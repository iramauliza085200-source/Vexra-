"""Routing, field service, kolom kustom. Butuh DATABASE_URL."""
import base64
import os

os.environ.setdefault("VEXRA_DEV", "1")
os.environ["FIELD_KEY"] = base64.b64encode(os.urandom(32)).decode()

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


tok = {}
for nama in ("bos", "bos2"):
    erp.user_set(nama, "sandi-uji-panjang-123", "owner")
    tok[nama] = erp.login(nama, "sandi-uji-panjang-123")


def api(_a, siapa="bos", **data):
    return erp.dispatch(_a, data, tok[siapa])


def ok(_a, siapa="bos", **data):
    s, r = api(_a, siapa, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


erp.opening_stock()
g, h = sorted(v.GRADES)[:2]
assert v.stock_of(erp.TENANT, g) >= 5

bom = ok("bom_buat", hasil=h, komponen=f"{g}:1")["id"]
ok("pusat_simpan", kode="CNC", menit_hari=480, tarif_jam=60)
ok("rute_simpan", bom=bom, urut=1, pusat="CNC", setup=30, per_unit=10)
ok("rute_simpan", bom=bom, urut=2, pusat="CNC", per_unit=5)
wo = ok("wo_buat", bom=bom, qty=2)["id"]
b = ok("beban_kapasitas")[0]
cek(b["menit_antre"] == 60, "beban kapasitas")
cek(api("operasi_lapor", wo=wo, urut=2, menit=10)[0] == 400, "operasi harus berurutan")
cek(api("wo_selesai", id=wo)[0] == 400, "WO tidak selesai sebelum operasi lengkap")
cek(ok("operasi_lapor", wo=wo, urut=1, menit=60)["biaya"] == 60.0, "biaya operasi")
ok("operasi_lapor", wo=wo, urut=2, menit=30)
ok("wo_selesai", id=wo)
cek(ok("beban_kapasitas")[0]["menit_antre"] == 0, "beban kosong sesudah selesai")

t = ok("tiket_buat", judul="AC rusak")["id"]
waktu = dict(tiket=t, teknisi="bos2", mulai="2027-01-05T09:00", selesai="2027-01-05T11:00")
k = ok("kunjungan_jadwal", **waktu)["id"]
cek(api("kunjungan_jadwal", **waktu)[0] == 400, "jadwal bertabrakan ditolak")
cek(api("tiket_selesai", id=t)[0] == 400, "tiket tertahan kunjungan")
cek(api("kunjungan_masuk", id=k)[0] == 400, "bukan teknisinya ditolak")
ok("kunjungan_masuk", "bos2", id=k)
stok = v.stock_of(erp.TENANT, g)
ok("kunjungan_keluar", "bos2", id=k, catatan="ganti", penerima="Ali", suku=f"{g}:1")
cek(v.stock_of(erp.TENANT, g) == stok - 1, "suku cadang keluar stok")
ok("tiket_selesai", id=t)
cek(len(ok("kunjungan_daftar")) == 1 and len(ok("kunjungan_daftar", "bos2")) == 1, "daftar kunjungan")
for aksi in ("rute_daftar", "kolom_daftar", "seri_daftar", "hukum_daftar", "jalur_semua"):
    ok(aksi)
cek(True, "semua daftar untuk layar web")
cek(sum(erp.balances().values()) == 0, "buku seimbang")

ok("kolom_definisi", entitas="tiket", nama="garansi", tipe="pilihan", pilihan="ya,tidak")
cek(api("kolom_isi", entitas="tiket", id=t, nama="garansi", nilai="mungkin")[0] == 400, "pilihan divalidasi")
ok("kolom_isi", entitas="tiket", id=t, nama="garansi", nilai="ya")
cek(ok("kolom_lihat", entitas="tiket", id=t)[0]["nilai"] == "ya", "kolom terbaca")
erp.user_set("gudang1", "sandi-uji-panjang-123", "gudang")
tok["gudang1"] = erp.login("gudang1", "sandi-uji-panjang-123")
cek(api("kolom_lihat", "gudang1", entitas="tiket", id=t)[0] == 400, "peran dibatasi per entitas")
print("TES OK")

