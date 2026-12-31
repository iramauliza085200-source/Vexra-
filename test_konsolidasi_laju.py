"""IAS 21 pada konsolidasi dan pembatas laju bersama."""

import os

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_enterprise as E
import vexra_v31_growth as g
import vexra_v31_nexus as nx

E.attach(g, nx)
assert [v.limited("x", n=3) for _ in range(5)] == [
    False,
    False,
    False,
    True,
    True,
] and not v.limited("y", n=3)
v.sql("INSERT INTO ent_entity(code,name,currency) VALUES(%s,%s,%s)", ("ID", "Cabang ID", "IDR"))
for d, r in (("2026-01-10", "2"), ("2026-01-31", "3")):
    v.sql("INSERT INTO ent_fx(currency,day,rate) VALUES(%s,%s,%s)", ("IDR", d, r))
erp.post(
    "2026-01-10", "jual", [("1000", 10000, 0), ("4000", 0, 10000)], "uji-ias21", "uji", entity="ID"
)
h = E.consolidate("2026-01")
s = {a: n for a, _, n in h["saldo"]}
assert (
    s["1000"] == 300.0
    and s["4000"] == -200.0
    and s["3900"] == -100.0
    and abs(sum(s.values())) < 0.005
), s
#  IAS 21.45: kurs bergerak sesudah pinjaman antar-entitas -> selisihnya tampil, neraca tetap seimbang
v.sql("INSERT INTO ent_entity(code,name,currency) VALUES(%s,%s,%s)", ("SG", "Cabang SG", "SGD"))
for d, r in (("2026-01-10", "4"), ("2026-01-31", "5")):
    v.sql("INSERT INTO ent_fx(currency,day,rate) VALUES(%s,%s,%s)", ("SGD", d, r))
E.intercompany("ID", "SG", 1200, "2026-01-10", "uji-gap", "uji")
h = E.consolidate("2026-01")
s = {a: n for a, _, n in h["saldo"]}
assert (
    h["selisih_antar_entitas"] != 0
    and s["3910"] == h["selisih_antar_entitas"]
    and abs(sum(s.values())) < 0.005
), h
print("LULUS konsolidasi+laju")

