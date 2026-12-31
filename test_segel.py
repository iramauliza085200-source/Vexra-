"""Tes segel dengan SQLite di memori (kunci Postgres diabaikan). Jalankan: python test_segel.py"""
import contextlib
import sqlite3
import sys
import types

c = sqlite3.connect(":memory:")


def sql(q, a=()):
    if "pg_advisory" in q:
        q = "SELECT 1"
    return c.execute(q.replace("%s", "?"), a)


sys.modules["vexra_v31_base"] = types.SimpleNamespace(sql=sql, tx=contextlib.nullcontext, TENANT="t")
import vexra_v31_segel as s

for q in (
    s.TABEL,
    "CREATE TABLE gl_entries(id INTEGER PRIMARY KEY, day, memo, src, by_user, cabang DEFAULT '')",
    "CREATE TABLE gl_lines(entry_id, account, debit, credit)",
    "CREATE TABLE gl_entity(entry_id, entity)",
    "CREATE TABLE pos(id, qty, unit_cost, status)",
    "CREATE TABLE klaim_pemasok(po_id, nilai, status, piutang)",
    "CREATE TABLE retur_beli(po_id, nilai, status, piutang)",
):
    sql(q)
for i in (1, 2):
    sql("INSERT INTO gl_entries(id,day,memo,src,by_user) VALUES(%s,'2026-12-24','m',%s,'u')", (i, f"s{i}"))
    sql("INSERT INTO gl_lines VALUES(%s,'1200',500,0)", (i,))
    sql("INSERT INTO gl_lines VALUES(%s,'2000',0,500)", (i,))
    sql("INSERT INTO pos VALUES(%s,5,100,'RECEIVED')", (i,))

cap = s.kunci_buku().splitlines()[-1]
assert s.periksa(cap)[0] == []
assert "cocok" in s.audit() and "tidak ada" in s.audit()
sql("UPDATE gl_lines SET debit=900 WHERE entry_id=1 AND account='1200'")
assert s.periksa()[0] and "#1" in s.audit()
assert s.kunci_buku().startswith("DITOLAK")
sql("UPDATE gl_lines SET debit=500 WHERE entry_id=1 AND account='1200'")
sql("DELETE FROM gl_segel WHERE n=2")
assert s.periksa()[0] == [] and s.periksa(cap)[0]  # ekor dipotong: hanya cap yang menangkap
print("SEGEL TES LULUS")

