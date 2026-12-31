"""Masuk lewat SAML 2.0 (SP-initiated, binding Redirect -> POST). Hanya pengguna ERP yang sudah ada.
ENV: SAML_IDP_SSO (URL https), SAML_IDP_ISSUER, SAML_IDP_CERT (path PEM), SAML_SP_ID, SAML_ACS (https://domain/saml/acs),
     SAML_USERS="email=nama_pengguna,..."
     SAML_SP_KEY (opsional): path PEM kunci privat RSA SP untuk EncryptedAssertion; beberapa path dipisah koma saat rotasi.
IdP harus menandatangani Assertion atau Response.
Enkripsi (W3C XML Encryption 1.1): isi AES-128/256-GCM atau CBC, kunci hanya RSA-OAEP (RSA v1.5 ditolak: Bleichenbacher).
CBC tidak berautentikasi (serangan Jager-Somorovsky), jadi hanya didekripsi bila tanda tangan Response sudah lolos."""

import base64
import datetime as dt
import hashlib
import os
import secrets
import time
import zlib
from urllib.parse import urlencode
from xml.sax.saxutils import quoteattr

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from lxml import etree

import vexra_v31_base as v
import vexra_v31_erp as erp

P = "urn:oasis:names:tc:SAML:2.0:protocol"
A = "urn:oasis:names:tc:SAML:2.0:assertion"
DS = "http://www.w3.org/2000/09/xmldsig#"
XE = "http://www.w3.org/2001/04/xmlenc#"
XE11 = "http://www.w3.org/2009/xmlenc11#"
NS = {"p": P, "a": A, "ds": DS, "xe": XE, "xe11": XE11}
GCM = {XE11 + "aes128-gcm": 16, XE11 + "aes256-gcm": 32}
CBC = {XE + "aes128-cbc": 16, XE + "aes256-cbc": 32}
OAEP = (XE + "rsa-oaep-mgf1p", XE11 + "rsa-oaep")
RINGKAS = {DS + "sha1": hashes.SHA1, XE + "sha256": hashes.SHA256, XE + "sha512": hashes.SHA512}
MGF = {XE11 + "mgf1sha1": hashes.SHA1, XE11 + "mgf1sha256": hashes.SHA256, XE11 + "mgf1sha512": hashes.SHA512}


def aktif() -> bool:
    return all(os.getenv(k) for k in ("SAML_IDP_SSO", "SAML_IDP_ISSUER", "SAML_IDP_CERT", "SAML_SP_ID", "SAML_ACS"))


def url_masuk() -> tuple:
    rid = "_" + secrets.token_hex(20)
    v.sql("DELETE FROM saml_state WHERE habis<%s", (time.time(),))
    v.sql("INSERT INTO saml_state VALUES(%s,%s)", (rid, time.time() + 600))
    kini = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    xml = (
        f'<samlp:AuthnRequest xmlns:samlp="{P}" xmlns:saml="{A}" ID="{rid}" Version="2.0" IssueInstant="{kini}" '
        f'AssertionConsumerServiceURL={quoteattr(os.environ["SAML_ACS"])}>'
        f'<saml:Issuer>{os.environ["SAML_SP_ID"]}</saml:Issuer></samlp:AuthnRequest>'
    )
    c = zlib.compressobj(wbits=-15)
    q = base64.b64encode(c.compress(xml.encode()) + c.flush()).decode()
    return os.environ["SAML_IDP_SSO"] + "?" + urlencode({"SAMLRequest": q}), rid


def _waktu(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def _xml(mentah: bytes):
    if len(mentah) > 200_000 or b"<!DOCTYPE" in mentah:
        raise ValueError("XML ditolak")
    return etree.fromstring(mentah, etree.XMLParser(resolve_entities=False, no_network=True))


def _kunci_sp() -> list:
    hasil = []
    for path in filter(None, (x.strip() for x in os.getenv("SAML_SP_KEY", "").split(","))):
        with open(path, "rb") as f:
            k = serialization.load_pem_private_key(f.read(), password=None)
        if not isinstance(k, rsa.RSAPrivateKey) or k.key_size < 2048:
            raise ValueError("SAML_SP_KEY harus RSA 2048 bit atau lebih")
        hasil.append(k)
    return hasil


def _sandi(el) -> bytes:
    return base64.b64decode("".join(el.findtext("xe:CipherData/xe:CipherValue", namespaces=NS).split()), validate=True)


def _buka(bungkus, bertanda: bool):
    """EncryptedAssertion -> Assertion. bertanda: ciphertext ini tercakup tanda tangan Response yang sah."""
    data = bungkus.findall("xe:EncryptedData", NS)
    kunci = bungkus.findall(".//xe:EncryptedKey", NS)
    if len(data) != 1 or len(kunci) != 1:
        raise ValueError("struktur enkripsi tidak didukung")
    data, kunci = data[0], kunci[0]
    alg = data.find("xe:EncryptionMethod", NS).get("Algorithm")
    ukuran = GCM.get(alg) or (CBC.get(alg) if bertanda else None)
    if not ukuran:
        raise ValueError("algoritma isi ditolak (CBC wajib Response bertanda tangan)")
    cara = kunci.find("xe:EncryptionMethod", NS)
    if cara.get("Algorithm") not in OAEP or cara.find("xe:OAEPparams", NS) is not None:
        raise ValueError("algoritma kunci ditolak")
    ringkas = cara.find("ds:DigestMethod", NS)
    ringkas = RINGKAS[DS + "sha1" if ringkas is None else ringkas.get("Algorithm")]
    mgf = cara.find("xe11:MGF", NS)
    #  rsa-oaep-mgf1p selalu MGF1-SHA1 menurut spesifikasi
    mgf = hashes.SHA1 if mgf is None or cara.get("Algorithm") == OAEP[0] else MGF[mgf.get("Algorithm")]
    oaep = padding.OAEP(mgf=padding.MGF1(mgf()), algorithm=ringkas(), label=None)
    sesi, terbungkus = None, _sandi(kunci)
    for k in _kunci_sp():
        try:
            sesi = k.decrypt(terbungkus, oaep)
            break
        except ValueError:
            continue
    if sesi is None or len(sesi) != ukuran:
        raise ValueError("kunci sesi tidak terbuka")
    isi = _sandi(data)
    if alg in GCM:  # IV 96 bit || sandi || tag 128 bit
        polos = AESGCM(sesi).decrypt(isi[:12], isi[12:], None)
    else:  # IV 128 bit || sandi; byte terakhir = panjang padding
        d = Cipher(algorithms.AES(sesi), modes.CBC(isi[:16])).decryptor()
        polos = d.update(isi[16:]) + d.finalize()
        if not polos or not 1 <= polos[-1] <= 16:
            raise ValueError("padding salah")
        polos = polos[:-polos[-1]]
    asersi = _xml(polos)
    if asersi.tag != f"{{{A}}}Assertion":
        raise ValueError("isi terenkripsi bukan Assertion")
    return asersi


def _asersi_sah(akar, sertifikat: str):
    """Assertion dari bagian yang bertanda tangan, baik yang polos maupun terenkripsi."""
    from signxml import XMLVerifier

    def periksa(el):
        return XMLVerifier().verify(el, x509_cert=sertifikat).signed_xml

    bungkus = akar.findall("a:EncryptedAssertion", NS)
    if not bungkus:
        sah = periksa(akar)
    else:
        if len(bungkus) != 1 or akar.findall("a:Assertion", NS):
            raise ValueError("harus tepat satu assertion")
        if akar.find("ds:Signature", NS) is None:
            #  Response tanpa tanda tangan: hanya GCM, dan Assertion di dalamnya wajib bertanda tangan
            sah = periksa(_buka(bungkus[0], False))
            if sah.tag != f"{{{A}}}Assertion":
                raise ValueError("assertion tidak ditandatangani")
            return sah
        sah = periksa(akar)
        if sah.tag != f"{{{P}}}Response":
            raise ValueError("tanda tangan Response tidak mencakup Response")
        dalam = sah.findall("a:EncryptedAssertion", NS)
        if len(dalam) != 1:
            raise ValueError("EncryptedAssertion di luar tanda tangan")
        return _buka(dalam[0], True)
    if sah.tag == f"{{{A}}}Assertion":
        return sah
    daftar = sah.findall("a:Assertion", NS) if sah.tag == f"{{{P}}}Response" else []
    if len(daftar) != 1:
        raise ValueError("assertion tidak ditandatangani")
    return daftar[0]


def selesai(respons_b64: str, rid_peramban: str) -> str:
    """Periksa SAMLResponse, terbitkan token ERP. Data hanya dibaca dari bagian yang ditandatangani."""
    try:
        akar = _xml(base64.b64decode(respons_b64, validate=False))
        with open(os.environ["SAML_IDP_CERT"], encoding="ascii") as f:
            sertifikat = f.read()
        status = akar.find("p:Status/p:StatusCode", NS)
        if akar.tag != f"{{{P}}}Response" or status is None or not status.get("Value", "").endswith(":Success"):
            raise ValueError("status bukan Success")
        asersi = _asersi_sah(akar, sertifikat)
        kini, longgar = dt.datetime.now(dt.UTC), dt.timedelta(seconds=60)
        if asersi.findtext("a:Issuer", namespaces=NS) != os.environ["SAML_IDP_ISSUER"]:
            raise ValueError("issuer salah")
        kond = asersi.find("a:Conditions", NS)
        if kond is None or not (_waktu(kond.get("NotBefore")) - longgar <= kini < _waktu(kond.get("NotOnOrAfter")) + longgar):
            raise ValueError("di luar masa berlaku")
        if os.environ["SAML_SP_ID"] not in [x.text for x in kond.findall("a:AudienceRestriction/a:Audience", NS)]:
            raise ValueError("audience salah")
        data = asersi.find("a:Subject/a:SubjectConfirmation/a:SubjectConfirmationData", NS)
        if data is None or data.get("Recipient") != os.environ["SAML_ACS"] or kini >= _waktu(data.get("NotOnOrAfter")) + longgar:
            raise ValueError("konfirmasi subjek salah")
        rid = data.get("InResponseTo") or ""
        email = (asersi.findtext("a:Subject/a:NameID", namespaces=NS) or "").strip().lower()
    except Exception as e:
        raise erp.Bad("respons SAML tidak sah") from e
    if not rid or not secrets.compare_digest(rid.encode(), rid_peramban.encode()):
        raise erp.Bad("respons bukan untuk peramban ini")
    if not v.sql("DELETE FROM saml_state WHERE rid=%s AND habis>%s RETURNING rid", (rid, time.time())).fetchone():
        raise erp.Bad("permintaan SAML tidak dikenal atau sudah dipakai")
    peta = dict(x.strip().lower().split("=", 1) for x in os.getenv("SAML_USERS", "").split(",") if "=" in x)
    nama = peta.get(email)
    if not nama or not v.sql("SELECT 1 FROM erp_users WHERE name=%s", (nama,)).fetchone():
        raise erp.Bad("akun tidak terdaftar")
    tok = secrets.token_urlsafe(32)
    v.sql("INSERT INTO erp_tokens VALUES(%s,%s,%s)",
          (hashlib.sha256(tok.encode()).hexdigest(), nama, time.time() + 8 * 3600))
    return tok


def pasang() -> None:
    v._db.executescript("CREATE TABLE IF NOT EXISTS saml_state(rid TEXT PRIMARY KEY, habis DOUBLE PRECISION);")
    if not aktif():
        return
    _kunci_sp()  # kunci salah harus gagal saat start, bukan saat orang masuk
    from fastapi import Request
    from fastapi.responses import RedirectResponse

    @erp.app.get("/saml/login")
    def masuk():
        url, rid = url_masuk()
        r = RedirectResponse(url, status_code=303)
        #  SameSite=None: balasan IdP adalah POST lintas situs
        r.set_cookie("saml", rid, max_age=600, httponly=True, secure=True, samesite="none", path="/saml")
        return r

    @erp.app.post("/saml/acs")
    async def acs(request: Request):
        from urllib.parse import parse_qs

        from fastapi import HTTPException

        isi = await request.body()
        if len(isi) > 300_000:
            raise HTTPException(413, "terlalu besar")
        try:
            tok = selesai(parse_qs(isi.decode("ascii", "replace")).get("SAMLResponse", [""])[0], request.cookies.get("saml", ""))
        except erp.Bad as e:
            raise HTTPException(401, str(e)) from e
        return RedirectResponse("/app#t=" + tok, status_code=303, headers={"Cache-Control": "no-store"})

