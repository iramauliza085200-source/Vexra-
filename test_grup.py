"""Kepemilikan grup lewat pintu API: angka dihitung tangan menurut IFRS 3, IFRS 10 B98, IAS 21.41/48/48B."""

import os

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")

import vexra_app  # noqa: F401
import vexra_v31_enterprise as ent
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


def saldo(periode):
    h = ok("consolidate", period=periode)
    s = {a: n for a, _, n in h["saldo"]}
    assert abs(sum(s.values())) < 0.005, s
    return s, {x["entitas"]: x for x in h["anak"]}


def sama(s, harap, m):
    beda = {a: (s.get(a, 0), harap.get(a, 0)) for a in set(s) | set(harap) if abs(s.get(a, 0) - harap.get(a, 0)) > 0.005}
    cek(not beda, f"{m} {beda or ''}")


def jurnal(kode, hari, debit, kredit, jumlah):
    ok("ent_journal", entity=kode, day=hari, debit=debit, credit=kredit, amount=jumlah, memo="uji")


erp.post("2026-01-02", "modal induk", [("1000", 100000, 0), ("3000", 0, 100000)], "uji-modal", "uji")

#  ---- anak bermata uang dasar, 80%, NCI proporsional ----
ok("entity_add", code="ANK", name="Anak MY", currency="MYR")
cek(tolak("anak_akuisisi", entity="ANK", persen="80", tanggal="2026-01-31", imbalan="120"), "tanpa saldo awal ditolak")
jurnal("ANK", "2026-01-05", "1000", "3000", "100")
cek(tolak("anak_akuisisi", "uang", entity="ANK", persen="80", tanggal="2026-01-31", imbalan="120"), "hanya owner")
cek(tolak("anak_akuisisi", entity="ANK", persen="40", tanggal="2026-01-31", imbalan="120"), "40% tanpa pengendalian ditolak")
cek(tolak("anak_akuisisi", entity="ANK", persen="80", tanggal="2026-01-31", imbalan="50"), "diskon tanpa penilaian ulang ditolak")
ok("anak_akuisisi", entity="ANK", persen="80", tanggal="2026-01-31", imbalan="120")
cek(tolak("anak_akuisisi", entity="ANK", persen="80", tanggal="2026-01-31", imbalan="120"), "akuisisi ganda ditolak")
jurnal("ANK", "2026-02-10", "1000", "4000", "50")
jurnal("ANK", "2026-03-10", "5200", "1000", "10")
awal = {"1000": 1020, "1710": 40, "3000": -1000, "3300": -28, "3310": 8, "4000": -50, "5200": 10}
s, a = saldo("2026-03")
sama(s, awal, "goodwill 40, NCI 28, investasi dan ekuitas pra-akuisisi tereliminasi")
cek(a["ANK"]["laba_nci"] == 8 and a["ANK"]["goodwill"] == 40, "atribusi laba NCI")
sama(saldo("2025-12")[0], {}, "sebelum akuisisi anak tidak ikut")

#  hilang kendali: B98 = 200 + NCI 28 - aset neto 140 - goodwill 40 = 48
cek(tolak("anak_lepas", entity="ANK", tanggal="2026-01-31", hasil="200"), "tanggal lepas harus sesudah akuisisi")
ok("anak_lepas", entity="ANK", tanggal="2026-04-15", hasil="200")
s, a = saldo("2026-04")
lepas = {"1000": 1080, "3000": -1000, "3310": 8, "4000": -50, "5200": 10, "4950": -48}
sama(s, lepas, "sesudah lepas: aset, goodwill, NCI dihentikan; laba sebelum lepas tetap")
cek(a["ANK"]["untung_pelepasan"] == 48, "keuntungan sama dengan rumus B98")
sama(saldo("2026-03")[0], awal, "periode sebelum pelepasan tidak berubah")
ok("anak_batal", entity="ANK")
sama(saldo("2026-04")[0], awal, "batal pelepasan memulihkan")
ok("anak_lepas", entity="ANK", tanggal="2026-04-15", hasil="150", nilai_wajar_sisa="50")
s, a = saldo("2026-04")
cek(s["1720"] == 50 and a["ANK"]["untung_pelepasan"] == 48, "sisa kepentingan diukur nilai wajar (B98b-iii)")
ok("anak_batal", entity="ANK")
ok("anak_lepas", entity="ANK", tanggal="2026-04-15", hasil="200")

#  ---- anak valas, NCI nilai wajar: translasi porsi NCI dan daur ulang porsi induk ----
dasar3, dasar4 = saldo("2026-03")[0], saldo("2026-04")[0]  # anak belum berentitas USD
for hari, kurs in (("2026-01-05", "3.9"), ("2026-01-31", "4"), ("2026-02-10", "4.2"), ("2026-03-31", "4.5"), ("2026-04-15", "5")):
    ok("fx_set", currency="USD", day=hari, rate=kurs)
ok("entity_add", code="USA", name="Anak US", currency="USD")
jurnal("USA", "2026-01-05", "1000", "3000", "100")
ok("anak_akuisisi", entity="USA", persen="80", tanggal="2026-01-31", imbalan="480", metode="WAJAR", nci_wajar="30")
jurnal("USA", "2026-02-10", "1000", "4000", "40")


def selisih(s, d):
    return {k: round(s.get(k, 0) - d.get(k, 0), 2) for k in set(s) | set(d)}


s, a = saldo("2026-03")
#  awal dasar3 sudah termasuk ANK; kontribusi USA saja
sama(selisih(s, dasar3), {"1000": 150, "1710": 225, "3300": -171, "3310": 33.6, "4000": -168, "3900": -69.6},
     "goodwill kurs penutup, NCI memuat porsi translasi, OCI induk 69,60")
ok("anak_lepas", entity="USA", tanggal="2026-04-15", hasil="900")
s, a = saldo("2026-04")
#  B98 + IAS 21.48: 900 + 190 - 700 - 250 + 145,60 = 285,60
sama(selisih(s, dasar4), {"1000": 420, "3310": 33.6, "4000": -168, "4950": -285.6}, "porsi induk didaur ulang, porsi NCI tidak")
cek(a["USA"]["untung_pelepasan"] == 285.6, "keuntungan valas sama dengan rumus B98")

#  ---- persetujuan dua orang untuk nilai besar ----
ok("entity_add", code="BSR", name="Anak besar", currency="MYR")
jurnal("BSR", "2026-01-05", "1000", "3000", "100")
r = ok("anak_akuisisi", entity="BSR", persen="100", tanggal="2026-01-31", imbalan="200000")
cek("menunggu persetujuan" in r and "BSR" not in {x["entitas"] for x in ok("anak_daftar")}, "di atas batas menunggu orang kedua")
ident = ok("approvals")[0]["id"]
cek(tolak("approve", id=ident), "pembuat tidak boleh menyetujui sendiri")
ok("approve", "uang", id=ident)
cek("BSR" in {x["entitas"] for x in ok("anak_daftar")}, "disetujui lalu dijalankan")
cek(sum(erp.balances().values()) == 0 and ent.consolidate("2026-04"), "buku induk tetap seimbang")

#  ---- pembelian dengan diskon (IFRS 3.34), lalu dilepas ----
d3, d4 = saldo("2026-03")[0], saldo("2026-04")[0]
ok("entity_add", code="MRH", name="Anak murah", currency="MYR")
jurnal("MRH", "2026-01-05", "1000", "3000", "100")
ok("anak_akuisisi", entity="MRH", persen="80", tanggal="2026-01-31", imbalan="50", sudah_dinilai_ulang="ya")
sama(selisih(saldo("2026-03")[0], d3), {"1000": 50, "3300": -20, "4950": -30}, "diskon 30 diakui, tanpa goodwill")
ok("anak_lepas", entity="MRH", tanggal="2026-04-15", hasil="90")
s, a = saldo("2026-04")
sama(selisih(s, d4), {"1000": 40, "4950": -40}, "kumulatif = hasil - biaya")
cek(a["MRH"]["untung_pelepasan"] == 10, "B98: 90 + NCI 20 - aset neto 100 = 10")

#  ---- data yang akan menghasilkan angka salah ditolak ----
ok("entity_add", code="TLK", name="Anak tolak", currency="MYR")
jurnal("TLK", "2026-01-05", "1000", "3000", "100")
ok("anak_akuisisi", entity="TLK", persen="60", tanggal="2026-01-31", imbalan="70")
jurnal("TLK", "2026-02-10", "1000", "3000", "5")
cek(tolak("consolidate", period="2026-03"), "setoran modal sesudah akuisisi pada anak 60% ditolak, tidak ditebak")
jurnal("TLK", "2026-02-10", "3000", "1000", "5")
ok("consolidate", period="2026-03")
jurnal("TLK", "2026-01-20", "1000", "3000", "1")
cek(tolak("consolidate", period="2026-03"), "buku sebelum akuisisi berubah: ditolak")
ok("anak_batal", entity="TLK")
ok("consolidate", period="2026-03")
print("LULUS grup")

