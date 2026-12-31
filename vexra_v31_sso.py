"""Masuk lewat OIDC (authorization code + PKCE). Hanya pengguna ERP yang sudah ada; tidak membuat akun.
ENV: OIDC_ISSUER, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET, OIDC_REDIRECT (https://domain/sso/callback),
     OIDC_USERS="email=nama_pengguna,..."
MFA ditangani penyedia identitas."""

import base64
import hashlib
import os
import secrets
import time
from urllib.parse import urlencode

import vexra_v31_base as v
import vexra_v31_erp as erp


def aktif() -> bool:
    return all(os.getenv(k) for k in ("OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_REDIRECT"))


def peta_pengguna() -> dict:
    hasil = {}
    for x in os.getenv("OIDC_USERS", "").split(","):
        email, _, nama = x.strip().partition("=")
        if email and nama:
            hasil[email.lower()] = nama.strip().lower()
    return hasil


def _temukan(klien):
    iss = os.environ["OIDC_ISSUER"].rstrip("/")
    if not iss.startswith("https://"):
        raise erp.Bad("OIDC_ISSUER harus https")
    r = klien.get(iss + "/.well-known/openid-configuration")
    r.raise_for_status()
    return r.json()


def url_masuk(klien) -> tuple:
    """(url penyedia, state). Verifier dan nonce disimpan di database, berlaku 10 menit, sekali pakai."""
    d = _temukan(klien)
    state, nonce, ver = (secrets.token_urlsafe(32) for _ in range(3))
    v.sql("DELETE FROM sso_state WHERE habis<%s", (time.time(),))
    v.sql("INSERT INTO sso_state VALUES(%s,%s,%s,%s)", (state, nonce, ver, time.time() + 600))
    tantang = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).rstrip(b"=").decode()
    q = urlencode({"response_type": "code", "client_id": os.environ["OIDC_CLIENT_ID"],
                   "redirect_uri": os.environ["OIDC_REDIRECT"], "scope": "openid email", "state": state,
                   "nonce": nonce, "code_challenge": tantang, "code_challenge_method": "S256"})
    return d["authorization_endpoint"] + "?" + q, state


def selesai(code: str, state: str, klien, kunci_publik=None) -> str:
    """Tukar code, periksa id_token, terbitkan token ERP."""
    import jwt

    r = v.sql("DELETE FROM sso_state WHERE state=%s AND habis>%s RETURNING nonce, verifier", (state, time.time())).fetchone()
    if not r:
        raise erp.Bad("sesi SSO tidak dikenal atau kedaluwarsa")
    d = _temukan(klien)
    t = klien.post(d["token_endpoint"], data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": os.environ["OIDC_REDIRECT"],
        "client_id": os.environ["OIDC_CLIENT_ID"], "client_secret": os.environ["OIDC_CLIENT_SECRET"],
        "code_verifier": r["verifier"]})
    if t.status_code != 200:
        raise erp.Bad("penyedia identitas menolak")
    idt = t.json()["id_token"]
    try:
        k = kunci_publik or jwt.PyJWKClient(d["jwks_uri"]).get_signing_key_from_jwt(idt).key
        c = jwt.decode(idt, k, algorithms=["RS256", "ES256"], audience=os.environ["OIDC_CLIENT_ID"],
                       issuer=d["issuer"], options={"require": ["exp", "iat", "sub"]})
    except jwt.PyJWTError as e:
        raise erp.Bad("id_token tidak sah") from e
    if c.get("nonce") != r["nonce"] or c.get("email_verified") is not True:
        raise erp.Bad("nonce atau email tidak terverifikasi")
    nama = peta_pengguna().get(str(c.get("email", "")).lower())
    if not nama or not v.sql("SELECT 1 FROM erp_users WHERE name=%s", (nama,)).fetchone():
        raise erp.Bad("akun tidak terdaftar")
    tok = secrets.token_urlsafe(32)
    v.sql("INSERT INTO erp_tokens VALUES(%s,%s,%s)",
          (hashlib.sha256(tok.encode()).hexdigest(), nama, time.time() + 8 * 3600))
    return tok


def pasang() -> None:
    v._db.executescript(
        "CREATE TABLE IF NOT EXISTS sso_state(state TEXT PRIMARY KEY, nonce TEXT, verifier TEXT, habis DOUBLE PRECISION);"
    )
    if not aktif():
        return
    import httpx
    from fastapi import Request
    from fastapi.responses import RedirectResponse

    @erp.app.get("/sso/login")
    def masuk():
        with httpx.Client(timeout=10) as c:
            url, state = url_masuk(c)
        r = RedirectResponse(url, status_code=303)
        r.set_cookie("sso", state, max_age=600, httponly=True, secure=True, samesite="lax", path="/sso")
        return r

    @erp.app.get("/sso/callback")
    def balik(request: Request, code: str = "", state: str = ""):
        from fastapi import HTTPException

        if not state or not secrets.compare_digest(request.cookies.get("sso", ""), state):
            raise HTTPException(400, "sesi SSO tidak cocok")
        try:
            with httpx.Client(timeout=10) as c:
                tok = selesai(code, state, c)
        except erp.Bad as e:
            raise HTTPException(401, str(e)) from e
        r = RedirectResponse("/app#t=" + tok, status_code=303, headers={"Cache-Control": "no-store"})
        r.delete_cookie("sso", path="/sso")
        return r

