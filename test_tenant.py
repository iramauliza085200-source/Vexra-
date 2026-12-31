"""Regresi: tenant admin ditentukan kunci; semua lapisan memakai satu tenant; tunggu kunci database dibatasi."""

import os
import time
import asyncio

os.environ.update(VEXRA_DEV="1", WA_PHONE_NUMBER_ID="60111", DB_LOCK_TIMEOUT_MS="1000")
for k in ("VEXRA_TENANT", "BANK_TENANT", "TENANT"):
    os.environ.pop(k, None)
import psycopg
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_nego
from fastapi import HTTPException


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


def kode(*a):
    try:
        return v.admin_tenant(*a)
    except HTTPException as e:
        return e.status_code


v.DEV, v.ADMIN_KEY, v.ADMIN_TENANT_KEYS = (
    False,
    "u" * 32,
    [("cabang", "c" * 32), ("lemah", "pendek")],
)
cek(
    v.TENANT == erp.TENANT == "60111",
    "webhook, ERP, panel memakai tenant yang sama",
)
cek(
    kode("u" * 32) == "60111" and kode("c" * 32) == "cabang", "tiap kunci membuka tenantnya sendiri"
)
cek(kode("u" * 32, "cabang") == 403 and kode("c" * 32, "60111") == 403, "lintas tenant ditolak 403")
cek(
    kode("pendek") == 401 and kode("salah" * 8) == 401 and kode(None) == 401,
    "kunci pendek, salah, kosong ditolak 401",
)
for f in (v.a_stock, v.a_leads):
    try:
        asyncio.run(f("cabang", "u" * 32))
        cek(False, f.__name__)
    except HTTPException as e:
        cek(e.status_code == 403, f"rute {f.__name__} menolak tenant lain")
v.DEV = True
v.sql("CREATE TABLE IF NOT EXISTS uji_kunci(x int)")
with psycopg.connect(os.environ["DATABASE_URL"]) as lain:
    lain.execute(f'LOCK TABLE "{v._db.schema}".uji_kunci IN ACCESS EXCLUSIVE MODE')
    t = time.time()
    try:
        v.sql("SELECT * FROM uji_kunci")
        hasil = "lolos"
    except v.pg.Error as e:
        hasil = str(e)
    lama = time.time() - t
    lain.rollback()
cek(
    "lock timeout" in hasil and lama < 3,
    f"menunggu kunci dibatasi ({lama:.1f} dtk), bukan selamanya",
)
cek(v.sql("SELECT 1").fetchone()[0] == 1, "koneksi tetap sehat sesudahnya")
print("LULUS tenant")

