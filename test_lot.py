"""Lapisan lot FIFO/FEFO. Butuh DATABASE_URL."""

import os
import tempfile
from datetime import date, timedelta

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_akrual as A
import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def api(aksi, **data):
    return erp.dispatch(aksi, data, tok)


def jumlah():
    return sum(x["sisa"] for x in api("lot_daftar")[1]["result"] if x["grade"] == g)


g = list(v.GRADES)[0]
awal = v.stock_of(erp.TENANT, g)
cek(jumlah() == awal, "lapisan awal = stok awal")
with v.tx():
    erp.terima_hpp(g, 5, 700)
    erp.move(g, 5, "terima", "bos")
baru = max((x for x in api("lot_daftar")[1]["result"] if x["grade"] == g), key=lambda x: x["id"])
harga = v.sql("SELECT biaya FROM stok_lot WHERE id=%s", (baru["id"],)).fetchone()[0]
cek(harga == 700, "lapisan memakai harga beli, bukan rata-rata")
s, r = api("lot_label", id=baru["id"], lot="B-1", kedaluwarsa=erp.today())
cek(s == 200, f"label {r}")
#  mutasi langsung pada tabel stock (seperti jalur bot) tetap tertangkap
v.sql("UPDATE stock SET qty=qty-2 WHERE tenant_id=%s AND grade=%s", (erp.TENANT, g))
sisa = v.sql("SELECT sisa FROM stok_lot WHERE id=%s", (baru["id"],)).fetchone()[0]
cek(sisa == 3, "FEFO: lot berkedaluwarsa diambil lebih dulu")
v.sql("UPDATE stock SET qty=qty-%s WHERE tenant_id=%s AND grade=%s", (4, erp.TENANT, g))
cek(jumlah() == v.stock_of(erp.TENANT, g) == awal - 1, "lintas lapisan: jumlah lot = stok")
baris = [x for x in api("lot_valuasi")[1]["result"] if x["grade"] == g][0]
cek(baris["qty"] == awal - 1, "valuasi pembanding jalan")
lama = [x for x in api("lot_daftar")[1]["result"] if x["grade"] == g][0]
s, r = api("lot_label", id=lama["id"], lot="B-2", kedaluwarsa=erp.today(), qty=2)
cek(s == 200 and jumlah() == v.stock_of(erp.TENANT, g), f"pecah lapisan {r}")
v.sql("UPDATE stok_lot SET kedaluwarsa='2000-01-01' WHERE lot='B-2'")
try:
    with v.tx():
        erp.move(g, -v.stock_of(erp.TENANT, g), "jual semua", "bos")
    tembus = True
except Exception as e:
    tembus = "kedaluwarsa" not in str(e)
cek(not tembus, "unit kedaluwarsa tidak bisa dijual")
stok = v.stock_of(erp.TENANT, g)
cek(api("lot_sapu")[1]["result"]["dimusnahkan"] == 2 and v.stock_of(erp.TENANT, g) == stok - 2, "sapu menghapus buku")
#  kembali ke lot asal
asal = v.sql("SELECT id,sisa FROM stok_lot WHERE tenant_id=%s AND grade=%s AND sisa>0 ORDER BY kedaluwarsa NULLS LAST,id LIMIT 1", (erp.TENANT, g)).fetchone()
for q in (-1, 1):
    with v.tx():
        v.sql("SELECT set_config('vexra.ref', 'uji:1', true)")
        erp.move(g, q, "qc", "bos")
cek(v.sql("SELECT sisa FROM stok_lot WHERE id=%s", (asal[0],)).fetchone()[0] == asal[1], "barang kembali ke lot asal")
print("TES LOT OK")

