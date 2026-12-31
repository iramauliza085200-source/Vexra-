"""Rotasi FIELD_KEY: semua tempat tersandi pindah ke kunci baru, lalu kunci lama boleh dibuang."""
import base64
import os

LAMA, BARU = (base64.b64encode(c * 32).decode() for c in (b"a", b"b"))
os.environ["FIELD_KEY"] = LAMA
os.environ.pop("FIELD_KEY_LAMA", None)

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_gaji_sandi as G
import vexra_v31_portal as P
import vexra_v31_putar_kunci as R
import vexra_v31_rahasia as S


def cek(syarat, apa):
    assert syarat, apa
    print("OK", apa)


T = v.TENANT
v.sql("INSERT INTO pii_kunci VALUES(%s,'s1',%s)", (T, S.sandi("kunci-subjek")))
v.sql("INSERT INTO ent_bank_accounts(tenant_id,cabang,bank,pemilik,nomor,swift,status,diusulkan_oleh,dibuat) "
      "VALUES(%s,'HQ','b','p',%s,'','MENUNGGU','u','t')", (T, S.sandi("12345678")))
v.sql("INSERT INTO ent_mfa(name,secret) VALUES('u',%s)", (S.sandi("MFARAHASIA"),))
G.tulis("employees", {"name": "A", "role": "r", "country": "MY", "salary": 100, "ded_employee": 0, "cost_employer": 0})
rahasia = sorted(R.RAHASIA)[0]
P.toko()[1].put("setelan", "toko", {rahasia: S.sandi("token-uji")})
cek(R.putar(False) == 0, "semua memakai kunci pertama")

os.environ.update(FIELD_KEY=BARU, FIELD_KEY_LAMA=LAMA)
cek(S.buka(v.sql("SELECT secret FROM ent_mfa").fetchone()[0]) == "MFARAHASIA", "kunci lama masih bisa membaca")
cek(R.putar(False) == 5 and R.putar() == 5 and R.putar() == 0, "lima tempat pindah, aman diulang")

del os.environ["FIELD_KEY_LAMA"]
cek(S.buka(v.sql("SELECT kunci FROM pii_kunci").fetchone()[0]) == "kunci-subjek"
    and S.buka(v.sql("SELECT nomor FROM ent_bank_accounts").fetchone()[0]) == "12345678"
    and G.baca("employees")[0]["salary"] == 100
    and P.setelan()[rahasia] == "token-uji", "terbaca tanpa kunci lama")

os.environ["FIELD_KEY"] = LAMA
try:
    S.buka(v.sql("SELECT secret FROM ent_mfa").fetchone()[0])
    raise SystemExit("kunci lama masih membuka")
except S.InvalidTag:
    print("OK kunci lama tidak lagi membuka")
print("PUTAR KUNCI LULUS")

