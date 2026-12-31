"""Demo sandbox: pagar nama database, alur order-ke-jurnal, idempoten, kunci baca. Butuh DATABASE_URL (hak CREATEDB)."""
import os
import subprocess
import sys
from urllib.parse import urlsplit, urlunsplit

import psycopg


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


asal = urlsplit(os.environ["DATABASE_URL"])
NAMA = "vexra_demo_uji"
with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
    db.execute(f"DROP DATABASE IF EXISTS {NAMA}")
    db.execute(f"CREATE DATABASE {NAMA}")


def jalan(url):
    return subprocess.run([sys.executable, "demo_sandbox.py", "--isi-saja"], env=dict(os.environ, DATABASE_URL=url),
                          capture_output=True, text=True, timeout=120, check=False)


cek(jalan(urlunsplit(asal._replace(path="/produksi"))).returncode != 0, "database bukan demo ditolak")
url = urlunsplit(asal._replace(path="/" + NAMA))
for putaran in (1, 2):
    r = jalan(url)
    cek(r.returncode == 0 and "vxk_" in r.stdout, f"isi demo putaran {putaran}")
with psycopg.connect(url) as db:
    skema = db.execute("SELECT table_schema FROM information_schema.tables WHERE table_name='kanal_order'").fetchall()
    cek(len(skema) == 1, "dua kali jalan memakai satu schema")
    db.execute(f'SET search_path TO "{skema[0][0]}"')
    status = [x[0] for x in db.execute("SELECT status FROM kanal_order ORDER BY no_luar")]
    cek(status == ["DIKIRIM", "DIPESAN", "DIPESAN"], "tiga order, tidak berganda")
    d, k = db.execute("SELECT SUM(debit), SUM(credit) FROM gl_lines").fetchone()
    cek(d == k and d > 0, "buku besar seimbang")
    cek(db.execute("SELECT COUNT(*) FROM erp_api_key WHERE tulis<>0").fetchone()[0] == 0, "tidak ada kunci tulis")
import pathlib
import re

import demo_sandbox

jalur = re.search(r"path /mcp (.*)", pathlib.Path("Caddyfile.demo").read_text())[1].split()
cek(sorted(jalur) == sorted("/api/" + a for a in demo_sandbox.AKSI_DEMO), "Caddy hanya membuka aksi demo")
print("\nSEMUA TES DEMO LULUS")

