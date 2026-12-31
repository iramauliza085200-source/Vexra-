"""Alur hulu ke hilir lewat HTTP: masuk, cabang, stok, varian, quotation, MFA terenkripsi, SAML, RLS inti."""

import base64
import datetime as dt
import os
import tempfile
import time

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  FIELD_KEY=base64.b64encode(os.urandom(32)).decode(), RLS_INTI="1",
                  SAML_IDP_SSO="https://idp.uji/sso", SAML_IDP_ISSUER="https://idp.uji", SAML_IDP_CERT=os.path.join(d, "idp.pem"),
                  SAML_SP_KEY=os.path.join(d, "sp.pem"), SAML_SP_ID="vexra", SAML_ACS="https://app.uji/saml/acs", SAML_USERS="bos@uji.my=bos")

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from lxml import etree
from signxml import XMLSigner


def sertifikat():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nm = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "idp")])
    kini = dt.datetime.now(dt.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(nm).issuer_name(nm).public_key(key.public_key()).serial_number(1)
         .not_valid_before(kini - dt.timedelta(1)).not_valid_after(kini + dt.timedelta(1)).sign(key, hashes.SHA256()))
    return (c.public_bytes(serialization.Encoding.PEM),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


pc, pk = sertifikat()
with open(os.environ["SAML_IDP_CERT"], "wb") as f:
    f.write(pc)
spc, spk = sertifikat()
with open(os.environ["SAML_SP_KEY"], "wb") as f:
    f.write(spk)

import vexra_app
import vexra_v31_base as v
import vexra_v31_core as core
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_portal as portal
import vexra_v31_saml as saml


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
c = TestClient(vexra_app.app, base_url="http://127.0.0.1")
tok = c.post("/api/login", json={"name": "bos", "password": "sandi-uji-panjang-123"}).json()["token"]


def api(aksi, _tok=None, **data):
    return c.post("/api/" + aksi, json=data, headers={"Authorization": "Bearer " + (_tok or tok)})


def ok(aksi, **data):
    r = api(aksi, **data)
    if r.status_code != 200:
        raise AssertionError(f"{aksi}: {r.status_code} {r.text}")
    return r.json()["result"]


g = next(iter(v.GRADES))
ok("lokal_kunci", cabang="MY-01", negara="MY", bahasa="ms", konfirmasi="MYR")
ok("cabang_simpan", kode="MY-01", nama="Cabang KL", mata_uang="MYR", zona="Asia/Kuala_Lumpur")
ok("cabang_pilih", kode="MY-01")
ok("fiskal_set", cabang="MY-01", bulan_mulai=4)
erp.move(g, 10, "uji", "bos")
ok("sku_simpan", sku="KAOS", nama="Kaos", kode=g)
ok("varian_buat", induk="KAOS", sku="KAOS-M", atribut="ukuran M")
ok("varian_buat", induk="KAOS", sku="KAOS-L", atribut="ukuran L")
ok("varian_stok", sku="KAOS-M", qty=6)
cek(api("varian_stok", sku="KAOS-L", qty=10**5).status_code == 400, "stok varian tidak melebihi stok fisik")
ok("varian_stok", sku="KAOS-M", qty=-2)
cek([x["qty"] for x in ok("varian_daftar")] == [0, 4], "stok varian lewat HTTP")
ok("lokasi_buat", lokasi="R1", cabang="MY-01")
ok("bin_taruh", lokasi="R1", kode=g, qty=3)
q = ok("quotation_buat", pelanggan="Toko A", baris=f"{g}:2:10")
cek("Total MYR 20.00" in q["teks"], "alur cabang -> stok -> quotation")

#  MFA tersimpan terenkripsi dan tetap bisa dipakai
sec = ok("mfa_enroll")["secret"]
mentah = v.sql("SELECT secret FROM ent_mfa WHERE name='bos'").fetchone()[0]
cek(mentah.startswith("enc1:") and sec not in mentah, "rahasia MFA terenkripsi")
ok("mfa_confirm", otp=ent.totp(sec, int(time.time() // 30)))
r = c.post("/api/login", json={"name": "bos", "password": "sandi-uji-panjang-123", "otp": ent.totp(sec, int(time.time() // 30) + 1)})
cek(r.status_code == 200, "masuk dengan OTP dari rahasia terenkripsi")

#  token bot di setelan terenkripsi
import vexra_v31_rahasia as R

portal.toko()[1].put("setelan", "toko", {"tg_token": R.sandi("123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ012345")})
cek(portal.setelan()["tg_token"].startswith("123456:") and portal.toko()[1].get("setelan", "toko")["tg_token"].startswith("enc1:"),
    "token bot terenkripsi")

#  SAML
P, A = saml.P, saml.A


def respons(rid, tanda=True, **ubah):
    z = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    kini = dt.datetime.now(dt.timezone.utc)
    x = {"email": "bos@uji.my", "aud": "vexra", "iss": "https://idp.uji", "sampai": kini + dt.timedelta(minutes=5)}
    x.update(ubah)
    asersi = etree.fromstring(
        f'<a:Assertion xmlns:a="{A}" ID="_a1" Version="2.0" IssueInstant="{z(kini)}"><a:Issuer>{x["iss"]}</a:Issuer>'
        f'<a:Subject><a:NameID>{x["email"]}</a:NameID><a:SubjectConfirmation><a:SubjectConfirmationData InResponseTo="{rid}" '
        f'Recipient="https://app.uji/saml/acs" NotOnOrAfter="{z(x["sampai"])}"/></a:SubjectConfirmation></a:Subject>'
        f'<a:Conditions NotBefore="{z(kini - dt.timedelta(minutes=1))}" NotOnOrAfter="{z(x["sampai"])}"><a:AudienceRestriction>'
        f'<a:Audience>{x["aud"]}</a:Audience></a:AudienceRestriction></a:Conditions></a:Assertion>')
    if tanda:
        asersi = XMLSigner(c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#").sign(asersi, key=pk, cert=pc.decode(), reference_uri="_a1")
    r = etree.Element(f"{{{P}}}Response", ID="_r1", Version="2.0")
    etree.SubElement(etree.SubElement(r, f"{{{P}}}Status"), f"{{{P}}}StatusCode", Value="urn:oasis:names:tc:SAML:2.0:status:Success")
    r.append(asersi)
    return base64.b64encode(etree.tostring(r)).decode()


def acs(isi, rid=None):
    if rid is None:  # peramban yang memulai membawa cookie berisi ID permintaan
        rid = etree.fromstring(base64.b64decode(isi)).find(".//{%s}SubjectConfirmationData" % A).get("InResponseTo")
    return c.post("/saml/acs", data={"SAMLResponse": isi}, headers={"Cookie": "saml=" + rid}, follow_redirects=False)


cek(c.get("/saml/login", follow_redirects=False).headers["location"].startswith("https://idp.uji/sso?SAMLRequest="), "SAML mengalihkan ke IdP")
rid = saml.url_masuk()[1]
baik = respons(rid)
cek(acs(baik, rid="_peramban_lain").status_code == 401, "SAML ditolak di peramban lain")
r = acs(baik)
cek(r.status_code == 303 and erp.who(r.headers["location"].split("#t=")[1])["name"] == "bos", "SAML menerbitkan token")
cek(acs(baik).status_code == 401, "respons SAML tidak bisa dipakai ulang")
cek(acs(respons(saml.url_masuk()[1], tanda=False)).status_code == 401, "tanpa tanda tangan ditolak")
for nama, ubah in (("audience", {"aud": "lain"}), ("issuer", {"iss": "x"}), ("email", {"email": "x@uji.my"}),
                   ("kedaluwarsa", {"sampai": dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=10)})):
    cek(acs(respons(saml.url_masuk()[1], **ubah)).status_code == 401, "SAML menolak " + nama + " salah")
diubah = base64.b64encode(base64.b64decode(respons(saml.url_masuk()[1], email="x@uji.my")).replace(b"x@uji.my", b"bos@uji.my")).decode()
cek(acs(diubah).status_code == 401, "isi yang diubah setelah ditandatangani ditolak")


#  SAML EncryptedAssertion (W3C XML Encryption 1.1)
XE, XE11 = saml.XE, saml.XE11
SP = x509.load_pem_x509_certificate(spc).public_key()
LAIN = x509.load_pem_x509_certificate(sertifikat()[0]).public_key()


def terenkripsi(rid, alg=XE11 + "aes256-gcm", tanda_asersi=True, tanda_response=False, pub=None,
                alg_kunci=XE + "rsa-oaep-mgf1p", rusak=False, **ubah):
    r = etree.fromstring(base64.b64decode(respons(rid, tanda=tanda_asersi, **ubah)))
    asersi = r.find("{%s}Assertion" % A)
    polos, sesi = etree.tostring(asersi), os.urandom(16 if "128" in alg else 32)
    if alg.endswith("gcm"):
        iv = os.urandom(12)
        isi = iv + AESGCM(sesi).encrypt(iv, polos, None)
    else:
        iv, n = os.urandom(16), 16 - len(polos) % 16
        e = Cipher(algorithms.AES(sesi), modes.CBC(iv)).encryptor()
        isi = iv + e.update(polos + os.urandom(n - 1) + bytes([n])) + e.finalize()
    if rusak:
        isi = isi[:-1] + bytes([isi[-1] ^ 1])
    bantalan = (padding.PKCS1v15() if alg_kunci.endswith("rsa-1_5")
                else padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None))
    b64 = lambda b: base64.b64encode(b).decode()
    bungkus = etree.fromstring(
        f'<a:EncryptedAssertion xmlns:a="{A}"><e:EncryptedData xmlns:e="{XE}"><e:EncryptionMethod Algorithm="{alg}"/>'
        f'<d:KeyInfo xmlns:d="{saml.DS}"><e:EncryptedKey><e:EncryptionMethod Algorithm="{alg_kunci}"/><e:CipherData>'
        f'<e:CipherValue>{b64((pub or SP).encrypt(sesi, bantalan))}</e:CipherValue></e:CipherData></e:EncryptedKey></d:KeyInfo>'
        f'<e:CipherData><e:CipherValue>{b64(isi)}</e:CipherValue></e:CipherData></e:EncryptedData></a:EncryptedAssertion>')
    r.replace(asersi, bungkus)
    if tanda_response:
        r = XMLSigner(c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#").sign(r, key=pk, cert=pc.decode(), reference_uri="_r1")
    return base64.b64encode(etree.tostring(r)).decode()


def coba(**kw):
    rid = saml.url_masuk()[1]
    return acs(terenkripsi(rid, **kw), rid=rid).status_code


for alg in (XE11 + "aes128-gcm", XE11 + "aes256-gcm"):
    cek(coba(alg=alg) == 303, "SAML terenkripsi diterima: " + alg.split("#")[1])
for alg in (XE + "aes128-cbc", XE + "aes256-cbc"):
    cek(coba(alg=alg, tanda_asersi=False, tanda_response=True) == 303, "CBC diterima bila Response bertanda: " + alg.split("#")[1])
    cek(coba(alg=alg) == 401, "CBC tanpa tanda tangan Response ditolak: " + alg.split("#")[1])
cek(coba(tanda_asersi=False, tanda_response=True) == 303, "GCM dengan Response bertanda diterima")
for nama, kw in (("tanpa tanda tangan", {"tanda_asersi": False}), ("RSA v1.5", {"alg_kunci": XE + "rsa-1_5"}),
                 ("kunci SP lain", {"pub": LAIN}), ("sandi diubah", {"rusak": True}), ("audience salah", {"aud": "lain"}),
                 ("CBC untuk kunci SP lain", {"alg": XE + "aes256-cbc", "tanda_response": True, "pub": LAIN})):
    cek(coba(**kw) == 401, "SAML terenkripsi menolak " + nama)
rid = saml.url_masuk()[1]
sekali = terenkripsi(rid)
cek(acs(sekali, rid=rid).status_code == 303 and acs(sekali, rid=rid).status_code == 401, "respons terenkripsi tidak bisa dipakai ulang")
x = base64.b64decode(terenkripsi(saml.url_masuk()[1], alg=XE + "aes256-cbc", tanda_response=True))
i = x.rindex(b"</e:CipherValue>") - 8
x = x[:i] + (b"A" if x[i:i + 1] != b"A" else b"B") + x[i + 1:]
cek(acs(base64.b64encode(x).decode(), rid="_x").status_code == 401, "ciphertext CBC yang diubah ditolak sebelum dekripsi")
os.environ["SAML_SP_KEY"] = ""
cek(coba() == 401, "tanpa SAML_SP_KEY, assertion terenkripsi ditolak")
with open(os.path.join(d, "sp_baru.pem"), "wb") as f:
    f.write(sertifikat()[1])
os.environ["SAML_SP_KEY"] = os.path.join(d, "sp_baru.pem") + "," + os.path.join(d, "sp.pem")
cek(coba() == 303, "rotasi: kunci lama masih diterima di samping yang baru")

#  RLS tabel inti
t = core.Toko("HQ")
t.put("uji", "a", 1)
core.Toko("HQ/KL").put("uji", "b", 2)
cek(t.get("uji", "a") == 1, "perusahaan sendiri tetap bisa baca")
if not core.DB.execute("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone()[0]:
    try:
        core.DB.execute("INSERT INTO ent VALUES('LAIN',-1,'x','DATA','1',NULL)")
        cek(False, "tulis perusahaan lain lolos")
    except Exception:
        cek(True, "RLS menolak tulis atas nama perusahaan lain")

