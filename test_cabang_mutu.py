"""Cabang/rekening (persetujuan ganda), karantina QC, dan penguncian IP keluar. Butuh DATABASE_URL."""

import os
import socket
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_url as U


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
erp.user_set("uang", "sandi-uji-panjang-123", "finance")
erp.user_set("gudang", "sandi-uji-panjang-123", "gudang")
import vexra_v31_lokal

vexra_v31_lokal.pasang()
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang", "gudang")}


def api(siapa, aksi, **data):
    return erp.dispatch(aksi, data, tok[siapa])


c = dict(kode="my-01", nama="Cabang KL", mata_uang="myr", zona="Asia/Kuala_Lumpur")
cek(api("bos", "lokal_kunci", cabang="MY-01", negara="MY", bahasa="ms", konfirmasi="MYR")[0] == 200, "cabang dikunci")
cek(api("bos", "cabang_simpan", **c)[0] == 200, "cabang disimpan")
cek(api("gudang", "cabang_simpan", **c)[0] == 403, "gudang tidak boleh mengubah cabang")
rek = dict(cabang="MY-01", bank="Bank Uji", pemilik="Toko", nomor="1234-567890")
cek(api("uang", "rekening_usul", **rek)[0] == 200, "rekening diusulkan")
rid = api("uang", "cabang_daftar")[1]["result"]["rekening"][0]["id"]
cek(api("uang", "rekening_putus", id=rid, setuju=1)[0] == 400, "pengusul tidak bisa menyetujui sendiri")
cek(api("bos", "rekening_putus", id=rid, setuju=1)[0] == 200, "pengguna lain menyetujui")
r = api("uang", "cabang_daftar")[1]["result"]["rekening"][0]
cek(r["status"] == "AKTIF" and "1234567890" in r["instruksi"], "instruksi transfer dari rekening aktif")

g = next(iter(v.GRADES))
erp.move(g, 10, "uji", "bos")
awal = v.stock_of(erp.TENANT, g)
x = dict(kode=g, qty=4, batch="L1", mutu="A", status="KARANTINA")
cek(api("gudang", "mutu_catat", **x)[0] == 200 and v.stock_of(erp.TENANT, g) == awal - 4, "karantina mengurangi stok jual")
iid = api("gudang", "mutu_daftar")[1]["result"][0]["id"]
cek(api("gudang", "mutu_putus", id=iid, keputusan="LULUS")[0] == 400, "pemeriksa tidak bisa melepas sendiri")
cek(api("bos", "mutu_putus", id=iid, keputusan="LULUS")[0] == 200 and v.stock_of(erp.TENANT, g) == awal, "lulus mengembalikan stok")
cek(api("bos", "mutu_putus", id=iid, keputusan="LULUS")[0] == 400, "tidak bisa dilepas dua kali")
api("gudang", "mutu_catat", **dict(x, mutu="REJECT"))
iid = api("gudang", "mutu_daftar")[1]["result"][0]["id"]
cek(api("bos", "mutu_putus", id=iid, keputusan="LULUS")[0] == 400, "REJECT tidak bisa diluluskan")
cek(api("bos", "mutu_putus", id=iid, keputusan="DITOLAK")[0] == 200 and v.stock_of(erp.TENANT, g) == awal - 4, "ditolak tetap keluar dari stok")
cek(erp.balances()["5900"] > 0, "susut dibukukan")
cek(api("gudang", "mutu_catat", **dict(x, qty=10**6))[0] == 400, "tidak bisa mengarantina melebihi stok")

#  dimensi cabang hulu ke hilir: pesanan -> kirim -> faktur -> bayar -> balik -> laba rugi per cabang
def ok(aksi, **data):
    s, r = api("bos", aksi, **data)
    assert s == 200, (aksi, s, r)
    return r["result"]


ok("piutang_plafon", pelanggan="PT Cabang", batas=1000000)
ok("harga_set", grade=g, harga=1000, min_qty=1)
cek(api("bos", "so_buat", pelanggan="PT Cabang", barang=f"{g}:1", cabang="XX-99")[0] == 400, "cabang tak terdaftar ditolak")
ok("cabang_pilih", kode="MY-01")
so = ok("so_buat", pelanggan="PT Cabang", barang=f"{g}:2")["nomor"]
cek(ok("so_daftar")[0]["cabang"] == "MY-01", "pesanan mengambil cabang aktif")
ok("so_konfirmasi", nomor=so)
inv = ok("so_kirim", nomor=so, grade=g, qty=1, ref="c1")["faktur"]
ok("so_kirim", nomor=so, grade=g, qty=1, ref="c2", faktur="gabung")
gab = ok("so_tagih_gabung", pelanggan="PT Cabang")["faktur"]
ok("piutang_bayar", nomor=inv, ref="bayar-1", jumlah=ok("piutang_daftar")[-1]["sisa_asing"])
ok("piutang_nota_kredit", nomor=gab, ref="nk-1", jumlah=1, alasan="uji")
cab = [r[0] for r in v.sql("SELECT DISTINCT e.cabang FROM gl_entries e WHERE e.src LIKE 'ar%%' OR e.src LIKE 'serah:%%' "
                           "OR e.src LIKE 'nk:%%'").fetchall()]
cek(cab == ["MY-01"], "semua jurnal jual membawa cabang")
bulan = erp.today()[:7]
laba = {r["kode"]: r for r in ok("laba_dimensi", dimensi="cabang", bulan=bulan)}
cek(float(laba["MY-01"]["pendapatan"]) > 0 and float(laba["MY-01"]["beban"]) > 0, "laba rugi per cabang")

#  DNS rebinding: pemeriksaan pertama publik, resolusi saat menyambung privat -> ditolak sebelum menyambung
asli = socket.getaddrinfo
jawab = iter(["93.184.216.34", "127.0.0.1"])
socket.getaddrinfo = lambda h, p, *a, **k: [(2, 1, 6, "", (next(jawab), p))]
lama = {k: os.environ.pop(k) for k in list(os.environ) if k.lower().endswith("_proxy")}
try:
    U.buka("http://rebind.example/", timeout=2)
    cek(False, "rebinding lolos")
except U.UrlDitolak:
    cek(True, "DNS rebinding ditolak")
finally:
    socket.getaddrinfo = asli
    os.environ.update(lama)

