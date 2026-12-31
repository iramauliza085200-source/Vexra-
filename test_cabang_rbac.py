"""Akses per cabang (RBAC), pembelian dan stok per cabang, serta segel jurnal versi 2. Butuh DATABASE_URL.

Peran basis data biasa: isolasi diuji penuh. Superuser (RLS dilewati): akun cabang wajib DITOLAK.
"""

import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_lokal
import vexra_v31_segel as segel


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


SANDI = "sandi-uji-panjang-123"
vexra_v31_lokal.pasang()
erp.user_set("bos", SANDI, "owner")
tok = {"bos": erp.login("bos", SANDI)}


def api(siapa, aksi, **data):
    return erp.dispatch(aksi, data, tok[siapa])


def ok(siapa, aksi, **data):
    s, r = api(siapa, aksi, **data)
    assert s == 200, (siapa, aksi, s, r)
    return r["result"]


for kode, nama in (("MY-01", "KL"), ("MY-02", "Penang")):
    ok("bos", "lokal_kunci", cabang=kode, negara="MY", bahasa="ms", konfirmasi="MYR")
    ok("bos", "cabang_simpan", kode=kode, nama=nama, mata_uang="MYR", zona="Asia/Kuala_Lumpur")
for nama, peran, cab in (("kl", "marketing", "MY-01"), ("png", "marketing", "MY-02"), ("uangkl", "finance", "MY-01"),
                         ("gdkl", "gudang", "MY-01"), ("pusat", "finance", "")):
    erp.user_set(nama, SANDI, peran, cab)
    tok[nama] = erp.login(nama, SANDI)

g = next(iter(v.GRADES))
erp.move(g, 20, "uji", "bos")
ok("bos", "piutang_plafon", pelanggan="PT Uji", batas=1000000)
ok("bos", "harga_set", grade=g, harga=1000, min_qty=1)

cek(api("uangkl", "report")[0] == 403 and api("uangkl", "journal")[0] == 403, "aksi tanpa saringan cabang ditolak")
cek(api("uangkl", "so_konfirmasi", nomor="SO-1")[0] == 403, "plafon tetap diputus pusat")
cek("report" not in ok("uangkl", "saya")["boleh"], "layar hanya menawarkan aksi yang boleh")

if not erp.saringan_berlaku():
    cek(api("kl", "so_daftar")[0] == 403, "peran basis data melewati RLS: akun cabang ditolak")
else:
    so1 = ok("kl", "so_buat", pelanggan="PT Uji", barang=f"{g}:2")["nomor"]
    so2 = ok("png", "so_buat", pelanggan="PT Uji", barang=f"{g}:3")["nomor"]
    cek(api("kl", "so_buat", pelanggan="PT Uji", barang=f"{g}:1", cabang="MY-02")[0] == 400, "tidak bisa menulis ke cabang lain")
    cek([x["nomor"] for x in ok("kl", "so_daftar")] == [so1], "daftar hanya cabang sendiri")
    cek({x["nomor"] for x in ok("bos", "so_daftar")} == {so1, so2}, "owner melihat semua")
    cek(len(ok("pusat", "so_daftar")) == 2, "finance pusat melihat semua")
    cek(api("kl", "so_batal", nomor=so2, alasan="x")[0] in (400, 403), "marketing tidak bisa membatalkan")
    cek(api("uangkl", "so_batal", nomor=so2, alasan="curang")[0] == 400, "dokumen cabang lain tidak ditemukan")
    for so in (so1, so2):
        ok("pusat", "so_konfirmasi", nomor=so)
    cek(api("gdkl", "so_kirim", nomor=so2, grade=g, qty=1, ref="x")[0] == 400, "tidak bisa mengirim pesanan cabang lain")
    inv1 = ok("gdkl", "so_kirim", nomor=so1, grade=g, qty=2, ref="k1")["faktur"]
    inv2 = ok("bos", "so_kirim", nomor=so2, grade=g, qty=3, ref="k2")["faktur"]
    daftar = ok("uangkl", "piutang_daftar")
    cek([x["nomor"] for x in daftar] == [inv1], "piutang hanya cabang sendiri")
    cek(api("uangkl", "piutang_bayar", nomor=inv2, ref="b2", jumlah=1)[0] == 400, "tidak bisa membayar faktur cabang lain")
    ok("uangkl", "piutang_bayar", nomor=inv1, ref="b1", jumlah=daftar[0]["sisa_asing"])
    laba = ok("uangkl", "laba_dimensi", dimensi="cabang", bulan=erp.today()[:7])
    cek([x["kode"] for x in laba] == ["MY-01"], "laba rugi hanya cabang sendiri")
    cek(len(ok("bos", "so_daftar")) == 2 and v.sql("SELECT current_setting('vexra.cabang', true)").fetchone()[0] == "",
        "lingkup cabang tidak bocor ke permintaan berikutnya")

#  pembelian dan stok per cabang: PO -> bin cabang -> retur
for lok, cab in (("KL-A", "MY-01"), ("PNG-A", "MY-02")):
    ok("bos", "lokasi_buat", lokasi=lok, cabang=cab)
beli = dict(grade=g, unit_cost=100, supplier="Pemasok Uji")
po1 = ok("bos", "po_new", qty=5, cabang="MY-01", **beli)["id"]
po2 = ok("bos", "po_new", qty=4, cabang="MY-02", **beli)["id"]
cek(api("bos", "po_receive", id=po1)[0] == 400, "cabang berbin wajib menyebut bin penerima")
cek(api("bos", "po_receive", id=po1, lokasi="PNG-A")[0] == 400, "bin cabang lain ditolak")


def isi(lok):
    return v.sql("SELECT COALESCE(SUM(qty),0) FROM wms_bins WHERE tenant_id=%s AND lokasi=%s", (erp.TENANT, lok)).fetchone()[0]


ok("bos", "po_receive", id=po2, lokasi="PNG-A")
if erp.saringan_berlaku():
    erp.user_set("gdkl2", SANDI, "gudang", "MY-01")
    tok["gdkl2"] = erp.login("gdkl2", SANDI)
    po3 = ok("gdkl", "po_new", qty=1, **beli)["id"]
    cek(erp.cabang_po(po3) == "MY-01", "PO akun cabang otomatis bercabang")
    cek(api("gdkl", "po_new", qty=1, cabang="MY-02", **beli)[0] == 400, "tidak bisa memesan atas nama cabang lain")
    cek(api("gdkl2", "po_receive", id=po2, lokasi="KL-A")[0] == 400, "PO cabang lain tidak ditemukan")
    ok("gdkl2", "po_receive", id=po1, lokasi="KL-A")
    lihat = ok("gdkl", "stok_gudang")
    cek([b["lokasi"] for b in lihat["bin"]] == ["KL-A"] and lihat["barang"] == [{"kode": g, "stok": 5}],
        "stok hanya bin cabang sendiri")
else:
    ok("bos", "po_receive", id=po1, lokasi="KL-A")
cek((isi("KL-A"), isi("PNG-A")) == (5, 4), "penerimaan masuk bin cabang masing-masing")

so3 = ok("bos", "so_buat", pelanggan="PT Uji", barang=f"{g}:6", cabang="MY-01")["nomor"]
cek(api("bos", "so_konfirmasi", nomor=so3)[0] == 400, "pesanan cabang tidak boleh memakai stok bin cabang lain")
so4 = ok("bos", "so_buat", pelanggan="PT Uji", barang=f"{g}:2", cabang="MY-01")["nomor"]
ok("bos", "so_konfirmasi", nomor=so4)
cek(api("bos", "so_kirim", nomor=so4, grade=g, qty=1, ref="k3", lokasi="PNG-A")[0] == 400, "kirim dari bin cabang lain ditolak")
ok("gdkl" if erp.saringan_berlaku() else "bos", "so_kirim", nomor=so4, grade=g, qty=2, ref="k4")
cek((isi("KL-A"), isi("PNG-A")) == (3, 4), "pengiriman memotong bin cabang pesanan")

erp.user_set("gdpusat", SANDI, "gudang")
tok["gdpusat"] = erp.login("gdpusat", SANDI)
rid = ok("gdpusat", "retur_beli_ajukan", po=po1, qty=2, alasan="cacat")["id"]
ok("bos", "retur_beli_putus", id=rid, keputusan="DISETUJUI")
cek((isi("KL-A"), isi("PNG-A")) == (1, 4), "retur memotong bin cabang pemilik PO")
jurnal = {r[0] for r in v.sql("SELECT cabang FROM gl_entries WHERE src IN (%s,%s)", (f"po:{po1}", f"retur:{rid}")).fetchall()}
cek(jurnal == {"MY-01"}, "jurnal penerimaan dan retur membawa cabang")

#  segel versi 2: mengubah cabang jurnal terdeteksi
v.jurnal_post(erp.today(), "uji segel", [("1000", 100, 0), ("4000", 0, 100)], "uji:segel", cabang="MY-01")
segel.kunci_buku()
cek(not segel.periksa()[0], "rantai utuh")
v.sql("UPDATE gl_entries SET cabang='MY-02' WHERE src='uji:segel'")
cek(bool(segel.periksa()[0]), "perubahan cabang merusak segel")
v.sql("UPDATE gl_entries SET cabang='MY-01' WHERE src='uji:segel'")
cek(not segel.periksa()[0], "nilai asli cocok kembali")
print("TES OK")

