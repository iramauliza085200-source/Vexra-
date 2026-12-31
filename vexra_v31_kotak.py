"""Kotak Keputusan: semua persetujuan yang menunggu dalam satu daftar, urut tenggat lalu nilai uang.

Hanya MEMBACA antrean; memutuskan tetap lewat aksi asli tiap modul (satu jalur, pemeriksaan peran dan pemisahan
tugas tidak diduplikasi). Butir yang tidak boleh diputuskan peran pemanggil tidak ditampilkan.
"""

import vexra_v31_base as v
import vexra_v31_erp as erp

YA, TIDAK = {"keputusan": "DISETUJUI"}, {"keputusan": "DITOLAK"}


def _q(sql, *a):
    return erp.all_(sql, a)


def _antrean(u):
    """(jenis, rujukan, keterangan, nilai_sen|None, tenggat, pengaju, setuju, tolak)"""
    t = erp.TENANT
    for r in _q("SELECT id,aksi,nilai,rantai,pengaju,(SELECT COUNT(*) FROM alur_putusan p WHERE p.ajuan=a.id) sudah"
                " FROM alur_ajuan a WHERE tenant_id=%s AND status='MENUNGGU'", t):
        if u["role"] in ("owner", r["rantai"].split(",")[r["sudah"]]):
            yield "Alur persetujuan", r["id"], r["aksi"], r["nilai"], "", r["pengaju"], ("alur_putus", {"id": r["id"], **YA}), ("alur_putus", {"id": r["id"], **TIDAK})
    for r in _q("SELECT id,po,dibuat_oleh,hari FROM massal_run WHERE tenant_id=%s AND status='DRAF'", t):
        ids = [int(x) for x in r["po"].split(",")]
        nilai = v.sql("SELECT COALESCE(SUM(qty*unit_cost),0) FROM pos WHERE id=ANY(%s)", (ids,)).fetchone()[0]
        yield "Bayar pemasok massal", r["id"], f"PO {r['po']} (nilai bruto)", int(nilai), "", r["dibuat_oleh"], ("massal_setuju", {"id": r["id"]}), ("massal_batal", {"id": r["id"]})
    for r in _q("SELECT p.nomor,p.grade,p.qty,p.oleh,(SELECT MIN(harga) FROM pr_tawaran w WHERE w.pr=p.id) harga"
                " FROM pr_minta p WHERE p.tenant_id=%s AND p.status='DIAJUKAN'", t):
        nilai = None if r["harga"] is None else int(r["harga"] * r["qty"])
        yield "Permintaan beli", r["nomor"], f"{r['grade']} x {r['qty']}", nilai, "", r["oleh"], ("pr_putus", {"nomor": r["nomor"], **YA}), ("pr_putus", {"nomor": r["nomor"], **TIDAK})
    for r in _q("SELECT s.nomor,s.oleh,COALESCE(SUM(ABS(b.nilai)),0) nilai FROM opn_sesi s JOIN opn_baris b ON b.sesi=s.id"
                " WHERE s.tenant_id=%s AND s.status='DIHITUNG' GROUP BY s.id", t):
        yield "Stok opname", r["nomor"], "selisih hitungan", int(r["nilai"]), "", r["oleh"], ("opname_putus", {"nomor": r["nomor"], **YA}), ("opname_putus", {"nomor": r["nomor"], **TIDAK})
    for r in _q("SELECT id,kode,qty,diperiksa_oleh FROM qm_inspections WHERE tenant_id=%s AND status='KARANTINA'", t):
        yield "Karantina mutu", r["id"], f"{r['kode']} x {r['qty']}", None, "", r["diperiksa_oleh"], ("mutu_putus", {"id": r["id"], "keputusan": "LULUS"}), ("mutu_putus", {"id": r["id"], **TIDAK})
    for r in _q("SELECT id,emp,jenis,dari,sampai,diajukan_oleh FROM hr_leave_requests WHERE tenant_id=%s AND status='DIAJUKAN'", t):
        yield "Cuti", r["id"], f"karyawan {r['emp']}: {r['jenis']} {r['dari']} s/d {r['sampai']}", None, r["dari"], r["diajukan_oleh"], ("cuti_putus", {"id": r["id"], **YA}), ("cuti_putus", {"id": r["id"], **TIDAK})
    for r in _q("SELECT id,emp,sen,ket,diajukan_oleh FROM hr_expense_claims WHERE tenant_id=%s AND status='DIAJUKAN'", t):
        yield "Klaim biaya karyawan", r["id"], f"karyawan {r['emp']}: {r['ket']}", r["sen"], "", r["diajukan_oleh"], ("klaim_biaya_putus", {"id": r["id"], **YA}), ("klaim_biaya_putus", {"id": r["id"], **TIDAK})
    for r in _q("SELECT id,po_id,jenis,nilai,batas,oleh FROM klaim_pemasok WHERE status='TERBUKA'"):
        yield "Klaim ke pemasok", r["id"], f"PO {r['po_id']}: {r['jenis']}", r["nilai"], r["batas"] or "", r["oleh"], ("klaim_setuju", {"id": r["id"]}), ("klaim_tolak", {"id": r["id"]})
    for r in _q("SELECT id,po_id,qty,nilai,oleh FROM retur_beli WHERE tenant_id=%s AND status='DIAJUKAN'", t):
        yield "Retur ke pemasok", r["id"], f"PO {r['po_id']}: {r['qty']} unit", r["nilai"], "", r["oleh"], ("retur_beli_putus", {"id": r["id"], **YA}), ("retur_beli_putus", {"id": r["id"], **TIDAK})
    for r in _q("SELECT id,cabang,bank,nomor,diusulkan_oleh FROM ent_bank_accounts WHERE tenant_id=%s AND status='MENUNGGU'", t):
        yield "Rekening penerima", r["id"], f"{r['cabang']}: {r['bank']} {r['nomor']}", None, "", r["diusulkan_oleh"], ("rekening_putus", {"id": r["id"], "setuju": "1"}), ("rekening_putus", {"id": r["id"], "setuju": "0"})
    for r in _q("SELECT id,kode,qty,oleh FROM srv_rma_claims WHERE tenant_id=%s AND status='DIAJUKAN'", t):
        yield "Retur (RMA)", r["id"], f"{r['kode']} x {r['qty']}", None, "", r["oleh"], ("rma_putus", {"id": r["id"], "keputusan": "DITERIMA"}), ("rma_putus", {"id": r["id"], **TIDAK})
    if erp.diizinkan(u["role"], "arahan_putus", erp.API["arahan_putus"][0]):
        for r in erp.jalankan("arahan_daftar", {}, u):
            if r["status"] == "MENUNGGU":
                yield "Arahan cabang", r["id"], str(r.get("teks", ""))[:120], None, "", "", ("arahan_putus", {"id": r["id"], "status": "AKTIF"}), ("arahan_putus", {"id": r["id"], "status": "DITOLAK"})


def a_kotak(d, u):
    hasil = []
    for jenis, rujukan, ket, sen, tenggat, pengaju, setuju, tolak in _antrean(u):
        if not erp.diizinkan(u["role"], setuju[0], erp.API[setuju[0]][0]):
            continue
        sendiri = pengaju == u["name"] and not (u["role"] == "owner" and setuju[0] in ("mutu_putus", "klaim_setuju"))
        hasil.append({
            "jenis": jenis, "rujukan": rujukan, "keterangan": ket, "nilai": None if sen is None else erp.rm(sen),
            "tenggat": tenggat, "pengaju": pengaju, "sendiri": sendiri,
            "setuju": None if sendiri else {"aksi": setuju[0], "data": setuju[1]},
            "tolak": {"aksi": tolak[0], "data": tolak[1]},
        })
    hasil.sort(key=lambda x: (x["tenggat"] or "9999", -float(x["nilai"] or 0)))
    return hasil


def pasang() -> None:
    """Dipasang setelah semua modul pemilik antrean."""
    erp.daftarkan_aksi({"kotak": ("self", a_kotak)}, baca={"kotak"})

