"""Kas 13 minggu (rolling forecast, praktik baku treasury) dari buku sendiri: tanpa tebakan penjualan baru.

Masuk: sisa faktur piutang menurut jatuh tempo, langganan aktif. Keluar: PO diterima belum dibayar,
gaji bulanan, klaim disetujui, komisi terutang, hutang lain di buku. Yang sudah lewat tempo masuk minggu 1.
"""

from datetime import date, timedelta

import vexra_v31_gaji_sandi as gs
import vexra_v31_base as v
import vexra_v31_erp as erp


def _satu(sql: str, p=()) -> int:
    return int(v.sql(sql, p).fetchone()[0] or 0)


def proyeksi(telat_hari: int = 0, churn_persen: int = 0) -> dict:
    """telat_hari dan churn_persen = skenario badai: semua pelanggan telat bayar, sebagian langganan hilang."""
    hari = date.fromisoformat(erp.today())
    masuk, keluar = [0] * 13, [0] * 13

    def minggu(t: date) -> int:
        return max(0, (t - hari).days // 7)

    for r in v.sql("SELECT sisa,tempo FROM ar_faktur WHERE tenant_id=%s AND sisa>0", (erp.TENANT,)).fetchall():
        i = minggu(date.fromisoformat(r[1]) + timedelta(days=telat_hari))
        if i < 13:
            masuk[i] += r[0]
    sub = _satu("SELECT SUM(harga) FROM sub_pelanggan WHERE tenant_id=%s AND akhir IS NULL", (erp.TENANT,))
    sub = sub * (100 - churn_persen) // 100
    gaji = sum(e["salary"] + e["cost_employer"] - e["ded_employee"] for e in gs.baca("employees", "WHERE active=1"))
    t = hari.replace(day=1)
    for _ in range(4):
        t = (t + timedelta(days=32)).replace(day=1)
        akhir_lalu = t - timedelta(days=1)  # gaji akhir bulan; langganan ditagih di belakang, tempo 14 hari
        for hari_bayar, nilai, daftar in ((akhir_lalu, gaji, keluar), (t + timedelta(days=14 + telat_hari), sub, masuk)):
            i = minggu(hari_bayar)
            if hari_bayar >= hari and i < 13:
                daftar[i] += nilai
    keluar[0] += _satu("SELECT SUM(qty*unit_cost) FROM pos WHERE status='RECEIVED'")
    keluar[0] += _satu("SELECT SUM(COALESCE(disetujui_sen,sen)) FROM hr_expense_claims WHERE tenant_id=%s AND status='DISETUJUI'", (erp.TENANT,))
    keluar[0] += _satu("SELECT SUM(komisi) FROM komisi_jalan WHERE tenant_id=%s AND status='AKRUAL'", (erp.TENANT,))
    saldo = erp.balances().get("1000", 0)
    baris, kurang = [], None
    for i in range(13):
        saldo += masuk[i] - keluar[i]
        mulai = (hari + timedelta(days=7 * i)).isoformat()
        if saldo < 0 and kurang is None:
            kurang = mulai
        baris.append({"minggu": i + 1, "mulai": mulai, "masuk": erp.rm(masuk[i]), "keluar": erp.rm(keluar[i]), "saldo": erp.rm(saldo)})
    return {"kas_awal": erp.rm(erp.balances().get("1000", 0)), "minggu_kas_minus": kurang, "baris": baris}


def a_kas13(d, u):
    return proyeksi()


def a_badai(d, u):
    """Bandingkan kas normal dengan skenario buruk: sejak minggu berapa kas minus."""
    telat, churn = erp.whole(d.get("telat_hari", 30), 0, 180), erp.whole(d.get("churn_persen", 20), 0, 100)
    dasar, badai = proyeksi(), proyeksi(telat, churn)
    return {"minus_normal": dasar["minggu_kas_minus"], "minus_badai": badai["minggu_kas_minus"],
            "kas_terendah_normal": min(b["saldo"] for b in dasar["baris"]),
            "kas_terendah_badai": min(b["saldo"] for b in badai["baris"]), "baris": badai["baris"]}


def pasang() -> None:
    erp.daftarkan_aksi({"kas13": ("report", a_kas13), "kas_badai": ("report", a_badai)}, baca={"kas13", "kas_badai"})

