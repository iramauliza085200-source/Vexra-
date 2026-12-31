"""Tiket selesai -> tautan survei -> jawaban sekali -> CSAT/NPS. Butuh DATABASE_URL, VEXRA_DEV=1."""
import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

from fastapi.testclient import TestClient

import vexra_app
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_operasi as op
import vexra_v31_survei as s


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


u = {"name": "bos", "role": "owner"}
web = TestClient(vexra_app.app, base_url="http://localhost")


def tutup():
    return op.a_tiket_selesai({"id": op.a_tiket({"judul": "uji"}, u)["id"]}, u)["survei"]


a, b, c = tutup(), tutup(), tutup()
cek(web.get(a).status_code == 200 and s.a_ringkas({}, u)["dijawab"] == 0, "membuka tautan tidak menjawab")
cek(web.post(a, data={"csat": "5", "nps": "10"}).status_code == 200, "jawaban pertama diterima")
cek(web.post(a, data={"csat": "1", "nps": "0"}).status_code == 410, "jawaban kedua ditolak")
cek(web.post(b, data={"csat": "2", "nps": "3"}).status_code == 200, "jawaban pencela diterima")
cek(web.post(c, data={"csat": "9", "nps": "3"}).status_code == 410, "nilai di luar skala ditolak")
r = s.a_ringkas({}, u)
cek((r["terbit"], r["dijawab"], r["csat_persen"], r["nps"]) == (3, 2, 50.0, 0), "CSAT 50% dan NPS 0")
import json
import time

os.environ["PAY_PUBLIC_URL"] = "https://toko.contoh"
for b, lalu, keluar in (("60111111111", 60, 0), ("60122222222", 90000, 0), ("60133333333", 60, 1), ("tg_77", 90000, 0)):
    v.sql("INSERT INTO customers(tenant_id,buyer_id,optout,last_inbound) VALUES(%s,%s,%s,%s)", (erp.TENANT, b, keluar, time.time() - lalu))


def kirim(kontak):
    return op.a_tiket_selesai({"id": op.a_tiket({"judul": "uji", "kontak": kontak}, u)["id"]}, u)["kirim"]


cek(kirim("+60 11-111 1111") == "ANTRE", "WA dalam 24 jam diantrekan")
cek("24 jam" in kirim("60122222222"), "WA di luar jendela tidak dikirim")
cek("opt-out" in kirim("60133333333"), "opt-out dihormati")
cek(kirim("tg_77") == "ANTRE", "Telegram tidak dibatasi 24 jam")
cek("belum pernah" in kirim("60199999999"), "orang asing tidak dikirimi")
antrean = [json.loads(r["body"]) for r in v.sql("SELECT body FROM outbox").fetchall()]
cek(sorted(x["to"] for x in antrean) == ["60111111111", "tg_77"] and all("https://toko.contoh/survei/" in x["text"]["body"] for x in antrean), "isi kotak keluar benar")
print("LULUS survei")

