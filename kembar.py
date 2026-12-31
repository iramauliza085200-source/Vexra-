"""MESIN KEMBAR: jalankan kode LAMA dan BARU di database uji yang sama-sama kosong, lalu bandingkan.
Taruh lama.txt, baru.txt, kembar.py dalam satu folder:
  python kembar.py postgresql://postgres:SANDI@localhost:5432/postgres
Hanya database 'vexra_kembar_tes' yang dibuat dan dihapus. Hasil: laporan.txt"""

import os
import re
import sys
import shutil
import pathlib
import subprocess
from urllib.parse import urlsplit, urlunsplit

AKAR = pathlib.Path(__file__).resolve().parent
DB = "vexra_kembar_tes"
if len(sys.argv) != 2:
    sys.exit(__doc__)
ADMIN = sys.argv[1]
u = urlsplit(ADMIN)
UJI = urlunsplit(u._replace(path="/" + DB))
LAPOR, ringkas = [], []


def tulis(t) -> None:
    t = t.replace(u.password, "***") if u.password else t
    print(t, flush=True)
    LAPOR.append(t)
    (AKAR / "laporan.txt").write_text("\n".join(LAPOR), encoding="utf-8")


def pecah(nama):
    teks = (AKAR / f"{nama}.txt").read_text(encoding="utf-8-sig")
    teks = "\n".join(b.rstrip() for b in teks.splitlines()) + "\n"
    p = re.split(r"^===== FILE: (.+?) =====\n", teks, flags=re.M)
    if len(p) < 3:
        sys.exit(f"{nama}.txt kosong atau salah tempel")
    d = AKAR / nama
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    for n, isi in zip(p[1::2], p[2::2]):
        (d / n).write_text(isi, encoding="utf-8")
    tulis(f"{nama}: {len(p) // 2} berkas")
    return d


def db_baru() -> None:
    import psycopg

    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {DB} ENCODING 'UTF8' TEMPLATE template0")


def jalan(label, folder, *arg, db=True, batas=300):
    env = dict(os.environ, DATABASE_URL=UJI, VEXRA_DEV="1", PYTHONUTF8="1")
    for k in ("WA_ACCESS_TOKEN", "NVIDIA_API_KEY"):
        env.pop(k, None)
    try:
        if db:
            db_baru()
        r = subprocess.run(
            [sys.executable, *arg],
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=batas,
        )
        ok, keluar = r.returncode == 0, (r.stdout + r.stderr).strip()
    except Exception as e:
        ok, keluar = False, f"{type(e).__name__}: {e}"
    ringkas.append((label, ok))
    tulis(f"[{'LULUS' if ok else 'GAGAL'}] {label}")
    if not ok:
        tulis(keluar[-2500:])
    return ok


lama, baru = pecah("lama"), pecah("baru")
jalan("pasang pustaka", baru, "-m", "pip", "install", "-r", "requirements.txt", db=False, batas=900)
if jalan("rekam jawaban kode lama", lama, "rekam_emas.py", "--rekam"):
    jalan("kode lama stabil (diulang)", lama, "rekam_emas.py")
    shutil.copy(lama / "emas.json", baru / "emas.json")
    jalan("kode baru = kode lama", baru, "rekam_emas.py")
jalan("rakit server kode baru", baru, "vexra_app.py", "--cek")
for f in sorted(baru.glob("test_*.py")):
    jalan(f.name, baru, f.name)
gagal = [n for n, ok in ringkas if not ok]
tulis(
    f"\nSELESAI: {len(ringkas) - len(gagal)} lulus, {len(gagal)} gagal: {', '.join(gagal) or '-'}"
)

