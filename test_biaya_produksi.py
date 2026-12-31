"""Standard costing, produk sampingan, dan subkontrak lewat pintu API; angka dihitung tangan."""

import os

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


for n, r in (("bos", "owner"), ("uang", "finance")):
    erp.user_set(n, "sandi-uji-panjang-123", r)
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang")}


def api(_a, siapa="bos", **data):
    return erp.dispatch(_a, data, tok[siapa])


def ok(_a, siapa="bos", **data):
    s, r = api(_a, siapa, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


def stok(k):
    return v.stock_of(erp.TENANT, k)


def harga_a(sen):
    v.sql("INSERT INTO erp_hpp VALUES('A',%s) ON CONFLICT(grade,cabang) DO UPDATE SET rata=excluded.rata", (sen,))


def akun(a):
    return erp.balances()[a]


ok("adjust", kode="A", grade="A", qty=100, reason="awal")
harga_a(1000)
bom = ok("bom_buat", hasil="B", komponen="A:2")["id"]
ok("pusat_simpan", kode="P1", menit_hari=480, tarif_jam="60")
ok("rute_simpan", bom=bom, urut=1, pusat="P1", setup=0, per_unit=6)
ok("sampingan_set", bom=bom, kode="C", qty=1, nrv="0.50", dasar="Data uji: harga jual bersih rekaan")
s = ok("standar_tetapkan", bom=bom, lot=10, overhead="1", dasar="Data uji: tarif overhead rekaan")
cek((s["bahan"], s["tenaga"], s["overhead"], s["total"]) == (19.5, 6, 1, 26.5), f"standar dari BOM dan rute {s}")

#  WO 10 unit: harga A naik 1, pakai 22 (lebih 2), 70 menit, overhead 8
harga_a(1100)
a0, b0, c0, p0 = stok("A"), stok("B"), stok("C"), akun("1200")
wo = ok("wo_buat", bom=bom, qty=10)["id"]
ok("operasi_lapor", wo=wo, urut=1, menit=70)
r = ok("wo_selesai", id=wo, pakai="A:22", overhead="8")
cek((stok("A"), stok("B"), stok("C")) == (a0 - 22, b0 + 10, c0 + 10), "bahan keluar, hasil dan sampingan masuk")
x = ok("selisih_produksi")[0]
cek((x["harga_bahan"], x["pemakaian_bahan"], x["tenaga"], x["overhead"], x["total"]) == (22, 20, 10, -2, 50), f"selisih {x}")
cek(r["nilai"] == 265 and akun("5020") == 5000 and akun("1200") - p0 == 7800 - 5000, "barang jadi pada standar")

#  subkontrak 4 unit: kirim 8 A, pakai 7, jasa 20
harga_a(1000)
a1 = stok("A")
w2 = ok("wo_buat", bom=bom, qty=4)["id"]
ok("subkon_kirim", id=w2, vendor="Maklon Uji")
cek(stok("A") == a1 - 8, "bahan titipan keluar gudang")
ok("subkon_batal", id=w2)
cek(stok("A") == a1, "titipan bisa ditarik")
ok("subkon_kirim", id=w2, vendor="Maklon Uji")
cek(api("wo_selesai", id=w2, pakai="A:9", jasa="20")[0] == 400, "pakai melebihi titipan ditolak")
ok("wo_selesai", id=w2, pakai="A:7", jasa="20")
cek(stok("A") == a1 - 7 and akun("2110") == -2000, "sisa kembali, jasa jadi hutang akrual")
cek(api("subkon_bayar", id=w2)[0] == 400, "pencatat tidak membayar sendiri")
ok("subkon_bayar", "uang", id=w2)
cek(akun("2110") == 0, "maklon lunas")
#  aktual 70 + 20 - sampingan 2 = 88; standar 4 x 26,5 = 106
cek(ok("selisih_produksi")[0]["total"] == -18, "selisih menguntungkan")
cek(sum(erp.balances().values()) == 0, "buku besar seimbang")
print("LULUS biaya_produksi")

