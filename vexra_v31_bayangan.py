"""VEXRA v31 bayangan: setiap saran dicatat, hasil nyata dilaporkan kemudian, akurasi diukur (batas bawah Wilson). Otonom hanya terbuka bila SEMUA gerbang lolos:
VEXRA_OTONOM=1, tanpa berkas KILL, eksekutor terdaftar oleh operator, >=VEXRA_MIN_N hasil nyata (50), batas bawah akurasi >=VEXRA_MIN_AKURASI (0.9),
10 hasil terakhir >=0.7 (pemutus sirkuit), dan di bawah VEXRA_MAKS_PER_JAM (20). Tanpa eksekutor terdaftar, sistem TIDAK PERNAH bertindak.
Rute (x-api-key = ADMIN_API_KEY): POST /v30/bayangan/hasil/{id} {"benar": true}, GET /v30/bayangan/status. Disimpan di PostgreSQL: satu catatan untuk semua worker. Tes: --selftest"""

import os
import json
import time
import sys
import hmac
import threading
import tempfile
import db
from math import sqrt

EKS, _L, _DB = {}, threading.RLock(), []


def basis():
    with _L:
        if not _DB:
            c = db.connect(":memory:" if "--selftest" in sys.argv else "vexra_v31_jejak.db")
            c.execute(
                "CREATE TABLE IF NOT EXISTS saran(id BIGSERIAL PRIMARY KEY, t DOUBLE PRECISION, nama TEXT, saran TEXT, mode TEXT, benar BIGINT, konteks TEXT)"
            )
            c.execute("CREATE INDEX IF NOT EXISTS saran_nama ON saran(nama, id)")
            _DB.append(c)
        return _DB[0]


def q(sql, args=()):
    with _L:
        return basis().execute(sql, args)


def BATAS():
    return {
        "min_n": int(os.getenv("VEXRA_MIN_N", 50)),
        "min_acc": float(os.getenv("VEXRA_MIN_AKURASI", 0.9)),
        "per_jam": int(os.getenv("VEXRA_MAKS_PER_JAM", 20)),
    }


def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0
    p = k / n
    return (p + z * z / (2 * n) - z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def catat(nama, saran, mode="bayangan", konteks=None):
    def js(x):
        return json.dumps(x, ensure_ascii=False, default=str)

    return q(
        "INSERT INTO saran(t,nama,saran,mode,konteks) VALUES(%s,%s,%s,%s,%s) RETURNING id",
        (time.time(), nama, js(saran), mode, js(konteks)),
    ).fetchone()[0]


def hasil(id_, benar):
    return q("UPDATE saran SET benar=%s WHERE id=%s", (int(bool(benar)), id_)).rowcount == 1


def akurasi(nama, n=200):
    h = [
        r[0]
        for r in q(
            "SELECT benar FROM saran WHERE nama=%s AND benar IS NOT NULL ORDER BY id DESC LIMIT %s",
            (nama, n),
        ).fetchall()
    ][::-1]
    k = sum(h)
    return {
        "n": len(h),
        "benar": k,
        "tingkat": k / len(h) if h else None,
        "batas_bawah": round(wilson(k, len(h)), 3),
        "sepuluh_terakhir": sum(h[-10:]) / len(h[-10:]) if h else None,
    }


def boleh_otonom(nama):
    b, a = BATAS(), akurasi(nama)
    if os.getenv("VEXRA_OTONOM") != "1":
        return False, "VEXRA_OTONOM belum 1"
    if os.path.exists(os.getenv("VEXRA_KILL_FILE", "KILL")):
        return False, "kill-switch aktif"
    if nama not in EKS:
        return False, "tak ada eksekutor terdaftar"
    if a["n"] < b["min_n"]:
        return False, f"hasil nyata {a['n']} < {b['min_n']}"
    if a["batas_bawah"] < b["min_acc"]:
        return False, f"batas bawah akurasi {a['batas_bawah']} < {b['min_acc']}"
    if a["sepuluh_terakhir"] < 0.7:
        return False, "pemutus sirkuit: 10 hasil terakhir di bawah 0.7"
    if (
        q(
            "SELECT count(*) FROM saran WHERE nama=%s AND mode='otonom' AND t>%s",
            (nama, time.time() - 3600),
        ).fetchone()[0]
        >= b["per_jam"]
    ):
        return False, "batas aksi per jam tercapai"
    return True, "lolos semua gerbang"


def daftar_eksekutor(nama, fn) -> None:
    EKS[nama] = fn


def jalankan(nama, saran, konteks=None):
    with _L, basis().tx():  # periksa batas + catat jatah: atomik lintas worker
        ok, alasan = boleh_otonom(nama)
        i = catat(nama, saran, "otonom" if ok else "bayangan", konteks)
    if not ok:
        return {"mode": "bayangan", "id": i, "gerbang": alasan}
    try:
        return {"mode": "otonom", "id": i, "eksekusi": EKS[nama](saran, konteks), "gerbang": alasan}
    except Exception as e:
        return {
            "mode": "otonom",
            "id": i,
            "eksekusi": "GAGAL " + type(e).__name__,
            "gerbang": alasan,
        }


def status():
    return {
        n: {**akurasi(n), "gerbang": boleh_otonom(n)[1]}
        for (n,) in q("SELECT DISTINCT nama FROM saran ORDER BY nama").fetchall()
    }


def pasang(app=None) -> None:
    if app is None:
        return
    from fastapi import Request, HTTPException

    def cek(rq) -> None:
        k = os.getenv("ADMIN_API_KEY", "")
        if not k or not hmac.compare_digest(rq.headers.get("x-api-key", "").encode(), k.encode()):
            raise HTTPException(401)

    @app.post("/v30/bayangan/hasil/{id_}")
    async def lapor(id_: int, request: Request):
        cek(request)
        b = await request.json()
        if not isinstance(b, dict) or "benar" not in b or not hasil(id_, b["benar"]):
            raise HTTPException(400)
        return {"ok": True}

    @app.get("/v30/bayangan/status")
    def stat(request: Request):
        cek(request)
        return status()


def selftest():
    n = 0

    def T(ok, nama) -> None:
        nonlocal n
        assert ok, "GAGAL: " + nama
        n += 1

    d = tempfile.mkdtemp()
    S = {k: os.environ.get(k) for k in ("VEXRA_OTONOM", "VEXRA_KILL_FILE", "VEXRA_MAKS_PER_JAM")}
    q("DELETE FROM saran")
    EKS.clear()
    try:
        os.environ["VEXRA_KILL_FILE"] = os.path.join(d, "KILL")
        os.environ.pop("VEXRA_OTONOM", None)
        daftar_eksekutor("harga", lambda s, c: "terapkan %s" % s)
        for _ in range(60):
            hasil(jalankan("harga", 100)["id"], True)
        T(jalankan("harga", 100)["mode"] == "bayangan", "tanpa VEXRA_OTONOM tetap bayangan")
        os.environ["VEXRA_OTONOM"] = "1"
        r = jalankan("harga", 101)
        T(
            r["mode"] == "otonom" and r["eksekusi"] == "terapkan 101",
            "semua gerbang lolos -> otonom",
        )
        open(os.environ["VEXRA_KILL_FILE"], "w").close()
        T(jalankan("harga", 1)["mode"] == "bayangan", "kill-switch menutup")
        os.remove(os.environ["VEXRA_KILL_FILE"])
        T(
            jalankan("tanpa_eksekutor", 1)["mode"] == "bayangan",
            "tanpa eksekutor tak pernah bertindak",
        )
        for _ in range(10):
            hasil(catat("harga", 1), False)
        T(jalankan("harga", 1)["mode"] == "bayangan", "pemutus sirkuit setelah 10 salah")
        daftar_eksekutor("kredit", lambda s, c: 1)
        for _ in range(60):
            hasil(catat("kredit", 1), True)
        os.environ["VEXRA_MAKS_PER_JAM"] = "2"
        m = [jalankan("kredit", 1)["mode"] for _ in range(3)]
        T(m == ["otonom", "otonom", "bayangan"], "batas per jam")
        T(wilson(50, 50) >= 0.9 and wilson(10, 20) < 0.5, "wilson")
        i = catat("x", 5)
        hasil(i, True)
        T(
            akurasi("x")["benar"] == 1 and not hasil(10**12, True),
            "hasil tersimpan; id asing ditolak",
        )
    finally:
        for k, v in S.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        q("DELETE FROM saran")
        EKS.clear()
    return n


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        print("OK", selftest(), "tes lulus")

