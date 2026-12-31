"""Pindai kebocoran grup dan rencana transfer netting. Butuh DATABASE_URL dan VEXRA_DEV=1."""

import vexra_app  # noqa: F401
import vexra_v31_erp as erp
import vexra_v31_netting as netting

U = {"name": "ani", "role": "owner"}


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


def pindai(jenis, csv):
    return erp.API["pindai_grup"][1]({"jenis": jenis, "csv": csv}, U)["baris"]


def ambil(baris, jenis):
    return [b for b in baris if b["jenis"] == jenis]


H = "entitas,pemasok,invoice,tanggal,jumlah,mata_uang\n"
r = pindai("pembayaran", H + 'A,PT Maju,INV-001,2026-01-02,"1,500.00",IDR\nB,Maju,inv 0O1,2026-03-09,1500,IDR\n'
                             "A,Sewa Co,S1,2026-01-01,800,MYR\nA,Sewa Co,S2,2026-02-01,800,MYR\n"
                             "A,Kilat,K1,2026-01-01,70,USD\nA,Kilat,K2,2026-01-04,70,USD\n")
cek(len(ambil(r, "DOBEL_INVOICE")) == 1 and ambil(r, "DOBEL_INVOICE")[0]["nilai"] == 1500.0, "dobel lintas anak usaha")
cek(len(ambil(r, "PERLU_CEK")) == 1, "nilai sama berdekatan ditandai; sewa bulanan tidak")
r = pindai("rekening", "pihak,nama,rekening\nPEMASOK,PT Satu,1234-5678-90\nKARYAWAN,Budi,1234567890\nPEMASOK,CV Dua,1234567890\n")
cek(ambil(r, "PEMASOK_SEREKENING_KARYAWAN") and ambil(r, "SATU_REKENING_BANYAK_PEMASOK"), "rekening bersama terdeteksi")
cek("1234567890" not in str(r), "nomor rekening penuh tidak dikembalikan")
r = pindai("utang", "debitur,kreditur,jumlah,mata_uang\nA,B,100,MYR\nB,C,100,MYR\nC,A,60,MYR\nA,B,5,USD\n")
cek(ambil(r, "POTENSI_NETTING")[0]["nilai"] == 220.0 and len(ambil(r, "TRANSFER")) == 2, "netting per mata uang")
for buruk in ("A,X,1,2026-01-01,1.234,50,MYR", "A,X,1,2026-01-01,1.234,50", "A,X,,2026-01-01,5,MYR"):
    try:
        pindai("pembayaran", H + buruk + "\n")
    except erp.Bad:
        continue
    raise AssertionError("harus ditolak: " + buruk)
print("PASS masukan ambigu atau kosong ditolak")
cek(netting.transfer_dari_posisi({"A": -5, "B": 5}) == ([("A", "B", 5)], True), "rencana transfer dari posisi bersih")
print("\nSEMUA TES PINDAI LULUS")

