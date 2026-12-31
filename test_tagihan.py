"""Regresi three-way matching di PostgreSQL nyata. Jalankan: python test_tagihan.py (DATABASE_URL, VEXRA_DEV=1)"""
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_klaim_pemasok as Q
import vexra_v31_tagihan as T

Q.pasang()
T.pasang()
T.pasang()  # idempoten


def po(qty=10):
    pid = erp.po_create("A", qty, 90, "Ali")
    erp.po_receive(pid, False, "uji")
    return pid


def ditolak(fn, kata):
    try:
        fn()
    except erp.Bad as e:
        assert kata in str(e), (kata, str(e))
        return
    raise AssertionError("harus ditolak: " + kata)


def status(pid):
    return v.sql("SELECT status FROM pos WHERE id=%s", (pid,)).fetchone()[0]


a, b = po(), po()
assert "COCOK" in T.catat(a, "INV-001", 10, 9000, "gudang")
erp.po_pay(a, "uji")
assert status(a) == "PAID"
ditolak(lambda: T.catat(b, "inv 001", 10, 9000, "gudang"), "GANDA")
assert "DITAHAN" in T.catat(b, "INV-002", 10, 9500, "gudang")
ditolak(lambda: erp.po_pay(b, "uji"), "three-way")
assert status(b) == "RECEIVED"
ditolak(lambda: T.lepas(b, "", "owner"), "alasan")
T.lepas(b, "kredit nota menyusul", "owner")
erp.po_pay(b, "uji")
assert status(b) == "PAID"

c = po()
assert "lebih kecil" in T.catat(c, "INV-003", 10, 8000, "gudang")
ditolak(lambda: T.lepas(c, "x", "owner"), "klaim")
T.batal(c, "gudang")
assert "COCOK" in T.catat(c, "INV-003", 10, 9000, "gudang")

d = po()
T.catat(d, "INV-004", 10, 9000, "gudang")
cid = Q.buka(d, "KURANG", 2, 0, "", "gudang")  # klaim setelah tagihan: diperiksa ulang saat bayar
Q.setuju(cid, "owner")
ditolak(lambda: erp.po_pay(d, "uji"), "diterima 8")
T.lepas(d, "nota kredit pemasok", "owner")
erp.po_pay(d, "uji")
assert [x["po"] for x in T.daftar()] == [c]
assert v.sql("SELECT SUM(debit)-SUM(credit) FROM gl_lines").fetchone()[0] == 0
print("SEMUA TES THREE-WAY MATCHING LULUS")

