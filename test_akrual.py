"""IFRS 15 sampai buku besar dan pemeriksa invarian. Butuh DATABASE_URL."""

import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_akrual as A
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("uang", "sandi-uji-panjang-123", "finance")
tok = erp.login("uang", "sandi-uji-panjang-123")


def api(aksi, **data):
    return erp.dispatch(aksi, data, tok)


kw = [
    dict(nama="Lisensi", ssp=800, mulai="2026-01-10", akhir="2026-01-10"),
    dict(nama="Dukungan", ssp=400, mulai="2026-01-01", akhir="2026-03-31"),
]
s, r = api("pendapatan_baru", ref="K-1", pelanggan="PT Uji", total=1000, kewajiban=kw, tanggal="2026-01-01")
cek(s == 200, f"kontrak dicatat {r}")
cek(api("pendapatan_baru", ref="K-1", pelanggan="x", total=1, kewajiban=kw)[0] != 200, "ref ganda ditolak")
al = [x[0] for x in v.sql("SELECT alokasi FROM rev_kewajiban ORDER BY id").fetchall()]
cek(al == [66667, 33333], f"alokasi SSP tepat ke sen {al}")
cek(A.akui("2026-01", "uang") == 66667 + 33333 * 31 // 90, "Januari: titik penuh + 31/90 hari")
cek(A.akui("2026-01", "uang") == 0, "diulang tidak membukukan lagi")
A.akui("2026-03", "uang")
cek(v.sql("SELECT SUM(diakui) FROM rev_kewajiban").fetchone()[0] == 100000, "selesai: seluruh harga diakui")
cek(A.periksa()["sehat"], "buku sehat")
#  IAS 37: harga 1000, estimasi 1200, biaya 600 -> pendapatan 500, rugi terasa 100, provisi 100
rid = A.buat("RUGI-1", "PT Uji", 100000, [("Proyek", 100000, "2026-01-01", "2026-12-31", "BIAYA")], "uang")
kid = v.sql("SELECT id FROM rev_kewajiban WHERE kontrak=%s", (rid,)).fetchone()[0]


def prov():
    return v.sql("SELECT COALESCE(SUM(credit-debit),0) FROM gl_lines WHERE account='2450'").fetchone()[0]


A.catat_biaya(kid, 60000, 120000, "2026-04-10", "uang")
A.akui("2026-04", "uang")
cek(prov() == 10000 and A.periksa()["sehat"], "provisi kontrak merugi dibukukan")
A.akui("2026-04", "uang")
cek(prov() == 10000, "akui ulang tidak menggandakan provisi")
A.catat_biaya(kid, 120000, 120000, "2026-05-10", "uang")
A.akui("2026-05", "uang")
cek(prov() == 0 and A.periksa()["sehat"], "provisi habis saat proyek selesai")
v.sql("INSERT INTO gl_lines VALUES(1,'2400',0,5)")
p = A.periksa()
cek(not p["sehat"] and p["jurnal_timpang"] == [1] and p["selisih_uang_muka"] == 0.05, f"kerusakan terdeteksi {p}")
print("TES AKRUAL OK")

