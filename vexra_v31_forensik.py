"""Forensik buku: uji Benford pada jurnal nyata dan Relative Size Factor pada tagihan dan klaim.

Ambang MAD digit pertama (Nigrini 2012): <=0,006 dekat; <=0,012 wajar; <=0,015 marjinal; di atasnya tidak sesuai.
RSF = nilai terbesar / terbesar kedua per pihak. Keduanya penunjuk untuk diperiksa manusia, bukan bukti curang.
"""

import vexra_v31_base as v
import vexra_v31_erp as erp
from vexra_v31_titan import benford_mad

MINIMUM = 300


def a_benford(d, u):
    nilai = [int(r[0]) for r in v.sql("SELECT SUM(debit) FROM gl_lines GROUP BY entry_id HAVING SUM(debit)>0").fetchall()]
    if len(nilai) < MINIMUM:
        return {"jurnal": len(nilai), "hasil": f"data belum cukup (minimal {MINIMUM} jurnal)"}
    mad = benford_mad(nilai)["mad"]
    kelas = next((nama for batas, nama in ((0.006, "dekat"), (0.012, "wajar"), (0.015, "marjinal")) if mad <= batas), "tidak sesuai")
    return {"jurnal": len(nilai), "mad": round(mad, 5), "hasil": kelas}


def a_rsf(d, u):
    rows = v.sql(
        "SELECT 'pemasok:'||pemasok, qty*harga FROM tagihan_pemasok WHERE status<>'DIBATALKAN'"
        " UNION ALL SELECT 'karyawan:'||emp, sen FROM hr_expense_claims WHERE tenant_id=%s AND status<>'DITOLAK'",
        (erp.TENANT,),
    ).fetchall()
    pihak: dict = {}
    for nama, sen in rows:
        pihak.setdefault(nama, []).append(int(sen))
    hasil = []
    for nama, x in pihak.items():
        if len(x) >= 3:
            a, b = sorted(x, reverse=True)[:2]
            hasil.append({"pihak": nama, "rsf": round(a / b, 2), "terbesar": erp.rm(a), "kedua": erp.rm(b)})
    return sorted(hasil, key=lambda r: -r["rsf"])[:20]


def pasang() -> None:
    erp.daftarkan_aksi(
        {"forensik_benford": ("report", a_benford), "forensik_rsf": ("report", a_rsf)},
        baca={"forensik_benford", "forensik_rsf"},
    )

