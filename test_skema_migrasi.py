"""Migrasi berversi: sekali pakai, riwayat, rollback aman, dan database lama."""

import os
import subprocess
import sys
import threading

import db as pg
import vexra_app  # noqa: F401  merakit seluruh aplikasi, semua migrasi diterapkan
import vexra_v31_base as v
import vexra_v31_migrasi as M


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


def kolom(tabel):
    return {r[0] for r in v.sql("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() "
                                "AND table_name=%s", (tabel,)).fetchall()}


def ditolak(fn, m):
    try:
        fn()
    except (ValueError, RuntimeError, pg.Error):
        print("PASS", m)
        return
    raise AssertionError(m)


def terpasang():
    return [r[0] for r in v.sql("SELECT id FROM skema_migrasi ORDER BY urut").fetchall()]


cek(sorted(terpasang()) == sorted(M.DAFTAR), "semua migrasi tercatat saat aplikasi dirakit")
cek(not M.naik(v._db, "007_sekali_jawaban"), "migrasi tidak diulang")

asli = M.DAFTAR["007_sekali_jawaban"]
M.DAFTAR["007_sekali_jawaban"] = [M.K("web_sekali", "jawab", "BIGINT")]
ditolak(lambda: M.naik(v._db, "007_sekali_jawaban"), "migrasi yang diubah sesudah diterapkan ditolak")
M.DAFTAR["007_sekali_jawaban"] = asli

semua = terpasang()
batal = M.turun(v._db, semua[0])
cek(batal == semua[::-1] and terpasang() == [], "turun penuh di database kosong, urutan terbalik")
cek("jawab" not in kolom("web_sekali") and "urut" in kolom("skema_migrasi"), "kolom hasil migrasi hilang")

#  database lama: kolom sudah ada sebagian, riwayat belum ada
v.sql("ALTER TABLE web_sekali ADD COLUMN jawab TEXT")
hasil = []
urut = list(M.DAFTAR)


def worker():
    db = pg.connect(v.DB_PATH, check_same_thread=False, isolation_level=None)
    try:
        hasil.extend(x for x in urut if M.naik(db, x))
    finally:
        db.close()


utas = [threading.Thread(target=worker) for _ in range(4)]
for t in utas:
    t.start()
for t in utas:
    t.join()
cek(sorted(hasil) == urut and len(terpasang()) == len(urut), "4 worker serentak: tiap migrasi tepat sekali")
cek("jawab" in kolom("web_sekali"), "database lama diadopsi tanpa galat")

v.sql("INSERT INTO web_sekali(tenant_id,pemakai,kunci,sidik,jawab) VALUES('a','b','c','d','isi')")
ditolak(lambda: M.turun(v._db, "007_sekali_jawaban"), "turun ditolak bila kolom berisi data")
cek("jawab" in kolom("web_sekali") and len(terpasang()) == len(urut), "penolakan tidak menyisakan perubahan separuh")
ditolak(lambda: M.turun(v._db, "tidak_ada"), "ID asing ditolak")


def cli(*a):
    return subprocess.run([sys.executable, "-B", M.__file__, *a], capture_output=True, text=True, env=os.environ, timeout=60, check=False)


r = cli("status")
cek(r.returncode == 0 and r.stdout.count("diterapkan") == len(urut), "perintah status")
cek(cli("turun", "007_sekali_jawaban").returncode == 1, "perintah turun menolak tanpa --hapus-data")
r = cli("turun", "007_sekali_jawaban", "--hapus-data")
cek(r.returncode == 0 and "jawab" not in kolom("web_sekali"), "turun dengan --hapus-data")
cek(all(M.naik(v._db, x) for x in urut if x not in terpasang()) and sorted(terpasang()) == urut, "naik lagi sesudah turun")

