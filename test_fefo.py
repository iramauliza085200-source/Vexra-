"""Diskon FEFO POS: aturan owner, batas unit lot dekat, lantai margin."""
import uuid
from datetime import date, timedelta

import test_gudang  # skema + data uji modul gudang
import vexra_v31_erp as erp, vexra_v31_pos as pos, vexra_v31_base as v

pos.pasang()
u = {"name": "uji", "role": "owner"}
kode, lok = v.sql("SELECT kode,lokasi FROM wms_bins WHERE qty>=5 LIMIT 1").fetchone()
pos.jual.a_harga_set({"grade": kode, "harga": 1000}, u)
pos.a_atur({"pelanggan": "TUNAI", "batas": "1000000", "ppn": "0"}, u)
v.sql("DELETE FROM wms_lot")
v.sql("INSERT INTO wms_lot VALUES(%s,%s,%s,'DEKAT',%s,2)", (erp.TENANT, lok, kode, date.fromisoformat(erp.today()) + timedelta(10)))
pos.a_fefo({"aturan": "30:10, 14:20"}, u)
harga = [b for b in pos.a_katalog({}, u)["barang"] if b["kode"] == kode][0]["harga"]
print("tingkat", harga)
assert harga[0][1] < 100000 and harga[-1] == [3, 100000], harga
nota = lambda q: {"id": str(uuid.uuid4()), "hari": erp.today(), "baris": [{"kode": kode, "qty": q, "harga": harga[0][1]}]}
try:
    pos.a_jual(nota(3), u)
    raise SystemExit("LOLOS melebihi lot dekat")
except erp.Bad as e:
    print(e)
print(pos.a_jual(nota(2), u)["total"])
try:
    pos.a_fefo({"aturan": "7:90"}, u)
    raise SystemExit("LOLOS persen 90")
except erp.Bad as e:
    print(e)
print("LULUS fefo")

