"""XAdES, SigV4, OIDC, fiskal, quotation, stok cabang, unggah, DLQ, RLS penuh. Butuh DATABASE_URL."""

import base64
import datetime as dt
import hashlib
import os
import tempfile
import time

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  S3_ENDPOINT="https://s3.uji", S3_BUCKET="b", S3_KEY="k", S3_SECRET="s",
                  OIDC_ISSUER="https://idp.uji", OIDC_CLIENT_ID="vx", OIDC_CLIENT_SECRET="r",
                  OIDC_REDIRECT="https://app.uji/sso/callback", OIDC_USERS="bos@uji.my=bos",
                  MYINVOIS_CLIENT_ID="i", MYINVOIS_CLIENT_SECRET="r")

import httpx
import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from lxml import etree

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_einvois as ei
import vexra_v31_erp as erp
import vexra_v31_lanjutan as L
import vexra_v31_simpan as S
import vexra_v31_sso as sso
import vexra_v31_ttd as T
from test_einvois import dok_my


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


#  SigV4: vektor resmi dokumentasi AWS (GET Object)
h = S.tanda("GET", "https://examplebucket.s3.amazonaws.com/test.txt", {"range": "bytes=0-9"}, b"",
            "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1", dt.datetime(2013, 5, 24))
cek(h["authorization"].endswith("f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"), "SigV4 cocok vektor AWS")

#  XAdES dengan sertifikat uji
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
nm = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "uji")])
kini = dt.datetime.now(dt.timezone.utc)
cert = (x509.CertificateBuilder().subject_name(nm).issuer_name(nm).public_key(key.public_key()).serial_number(7)
        .not_valid_before(kini).not_valid_after(kini + dt.timedelta(1)).sign(key, hashes.SHA256()))
pc = cert.public_bytes(serialization.Encoding.PEM)
pk = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
asal = ei.einvois(dok_my())["xml"]
s = T.tandatangani(asal, pc, pk)
r = etree.fromstring(s.encode())
sig = base64.b64decode(r.find(".//ds:SignatureValue", T.NS).text)
key.public_key().verify(sig, T.isi_bertanda(s.encode()), padding.PKCS1v15(), hashes.SHA256())
cek(T.isi_bertanda(s.encode()) == T.isi_bertanda(asal.encode()), "tanda tangan sah dan isi dokumen tidak berubah")
sp = r.find(".//xades:SignedProperties", T.NS)
cek(r.findall(".//ds:Reference/ds:DigestValue", T.NS)[1].text == base64.b64encode(hashlib.sha256(etree.tostring(sp, method="c14n")).digest()).decode(), "digest SignedProperties cocok")


def myinvois(q):
    if q.url.path == "/connect/token":
        return httpx.Response(200, json={"access_token": "t"})
    return httpx.Response(202, json={"submissionUid": "U1"})


cek(T.kirim(s, "INV-1", httpx.Client(transport=httpx.MockTransport(myinvois)))["submissionUid"] == "U1", "alur kirim MyInvois (server tiruan)")

erp.user_set("bos", "sandi-uji-panjang-123", "owner")
erp.user_set("toko", "sandi-uji-panjang-123", "finance")
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "toko")}


def api(siapa, aksi, **data):
    return erp.dispatch(aksi, data, tok[siapa])


cek(L.periode_fiskal(dt.date(2026, 4, 1), 4) == (2027, 1) and L.periode_fiskal(dt.date(2026, 3, 31), 4) == (2026, 12)
    and L.periode_fiskal(dt.date(2026, 12, 1), 1) == (2026, 12), "kalender fiskal")
import vexra_v31_lokal

vexra_v31_lokal.pasang()
api("bos", "lokal_kunci", cabang="MY-01", negara="MY", bahasa="ms", konfirmasi="MYR")
api("bos", "cabang_simpan", kode="MY-01", nama="Cabang KL", mata_uang="MYR", zona="Asia/Kuala_Lumpur")
api("bos", "cabang_pilih", kode="MY-01")
g = next(iter(v.GRADES))
q1 = api("bos", "quotation_buat", pelanggan="A", baris=f"{g}:2:10.50")[1]["result"]
q2 = api("bos", "quotation_buat", pelanggan="B", baris=f"{g}:1:1")[1]["result"]
cek("Total MYR 21.00" in q1["teks"] and q1["nomor"].endswith("00001") and q2["nomor"].endswith("00002"), "quotation bernomor per cabang")

erp.move(g, 10, "uji", "bos")
api("bos", "lokasi_buat", lokasi="R1", cabang="MY-01")
api("bos", "bin_taruh", lokasi="R1", kode=g, qty=3)
cek([(r["cabang"], r["kode"], r["fisik"]) for r in api("bos", "stok_gudang")[1]["result"]["bin"]] == [("MY-01", g, 3)], "stok per gudang")

kirim = []
S.taruh = lambda n, i, j: kirim.append((n, j))
png = base64.b64encode(b"\x89PNG\r\n\x1a\nxx").decode()
cek(api("bos", "berkas_unggah", data=png, rujukan="QC-1")[0] == 200 and kirim[0][1] == "image/png", "unggah PNG")
cek(api("bos", "berkas_unggah", data=base64.b64encode(b"<svg/>").decode(), rujukan="x")[0] == 400, "jenis lain ditolak")

import vexra_v31_core as core

t = core.Toko("HQ")
t.put("outbox", "m1", {"status": "MATI", "tujuan": "+60", "teks": "x"})
t.put("outbox", "m2", {"status": "TAK_PASTI", "tujuan": "+60", "teks": "x"})
ids = {x["id"] for x in api("bos", "dlq_daftar")[1]["result"]}
cek({"m1", "m2"} <= ids, "DLQ terpadu")
cek(api("bos", "dlq_ulang", antrean="modul40:HQ", id="m1")[0] == 200, "gagal pasti bisa diulang")
cek(api("bos", "dlq_ulang", antrean="modul40:HQ", id="m2")[0] == 400, "TAK_PASTI tidak diulang")

#  OIDC dengan penyedia tiruan
klaim = {}


def idp(q):
    if q.url.path.endswith("openid-configuration"):
        return httpx.Response(200, json={"issuer": "https://idp.uji", "authorization_endpoint": "https://idp.uji/a",
                                         "token_endpoint": "https://idp.uji/t", "jwks_uri": "https://idp.uji/k"})
    return httpx.Response(200, json={"id_token": jwt.encode(klaim, pk, algorithm="RS256")})


c = httpx.Client(transport=httpx.MockTransport(idp))


def coba(**ubah):
    url, state = sso.url_masuk(c)
    nonce = httpx.URL(url).params["nonce"]
    klaim.clear()
    klaim.update({"iss": "https://idp.uji", "aud": "vx", "sub": "1", "iat": int(time.time()), "exp": int(time.time()) + 60,
                  "nonce": nonce, "email": "bos@uji.my", "email_verified": True})
    klaim.update(ubah)
    try:
        return sso.selesai("kode", state, c, key.public_key()), state
    except erp.Bad:
        return None, state


tk, state = coba()
cek(erp.who(tk)["name"] == "bos", "SSO menerbitkan token")
for nama, ubah in (("audiens salah", {"aud": "lain"}), ("email belum verifikasi", {"email_verified": False}),
                   ("email tak terdaftar", {"email": "x@uji.my"}), ("nonce salah", {"nonce": "z"})):
    cek(coba(**ubah)[0] is None, "SSO menolak " + nama)
try:
    sso.selesai("kode", state, c, key.public_key())
    cek(False, "state dipakai ulang")
except erp.Bad:
    cek(True, "state hanya sekali pakai")

sisa = v.sql("SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='tenant_id' "
             "WHERE c.relkind='r' AND c.relnamespace=current_schema()::regnamespace AND NOT c.relrowsecurity").fetchall()
cek(not sisa, "semua tabel ber-tenant_id di schema aplikasi ber-RLS")

