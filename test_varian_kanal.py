"""Stok varian ikut bergerak di kasir, sales order, dan retur (dikredit sesudah lulus QC)."""

import os
import uuid

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp

tokens = {}
for nama, peran in (("bos", "owner"), ("dua", "owner")):
    erp.user_set(nama, "sandi-uji-panjang-123", peran)
    tokens[nama] = erp.login(nama, "sandi-uji-panjang-123")


def api(aksi, oleh="bos", **data):
    return erp.dispatch(aksi, data, tokens[oleh])


def ok(aksi, oleh="bos", **data):
    s, r = api(aksi, oleh, **data)
    assert s == 200, (aksi, s, r)
    return r["result"]


def stok_varian(sku):
    return v.sql("SELECT qty FROM ent_varian WHERE sku=%s", (sku,)).fetchone()[0]


ok("adjust", kode="A", grade="A", qty=10, reason="awal")
ok("harga_set", grade="A", harga="100")
ok("pos_atur", pelanggan="TUNAI", batas="100000", ppn="0")
for sku in ("X-M", "X-L"):
    v.sql("INSERT INTO ent_varian VALUES(%s,%s,'X','A',%s,4)", (erp.TENANT, sku, sku[-1]))
assert [b["sku"] for b in ok("pos_katalog")["barang"]] == ["X-L", "X-M"]


def nota(*baris):
    return dict(id=str(uuid.uuid4()), hari=erp.today(),
                baris=[{"kode": "A", "qty": q, "harga": 10000, **({"sku": s} if s else {})} for s, q in baris])


s0 = v.stock_of(erp.TENANT, "A")
assert api("pos_jual", **nota(("", 1)))[0] == 400, "kasir wajib SKU"
assert api("pos_jual", **nota(("X-M", 5)))[0] == 400, "melebihi stok varian"
assert v.stock_of(erp.TENANT, "A") == s0, "gagal = stok utuh"
ok("pos_jual", **nota(("X-M", 1), ("X-L", 2)))
assert (stok_varian("X-M"), stok_varian("X-L"), v.stock_of(erp.TENANT, "A")) == (3, 2, s0 - 3)
print("PASS kasir")

ok("piutang_plafon", pelanggan="PT", batas=100000)
n = ok("so_buat", pelanggan="PT", barang="A:2")["nomor"]
ok("so_konfirmasi", nomor=n)
assert api("so_kirim", nomor=n, grade="A", qty=2, ref="r0")[0] == 400, "SO wajib SKU"
ok("so_kirim", nomor=n, grade="A", qty=2, ref="r1", sku="x-m")
assert stok_varian("X-M") == 1
print("PASS sales order")

tiket = ok("tiket_buat", judul="rusak", prioritas="TINGGI")["id"]
rma = ok("rma_ajukan", tiket=tiket, kode="A", qty=1, sku="X-M")["id"]
ok("rma_putus", "dua", id=rma, keputusan="DITERIMA")
assert stok_varian("X-M") == 1, "masih karantina"
iid = v.sql("SELECT id FROM qm_inspections WHERE batch=%s", (f"RMA-{rma}",)).fetchone()[0]
ok("mutu_putus", "dua", id=iid, keputusan="LULUS")
assert stok_varian("X-M") == 2
print("PASS retur")
print("LULUS varian_kanal")

