"""Dua alat keputusan dari data nyata perusahaan sendiri (deterministik, tanpa LLM):

1. janji_kirim: tanggal paling jujur untuk menjanjikan sejumlah barang (available-to-promise): stok bebas
   sekarang, lalu PO berjalan menurut median lama kirim pemasok itu. Tanpa riwayat, PO tidak dihitung sebagai janji.
2. radar_bocor: uang yang bocor atau tertahan di sela dokumen.
Tes: python test_alur_jual_beli.py
"""

from datetime import date, timedelta
from math import ceil

import vexra_v31_base as v
import vexra_v31_beli as beli
import vexra_v31_erp as erp


def janji_kirim(grade: str, qty: int) -> dict:
    hari = date.fromisoformat(erp.today())
    bebas = v.available(erp.TENANT, grade)
    if bebas >= qty:
        return dict(bisa=True, tanggal=hari.isoformat(), sumber=f"stok bebas {bebas}")
    datang, tanpa_riwayat = [], 0
    for p in erp.all_("SELECT id,qty,supplier,created_at FROM pos WHERE grade=%s AND status='ORDERED'", (grade,)):
        lead = beli.lead_nyata(p["supplier"])
        t = v.sql("SELECT t.lead_hari FROM pr_minta r JOIN pr_tawaran t ON t.id=r.tawaran WHERE r.tenant_id=%s AND r.po_id=%s",
                  (erp.TENANT, p["id"])).fetchone()
        if not lead and not t:
            tanpa_riwayat += p["qty"]
            continue
        lama = sorted(lead)[ceil(len(lead) / 2) - 1] if lead else t[0]
        tiba = max(hari + timedelta(1), v.tanggal_lokal(p["created_at"]) + timedelta(lama))
        datang.append((tiba, p["qty"], p["id"]))
    for tiba, n, pid in sorted(datang):
        bebas += n
        if bebas >= qty:
            return dict(bisa=True, tanggal=tiba.isoformat(), sumber=f"menunggu PO#{pid} (perkiraan dari riwayat pemasok)")
    return dict(bisa=False, kurang=qty - bebas, po_tanpa_riwayat=tanpa_riwayat,
                saran="buat PR" if not tanpa_riwayat else "minta konfirmasi tanggal ke pemasok")


def radar_bocor(hari_batas: int = 7) -> list:
    hari = date.fromisoformat(erp.today())
    lama = (hari - timedelta(hari_batas)).isoformat()
    temuan = []

    def tambah(jenis, ref, sen, tindakan):
        temuan.append(dict(jenis=jenis, ref=ref, nilai=erp.rm(int(sen)), tindakan=tindakan))

    for p in erp.all_("SELECT id,qty,unit_cost FROM pos p WHERE status='RECEIVED' AND NOT EXISTS "
                      "(SELECT 1 FROM tagihan_pemasok t WHERE t.po_id=p.id AND t.status<>'DIBATALKAN')"):
        t = beli.tanggal_terima(p["id"])
        if t and t.isoformat() <= lama:
            tambah("BARANG_DITERIMA_TANPA_TAGIHAN", f"PO#{p['id']}", p["qty"] * p["unit_cost"], "minta tagihan pemasok")
    for o in erp.all_("SELECT o.nomor,o.janji,o.status,o.berlaku, SUM((b.qty-b.terkirim)*b.harga)::bigint sisa FROM so_order o "
                      "JOIN so_baris b ON b.so_id=o.id WHERE o.tenant_id=%s AND o.status IN ('PENAWARAN','DIKONFIRMASI','SEBAGIAN') "
                      "GROUP BY o.id ORDER BY o.id", (erp.TENANT,)):
        if o["status"] == "PENAWARAN":
            if o["berlaku"] < hari.isoformat():
                tambah("PENAWARAN_HANGUS", o["nomor"], o["sisa"], "tindak lanjuti atau batalkan")
        elif o["janji"] and o["janji"] < hari.isoformat():
            tambah("KIRIM_LEWAT_JANJI", o["nomor"], o["sisa"], "kirim atau kabari pelanggan")
    for f in erp.all_("SELECT nomor,sisa FROM ar_faktur WHERE tenant_id=%s AND sisa>0 AND tempo<%s ORDER BY sisa DESC",
                      (erp.TENANT, lama)):
        tambah("PIUTANG_LEWAT_TEMPO", f["nomor"], f["sisa"], "tagih pelanggan")
    for b in erp.all_("SELECT o.nomor,b.grade,(b.harga_daftar-b.harga)*b.qty selisih FROM so_baris b JOIN so_order o ON o.id=b.so_id "
                      "WHERE b.tenant_id=%s AND o.status<>'BATAL' AND b.harga<b.harga_daftar", (erp.TENANT,)):
        tambah("DI_BAWAH_DAFTAR_HARGA", f"{b['nomor']} {b['grade']}", b["selisih"], "periksa siapa memberi diskon")
    for s in erp.all_("SELECT b.grade, COUNT(*) n, SUM(-b.nilai)::bigint hilang FROM opn_baris b JOIN opn_sesi s ON s.id=b.sesi "
                      "WHERE b.tenant_id=%s AND b.nilai<0 AND s.status='DISETUJUI' AND s.hari>=%s GROUP BY b.grade",
                      (erp.TENANT, (hari - timedelta(90)).isoformat())):
        if s["n"] >= 2:
            tambah("SUSUT_BERULANG", s["grade"], s["hilang"], "audit gudang: selisih kurang berulang dalam 90 hari")
    return sorted(temuan, key=lambda x: -x["nilai"])


def a_janji(d, u):
    return janji_kirim(erp.grade_of(d.get("grade")), erp.whole(d.get("qty")))


def a_radar(d, u):
    return radar_bocor(erp.whole(d.get("hari", 7), 0, 365))


def pasang() -> None:
    erp.daftarkan_aksi({"janji_kirim": ("self", a_janji), "radar_bocor": ("report", a_radar)},
                       baca={"janji_kirim", "radar_bocor"})

