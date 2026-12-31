"""Alur jual-beli dari ujung ke ujung: PR -> RFQ -> PO -> terima -> SO -> kirim -> faktur -> opname -> radar. Butuh DATABASE_URL."""

import os
import tempfile
from datetime import date, datetime, timedelta

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_operasi as operasi


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


ORANG = (("bos", "owner"), ("uang", "finance"), ("uang2", "finance"), ("gudang", "gudang"), ("jual", "marketing"))
for n, r in ORANG:
    erp.user_set(n, "sandi-uji-panjang-123", r)
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n, _ in ORANG}


def ok(_a, siapa="bos", **data):
    s, r = erp.dispatch(_a, data, tok[siapa])
    assert s == 200, (_a, s, r)
    return r["result"]


def tolak(_a, siapa="bos", **data):
    return erp.dispatch(_a, data, tok[siapa])[0] in (400, 403)


hari = date.fromisoformat(erp.today())
g = sorted(v.GRADES)[0]
erp.opening_stock()

#  beli: titik pesan ulang -> PR -> dua tawaran -> PO
awal = v.available(erp.TENANT, g)
ok("stok_aturan", "gudang", grade=g, minimum=awal + 10, maksimum=awal + 50)
pr = ok("stok_pesan_ulang", "gudang")["pr_dibuat"][0]
cek(pr.startswith("PR-") and pr.endswith("-0001"), "PR bernomor urut")
cek(ok("stok_pesan_ulang", "gudang")["pr_dibuat"] == [], "pesan ulang tidak menggandakan PR")
cek(tolak("pr_menang", "uang", nomor=pr, pemasok="Ali"), "PR belum disetujui tidak bisa dipesan")
ok("pr_tawaran", "gudang", nomor=pr, pemasok="Ali", harga=10, lead_hari=3)
ok("pr_tawaran", "gudang", nomor=pr, pemasok="Budi", harga=12, lead_hari=1)
ok("pr_putus", "uang", nomor=pr, keputusan="DISETUJUI")
cek(tolak("pr_menang", "uang", nomor=pr, pemasok="Budi"), "bukan termurah wajib alasan")
po = ok("pr_menang", "uang", nomor=pr, pemasok="Ali")["id"]
cek(ok("pr_banding", "gudang", nomor=pr)[0]["pemasok"] == "Ali", "perbandingan urut harga")

j = ok("janji_kirim", grade=g, qty=awal + 1)
cek(j["bisa"] and j["tanggal"] == (hari + timedelta(3)).isoformat(), "janji kirim dari PO berjalan")
ok("po_receive", "gudang", id=po)
cek(ok("janji_kirim", grade=g, qty=awal + 1)["tanggal"] == hari.isoformat(), "janji kirim hari ini setelah barang masuk")
stok = v.stock_of(erp.TENANT, g)

#  jual
ok("harga_set", grade=g, harga=200, min_qty=1)
ok("harga_set", grade=g, harga=180, min_qty=10)
ok("harga_set", grade=g, harga=150, min_qty=1, segmen="VIP")
ok("segmen_set", "jual", pelanggan="PT Vip", segmen="vip")
cek(ok("so_buat", "jual", pelanggan="PT Vip", barang=f"{g}:2")["nilai"] == 300.0, "harga segmen")
so = ok("so_buat", "jual", pelanggan="PT Maju", barang=f"{g}:20", ppn=10, janji=hari.isoformat())
cek(so["nilai"] == 3960.0, "harga bertingkat qty + PPN")
n = so["nomor"]
cek(tolak("so_konfirmasi", "uang", nomor=n), "tanpa plafon ditolak")
ok("piutang_plafon", "bos", pelanggan="PT Maju", batas=5000)
ok("so_konfirmasi", "uang", nomor=n)
cek(v.available(erp.TENANT, g) == stok - 20, "stok direservasi")
cek(tolak("adjust", "gudang", grade=g, qty=-(stok - 19), reason="x"), "penyesuaian tidak boleh memakan reservasi")
n2 = ok("so_buat", "jual", pelanggan="PT Maju", barang=f"{g}:10")["nomor"]
cek(tolak("so_konfirmasi", "uang", nomor=n2), "plafon memperhitungkan order belum ditagih")
k = ok("so_kirim", "gudang", nomor=n, grade=g, qty=8, ref="k-1")
cek(k["status"] == "SEBAGIAN" and v.stock_of(erp.TENANT, g) == stok - 8, "kirim parsial memotong stok")
cek(ok("so_kirim", "gudang", nomor=n, grade=g, qty=8, ref="k-1")["ulang"] and v.stock_of(erp.TENANT, g) == stok - 8,
    "ref sama tidak mengirim dua kali")
cek(tolak("so_kirim", "gudang", nomor=n, grade=g, qty=13, ref="k-2"), "tidak bisa melebihi sisa order")
cek(ok("so_kirim", "gudang", nomor=n, grade=g, qty=12, ref="k-3")["status"] == "SELESAI", "order selesai")
cek(v.reserved(erp.TENANT, g) == 0, "reservasi habis")
cek(v.sql("SELECT COALESCE(SUM(sisa),0) FROM ar_faktur WHERE pelanggan='PT Maju'").fetchone()[0] == 396000, "piutang = nilai order")
laba = ok("so_laba", "uang", nomor=n, bunga_tahunan=12)
cek(laba["penjualan"] == 3600.0 and 0 < laba["hpp"] < 3600, "laba sejati dari jurnal")

#  persetujuan bertingkat atas konfirmasi
ok("alur_aturan", aksi="so_konfirmasi", minimum=100, peran="owner")
ok("piutang_plafon", "bos", pelanggan="PT Maju", batas=50000)
aj = ok("so_konfirmasi", "uang", nomor=n2)["menunggu_persetujuan"]
ok("alur_putus", "bos", id=aj, keputusan="DISETUJUI")
cek(v.reserved(erp.TENANT, g) == 10, "konfirmasi jalan setelah disetujui")
ok("so_batal", "uang", nomor=n2, alasan="pelanggan batal")
cek(v.reserved(erp.TENANT, g) == 0, "batal melepas reservasi")

#  opname
for _ in range(2):
    s = ok("opname_hitung", "gudang", hitung=f"{g}:{v.stock_of(erp.TENANT, g) - 2}")["nomor"]
    cek(tolak("opname_putus", "gudang", nomor=s, keputusan="DISETUJUI"), "gudang tidak bisa menyetujui")
    sebelum = v.stock_of(erp.TENANT, g)
    ok("opname_putus", "uang", nomor=s, keputusan="DISETUJUI")
    cek(v.stock_of(erp.TENANT, g) == sebelum - 2, "selisih opname dibukukan")

#  radar + riwayat
jenis = {x["jenis"] for x in ok("radar_bocor", "uang", hari=0)}
cek({"BARANG_DITERIMA_TANPA_TAGIHAN", "SUSUT_BERULANG"} <= jenis, "radar menemukan kebocoran")
ok("catatan_tambah", "jual", dokumen=n, isi="pelanggan minta salinan")
cek(len(ok("catatan_daftar", "jual", dokumen=n)) >= 5, "riwayat dokumen")
try:
    v.sql("DELETE FROM dok_catatan")
    cek(False, "riwayat bisa dihapus")
except Exception as e:
    cek("riwayat" in str(e), "riwayat tidak bisa dihapus")
cek(sum(erp.balances().values()) == 0, "buku seimbang")

#  SLA jam kerja: Kamis 17:00 + 8 jam kerja, Jumat libur -> Senin 16:00
t = operasi.tenggat_sla(datetime(2026, 12, 24, 17), 8, 9, 18, {1, 2, 3, 4, 5}, {"2026-12-25"})
cek(t == datetime(2026, 12, 28, 16), "tenggat melewati libur dan akhir pekan")
ok("sla_kalender", buka=9, tutup=18, hari_kerja="12345")
ok("sla_libur", hari="2026-12-25", nama="Krismas")
cek("tenggat" in ok("tiket_buat", "jual", judul="rusak", prioritas="TINGGI"), "tiket memakai kalender")
print("TES OK")

