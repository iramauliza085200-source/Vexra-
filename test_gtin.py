"""Barcode: cek digit GS1, satu GTIN satu barang, ikut katalog kasir, kamera hanya diizinkan di halaman kasir."""

import os

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")

import vexra_app  # noqa: F401
import vexra_v31_erp as erp
import vexra_v31_pos as pos
import vexra_v31_varian as varian  # noqa: F401
from starlette.testclient import TestClient
import vexra_v31 as w
import vexra_v31_base as v

erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def api(_a, **d):
    return erp.dispatch(_a, d, tok)


assert pos.gtin14("5012345670003") == "05012345670003" == pos.gtin14("05012345670003")
assert api("adjust", kode="A", grade="A", qty=5, reason="awal")[0] == 200
assert api("harga_set", grade="A", harga="10")[0] == 200
assert api("pos_atur", pelanggan="TUNAI", batas="1000", ppn="0")[0] == 200
v.sql("INSERT INTO ent_varian VALUES(%s,'X-M','X','A','M',3)", (erp.TENANT,))
assert api("gtin_set", gtin="5012345670004", kode="A", sku="X-M")[0] == 400, "cek digit"
assert api("gtin_set", gtin="5012345670003", kode="A")[0] == 400, "varian wajib SKU"
assert api("gtin_set", gtin="5012345670003", kode="A", sku="X-M")[0] == 200
v.sql("INSERT INTO ent_varian VALUES(%s,'X-L','X','A','L',2)", (erp.TENANT,))
assert api("gtin_set", gtin="5012345670003", kode="A", sku="X-L")[0] == 400, "tidak pindah diam-diam"
baris = {b["sku"]: b["gtin"] for b in api("pos_katalog")[1]["result"]["barang"]}
assert baris == {"X-L": [], "X-M": ["05012345670003"]}, baris
assert api("gtin_set", gtin="5012345670003")[0] == 200 and api("gtin_daftar")[1]["result"] == []
with TestClient(w.app) as c:
    assert "camera=(self)" in c.get("/app/pos").headers["permissions-policy"]
    assert "camera=()" in c.get("/v31/healthz").headers["permissions-policy"]
print("LULUS gtin")

