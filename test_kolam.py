"""Kolam koneksi: kueri lambat tidak menahan yang lain, transaksi terpisah, kunci sesi stabil. Butuh DATABASE_URL."""

import threading
import time
import db

c = db.connect(":memory:")
c.execute("CREATE TABLE t(x int)")
lambat = threading.Thread(target=lambda: c.execute("SELECT pg_sleep(1)"))
lambat.start()
time.sleep(0.1)
t0 = time.time()
c.execute("SELECT 1")
tunggu = time.time() - t0
lambat.join()
assert tunggu < 0.5, tunggu
dilihat = []
with c.tx():
    c.execute("INSERT INTO t VALUES(1)")
    b = threading.Thread(
        target=lambda: dilihat.append(c.execute("SELECT count(*) FROM t").fetchone()[0])
    )
    b.start()
    b.join()
assert dilihat == [0] and c.execute("SELECT count(*) FROM t").fetchone()[0] == 1, dilihat
pid = {c.sesi("SELECT pg_backend_pid()").fetchone()[0] for _ in range(5)}
assert len(pid) == 1
c.execute(f'DROP SCHEMA "{c.schema}" CASCADE')
print(f"LULUS kolam: kueri lain menunggu {tunggu * 1000:.0f} ms saat ada kueri 1 detik")

