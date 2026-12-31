"""IAS 29 lewat pintu API: angka dihitung tangan (IAS 29 par. 12, 26-28, 38; IAS 21 par. 42-43). Indeks dan kurs rekaan uji."""

import os

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")

import vexra_app  # noqa: F401
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


for n, r in (("bos", "owner"), ("uang", "finance")):
    erp.user_set(n, "sandi-uji-panjang-123", r)
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang")}


def api(_a, siapa="bos", **data):
    return erp.dispatch(_a, data, tok[siapa])


def ok(_a, siapa="bos", **data):
    s, r = api(_a, siapa, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


def tolak(_a, siapa="bos", **data):
    return api(_a, siapa, **data)[0] in (400, 403)


def jurnal(hari, debit, kredit, jumlah):
    ok("ent_journal", entity="HIP", day=hari, debit=debit, credit=kredit, amount=jumlah, memo="uji")


def saldo(periode):
    h = ok("consolidate", period=periode)
    s = {a: n for a, _, n in h["saldo"]}
    assert abs(sum(s.values())) < 0.005, s
    return s, h


def sama(s, harap, m):
    beda = {a: (s.get(a, 0), harap.get(a, 0)) for a in set(s) | set(harap) if abs(s.get(a, 0) - harap.get(a, 0)) > 0.005}
    cek(not beda, f"{m} {beda or ''}")


ok("entity_add", code="HIP", name="Anak uji", currency="ARS")
for hari in ("2026-01-05", "2026-01-10", "2026-01-31", "2026-02-10", "2026-02-20", "2026-02-28", "2026-03-10", "2026-03-31"):
    ok("fx_set", currency="ARS", day=hari, rate="0.5")
jurnal("2026-01-05", "1000", "3000", "1000")  # setoran modal
jurnal("2026-01-10", "1200", "1000", "400")  # beli persediaan
jurnal("2026-01-15", "1600", "1000", "200")  # beli aset tetap
jurnal("2026-02-10", "5000", "1200", "100")  # HPP
jurnal("2026-02-10", "1000", "4000", "300")  # penjualan
jurnal("2026-02-20", "5600", "1590", "50")  # penyusutan

src = "Data uji buatan, bukan statistik resmi"
cek(tolak("indeks_set", currency="ARS", bulan="2026-01", nilai="100", sumber=""), "indeks tanpa sumber ditolak")
cek(tolak("indeks_set", currency="ARS", bulan="2026-01", nilai="0", sumber=src), "indeks nol ditolak")
cek(tolak("hiper_tetapkan", "uang", currency="ARS", mulai="2026-01", dasar="x" * 30), "hanya owner")
ok("indeks_set", currency="ARS", bulan="2026-01", nilai="100", sumber=src)
ok("hiper_tetapkan", currency="ARS", mulai="2026-01", dasar="Inflasi kumulatif tiga tahun di atas 100 persen (uji)")
cek(tolak("consolidate", period="2026-02"), "indeks bulan laporan kosong: ditolak, tidak menebak")
ok("indeks_set", currency="ARS", bulan="2026-02", nilai="150", sumber=src)

#  Unit pengukuran Feb = 150. Non-moneter Jan x1,5; Feb x1. Kas 700 moneter.
#  Persediaan 300x1,5=450; HPP 400x1,5-450=150; aset 300; akum. 50x1,5=75 dan beban 75; modal 1500; jualan 300.
#  Rugi moneter = 700+450+300-75-1500-300+150+75 = -200 -> rugi 200. Kurs 0,5.
s, h = saldo("2026-02")
sama(s, {"1000": 350, "1200": 225, "1600": 150, "1590": -37.5, "3000": -750, "4000": -150, "5000": 75,
         "5600": 37.5, "5975": 100}, "saji ulang lalu kurs penutup")
cek(h["hiperinflasi"][0]["hasil_moneter_neto"] == -200, "rugi moneter 200 diungkap terpisah")
cek(sum(x for a, x in s.items() if a in ("1000", "1200", "1600", "1590")) == 687.5, "aset neto = 1.375 x 0,5")

#  berhenti hiperinflasi Feb: angka Feb jadi basis; indeks Mar tidak diperlukan; transaksi Mar kurs transaksi
ok("hiper_tetapkan", currency="ARS", mulai="2026-01", akhir="2026-02", dasar="Kondisi IAS 29.3 tidak lagi terpenuhi (uji)")
jurnal("2026-03-10", "5200", "1000", "40")
s2, _ = saldo("2026-03")
sama(s2, {**s, "1000": 330, "5200": 20}, "par. 38: basis tetap, beban baru tanpa saji ulang")

ok("anak_akuisisi", entity="HIP", persen="80", tanggal="2026-01-31", imbalan="1000")
#  akuisisi 80% akhir Jan: aset neto Jan 1.000 (x1,5 = 1.500), imbalan MYR 1.000 = ARS 2.000; NCI 200; goodwill 1.200 x1,5
ok("hiper_tetapkan", currency="ARS", mulai="2026-01", dasar="Inflasi kumulatif tiga tahun di atas 100 persen (uji)")
s3, h3 = saldo("2026-02")
a = h3["anak"][0]
#  aset neto Feb 1.375: NCI = (200x1,5 + 20% x (1.375-1.500)) x 0,5 = 137,5; goodwill 1.800 x 0,5 = 900; rugi NCI 20% x 62,5
cek((a["nci"], a["goodwill"], a["laba_nci"]) == (137.5, 900, -12.5), f"NCI dan goodwill disaji ulang {a}")
cek(h3["hiperinflasi"][0]["hasil_moneter_neto"] == -200 - 0, "rugi moneter pasca-akuisisi")
cek(ok("hiper_daftar")[0]["indeks_terakhir"] == "2026-02", "daftar status")
print("LULUS ias29")

