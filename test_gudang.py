"""Stok per gudang/bin: reservasi per bin, pindah antar gudang, dan isi bin ikut stok di semua jalur keluar. Butuh DATABASE_URL."""

import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_gudang as gudang


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


for n, r in (("bos", "owner"), ("g1", "gudang"), ("jual", "marketing")):
    erp.user_set(n, "sandi-uji-panjang-123", r)
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "g1", "jual")}


def ok(_a, siapa="bos", **data):
    s, r = erp.dispatch(_a, data, tok[siapa])
    assert s == 200, (_a, s, r)
    return r["result"]


def tolak(_a, siapa="bos", **data):
    return erp.dispatch(_a, data, tok[siapa])[0] in (400, 403)


g = sorted(v.GRADES)[0]
erp.opening_stock()
ok("adjust", grade=g, qty=100 - v.stock_of(erp.TENANT, g), reason="set 100")


def isi():
    return {r["lokasi"]: (r["fisik"], r["direservasi"]) for r in ok("stok_gudang")["bin"] if r["kode"] == g}


def barang():
    return next(r for r in ok("stok_gudang")["barang"] if r["kode"] == g)


def selalu_benar():
    b = barang()
    assert b["belum_ditempatkan"] >= 0, b
    assert all(f >= r >= 0 for f, r in isi().values()), isi()


ok("lokasi_buat", lokasi="a1", cabang="MY-01", gudang="KL")
ok("lokasi_buat", lokasi="a2", cabang="MY-01", gudang="KL")
ok("lokasi_buat", lokasi="p1", cabang="MY-02", gudang="PG")
ok("bin_taruh", "g1", lokasi="A1", kode=g, qty=40)
ok("bin_taruh", "g1", lokasi="A2", kode=g, qty=20)
cek(barang()["belum_ditempatkan"] == 40, "sisa stok tercatat belum ditempatkan")
cek(tolak("bin_taruh", lokasi="A1", kode=g, qty=41), "bin tidak bisa melebihi stok")
cek(tolak("stok_pindah", "jual", dari="A1", ke="A2", kode=g, qty=1, alasan="x"), "peran tanpa akses gudang ditolak")

#  keluar tanpa menyebut bin: yang belum ditempatkan dulu, lalu bin
ok("adjust", grade=g, qty=-30, reason="keluar")
cek(isi() == {"A1": (40, 0), "A2": (20, 0)}, "stok belum ditempatkan terpakai lebih dulu")
ok("adjust", grade=g, qty=-15, reason="keluar")
cek(isi() == {"A1": (35, 0), "A2": (20, 0)} and barang()["stok"] == 55, "kelebihan dipotong dari bin, bukan dibiarkan")
selalu_benar()

#  pindah antar gudang dua langkah
ok("adjust", grade=g, qty=45, reason="masuk")
r = ok("stok_pindah", "g1", dari="A1", ke="P1", kode=g, qty=10, alasan="isi ulang Penang")
cek(r["status"] == "DIKIRIM" and barang()["dalam_perjalanan"] == 10, "antar gudang: dalam perjalanan")
cek(v.available(erp.TENANT, g) == 90, "barang dalam perjalanan tidak bisa dijual")
cek(tolak("opname_hitung", "g1", hitung=f"{g}:100"), "opname ditolak selama ada kiriman")
cek(tolak("adjust", grade=g, qty=-91, reason="x"), "barang dalam perjalanan tidak bisa dikeluarkan")
ok("stok_pindah_terima", "g1", id=r["id"], keputusan="DITERIMA")
cek(isi()["P1"] == (10, 0) and barang()["dalam_perjalanan"] == 0, "diterima di gudang tujuan")
cek(tolak("stok_pindah_terima", id=r["id"], keputusan="DITERIMA"), "tidak bisa diterima dua kali")
r = ok("stok_pindah", dari="P1", ke="A1", kode=g, qty=4, alasan="salah kirim")
ok("stok_pindah_terima", id=r["id"], keputusan="BATAL")
cek(isi()["P1"] == (10, 0), "batal mengembalikan ke asal")
cek(ok("stok_pindah", dari="A2", ke="A1", kode=g, qty=5, alasan="rapikan")["status"] == "SELESAI", "dalam gudang selesai seketika")
cek(isi() == {"A1": (30, 0), "A2": (15, 0), "P1": (10, 0)}, "isi bin setelah pindah")
selalu_benar()

#  reservasi per bin pada sales order
tempo = (date.fromisoformat(erp.today()) + timedelta(30)).isoformat()
ok("harga_set", grade=g, harga=200, min_qty=1)
ok("piutang_plafon", pelanggan="PT Maju", batas=10**6)
so = ok("so_buat", "jual", pelanggan="PT Maju", barang=f"{g}:20")["nomor"]
cek(tolak("so_konfirmasi", nomor=so, gudang="PG"), "gudang yang kurang stok ditolak")
cek(isi()["P1"] == (10, 0), "penolakan tidak meninggalkan reservasi")
ok("so_konfirmasi", nomor=so, gudang="KL")
cek(isi()["A1"] == (30, 20) and v.available(erp.TENANT, g) == 80, "direservasi di bin gudang KL")
cek(tolak("pick", lokasi="A1", kode=g, qty=11), "pick tidak boleh mengambil yang direservasi")
cek(tolak("stok_pindah", dari="A1", ke="P1", kode=g, qty=11, alasan="x"), "pindah tidak boleh membawa reservasi")

#  keluar tanpa bin tidak boleh memakan reservasi bin
ok("adjust", grade=g, qty=-70, reason="keluar besar")
cek(isi().get("A1") == (20, 20) and barang()["stok"] == 30, "reservasi bin utuh saat stok lain keluar")
cek(tolak("adjust", grade=g, qty=-11, reason="x"), "sisanya tidak cukup: ditolak")
selalu_benar()

k = ok("so_kirim", "g1", nomor=so, grade=g, qty=8, ref="k1", tempo=tempo)
cek(k["dari_bin"] == {"A1": 8} and isi()["A1"] == (12, 12), "kirim memotong bin yang direservasi")
ulang = ok("so_kirim", "g1", nomor=so, grade=g, qty=8, ref="k1", tempo=tempo)
cek(ulang["ulang"] and isi()["A1"] == (12, 12), "ref sama tidak memotong dua kali")
cek(tolak("so_kirim", nomor=so, grade=g, qty=12, ref="k2", tempo=tempo, lokasi="P9"), "bin tidak dikenal ditolak")
k = ok("so_kirim", "g1", nomor=so, grade=g, qty=5, ref="k3", tempo=tempo, lokasi="P1")
cek(k["dari_bin"] == {"P1": 5} and isi()["P1"] == (5, 0) and isi()["A1"] == (12, 7), "kirim dari bin lain melepas reservasi lama")
selalu_benar()
ok("so_batal", nomor=so, alasan="selesai uji")
cek(all(r == 0 for _, r in isi().values()), "batal melepas reservasi bin")

#  serentak: dua pindah atas isi bin yang sama hanya satu yang lolos
ada = isi()["P1"][0]
with ThreadPoolExecutor(2) as ex:
    hasil = list(ex.map(lambda _: erp.dispatch("stok_pindah", {"dari": "P1", "ke": "A1", "kode": g, "qty": ada, "alasan": "balap"}, tok["bos"])[0], range(2)))
cek(sorted(hasil) == [200, 400], "pindah serentak tidak bisa mengambil dua kali")
selalu_benar()

#  data lama yang sudah melenceng dirapikan sekali
v.sql("UPDATE wms_bins SET qty=qty+1000 WHERE tenant_id=%s AND lokasi='A1' AND kode=%s", (erp.TENANT, g))
gudang.rapikan()
selalu_benar()
cek(barang()["belum_ditempatkan"] == 0, "kelebihan isi bin lama dipangkas dan dicatat")
cek(v.sql("SELECT 1 FROM wms_pindah WHERE alasan='koreksi isi bin melebihi stok'").fetchone(), "koreksi tercatat")
print("LULUS")

