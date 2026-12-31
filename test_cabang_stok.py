"""Stok milik cabang tidak bisa dipotong jalur lain: bot, penyesuaian, kasir, opname, QC, produksi. Butuh DATABASE_URL."""

import os
import tempfile
import uuid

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


def isi():
    return gudang.stok_milik(g, "MY-01"), gudang.stok_milik(g, "MY-02"), gudang.stok_milik(g)


cek(isi() == (40, 30, 30), "stok terbagi: KL, Penang, bersama")
cek(v.available(T, g) == 30, "bot hanya melihat stok bersama")
cek(api("bos", "adjust", grade=g, qty=-31, reason="x")[0] != 200 and isi() == (40, 30, 30),
    "keluar tanpa cabang tidak bisa memotong bin cabang")
erp.move(g, -5, "uji", "bos", "MY-01")
cek(isi() == (35, 30, 30), "keluar milik KL hanya memotong bin KL")

#  opname per cabang
n = ok("bos", "opname_hitung", hitung=f"{g}:33", cabang="MY-01")["nomor"]
ok("bos2", "opname_putus", nomor=n, keputusan="DISETUJUI")
cek(isi() == (33, 30, 30), "susut opname KL hanya di KL")
n = ok("bos", "opname_hitung", hitung=f"{g}:36", cabang="MY-01")["nomor"]
cek(api("bos2", "opname_putus", nomor=n, keputusan="DISETUJUI")[0] == 400, "lebih di cabang berbin wajib bin")
ok("bos2", "opname_putus", nomor=n, keputusan="DISETUJUI", lokasi="KL-A")
cek(isi() == (36, 30, 30), "lebih opname masuk bin KL")
n = ok("bos", "opname_hitung", hitung=f"{g}:28")["nomor"]
ok("bos2", "opname_putus", nomor=n, keputusan="DISETUJUI")
cek(isi() == (36, 30, 28), "opname pusat hanya stok bersama")

#  QC
ok("bos", "mutu_catat", kode=g, qty=4, batch="B1", mutu="C", status="KARANTINA", cabang="MY-02")
cek(isi() == (36, 26, 28), "karantina keluar dari bin Penang")
iid = ok("bos", "mutu_daftar")[0]["id"]
ok("bos", "mutu_putus", id=iid, keputusan="LULUS", lokasi="PG-A")
cek(isi() == (36, 30, 28), "lulus kembali ke bin Penang")
dim = v.sql("SELECT DISTINCT cabang FROM gl_entries WHERE memo LIKE 'Selisih opname%' ORDER BY 1").fetchall() \
    if v.sql("SELECT 1 FROM information_schema.columns WHERE table_name='gl_entries' AND column_name='memo'").fetchone() else None
cek(dim is None or [r[0] for r in dim] == ["", "MY-01"], "jurnal selisih membawa cabang")
cek(isi()[2] == v.available(T, g), "stok bersama sama dengan yang bisa dijual bot")

#  kasir: nota bercabang memotong bin cabang itu saja
ok("bos", "harga_set", grade=g, harga="100")
ok("bos", "pos_atur", pelanggan="TUNAI", batas="100000", ppn="0")
kat = ok("bos", "pos_katalog", cabang="MY-02")
cek(kat["cabang"] == "MY-02" and kat["barang"][0]["stok"] == 30, "katalog kasir menampilkan stok Penang")
ok("bos", "pos_jual", id=str(uuid.uuid4()), hari=erp.today(), cabang="MY-02", metode="TUNAI",
   baris=[{"kode": g, "qty": 2, "harga": kat["barang"][0]["harga"][0][1]}])
cek(isi() == (36, 28, 28), "penjualan kasir Penang hanya memotong bin Penang")
s_, _ = api("bos", "pos_jual", id=str(uuid.uuid4()), hari=erp.today(), cabang="-", metode="TUNAI",
            baris=[{"kode": g, "qty": 29, "harga": kat["barang"][0]["harga"][0][1]}])
cek(s_ == 400 and isi() == (36, 28, 28), "kasir pusat tidak bisa menjual stok cabang")

#  produksi: bahan dari bin cabang, hasil masuk bin cabang
h = [k for k in v.GRADES if k != g][0]
awal_h = v.stock_of(T, h)
bom = ok("bos", "bom_buat", hasil=h, komponen=f"{g}:2")["id"]
wo = ok("bos", "wo_buat", bom=bom, qty=3, cabang="MY-01")["id"]
cek(api("bos", "wo_selesai", id=wo)[0] == 400 and isi() == (36, 28, 28), "hasil cabang berbin wajib bin; batal utuh")
ok("bos", "wo_selesai", id=wo, lokasi="KL-A")
cek(isi() == (30, 28, 28) and gudang.stok_milik(h, "MY-01") == 3 and v.stock_of(T, h) == awal_h + 3,
    "produksi KL: bahan keluar dan hasil masuk bin KL")

#  retur pelanggan: masuk bin cabang lalu langsung karantina di cabang itu
tk = ok("bos", "tiket_buat", judul="rusak", prioritas="TINGGI")["id"]
rm = ok("bos", "rma_ajukan", tiket=tk, kode=g, qty=1, cabang="MY-02")["id"]
ok("bos2", "rma_putus", id=rm, keputusan="DITERIMA", lokasi="PG-A")
cek(isi() == (30, 28, 28), "retur masuk lalu karantina di Penang, stok jual tidak berubah")
print("TES OK")

