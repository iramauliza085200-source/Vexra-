"""Koneksi database diputus paksa. Butuh DATABASE_URL (staging)."""

import time
import db

c, admin = db.connect(":memory:"), db.connect(":memory:")
c.execute("CREATE TABLE t(x int)")


def putus() -> None:
    admin.execute(
        "SELECT pg_terminate_backend(%s::int)",
        (c.execute("SELECT pg_backend_pid()").fetchone()[0],),
    )
    time.sleep(0.5)


putus()
assert c.execute("SELECT 1").fetchone()[0] == 1  # baca: pulih langsung
putus()
with c.tx():
    c.execute("INSERT INTO t VALUES(1)")  # transaksi baru: pulih langsung
putus()
try:
    c.execute("INSERT INTO t VALUES(2)")
    raise SystemExit("tulis tidak boleh diulang diam-diam")
except db.Error:
    pass
try:
    with c.tx():
        c.execute("INSERT INTO t VALUES(3)")
        admin.execute("SELECT pg_terminate_backend(%s::int)", (c.c.info.backend_pid,))
        time.sleep(0.5)
        c.execute("INSERT INTO t VALUES(4)")
except db.Error:
    pass
#  putus di tengah transaksi: tidak ada setengah data
assert [r[0] for r in c.execute("SELECT x FROM t ORDER BY x")] == [1]
c.execute(f'DROP SCHEMA "{c.schema}" CASCADE')
admin.execute(f'DROP SCHEMA "{admin.schema}" CASCADE')
print("TES PULIH OK")

