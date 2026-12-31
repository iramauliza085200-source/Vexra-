"""Cetak PDF lewat gerbang API (peran ikut diuji). Jalankan: python test_cetak.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import base64

import vexra_app  # noqa: F401
import vexra_v31_erp as erp

U = {"name": "ani", "role": "owner"}


def aksi(nama, d, u=U):
    return erp.API[nama][1](d, u)


def cek(c, m):
    if not c:
        raise AssertionError(m)
    print("PASS", m)


def pdf(r):
    return base64.b64decode(r["pdf"]).startswith(b"%PDF")


pid = erp.po_create("A", 4, 90, "Ali <b>& Co")  # markup dalam nama harus tercetak apa adanya
erp.po_receive(pid, False, "uji")
cek(pdf(aksi("cetak_po", {"po": pid})), "PO")
r = aksi("retur_beli_ajukan", {"po": pid, "qty": 1, "alasan": "x"})
nd = aksi("retur_beli_putus", {"id": r["id"], "keputusan": "DISETUJUI"}, {"name": "budi", "role": "owner"})["nota_debit"]
cek(pdf(aksi("cetak_nota_debit", {"nomor": nd})), "nota debit")
aksi("piutang_plafon", {"pelanggan": "Toko Maju", "batas": "1000"})
aksi("piutang_faktur", {"nomor": "F-1", "pelanggan": "Toko Maju", "jumlah": "150", "tempo": "2099-01-31"})
cek(pdf(aksi("cetak_faktur", {"nomor": "F-1"})), "faktur")
so = aksi("so_buat", {"pelanggan": "Toko Maju", "barang": "A:2:100"})
cek(pdf(aksi("cetak_so", {"nomor": so["nomor"]})), "sales order")
try:
    aksi("cetak_so", {"nomor": "SO-TIDAK-ADA"})
    raise AssertionError("harus ditolak")
except erp.Bad:
    cek(True, "SO tidak dikenal ditolak")
cek(not erp.diizinkan("marketing", "cetak_faktur", erp.API["cetak_faktur"][0]), "peran marketing tidak boleh mencetak faktur")
print("\nSEMUA TES CETAK LULUS")

