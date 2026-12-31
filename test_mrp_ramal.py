"""MRP bertingkat, HPP barang jadi, ramalan pipeline, pagar margin faktur. Butuh DATABASE_URL."""

import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_akrual as A
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def api(aksi, **data):
    return erp.dispatch(aksi, data, tok)


def ok(aksi, **data):
    s, r = api(aksi, **data)
    cek(s == 200, f"{aksi} {'' if s == 200 else r}")
    return r["result"]


def stok(g):
    return v.stock_of(erp.TENANT, g)


a, b, c = list(v.GRADES)[:3]
#  C dibuat dari B, B dibuat dari A
bom_c = ok("bom_buat", hasil=c, komponen=f"{b}:2")["id"]
ok("bom_buat", hasil=b, komponen=f"{a}:3")
wo = ok("wo_buat", bom=bom_c, qty=stok(b) // 2 + 5)["id"]
rencana = {x["kode"]: x for x in ok("mrp", aman=f"{a}:1")}
butuh_b = (stok(b) // 2 + 5) * 2
cek(rencana[b]["kurang"] == butuh_b - stok(b) and rencana[b]["cara"] == "produksi", f"B kurang {rencana[b]}")
cek(rencana[a]["kebutuhan"] == 3 * rencana[b]["kurang"], "kebutuhan A diturunkan dari kekurangan B")

kecil = ok("wo_buat", bom=bom_c, qty=2)["id"]
bahan, lama_qty, lama_rata = 4 * float(erp.hpp(b)), stok(c), float(erp.hpp(c))
ok("wo_selesai", id=kecil, baik=1, tenaga=10, overhead=5)
harap = (lama_qty * lama_rata + bahan + 1500) / (lama_qty + 1)
cek(stok(c) == lama_qty + 1 and abs(float(erp.hpp(c)) - harap) < 0.001, "HPP jadi = bahan + tenaga + overhead per unit baik")
cek(api("wo_selesai", id=wo, baik=10**6)[0] != 200, "unit baik melebihi rencana ditolak")

p = ok("peluang_simpan", akun="PT Uji", probabilitas="40", mata_uang="USD")["id"]
ok("peluang_tambah", id=p, jenis="barang", produk="x", qty=10, harga=100)
q = ok("peluang_simpan", akun="PT Dua", mata_uang="USD", hasil="MENANG")["id"]
cek(api("peluang_simpan", id=q, hasil="MUNGKIN")[0] != 200, "hasil selain MENANG/KALAH ditolak")
r = ok("peluang_ramal")
cek(r["per_mata_uang"]["USD"] == {"terbuka": "1000", "tertimbang": "400.00"} and r["win_rate_persen"] == 100.0, f"ramalan {r}")

ok("piutang_plafon", pelanggan="PT Uji", batas=100000)
modal = float(erp.hpp(a)) / 100
s, r = api("piutang_faktur", nomor="F-1", pelanggan="PT Uji", jumlah=round(modal * 1.01, 2), tempo=erp.today(), grade=a, qty=1)
cek(s != 200 and "margin" in str(r), f"di bawah lantai margin ditolak {r}")
ok("piutang_faktur", nomor="F-2", pelanggan="PT Uji", jumlah=round(modal * 1.5, 2), tempo=erp.today(), grade=a, qty=1)
cek(A.periksa()["sehat"], "buku sehat")
print("TES MRP RAMAL OK")

