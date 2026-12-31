"""VEXRA v31: klaim biaya karyawan dan cuti, dengan pemisahan tugas.

Klaim: DIAJUKAN -> DISETUJUI (beban + hutang) -> DIBAYAR (kas), atau DITOLAK. Pengaju tidak bisa memutus.
Cuti: persetujuan menulis baris absensi (Senin-Sabtu), sehingga UNPAID otomatis memotong payroll.
Kuota CUTI per tahun: ENV CUTI_PER_TAHUN (bawaan 12). Libur nasional belum dikenali. Tes: python test_sdm.py
"""

import os
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi
import vexra_v31_gaji_sandi as gs
import vexra_v31_erp as erp
from vexra_v31_uang import desimal

KUOTA = int(os.getenv("CUTI_PER_TAHUN", "12"))

v._db.executescript("""
CREATE TABLE IF NOT EXISTS hr_expense_claims(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, emp BIGINT NOT NULL, sen BIGINT NOT NULL CHECK(sen>0), bukti TEXT NOT NULL, ket TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'DIAJUKAN', diajukan_oleh TEXT NOT NULL, diputus_oleh TEXT);
CREATE TABLE IF NOT EXISTS hr_expense_policy(tenant_id TEXT NOT NULL, kategori TEXT NOT NULL, batas BIGINT NOT NULL CHECK(batas>0), PRIMARY KEY(tenant_id, kategori));
CREATE TABLE IF NOT EXISTS hr_leave_requests(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, emp BIGINT NOT NULL, jenis TEXT NOT NULL, dari TEXT NOT NULL, sampai TEXT NOT NULL, hari BIGINT NOT NULL, status TEXT NOT NULL DEFAULT 'DIAJUKAN', diajukan_oleh TEXT NOT NULL, diputus_oleh TEXT);
""")
migrasi.naik(v._db, "012_klaim_kategori")


def _karyawan(x) -> int:
    e = erp.whole(x, 1, 2_000_000_000)
    #  FOR UPDATE: pengajuan bersamaan untuk orang yang sama diproses bergiliran
    if not v.sql("SELECT 1 FROM employees WHERE id=%s AND active=1 FOR UPDATE", (e,)).fetchone():
        raise erp.Bad("karyawan aktif tidak ditemukan")
    return e


def _ambil(tabel: str, d, status: str):
    iid = erp.whole(d.get("id"), 1, 2_000_000_000)
    r = v.sql(f"SELECT * FROM {tabel} WHERE id=%s AND tenant_id=%s AND status=%s FOR UPDATE", (iid, erp.TENANT, status)).fetchone()
    if not r:
        raise erp.Bad(f"data berstatus {status} tidak ditemukan")
    return r


def _keputusan(d, r, u) -> str:
    k = str(d.get("keputusan", "")).upper()
    if k not in ("DISETUJUI", "DITOLAK"):
        raise erp.Bad("keputusan: DISETUJUI atau DITOLAK")
    if r["diajukan_oleh"] == u["name"]:
        raise erp.Bad("pengaju tidak boleh memutuskan pengajuannya sendiri")
    return k


def a_klaim_ajukan(d, u):
    sen, bukti, ket = erp.sen(d.get("jumlah")), erp.text(d.get("bukti"), 80).upper(), erp.text(d.get("ket"), 200)
    if not sen:
        raise erp.Bad("jumlah harus lebih dari 0")
    with v.tx():
        e = _karyawan(d.get("emp"))
        if v.sql("SELECT 1 FROM hr_expense_claims WHERE tenant_id=%s AND emp=%s AND bukti=%s AND status<>'DITOLAK'", (erp.TENANT, e, bukti)).fetchone():
            raise erp.Bad("nomor bukti ini sudah pernah diklaim")
        cid = v.sql(
            "INSERT INTO hr_expense_claims(tenant_id,emp,sen,bukti,ket,diajukan_oleh,kategori) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (erp.TENANT, e, sen, bukti, ket, u["name"], erp.text(d.get("kategori") or "UMUM", 40).upper()),
        ).fetchone()[0]
    return {"id": cid}


def a_klaim_kebijakan(d, u):
    kategori, batas = erp.text(d.get("kategori"), 40).upper(), erp.sen(d.get("batas"))
    if not batas:
        raise erp.Bad("batas harus lebih dari 0")
    v.sql(
        "INSERT INTO hr_expense_policy VALUES(%s,%s,%s) ON CONFLICT (tenant_id,kategori) DO UPDATE SET batas=excluded.batas",
        (erp.TENANT, kategori, batas),
    )
    return f"batas klaim {kategori}: {erp.rm(batas):.2f}"


def a_klaim_putus(d, u):
    with v.tx():
        r = _ambil("hr_expense_claims", d, "DIAJUKAN")
        k = _keputusan(d, r, u)
        if k == "DISETUJUI":
            #  reimburse = min(klaim, batas kebijakan kategori)
            batas = v.sql("SELECT batas FROM hr_expense_policy WHERE tenant_id=%s AND kategori=%s", (erp.TENANT, r["kategori"])).fetchone()
            sen = min(r["sen"], batas[0]) if batas else r["sen"]
            v.sql("UPDATE hr_expense_claims SET disetujui_sen=%s WHERE id=%s", (sen, r["id"]))
            erp.post(erp.today(), f"Klaim karyawan #{r['id']}", [("5200", sen, 0), ("2150", 0, sen)], f"exp:{erp.TENANT}:{r['id']}", u["name"])
        v.sql("UPDATE hr_expense_claims SET status=%s, diputus_oleh=%s WHERE id=%s", (k, u["name"], r["id"]))
    return k


def a_klaim_bayar(d, u):
    with v.tx():
        r = _ambil("hr_expense_claims", d, "DISETUJUI")
        sen = r["sen"] if r["disetujui_sen"] is None else r["disetujui_sen"]
        erp.post(erp.today(), f"Bayar klaim #{r['id']}", [("2150", sen, 0), ("1000", 0, sen)], f"exppay:{erp.TENANT}:{r['id']}", u["name"])
        v.sql("UPDATE hr_expense_claims SET status='DIBAYAR' WHERE id=%s", (r["id"],))
    return "dibayar"


def _hari_kerja(dari: str, sampai: str) -> list:
    a, b = date.fromisoformat(dari), date.fromisoformat(sampai)
    semua = (a + timedelta(i) for i in range((b - a).days + 1))
    return [x.isoformat() for x in semua if x.weekday() != 6]


def a_cuti_ajukan(d, u):
    jenis = str(d.get("jenis", "")).upper()
    dari, sampai = erp.day_of(d.get("dari")), erp.day_of(d.get("sampai"))
    if jenis not in ("CUTI", "SAKIT", "UNPAID"):
        raise erp.Bad("jenis: CUTI, SAKIT, UNPAID")
    if sampai < dari or dari[:4] != sampai[:4] or (date.fromisoformat(sampai) - date.fromisoformat(dari)).days > 90:
        raise erp.Bad("rentang tidak sah (maks 91 hari, dalam satu tahun)")
    hari = len(_hari_kerja(dari, sampai))
    if not hari:
        raise erp.Bad("tidak ada hari kerja dalam rentang")
    with v.tx():
        e = _karyawan(d.get("emp"))
        aktif = "tenant_id=%s AND emp=%s AND status<>'DITOLAK'"
        if v.sql(f"SELECT 1 FROM hr_leave_requests WHERE {aktif} AND dari<=%s AND sampai>=%s", (erp.TENANT, e, sampai, dari)).fetchone():
            raise erp.Bad("bertumpang tindih dengan pengajuan lain")
        if jenis == "CUTI":
            pakai = v.sql(f"SELECT COALESCE(SUM(hari),0) FROM hr_leave_requests WHERE {aktif} AND jenis='CUTI' AND dari LIKE %s", (erp.TENANT, e, dari[:4] + "-%")).fetchone()[0]
            if pakai + hari > KUOTA:
                raise erp.Bad(f"kuota cuti tidak cukup: sisa {KUOTA - pakai} hari")
        lid = v.sql(
            "INSERT INTO hr_leave_requests(tenant_id,emp,jenis,dari,sampai,hari,diajukan_oleh) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (erp.TENANT, e, jenis, dari, sampai, hari, u["name"]),
        ).fetchone()[0]
    return {"id": lid, "hari": hari}


def a_cuti_putus(d, u):
    with v.tx():
        r = _ambil("hr_leave_requests", d, "DIAJUKAN")
        k = _keputusan(d, r, u)
        if k == "DISETUJUI":
            hari = _hari_kerja(r["dari"], r["sampai"])
            for bulan in {h[:7] for h in hari}:
                if v.sql("SELECT 1 FROM payslips WHERE period=%s", (bulan,)).fetchone():
                    raise erp.Bad(f"gaji {bulan} sudah dijalankan")
            for h in hari:
                v.sql("INSERT INTO attendance VALUES(%s,%s,%s) ON CONFLICT (emp,day) DO UPDATE SET status=excluded.status", (r["emp"], h, r["jenis"]))
        v.sql("UPDATE hr_leave_requests SET status=%s, diputus_oleh=%s WHERE id=%s", (k, u["name"], r["id"]))
    return k


def lembur_sen(gaji: int, jam: Decimal, pengali: Decimal, jam_per_hari: Decimal) -> int:
    """Malaysia, Akta Kerja 1955 s.60I dan s.60A(3): upah harian = gaji bulanan / 26; upah jam = upah harian / jam
    normal; lembur hari kerja minimal 1,5x (hari istirahat dan libur memakai pengali lebih tinggi)."""
    return int((Decimal(gaji) * jam * pengali / (26 * jam_per_hari)).to_integral_value(ROUND_HALF_UP))


def a_gaji_tambah(d, u):
    """LEMBUR dihitung dari gaji karyawan; TUNJANGAN dan BONUS diisi nominalnya. Masuk ke payroll periode itu."""
    jenis, period = str(d.get("jenis", "")).upper(), erp.day_of(f"{d.get('periode')}-01")[:7]
    if jenis not in ("LEMBUR", "TUNJANGAN", "BONUS"):
        raise erp.Bad("jenis: LEMBUR, TUNJANGAN, atau BONUS")
    with v.tx():
        e = _karyawan(d.get("emp"))
        if v.sql("SELECT 1 FROM payslips WHERE period=%s", (period,)).fetchone():
            raise erp.Bad("gaji periode itu sudah dijalankan")
        if jenis == "LEMBUR":
            jam, kali, normal = desimal(d.get("jam")), desimal(d.get("pengali") or "1.5"), desimal(d.get("jam_per_hari") or 8)
            if not (0 < jam <= 104 and 1 <= kali <= 3 and 1 <= normal <= 12):
                raise erp.Bad("jam 0-104 per bulan, pengali 1-3, jam_per_hari 1-12")
            pokok = gs.baca("employees", "WHERE id=%s", (e,))[0]["salary"]
            sen = lembur_sen(pokok, jam, kali, normal)
            ket = f"{jam} jam x {kali}"
        else:
            sen, ket = erp.sen(d.get("jumlah")), erp.text(d.get("ket"), 120)
        if not sen:
            raise erp.Bad("nilai harus lebih dari 0")
        gs.tulis("hr_gaji_tambahan", {"emp": e, "period": period, "jenis": jenis, "sen": sen, "ket": ket, "oleh": u["name"]})
    return {"jumlah": erp.rm(sen)}


def a_sdm_daftar(d, u):
    klaim = erp.all_("SELECT id,emp,sen,bukti,ket,status,diajukan_oleh,diputus_oleh FROM hr_expense_claims WHERE tenant_id=%s ORDER BY id DESC LIMIT 100", (erp.TENANT,))
    for r in klaim:
        r["jumlah"] = erp.rm(r.pop("sen"))
    cuti = erp.all_("SELECT id,emp,jenis,dari,sampai,hari,status,diajukan_oleh,diputus_oleh FROM hr_leave_requests WHERE tenant_id=%s ORDER BY id DESC LIMIT 100", (erp.TENANT,))
    return {"klaim": klaim, "cuti": cuti}


def pasang() -> None:
    erp.reklas("2200", "2150", ("exp:", "exppay:"))  # dulu menumpang di PPN keluaran
    erp.daftarkan_aksi(
        {
            "klaim_biaya_ajukan": ("hr", a_klaim_ajukan),
            "klaim_biaya_putus": ("gl", a_klaim_putus),
            "klaim_biaya_bayar": ("gl", a_klaim_bayar),
            "klaim_biaya_kebijakan": ("owner", a_klaim_kebijakan),
            "gaji_tambah": ("hr", a_gaji_tambah),
            "cuti_ajukan": ("hr", a_cuti_ajukan),
            "cuti_putus": ("hr", a_cuti_putus),
            "sdm_daftar": ("hr", a_sdm_daftar),
        },
        baca={"sdm_daftar"},
    )

