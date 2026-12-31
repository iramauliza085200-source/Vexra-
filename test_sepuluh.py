"""Uji ujung ke ujung 10 mesin lewat pintu API asli (butuh DATABASE_URL). Data uji buatan."""
import os
from datetime import date, timedelta

os.environ.update(VEXRA_DEV="1", VEXRA_OFFLINE_KEY="k" * 32, VEXRA_OFFLINE_KUOTA="100")
os.environ.setdefault("VEXRA_DB", ":memory:")

import vexra_v31_growth as g
import vexra_v31_sepuluh as O

erp = g.erp
erp.user_set("owner", "rahsia-sangat-panjang", "owner")
T = erp.login("owner", "rahsia-sangat-panjang")


def call(a, d=None, kode=200):
    c, b = erp.dispatch(a, d or {}, T)
    assert c == kode, (a, c, b)
    return b.get("result", b.get("error"))


besok = (date.today() + timedelta(days=9)).isoformat()
i = call("janji_baru", {"isi": "kirim 10 bal", "tenggat": besok})["id"]
call("janji_hasil", {"id": i, "tepat": "ya"})
call("janji_hasil", {"id": i, "tepat": "tidak"}, 400)
assert call("paspor")["tepat"] == 1
g.v.sql("DELETE FROM sepuluh_janji")
call("paspor", kode=400)  # penghapusan ketahuan dari audit

kargo = dict(kg=500000, m3=30, tipe="20ft", jumlah=1, asal=[3.0, 101.4], tujuan=[51.9, 4.5], jam=48, moda="laut")
assert len(call("fraud_fisika", kargo)["pelanggaran"]) == 2
pid = call("po_new", {"grade": "A", "qty": 5, "unit_cost": 10, "supplier": "Ali"})["id"]
call("po_receive", {"id": pid, "kargo": kargo}, 400)
call("po_receive", {"id": pid})
assert call("titik_rapuh") == [("ali", ["A"])]

for code, cur in (("ID01", "IDR"), ("SG01", "SGD")):
    call("entity_add", {"code": code, "name": code, "currency": cur})
call("fx_set", {"currency": "IDR", "rate": "0.00027"})
call("fx_set", {"currency": "SGD", "rate": "3.3"})
call("intercompany", {"lender": "ID01", "borrower": "SG01", "amount": "330", "key": "a"})
call("intercompany", {"lender": "SG01", "borrower": "ID01", "amount": "100", "key": "b"})
n = call("netting")
assert n["utang_awal"] == 2 and len(n["transfer"]) == 1 and n["transfer"][0][:2] == ["SG01", "ID01"], n
assert "ikut_gagal" in call("domino_kas", {"gagal": "SG01"})

call("tender_add", {"tujuan": "ID", "buyer": "Uji", "nilai": 1000, "mata_uang": "SGD", "biaya": 2000, "ongkir": 100, "kemasan": 0})
k = call("kurs_pembunuh")[0]
assert abs(k["kurs_batas"] - 2.1) < 1e-9 and k["status"] == "AMAN", k

r = []
O.catat_offline(r, b"k" * 32, 40, "x1", 100)
paket = {"rantai": r, "kepala": [1, r[-1]["tanda"]]}
assert call("offline_sinkron", paket)["baru"] == 1 and call("offline_sinkron", paket)["baru"] == 0
call("offline_sinkron", {"rantai": [], "kepala": [0, ""]}, 400)

call("tolakan_catat", {"id": "d1", "aturan": "margin", "untung": 50})
assert call("rapor_aturan")["margin"]["vonis"] == "DATA_KURANG"
assert call("nilai_kini", dict(jumlah=100, hari=0, pd=0.5, lgd=1, bunga=0.1))["nilai_kini"] == 50
assert call("biaya_diskon", dict(diskon=0.02, hari=20, bunga=0.12))["saran"].startswith("TOLAK")
assert g.v.audit_verify()
print("SEPULUH SISTEM LULUS")

