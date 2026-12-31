"""VEXRA v31 eksekutor aman: bahkan saat gerbang otonom terbuka, eksekutor di sini HANYA menaruh draf ke kotak keluar (status "menunggu").
Tidak ada yang terkirim sampai manusia menyetujui DAN operator memasang pengirim lewat pasang_pengirim(fn). Tanpa pengirim, "setuju" hanya mengubah status.
Rute (x-api-key = ADMIN_API_KEY): GET /v30/outbox, POST /v30/outbox/{id}/setuju, POST /v30/outbox/{id}/tolak. Disimpan di PostgreSQL (bersama semua worker). Tes: --selftest"""

import os
import json
import time
import sys
import hmac
import vexra_v31_bayangan as BY

PENGIRIM, _SIAP = [], []


def q(sql, args=()):
    if not _SIAP:
        BY.q(
            "CREATE TABLE IF NOT EXISTS outbox_v30(id BIGSERIAL PRIMARY KEY, t DOUBLE PRECISION, jenis TEXT, isi TEXT, status TEXT, konteks TEXT, oleh TEXT, selesai DOUBLE PRECISION, terkirim BIGINT, galat TEXT)"
        )
        _SIAP.append(1)
    return BY.q(sql, args)


def _baris(r):
    d = dict(zip(r.keys(), r))
    d["konteks"] = json.loads(d["konteks"])
    for k in ("oleh", "selesai", "galat"):
        if d[k] is None:
            del d[k]
    if d["terkirim"] is None:
        del d["terkirim"]
    else:
        d["terkirim"] = bool(d["terkirim"])
    return d


def daftar_draf(n=100):
    return [
        _baris(r) for r in q("SELECT * FROM outbox_v30 ORDER BY id DESC LIMIT %s", (n,)).fetchall()
    ][::-1]


def taruh(jenis, isi, konteks=None):
    return q(
        "INSERT INTO outbox_v30(t,jenis,isi,status,konteks) VALUES(%s,%s,%s,'menunggu',%s) RETURNING id",
        (time.time(), jenis, isi, json.dumps(konteks or {}, ensure_ascii=False, default=str)),
    ).fetchone()[0]


def pasang_pengirim(fn) -> None:
    PENGIRIM[:] = [fn]


def _putus(id_, status, oleh):
    r = q(
        "UPDATE outbox_v30 SET status=%s,oleh=%s,selesai=%s WHERE id=%s AND status='menunggu' RETURNING *",
        (status, oleh, time.time(), id_),
    ).fetchone()
    if not r:
        return None  # sudah diputus (mungkin oleh worker lain)
    r = _baris(r)
    if status == "disetujui" and PENGIRIM:
        try:
            r["terkirim"] = bool(PENGIRIM[0](r))
        except Exception as e:
            r["terkirim"] = False
            r["galat"] = type(e).__name__
        q(
            "UPDATE outbox_v30 SET terkirim=%s,galat=%s WHERE id=%s",
            (int(r["terkirim"]), r.get("galat"), id_),
        )
    return r


def setuju(id_, oleh="manusia"):
    return _putus(id_, "disetujui", oleh)


def tolak(id_, oleh="manusia"):
    return _putus(id_, "ditolak", oleh)


def draf_pengingat(saran, konteks):
    if saran != "kirim pengingat":
        return {"outbox": None, "catatan": "tidak perlu pengingat"}
    nama = (konteks or {}).get("nama", "Pelanggan")
    return {
        "outbox": taruh(
            "pesan_pengingat",
            f"Halo {nama}, kami ingin memastikan kebutuhan Anda tetap terpenuhi. Mau kami siapkan penawaran terbaru?",
            konteks,
        )
    }


def draf_harga(saran, konteks):
    return {
        "outbox": taruh(
            "usulan_harga",
            f"Usulan harga {saran} (perlu persetujuan pemilik, bukan otomatis diterapkan)",
            konteks,
        )
    }


def draf_kredit(saran, konteks):
    return {"outbox": taruh("usulan_kredit", f"Tenggat kredit usulan: {saran}", konteks)}


def tiket_tinjau(saran, konteks):
    return (
        {
            "outbox": taruh(
                "tiket_tinjau",
                "Gugus akun mencurigakan, tinjau manual. Jangan blokir otomatis.",
                konteks,
            )
        }
        if saran == "TINJAU MANUAL"
        else {"outbox": None}
    )


def daftarkan() -> None:
    for nama, fn in (
        ("risiko_churn", draf_pengingat),
        ("harga", draf_harga),
        ("tenggat_kredit", draf_kredit),
        ("cincin_penipuan", tiket_tinjau),
    ):
        BY.daftar_eksekutor(nama, fn)


def pasang(app=None) -> None:
    daftarkan()
    if app is None:
        return
    from fastapi import Request, HTTPException

    def cek(rq) -> None:
        k = os.getenv("ADMIN_API_KEY", "")
        if not k or not hmac.compare_digest(rq.headers.get("x-api-key", "").encode(), k.encode()):
            raise HTTPException(401)

    @app.get("/v30/outbox")
    def daftar(request: Request):
        cek(request)
        return daftar_draf()

    @app.post("/v30/outbox/{id_}/setuju")
    def ya(id_: int, request: Request):
        cek(request)
        r = setuju(id_)
        if not r:
            raise HTTPException(400)
        return r

    @app.post("/v30/outbox/{id_}/tolak")
    def tdk(id_: int, request: Request):
        cek(request)
        r = tolak(id_)
        if not r:
            raise HTTPException(400)
        return r


def selftest():
    n = 0

    def T(ok, nama) -> None:
        nonlocal n
        assert ok, "GAGAL: " + nama
        n += 1

    q("DELETE FROM outbox_v30")
    PENGIRIM.clear()
    BY.q("DELETE FROM saran")
    BY.EKS.clear()
    daftarkan()
    kirim = []
    T(draf_pengingat("tunggu", {})["outbox"] is None, "tidak perlu pengingat -> tak ada draf")
    i = draf_pengingat("kirim pengingat", {"nama": "Budi"})["outbox"]
    T(
        daftar_draf()[0]["status"] == "menunggu" and "Budi" in daftar_draf()[0]["isi"],
        "draf menunggu",
    )
    pasang_pengirim(lambda r: kirim.append(r["id"]) or True)
    T(kirim == [], "draf belum terkirim sebelum disetujui")
    r = setuju(i, "owner")
    T(
        r["status"] == "disetujui" and kirim == [i] and r["terkirim"] is True,
        "terkirim hanya setelah persetujuan",
    )
    T(setuju(i) is None and tolak(i) is None, "keputusan manusia tak bisa diulang")
    j = draf_harga(100, {})["outbox"]
    T(tolak(j)["status"] == "ditolak" and kirim == [i], "tolak tidak mengirim")
    PENGIRIM.clear()
    k = draf_kredit(30, {})["outbox"]
    T(
        setuju(k)["status"] == "disetujui" and "terkirim" not in daftar_draf()[-1],
        "tanpa pengirim terpasang hanya ubah status",
    )
    T(
        tiket_tinjau("aman", {})["outbox"] is None
        and tiket_tinjau("TINJAU MANUAL", {})["outbox"] is not None,
        "tiket hanya bila perlu",
    )
    q("DELETE FROM outbox_v30")
    PENGIRIM.clear()
    BY.EKS.clear()
    return n


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        print("OK", selftest(), "tes lulus")

