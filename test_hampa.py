"""Ruang Hampa tahap 1: BOCPD, penilaian, dan jejak di PostgreSQL."""
import os
import random

import vexra_v31_hampa as H
import vexra_v31_merkle as MK

acak = random.Random(7)
tenang = [int(acak.random() < 0.05) for _ in range(100)]
serang = tenang + [1] * 12
assert H.percabangan([float(i) for i in range(10)]) is None
assert not H.nilai(tenang)["berubah"]
assert H.nilai(serang)["berubah"]
assert not H.nilai([1] * 10)["berubah"]
for _ in range(40):
    H.catat("203.0.113.9", "/x", 200)
baris = H.laporan()
assert baris and baris[0]["n"] >= 40 and "203.0.113.9" not in str(baris)
bersih = [[int(acak.random() < 0.03) for _ in range(60)] for _ in range(400)]
h = H.gladi_nilai(bersih)
print(h)
assert h["sumber"] == 400 and min(h["batas_bawah_deteksi"].values()) >= 0.8
assert H.pelan([0, 0, 0, 0, 1] * 30, 0.03) and not H.pelan([0] * 200, 0.03)
assert H.laju_wajar([0.0] * 9 + [1.0] * 3) == 0.01  # pencemar minoritas tidak menggeser
assert H.gladi_nilai(bersih[:20])["vonis"] == "BELUM"  # sampel kecil tidak pernah cukup
assert H.gladi_nilai([])["vonis"] == "BELUM"
assert H.gladi()["sumber"] >= 1
kal = [H.skor_cusum(b[:30], 0.03) for b in bersih]
g = H.gerbang([H.skor_cusum([0] * 30, 0.03), H.skor_cusum([1] * 30, 0.03)], kal)
assert [x["gerbang"] for x in g] == ["lolos", "verifikasi"], g
assert H.gerbang([9.0], kal[:50])[0]["gerbang"] == "belum_kalibrasi"
assert "gerbang" in H.laporan()[0]
for i in range(3):
    for j in ("/.env", "/wp-admin", "/x1", "/x2"):
        H.catat(f"198.51.100.{i}", j, 404)
lap = H.laporan()
jahat = [x for x in lap if x["ranjau"]]
assert len(jahat) == 3 and len({x["kampanye"] for x in jahat}) == 1 and jahat[0]["kampanye"]
assert not next(x for x in lap if not x["ranjau"])["kampanye"]
w = H.tandai(jahat[0]["sumber"], True)["bobot"]
assert w["ranjau"] > w["berubah"], w
assert H.laporan()[0]["ranjau"]
try:
    H.tandai("tidak-ada", True)
    raise AssertionError("harus KeyError")
except KeyError:
    pass
os.environ.update(VEXRA_LOG_SEED="11" * 32, VEXRA_LOG_ASAL="uji.vexra")
s1 = H.segel()
assert s1["n"] >= 3 and s1["catatan"].startswith("uji.vexra/hampa")
assert H.segel()["baru"] == 0  # tidak dicatat ganda
H.tandai(jahat[1]["sumber"], False)
s2 = H.segel()
b = H.bukti(0, s1["n"])
akar = bytes.fromhex(b["akar"])
assert MK.verifikasi_inklusi(b["isi"].encode(), 0, b["n"], [bytes.fromhex(x) for x in b["inklusi"]], akar)
assert MK.verifikasi_konsistensi(s1["n"], b["n"], bytes.fromhex(s1["akar"]), akar,
                                 [bytes.fromhex(x) for x in b["konsistensi"]])
db = H._sambung()
db.execute("UPDATE hampa_bukti SET isi=isi || ' ' WHERE n=0")  # orang dalam mengubah bukti
db.close()
c = H.bukti(1, s1["n"])
assert not MK.verifikasi_konsistensi(s1["n"], c["n"], bytes.fromhex(s1["akar"]), bytes.fromhex(c["akar"]),
                                     [bytes.fromhex(x) for x in c["konsistensi"]])

#  audit: pemindai berjumlah sedikit tidak boleh tersembunyi di balik sumber yang ramai
for i in range(5):
    for _ in range(80):
        H.catat(f"192.0.2.{i}", "/ramai", 200)
H.catat("192.0.2.200", "/.env", 404)
assert H.laporan(maks=20)[0]["ranjau"] and any(x["ranjau"] and x["n"] == 1 for x in H.laporan(maks=20))

#  audit: database bermasalah tidak membuang jejak
class Rusak:
    def tx(self):
        raise RuntimeError("putus")

H.catat("192.0.2.201", "/y", 500)
antre = len(H._penyangga)
try:
    H.tulis(Rusak())
except RuntimeError:
    pass
assert len(H._penyangga) == antre >= 1

#  audit: vonis yang terulang sesudah 24 jam dicatat lagi
db = H._sambung()
v = [{"jenis": "vonis", "sumber": "ulang", "suara": "0001"}]
assert H._tambah(db, v) == 1 and H._tambah(db, v) == 0
asli = H.time.time
H.time.time = lambda: asli() + 90000
assert H._tambah(db, v) == 1
H.time.time = asli
db.close()
print("LULUS hampa")

