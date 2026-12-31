"""Hitung palet sekali foto lawan PO. python test_palet.py"""
import base64, io
import numpy as np, zxingcpp
from PIL import Image
import test_gudang  # noqa: F401  skema + data uji
import vexra_v31_base as v, vexra_v31_erp as erp, vexra_v31_pos as pos

u = {"name": "uji", "role": "owner"}
G = "09506000134352"
k = v.sql("SELECT kode FROM wms_bins LIMIT 1").fetchone()[0]
pos.a_gtin_set({"gtin": G, "kode": k}, u)

def gambar(*isi):
    gbr = [Image.fromarray(np.array(zxingcpp.create_barcode(s, zxingcpp.BarcodeFormat.DataMatrix).to_image(scale=6))).convert("L") for s in isi]
    kanvas = Image.new("L", (sum(g.width + 60 for g in gbr) + 60, max(g.height for g in gbr) + 120), 255)
    x = 60
    for g in gbr:
        kanvas.paste(g, (x, 60)); x += g.width + 60
    b = io.BytesIO(); kanvas.save(b, "PNG")
    return pos.a_baca_foto({"foto": base64.b64encode(b.getvalue()).decode(), "semua": 1}, u)["label"]

def hitung(po, *foto, aksi=None):
    return (aksi or pos.a_hitung_palet)({"po": po, "label": list(foto), "lokasi": LOK}, u)

LOK = v.sql("SELECT lokasi FROM wms_bins WHERE kode=%s LIMIT 1", (k,)).fetchone()[0]
status = lambda po: v.sql("SELECT status FROM pos WHERE id=%s", (po,)).fetchone()[0]
po = erp.po_create(k, 3, 100, "PEMASOK", "")
assert len(gambar(*[f"(01){G}"] * 3)) == 3, "label identik harus terbaca per label"
s = [f"(01){G}(21)S{i}" for i in (1, 2, 3)]
r = hitung(po, gambar(*s[:2]), gambar(*s[1:]))  # dua foto tumpang tindih
assert r["cocok"] and r["terbaca"] == 3, r
r = hitung(po, [f"(01){G}"], [f"(01){G}", f"(01){G}"])
assert not r["cocok"] and r["tanpa_id"] == 3, r
r = hitung(po, [s[0], s[0], f"(01){G}(17)200101", "ASING"])
assert r["ganda"] == 1 and r["basi"] == 1 and r["asing"] == ["ASING"], r
karton = f"(00)106141411234567897(02){G}(17)310101(37)12"
assert pos.gs1(karton)["isi"] == 12
try:
    hitung(po, s[:2], aksi=pos.a_terima_palet); raise SystemExit("SELISIH LOLOS")
except erp.Bad:
    assert status(po) == "ORDERED"
try:
    pos.a_terima_palet({"po": po, "label": [s], "lokasi": "TIDAKADA"}, u); raise SystemExit("BIN PALSU LOLOS")
except erp.Bad:
    assert status(po) == "ORDERED", "harus batal seluruhnya"
po2 = erp.po_create(k, 12, 100, "PEMASOK", "")
r = hitung(po2, [karton], [karton], aksi=pos.a_terima_palet)
assert r["diterima"] and status(po2) != "ORDERED"
assert v.sql("SELECT SUM(qty) FROM wms_lot WHERE kedaluwarsa='2031-01-01'").fetchone()[0] == 12
assert hitung(po, s, aksi=pos.a_terima_palet)["diterima"]
assert v.sql("SELECT COUNT(*) FROM wms_seri WHERE gtin=%s", (G,)).fetchone()[0] == 3
#  SKU varian: stok varian ikut naik, lalu masuk bin
G2 = "04006381333931"
v.sql("INSERT INTO ent_varian VALUES(%s,'V-L','IND',%s,'L',0)", (erp.TENANT, k))
pos.a_gtin_set({"gtin": G2, "kode": k, "sku": "V-L"}, u)
po3 = erp.po_create(k, 2, 100, "PEMASOK", "")
assert hitung(po3, [f"(01){G2}(21)A", f"(01){G2}(21)B"], aksi=pos.a_terima_palet)["diterima"]
assert v.sql("SELECT qty FROM ent_varian WHERE sku='V-L'").fetchone()[0] == 2
assert v.sql("SELECT SUM(qty) FROM wms_bin_varian WHERE kode='sku:V-L'").fetchone()[0] == 2
print("LULUS hitung palet")

