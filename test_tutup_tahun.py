"""Tutup buku tahunan. Jalankan: python test_tutup_tahun.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp

U = {"name": "ani", "role": "owner"}
T = int(erp.today()[:4]) - 1


def aksi(d):
    return erp.API["tutup_tahun"][1](d, U)


def cek(c, m):
    if not c:
        raise AssertionError(m)
    print("PASS", m)


def tolak(d, kata):
    try:
        aksi(d)
    except erp.Bad as e:
        cek(kata in str(e), f"ditolak: {kata}")
        return
    raise AssertionError(f"harus ditolak: {kata}")


erp.post(f"{T}-03-10", "jual", [("1000", 100000, 0), ("4000", 0, 100000)], "t:1")
erp.post(f"{T}-12-05", "beban", [("5200", 40000, 0), ("1000", 0, 40000)], "t:2")
tolak({"tahun": T + 1}, "sudah berakhir")
tolak({"tahun": T, "jalankan": "ya"}, f"{T}-03")
ent.close_period(f"{T}-03", "ani")
sebelum = erp.report(f"{T}-12")
pratinjau = aksi({"tahun": T})
cek(pratinjau["baris"][0]["laba_bersih"] == 600.0 and not pratinjau["dibukukan"], "pratinjau laba 600")
cek(erp.balances()["3100"] == 0 and not erp.closed(f"{T}-12-31"), "pratinjau tidak membukukan")
aksi({"tahun": T, "jalankan": "ya"})
b = erp.balances()
cek(b["3100"] == -60000 and b["4000"] == 0 and b["5200"] == 0, "laba masuk Laba ditahan")
cek(erp.closed(f"{T}-12-31"), "Desember terkunci")
sesudah = erp.report(f"{T}-12")
cek(sesudah["untung_rugi"] == sebelum["untung_rugi"] and sesudah["seimbang"], "laba rugi Desember utuh, neraca seimbang")
cek(erp.report(erp.today()[:7])["untung_terkumpul"] == 0, "laba berjalan mulai dari nol")
tolak({"tahun": T, "jalankan": "ya"}, "sudah ditutup")
cek(v.sql("SELECT COUNT(*) FROM gl_entries WHERE src LIKE 'tutup_tahun:%'").fetchone()[0] == 1, "tepat satu jurnal penutup")
print("\nSEMUA TES TUTUP TAHUN LULUS")

