"""Faktur gabungan lewat pintu API: kirim dua kali -> satu faktur per bulan -> bayar. Butuh DATABASE_URL."""

import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_akrual as akrual
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


for n, r in (("bos", "owner"), ("uang", "finance"), ("gudang", "gudang")):
    erp.user_set(n, "sandi-uji-panjang-123", r)
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang", "gudang")}


def api(a, siapa="bos", **data):
    return erp.dispatch(a, data, tok[siapa])


def ok(a, siapa="bos", **data):
    s, r = api(a, siapa, **data)
    assert s == 200, (a, s, r)
    return r["result"]


def tolak(a, siapa="bos", **data):
    return api(a, siapa, **data)[0] in (400, 403)


def saldo(akun):
    return int(v.sql("SELECT COALESCE(SUM(debit-credit),0) FROM gl_lines WHERE account=%s", (akun,)).fetchone()[0])


g = sorted(v.GRADES)[0]
erp.opening_stock()
ok("harga_set", grade=g, harga=200, min_qty=1)
ok("piutang_plafon", pelanggan="PT Gabung", batas=2500)
n = ok("so_buat", pelanggan="PT Gabung", barang=f"{g}:10", ppn=10)["nomor"]
ok("so_konfirmasi", "uang", nomor=n)
stok, awal = v.stock_of(erp.TENANT, g), {a: saldo(a) for a in ("1100", "4000", "2200")}
cek(tolak("so_kirim", "gudang", nomor=n, grade=g, qty=1, ref="x", faktur="lain"), "cara faktur tak dikenal ditolak")
a = ok("so_kirim", "gudang", nomor=n, grade=g, qty=4, ref="g-1", faktur="gabung")
b = ok("so_kirim", "gudang", nomor=n, grade=g, qty=6, ref="g-2", faktur="gabung")
cek(a["faktur"] == "" and b["status"] == "SELESAI" and v.stock_of(erp.TENANT, g) == stok - 10, "dua pengiriman tanpa faktur")
cek(ok("so_kirim", "gudang", nomor=n, grade=g, qty=4, ref="g-1", faktur="gabung")["ulang"], "kirim ulang aman")
cek(saldo("1110") == 220000 and saldo("1100") == awal["1100"], "piutang belum difakturkan 2200")
cek(saldo("4000") - awal["4000"] == -200000 and saldo("2200") - awal["2200"] == -20000, "pendapatan dan PPN saat penyerahan")
cek(akrual.periksa()["sehat"], "invarian buku sehat sebelum ditagih")
cek(ok("so_belum_faktur", "uang")[0]["surat_jalan"] == 2, "daftar belum difakturkan")
m = ok("so_buat", pelanggan="PT Gabung", barang=f"{g}:2", ppn=10)["nomor"]
cek(tolak("so_konfirmasi", "uang", nomor=m), "penyerahan belum ditagih memakan plafon")
cek(tolak("piutang_faktur", "uang", nomor="M-1", pelanggan="PT Gabung", jumlah=400, asing=400, tempo="2099-01-01"),
    "faktur manual juga menghormati plafon")
cek(tolak("so_tagih_gabung", "gudang", pelanggan="PT Gabung"), "peran gudang tidak boleh menagih")
cek(tolak("so_tagih_gabung", "uang", pelanggan="PT Gabung", bulan="2000-01"), "bulan kosong ditolak")
f = ok("so_tagih_gabung", "uang", pelanggan="PT Gabung")
cek(f["nilai"] == 2200.0 and len(f["surat_jalan"]) == 2 and not f["lewat_batas"], "satu faktur dua surat jalan")
cek(saldo("1110") == 0 and saldo("1100") - awal["1100"] == 220000, "pindah ke piutang dagang")
cek(saldo("4000") - awal["4000"] == -200000, "pendapatan tidak dobel")
cek(tolak("so_tagih_gabung", "uang", pelanggan="PT Gabung"), "tidak bisa ditagih dua kali")
cek(ok("cetak_faktur", "uang", nomor=f["faktur"])["pdf"], "PDF faktur gabungan")
laba = ok("so_laba", "uang", nomor=n, bunga_tahunan=0)
cek(laba["penjualan"] == 2000.0 and laba["hpp"] > 0, "laba order benar")
ok("piutang_bayar", "uang", nomor=f["faktur"], ref="B-1", jumlah=2200, asing=2200)
cek(saldo("1100") == awal["1100"] and akrual.periksa()["sehat"], "lunas dan buku sehat")
print("TES OK")

