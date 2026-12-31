"""MPS, ATP, dan jadwal berkapasitas terbatas lewat pintu API; angka dihitung tangan."""

import os
from datetime import date, timedelta

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")

import vexra_app  # noqa: F401
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def api(_a, **data):
    return erp.dispatch(_a, data, tok)


def ok(_a, **data):
    s, r = api(_a, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


hari = date.fromisoformat(erp.today())
senin = hari - timedelta(days=hari.weekday())
m = [(senin + timedelta(weeks=i)).isoformat() for i in range(4)]
src = "Data uji rekaan"
ok("adjust", kode="A", grade="A", qty=100, reason="awal")
bom = ok("bom_buat", hasil="B", komponen="A:2")["id"]
for i, q in ((1, 30), (2, 30), (3, 30)):
    ok("mps_ramalan", kode="B", minggu=m[i], qty=q, dasar=src)
awal = ok("mps", kode="B", minggu=4, pagar=1, aman=5, lot=20)
stok0 = awal[0]["saldo"]
x = awal
cek([r["permintaan"] for r in x] == [0, 30, 30, 30], "di dalam pagar hanya pesanan, di luar pagar ramalan")
saldo = stok0
for r in x:
    saldo += r["pasokan_wo"] + r["rencana"] - r["permintaan"]
    assert r["saldo"] == saldo and (r["rencana"] % 20 == 0) and (r["minggu"] == m[0] or r["saldo"] >= 5), r
cek(True, "saldo proyeksi, kelipatan lot, dan stok aman")
minggu = next(r for r in x if r["rencana"])
wo = ok("mps_rilis", kode="B", minggu=4, pagar=1, aman=5, lot=20, periode=minggu["minggu"])
cek(wo["qty"] == minggu["rencana"], "rencana jadi WO bertenggat")
cek(api("mps_rilis", kode="B", minggu=4, pagar=1, aman=5, lot=20, periode=minggu["minggu"])[0] == 400, "tidak dirilis dua kali")

cek(api("jadwal_produksi")[0] == 400, "tanpa kalender ditolak")
ok("kalender_set", hari_kerja="1,2,3,4,5,6,7")
ok("pusat_simpan", kode="P1", menit_hari=100, tarif_jam="60")
bom2 = ok("bom_buat", hasil="C", komponen="A:1")["id"]
ok("rute_simpan", bom=bom2, urut=1, pusat="P1", setup=0, per_unit=10)
w1 = ok("wo_buat", bom=bom2, qty=15)["id"]  # 150 menit = 1,5 hari
w2 = ok("wo_buat", bom=bom2, qty=10)["id"]  # 100 menit = 1 hari
h = lambda n: (hari + timedelta(days=n)).isoformat()  # noqa: E731
ok("wo_tenggat", id=w2, tanggal=h(0))
ok("wo_tenggat", id=w1, tanggal=h(5))
j = {r["wo"]: r for r in ok("jadwal_produksi")}
cek((j[w2]["operasi"][0]["mulai"], j[w2]["selesai"]) == (h(0), h(0)), "tenggat terawal dikerjakan dulu")
cek((j[w1]["operasi"][0]["mulai"], j[w1]["selesai"]) == (h(1), h(2)), "kapasitas tidak ditumpuk")
cek(j[wo["wo"]]["tanpa_rute"], "WO tanpa rute ditandai")
print("LULUS mps")

