"""Satu pintu eksekusi aksi: persetujuan TIDAK boleh melewati pemeriksaan. Butuh DATABASE_URL.

Acuan: OWASP Authorization Cheat Sheet (periksa izin pada setiap permintaan) dan NIST SP 800-53 AC-5.
"""

import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  ERP_APPROVAL_LIMIT="100", ERP_DAILY_LIMIT="1000000")

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_lokal

SANDI = "sandi-uji-panjang-123"


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


vexra_v31_lokal.pasang()
tok = {}
for nama, peran in (("bos", "owner"), ("fina", "admin_pusat"), ("fino", "admin_pusat")):
    erp.user_set(nama, SANDI, peran)
    tok[nama] = erp.login(nama, SANDI)


def aksi(siapa, nama, **d):
    return erp.dispatch(nama, d, tok[siapa])


def ok(siapa, nama, **d):
    status, isi = aksi(siapa, nama, **d)
    if status != 200:
        raise AssertionError(f"{nama}: {status} {isi}")
    return isi["result"]


ok("bos", "sod_aturan", aksi_a="po_new", aksi_b="po_pay")
po = ok("fina", "po_new", grade="A", qty=10, unit_cost="50", supplier="PT Uji")["id"]
ok("bos", "po_receive", id=po)

#  1) pembuat PO mengajukan bayar di atas batas: SoD harus menolak SAAT DIAJUKAN
status, isi = aksi("fina", "po_pay", id=po)
cek(status == 400 and "pemisahan tugas" in isi["error"], f"pengajuan bayar oleh pembuat PO ditolak ({status} {isi})")

#  2) aturan SoD dibuat SETELAH pengajuan antre: persetujuan harus tetap memeriksanya
ok("bos", "sod_aturan", aksi_a="po_new", aksi_b="po_pay", hapus="ya")
antre = ok("fina", "po_pay", id=po)
cek("menunggu persetujuan" in str(antre), "bayar di atas batas masuk antrean")
jejak = v.sql("SELECT COUNT(*) FROM sod_jejak WHERE aksi='po_pay'").fetchone()[0]
cek(jejak == 0, "aksi yang baru antre belum tercatat sebagai sudah dilakukan")
ok("bos", "sod_aturan", aksi_a="po_new", aksi_b="po_pay")
aid = v.sql("SELECT MAX(id) FROM ent_approvals").fetchone()[0]
status, isi = aksi("bos", "approve", id=aid)
cek(status == 400 and "pemisahan tugas" in isi["error"], f"persetujuan tidak melewati SoD ({status} {isi})")
cek(v.sql("SELECT status FROM pos WHERE id=%s", (po,)).fetchone()[0] == "RECEIVED", "PO belum terbayar")

#  3) cek kargo tetap berjalan pada penerimaan yang sekaligus membayar di atas batas
po2 = ok("fina", "po_new", grade="A", qty=10, unit_cost="50", supplier="PT Uji")["id"]
status, isi = aksi("fino", "po_receive", id=po2, pay_now="ya", kargo={"rusak": 1})
cek(status == 400 and "kargo" in isi["error"], f"kargo tidak sah ditahan sebelum antre ({status} {isi})")
print("LULUS test_pintu_aksi")

