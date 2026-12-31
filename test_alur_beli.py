"""Pembelian ujung ke ujung: PO -> terima -> tagihan tak cocok -> klaim -> setuju -> bayar. Butuh DATABASE_URL."""
import vexra_app

vexra_app.susun()

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_klaim_pemasok as q
import vexra_v31_tagihan as t

sku = sorted(v.GRADES)[0]
pid = erp.po_create(sku, 10, "5", "Pemasok Uji")


def baris():
    return next(x for x in t.status_pembelian() if x["id"] == pid)


assert baris()["langkah"] == "terima barang"
erp.po_receive(pid, False, "gudang")
assert baris()["langkah"] == "bayar"
t.catat(pid, "INV-1", 10, 500, "gudang")
cid = q.buka(pid, "KURANG", 2, 0, "kurang 2", "gudang")
assert "klaim" in baris()["penahan"]
try:
    erp.po_pay(pid, "keuangan")
    raise AssertionError("bayar lolos saat klaim terbuka")
except erp.Bad:
    pass
q.setuju(cid, "owner")
assert "ditagih 10 unit" in baris()["penahan"]
t.lepas(pid, "kurang 2 sudah dipotong lewat klaim", "owner")
assert baris()["langkah"] == "bayar", baris()
erp.po_pay(pid, "keuangan")
assert baris()["status"] == "PAID" and baris()["langkah"] == "selesai"
assert "pembelian_status" in erp.READS
print("TES OK")

