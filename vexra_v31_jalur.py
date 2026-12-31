"""Jalur kritis proyek (Critical Path Method): hari mulai/selesai paling awal dan lambat, serta kelonggaran.

Menempel pada prj_projects milik vexra_v31_operasi. Hubungan antar tugas: selesai-ke-mulai.
Satuan hari kerja relatif terhadap awal proyek; kalender libur dan batas sumber daya tidak dihitung.
"""

from graphlib import CycleError, TopologicalSorter

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS prj_tugas(tenant_id TEXT NOT NULL, proyek BIGINT NOT NULL, kode TEXT NOT NULL, nama TEXT NOT NULL,
 durasi BIGINT NOT NULL CHECK(durasi>0), pendahulu TEXT NOT NULL, PRIMARY KEY(tenant_id, proyek, kode));
"""


def hitung(tugas: dict) -> dict:
    """tugas: {kode: (durasi, [pendahulu])}."""
    hilang = {p for _, pra in tugas.values() for p in pra} - set(tugas)
    if hilang:
        raise erp.Bad("pendahulu tidak dikenal: " + ", ".join(sorted(hilang)))
    try:
        urut = list(TopologicalSorter({k: pra for k, (_, pra) in tugas.items()}).static_order())
    except CycleError as e:
        raise erp.Bad("ketergantungan melingkar: " + " -> ".join(e.args[1])) from e
    awal, lambat, lanjut = {}, {}, {k: [] for k in tugas}
    for k in urut:
        awal[k] = max((awal[p] + tugas[p][0] for p in tugas[k][1]), default=0)
        for p in tugas[k][1]:
            lanjut[p].append(k)
    total = max((awal[k] + tugas[k][0] for k in tugas), default=0)
    for k in reversed(urut):
        lambat[k] = min((lambat[s] for s in lanjut[k]), default=total) - tugas[k][0]
    baris = [{"kode": k, "mulai_awal": awal[k], "selesai_awal": awal[k] + tugas[k][0], "mulai_lambat": lambat[k],
              "longgar": lambat[k] - awal[k]} for k in urut]
    return {"durasi_proyek": total, "kritis": [b["kode"] for b in baris if not b["longgar"]], "tugas": baris}


def _proyek(d) -> int:
    pid = erp.whole(d.get("proyek"), 1, 2_000_000_000)
    if not v.sql("SELECT 1 FROM prj_projects WHERE id=%s AND tenant_id=%s FOR UPDATE", (pid, erp.TENANT)).fetchone():
        raise erp.Bad("proyek tidak ditemukan")
    return pid


def _tugas(pid: int) -> dict:
    return {r["kode"]: (r["durasi"], [p for p in r["pendahulu"].split(",") if p])
            for r in erp.all_("SELECT kode,durasi,pendahulu FROM prj_tugas WHERE tenant_id=%s AND proyek=%s ORDER BY kode",
                              (erp.TENANT, pid))}


def a_tugas(d, u):
    kode = erp.text(d.get("kode"), 20).upper()
    pra = sorted({p.strip().upper() for p in str(d.get("pendahulu") or "").split(",") if p.strip()})
    with v.tx():
        pid = _proyek(d)
        semua = _tugas(pid)
        semua[kode] = (erp.whole(d.get("durasi"), 1, 3650), pra)
        hitung(semua)  # tolak siklus dan pendahulu asing sebelum disimpan
        v.sql("INSERT INTO prj_tugas VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,proyek,kode) DO UPDATE SET "
              "nama=excluded.nama, durasi=excluded.durasi, pendahulu=excluded.pendahulu",
              (erp.TENANT, pid, kode, erp.text(d.get("nama")), semua[kode][0], ",".join(pra)))
    return {"kode": kode}


def a_jalur(d, u):
    with v.tx():
        return hitung(_tugas(_proyek(d)))


def a_semua(d, u):
    baris = []
    for p in erp.all_("SELECT DISTINCT proyek FROM prj_tugas WHERE tenant_id=%s ORDER BY proyek", (erp.TENANT,)):
        h = hitung(_tugas(p["proyek"]))
        baris += [{"proyek": p["proyek"], "kode": t["kode"], "mulai_awal": t["mulai_awal"], "selesai_awal": t["selesai_awal"],
                   "longgar": t["longgar"], "kritis": "YA" if not t["longgar"] else ""} for t in h["tugas"]]
    return baris


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"tugas_simpan": ("gl", a_tugas), "jalur_kritis": ("report", a_jalur), "jalur_semua": ("report", a_semua)},
                       baca={"jalur_kritis", "jalur_semua"})

