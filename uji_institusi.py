#!/usr/bin/env python3
#  uji_institusi.py - satu perintah, satu rapor. Pakai database UJI (nama wajib mengandung "uji").
#    createdb vexra_uji
#    DATABASE_URL_UJI=postgresql://user:sandi@localhost:5432/vexra_uji python uji_institusi.py
#    Peran aplikasi bukan superuser: isi juga URL_ADMIN_UJI (superuser, database sama) untuk uji backup/pulih.
#    Opsional (server yang sedang jalan, TANPA VEXRA_DEV): URL_APP=http://127.0.0.1:8000
import glob
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from vexra_v31_url import buka as buka_url
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit, urlunsplit

HASIL = []


def catat(nama, ok, info="") -> None:
    HASIL.append((nama, ok))
    print({True: "LULUS", False: "GAGAL", None: "LEWAT"}[ok], nama, info[-600:], flush=True)


def jalan(nama, cmd, env, batas=900):
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=batas)
        catat(nama, r.returncode == 0, "" if r.returncode == 0 else r.stdout + r.stderr)
        return r
    except (OSError, subprocess.TimeoutExpired) as e:
        catat(nama, False, str(e))


def tes_proyek(env) -> None:  # urutan sama dengan ci_vexra.yml
    py = sys.executable
    jalan("perakitan", [py, "vexra_app.py", "--cek"], env)
    for f in sorted(glob.glob("test_*.py")):
        jalan(f, [py, f], env)
    for m in "base aura core erp extras growth hantu kanal nexus plus titan enterprise".split():
        jalan("selftest " + m, [py, f"vexra_v31_{m}.py", "--selftest"], env)
    jalan("selftest global", [py, "vexra_global.py", "--selftest"], env)
    jalan("tes pemburu", [py, "pemburu.py", "--tes"], env)
    jalan("tes jembatan pemburu", [py, "vexra_pemburu.py", "--tes"], env)


def tes_balapan(env) -> None:  # 8 proses membukukan ref yang sama: tepat satu boleh berhasil
    kode = (
        "import sys,time,vexra_v31_base as v\n"
        "i=sys.argv[1]; time.sleep(max(0,float(sys.argv[2])-time.time()))\n"
        "try:\n with v.tx(): print('MASUK' if v.jurnal_post('2026-01-05','uji',[('1000',1,0),('3000',0,1)],sys.argv[3]) else 'DITOLAK')\n"
        "except v.pg.IntegrityError: print('DITOLAK')\n"
    )
    ref, mulai = f"balapan:{time.time_ns()}", str(time.time() + 20)
    p = [
        subprocess.Popen(
            [sys.executable, "-c", kode, str(i), mulai, ref],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for i in range(8)
    ]
    out = [x.communicate(timeout=300) for x in p]
    teks = [o.split()[-1] if o.split() else "ERROR" for o, _ in out]
    catat(
        "balapan ledger",
        teks.count("MASUK") == 1 and teks.count("DITOLAK") == 7,
        f"{teks} {out[0][1]}",
    )


def tes_pulih(url, env) -> None:
    b = urlsplit(url)
    pulih = b.path.lstrip("/") + "_pulih"
    url2 = urlunsplit(b._replace(path="/" + pulih))
    admin = urlunsplit(b._replace(path="/postgres"))
    psql = lambda u, q: subprocess.run(
        ["psql", u, "-XAtc", q, "-v", "ON_ERROR_STOP=1"], capture_output=True, text=True, check=True
    ).stdout.strip()
    try:
        psql(admin, f'DROP DATABASE IF EXISTS "{pulih}"')
        psql(admin, f'CREATE DATABASE "{pulih}"')
        subprocess.run(["pg_dump", "-Fc", "-f", "uji.dump", url], check=True, capture_output=True)
        subprocess.run(
            ["pg_restore", "--exit-on-error", "--no-owner", "-d", url2, "uji.dump"],
            check=True,
            capture_output=True,
        )
        tabel = psql(
            url,
            "SELECT format('%I.%I',schemaname,tablename) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema') ORDER BY 1",
        ).splitlines()
        beda = [
            t
            for t in tabel
            #  t keluaran format('%I.%I') PostgreSQL: sudah dikutip oleh server
            if psql(url, f"SELECT COUNT(*) FROM {t}") != psql(url2, f"SELECT COUNT(*) FROM {t}")  # nosec B608
        ]
        catat("backup lalu pulih", bool(tabel) and not beda, f"{len(tabel)} tabel, beda: {beda}")
        buku = [t for t in tabel if t.endswith(".gl_lines")]
        n = sum(
            int(
                psql(
                    url2,
                    f"SELECT COUNT(*) FROM (SELECT entry_id FROM {t} GROUP BY 1 HAVING SUM(debit)<>SUM(credit)) x",  # nosec B608
                )
            )
            for t in buku
        )
        catat(
            "ledger seimbang setelah pulih",
            bool(buku) and n == 0,
            f"{len(buku)} buku diperiksa, {n} ref pincang",
        )
    except (OSError, subprocess.CalledProcessError) as e:
        catat("backup lalu pulih", False, str(getattr(e, "stderr", "") or e))


def minta(url, data=None, header=None):
    try:
        with buka_url(
            urllib.request.Request(url, data=data, headers=header or {}), 15, izinkan_lokal=True
        ) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except OSError:
        return 0


def tes_server(app) -> None:
    for nama, args, boleh in (
        ("admin tanpa kunci ditolak", (app + "/admin/stock",), (401, 403)),
        (
            "admin kunci salah ditolak",
            (app + "/admin/report", None, {"x-admin-key": "salah"}),
            (401, 403),
        ),
        ("webhook tanpa tanda tangan ditolak", (app + "/webhook/whatsapp", b"{}"), (401,)),
        (
            "mutasi bank palsu ditolak",
            (
                app + "/bank/in",
                b"{}",
                {"x-vexra-ts": str(int(time.time())), "x-vexra-sig": "palsu"},
            ),
            (401, 404),
        ),
    ):
        k = minta(*args)
        catat(nama, k in boleh, f"HTTP {k}")

    def satu(_):
        t = time.perf_counter()
        return minta(app + "/health"), time.perf_counter() - t

    with ThreadPoolExecutor(50) as ex:
        r = list(ex.map(satu, range(1000)))
    rusak, dibatasi = sum(k not in (200, 429) for k, _ in r), sum(k == 429 for k, _ in r)
    p95 = sorted(d for _, d in r)[949]
    catat(
        "tahan banjir /health 1000 permintaan, 50 serentak",
        rusak == 0 and dibatasi > 0 and p95 < 1.0,
        f"rusak={rusak} dibatasi(429)={dibatasi} p95={p95 * 1000:.0f} ms (ketahanan, BUKAN ukuran kapasitas)",
    )


def main() -> None:
    url, app = os.getenv("DATABASE_URL_UJI", ""), os.getenv("URL_APP", "").rstrip("/")
    if "uji" not in urlsplit(url).path:
        sys.exit(
            'Set DATABASE_URL_UJI ke database yang namanya mengandung "uji". Database produksi ditolak.'
        )
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, DATABASE_URL=url, VEXRA_DEV="1")
    tes_proyek(env)
    tes_balapan(env)
    tes_pulih(os.getenv("URL_ADMIN_UJI") or url, env)
    if app:
        tes_server(app)
    else:
        catat("keamanan dan beban server", None, "URL_APP kosong")
    g = sum(ok is False for _, ok in HASIL)
    l = sum(ok is None for _, ok in HASIL)
    print(f"\nRAPOR: {sum(ok is True for _, ok in HASIL)} lulus, {g} gagal, {l} dilewati")
    sys.exit(1 if g else 0)


if __name__ == "__main__":
    main()

