"""Alur CRM sampai lunas: peluang -> MENANG -> faktur -> bayar. Butuh DATABASE_URL."""
from datetime import timedelta

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_peluang as p
import vexra_v31_piutang as ar

ar.pasang()
import vexra_v31_fondasi

import vexra_v31_cabang

vexra_v31_cabang.pasang()
vexra_v31_fondasi.pasang()  # peluang baru memakai cabang aktif
u = {"name": "uji"}


def ditolak(fn, d):
    try:
        fn(d, u)
    except erp.Bad as e:
        return str(e)
    raise AssertionError(d)


tempo = (v.local().date() + timedelta(days=30)).isoformat()
pid = p.a_simpan({"akun": "PT Uji", "mata_uang": "MYR"}, u)["id"]
p.a_tambah({"id": pid, "jenis": "barang", "produk": "Instalasi", "qty": "2", "harga": "150.50"}, u)
minta = {"id": pid, "tempo": tempo, "jasa": "1"}
assert "MENANG" in ditolak(p.a_tagih, minta)
p.a_simpan({"id": pid, "hasil": "MENANG"}, u)
assert "plafon" in ditolak(p.a_tagih, minta)
ar.plafon("PT Uji", 1_000_000, "uji")
assert "bukan kode SKU" in ditolak(p.a_tagih, {"id": pid, "tempo": tempo})
nomor = p.a_tagih(minta, u)["faktur"]
assert "sudah ditagih" in ditolak(p.a_tagih, minta)
ditolak(p.a_simpan, {"id": pid, "hasil": "KALAH"})
ditolak(p.a_tambah, {"id": pid, "jenis": "barang", "produk": "B", "qty": "1", "harga": "1"})
ar.bayar(nomor, "TRX-1", 30100, erp.today(), "uji")
assert v.sql("SELECT sisa_asing FROM ar_faktur WHERE tenant_id=%s", (erp.TENANT,)).fetchone()[0] == 0

#  barang ber-SKU: stok terpotong, HPP dibukukan; stok kurang membatalkan seluruh tagihan
sku = sorted(v.GRADES)[0]
awal = v.stock_left(v.Sess(buyer_id="UJI", tenant_id=erp.TENANT, grade=sku))
assert awal >= 2, awal


def menang(qty):
    i = p.a_simpan({"akun": "PT Uji", "mata_uang": "MYR"}, u)["id"]
    p.a_tambah({"id": i, "jenis": "barang", "produk": sku, "qty": str(qty), "harga": "5000"}, u)
    p.a_tambah({"id": i, "jenis": "barang", "produk": "Jasa pasang", "qty": "1", "harga": "10"}, u)
    p.a_simpan({"id": i, "hasil": "MENANG"}, u)
    return {"id": i, "tempo": tempo, "jasa": "1"}


def jumlah_faktur():
    return v.sql("SELECT COUNT(*) FROM ar_faktur WHERE tenant_id=%s", (erp.TENANT,)).fetchone()[0]


ar.plafon("PT Uji", 10**12, "uji")
p.a_tagih(menang(2), u)
assert v.stock_left(v.Sess(buyer_id="UJI", tenant_id=erp.TENANT, grade=sku)) == awal - 2
n = jumlah_faktur()
ditolak(p.a_tagih, menang(awal + 100))
assert jumlah_faktur() == n
print("TES OK")

