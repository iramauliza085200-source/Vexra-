"""HPP per area valuasi: cabang berbin punya rata-rata sendiri, pindah stok membawa nilai. Butuh DATABASE_URL."""

import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_gudang as gudang
import vexra_v31_lokal


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


SANDI = "sandi-uji-panjang-123"
vexra_v31_lokal.pasang()
tok = {}
for nama, peran in (("bos", "owner"), ("bos2", "owner")):
    erp.user_set(nama, SANDI, peran)
    tok[nama] = erp.login(nama, SANDI)


def api(siapa, aksi, **data):
    return erp.dispatch(aksi, data, tok[siapa])


def ok(siapa, aksi, **data):
    s, r = api(siapa, aksi, **data)
    assert s == 200, (siapa, aksi, s, r)
    return r["result"]


for kode, nama in (("MY-01", "KL"), ("MY-02", "Penang")):
    ok("bos", "lokal_kunci", cabang=kode, negara="MY", bahasa="ms", konfirmasi="MYR")
    ok("bos", "cabang_simpan", kode=kode, nama=nama, mata_uang="MYR", zona="Asia/Kuala_Lumpur")

g = next(iter(v.GRADES))
T = erp.TENANT
erp.move(g, 100 - v.stock_of(T, g), "uji", "bos")
ok("bos", "lokasi_buat", lokasi="KL-A", cabang="MY-01")
ok("bos", "lokasi_buat", lokasi="PG-A", cabang="MY-02")
ok("bos", "bin_taruh", lokasi="KL-A", kode=g, qty=40)
ok("bos", "bin_taruh", lokasi="PG-A", kode=g, qty=30)


import vexra_v31_migrasi as migrasi

c = erp.sen(v.GRADES[g]["cogs"])


def rata(cab=""):
    return float(erp.hpp(g, cab))


def dekat(a, b):
    return abs(float(a) - float(b)) < 0.001


def nilai():
    return sum(erp.stok_area(g, a) * rata(a) for a in ("", "MY-01", "MY-02"))


def saldo(akun, cab=None):
    q = "SELECT COALESCE(SUM(l.debit-l.credit),0) FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id WHERE l.account=%s"
    return int(v.sql(q + ("" if cab is None else " AND e.cabang=%s"), (akun,) if cab is None else (akun, cab)).fetchone()[0])


cek(rata() == rata("MY-01") == rata("MY-02") == c, "awal: semua area sama dengan HPP lama")
erp.po_receive(erp.po_create(g, 30, 3 * c / 100, "S"), False, "bos")
cek(dekat(rata(), 2 * c) and rata("MY-01") == c and rata("MY-02") == c,
    "beli ke stok bersama tidak menggeser HPP cabang")
erp.po_receive(erp.po_create(g, 40, 5 * c / 100, "S", "MY-01"), False, "bos", "KL-A")
cek(dekat(rata("MY-01"), 3 * c) and dekat(rata(), 2 * c) and rata("MY-02") == c, "beli cabang hanya mengubah HPP cabang itu")

total = nilai()
k0 = {x: saldo("1280", x) for x in ("MY-01", "MY-02")}
k = ok("bos", "stok_pindah", dari="KL-A", ke="PG-A", kode=g, qty=10, alasan="uji")
cek(erp.stok_area(g, "MY-01") == 80 and dekat(nilai(), total), "dalam perjalanan masih milik dan dinilai di KL")
ok("bos", "stok_pindah_terima", id=k["id"], keputusan="DITERIMA")
cek(dekat(rata("MY-02"), 1.5 * c) and dekat(rata("MY-01"), 3 * c), "penerima dirata-rata pada biaya asal")
cek(dekat(nilai(), total), "pindah cabang tidak mengubah nilai perusahaan")
cek(saldo("1280") == 0 and saldo("1280", "MY-01") - k0["MY-01"] == 30 * c and saldo("1280", "MY-02") - k0["MY-02"] == -30 * c,
    "kliring 1280 nol, nilai per cabang ikut pindah")

ok("bos", "bin_taruh", lokasi="KL-A", kode=g, qty=10)
cek(dekat(rata("MY-01"), 2.875 * c) and dekat(rata(), 2 * c) and dekat(nilai(), total), "taruh dari stok bersama membawa nilai")
ok("bos", "pick", lokasi="KL-A", kode=g, qty=10)
cek(dekat(rata(), (50 * 2 + 10 * 2.875) / 60 * c) and dekat(nilai(), total), "ambil dari bin cabang mengembalikan nilai")

susut = saldo("5900", "MY-01")
n = ok("bos", "opname_hitung", hitung=f"{g}:{gudang.stok_milik(g, 'MY-01') - 2}", cabang="MY-01")["nomor"]
ok("bos2", "opname_putus", nomor=n, keputusan="DISETUJUI")
cek(saldo("5900", "MY-01") - susut == round(2 * rata("MY-01")), "susut opname dinilai pada HPP cabang")

pid = erp.po_create(g, 5, c / 100, "S")
erp.po_receive(pid, False, "bos", "PG-A")
cek(erp.cabang_po(pid) == "MY-02", "PO pusat yang diterima di bin cabang menjadi milik cabang itu")

sebelum = erp.stok_area(g, "") + erp.stok_area(g, "MY-01") + erp.stok_area(g, "MY-02")
hasil = erp.keluar_lintas_area(g, erp.stok_area(g, "") + 3, "uji recall", "bos")
cek(sum(x[1] for x in hasil) == sebelum - sum(erp.stok_area(g, a) for a in ("", "MY-01", "MY-02"))
    and len(hasil) == 2 and all(x[2] == round(x[1] * rata(x[0])) for x in hasil), "koreksi lintas area dinilai per area")
buku = next(r for r in __import__("vexra_v31_lot").valuasi() if r["grade"] == g)["buku"]
cek(buku == erp.rm(round(nilai())), "laporan valuasi = jumlah nilai semua area")

try:
    migrasi.turun(v._db, "025_hpp_cabang")
    raise AssertionError("turun harus ditolak")
except ValueError:
    print("PASS turun migrasi ditolak bila ada HPP cabang")
migrasi.turun(v._db, "025_hpp_cabang", True)
cek(migrasi.naik(v._db, "025_hpp_cabang") and dekat(rata("MY-01"), rata()), "turun lalu naik bersih")
print("SEMUA LULUS")

