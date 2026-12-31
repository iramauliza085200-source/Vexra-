#!/usr/bin/env python3
"""VEXRA KANAL: Hantu -> persetujuan Owner -> email/Telegram/LINE/webhook/portal. Tes: python vexra_v31_kanal.py --selftest
ENV: KANAL_HMAC (>=32), KANAL_KEYS=tenant:peran:kunci,... (peran owner|staf), PUBLIC_URL, SMTP_HOST/PORT/USER/PASS/FROM,
TELEGRAM_BOT_TOKEN, LINE_TOKEN, WEBHOOK_URL_<TENANT>. Kredensial kirim dipakai bersama semua tenant."""

import base64
import hashlib
import hmac
import json
import math
import os
import smtplib
import ssl
import sys
import threading
import time
import urllib.request
from vexra_v31_url import buka as buka_url
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import vexra_v31_einvois as E
import vexra_v31_hantu as H

KUNCI_DB = threading.RLock()


def rahasia():
    k = os.getenv("KANAL_HMAC", "").encode()
    if len(k) < 32:
        raise RuntimeError("KANAL_HMAC wajib minimal 32 karakter")
    return k


def ttd(s):
    return hmac.new(rahasia(), s.encode(), hashlib.sha256).hexdigest()


def canon(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":"))


def siapkan(db) -> None:
    for q in (
        "CREATE TABLE IF NOT EXISTS deal(tenant TEXT, ref TEXT, status TEXT, isi TEXT, setelah DOUBLE PRECISION, PRIMARY KEY(tenant,ref))",
        "CREATE TABLE IF NOT EXISTS izin(tenant TEXT, kanal TEXT, tujuan TEXT, boleh INTEGER, PRIMARY KEY(tenant,kanal,tujuan))",
        "CREATE TABLE IF NOT EXISTS jejak(tenant TEXT, n INTEGER, isi TEXT, h TEXT, PRIMARY KEY(tenant,n))",
    ):
        db.execute(q)


def catat(db, t, kejadian, ref) -> None:
    r = db.execute("SELECT n,h FROM jejak WHERE tenant=%s ORDER BY n DESC LIMIT 1", (t,)).fetchone()
    n, prev = (r[0] + 1, r[1]) if r else (1, "")
    isi = canon({"e": kejadian, "ref": ref, "t": int(time.time())})
    db.execute("INSERT INTO jejak VALUES(%s,%s,%s,%s)", (t, n, isi, ttd(canon([t, n, prev, isi]))))


def jejak_sah(db, t):
    prev = ""
    for i, (n, isi, h) in enumerate(
        db.execute("SELECT n,isi,h FROM jejak WHERE tenant=%s ORDER BY n", (t,)).fetchall(), 1
    ):
        if n != i or not hmac.compare_digest(h, ttd(canon([t, n, prev, isi]))):
            return False
        prev = h
    return True


def boleh(db, t, kanal, tujuan):
    if kanal in ("webhook", "portal"):
        return True
    r = db.execute(
        "SELECT boleh FROM izin WHERE tenant=%s AND kanal=%s AND tujuan=%s", (t, kanal, tujuan)
    ).fetchone()
    return bool(r and r[0])


def atur_izin(db, t, kanal, tujuan, ya) -> None:
    with KUNCI_DB, db.tx():
        db.execute(
            "INSERT INTO izin VALUES(%s,%s,%s,%s) ON CONFLICT(tenant,kanal,tujuan) DO UPDATE SET boleh=excluded.boleh",
            (t, kanal, tujuan, int(ya is True)),
        )
        catat(db, t, "izin", kanal)


#  Ide 5: kirim saat jam kerja penerima (09-17, Senin-Jumat; offset tetap, tanpa DST/libur)
def jadwal(utc_offset, kini=None):
    t = datetime.fromtimestamp(
        time.time() if kini is None else kini, timezone(timedelta(hours=utc_offset))
    )
    while t.weekday() > 4 or not 9 <= t.hour < 17:
        t = t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return t.timestamp()


def usul(db, t, d):
    """suara = {agen: peluang}; larangan dihitung server. Tidak ada yang terkirim di sini."""
    if d["kanal"] not in PENGIRIM:
        raise ValueError("kanal tidak dikenal")
    untung, rugi = float(d["untung"]), float(d["rugi"])
    if not (math.isfinite(untung + rugi) and rugi >= 0):
        raise ValueError("angka tidak valid")
    larangan = [] if boleh(db, t, d["kanal"], d["tujuan"]) else ["belum ada izin kontak"]
    hasil = H.pengadilan(d["suara"], {a: 1 for a in d["suara"]}, untung, rugi, larangan)
    if hasil["putusan"] != "MENUNGGU_OWNER":
        return hasil
    isi = {k: str(d[k]) for k in ("kanal", "tujuan", "judul", "teks")}
    with KUNCI_DB, db.tx():
        if db.execute("SELECT 1 FROM deal WHERE tenant=%s AND ref=%s", (t, d["ref"])).fetchone():
            return {"putusan": "DUPLIKAT"}
        db.execute(
            "INSERT INTO deal VALUES(%s,%s,'DRAF',%s,%s)",
            (t, d["ref"], canon(isi), jadwal(float(d.get("utc_offset", 7)))),
        )
        catat(db, t, "usul", d["ref"])
    return hasil


def setujui(db, t, ref):
    with KUNCI_DB, db.tx():
        ok = (
            db.execute(
                "UPDATE deal SET status='ANTRE' WHERE tenant=%s AND ref=%s AND status='DRAF'",
                (t, ref),
            ).rowcount
            == 1
        )
        if ok:
            catat(db, t, "setuju", ref)
    return ok


def _post(url, body, header) -> None:
    req = urllib.request.Request(url, body.encode(), {"Content-Type": "application/json"} | header)
    buka_url(req, 15, hanya_https=True).close()


def email(t, d) -> None:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = os.environ["SMTP_FROM"], d["tujuan"], d["judul"]
    m.set_content(d["teks"] + "\n\nBalas STOP untuk berhenti menerima email.")
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=20) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        s.send_message(m)


def telegram(t, d) -> None:
    import vexra_v31_telegram as tg  # satu sumber token dan URL untuk seluruh kanal Telegram

    if not tg.token():
        raise KeyError("TELEGRAM_BOT_TOKEN")
    _post(
        f"{tg.api()}/bot{tg.token()}/sendMessage",
        canon({"chat_id": tg.rujukan(d["tujuan"]), "text": d["teks"]}),
        {},
    )


def line(t, d) -> None:
    _post(
        "https://api.line.me/v2/bot/message/push",
        canon({"to": d["tujuan"], "messages": [{"type": "text", "text": d["teks"]}]}),
        {"Authorization": "Bearer " + os.environ["LINE_TOKEN"]},
    )


def webhook(t, d) -> None:  # URL hanya dari server (cegah SSRF)
    body = canon(d | {"ts": int(time.time())})
    _post(os.environ["WEBHOOK_URL_" + t.upper()], body, {"X-Signature": ttd(body)})


def portal(t, d) -> None:
    pass  # penawaran dibaca lewat tautan bertanda tangan


PENGIRIM = {
    "email": email,
    "telegram": telegram,
    "line": line,
    "webhook": webhook,
    "portal": portal,
}


def kirim(db, t, kini=None, pengirim=None):
    """Klaim dulu baru kirim. Gagal -> PERIKSA (tidak diulang otomatis agar tidak dobel)."""
    hasil = {}
    with KUNCI_DB:
        rows = db.execute(
            "SELECT ref,isi FROM deal WHERE tenant=%s AND status='ANTRE' AND setelah<=%s LIMIT 20",
            (t, kini or time.time()),
        ).fetchall()
    for ref, isi in rows:
        d = json.loads(isi)
        with KUNCI_DB:
            if (
                db.execute(
                    "UPDATE deal SET status='KIRIM' WHERE tenant=%s AND ref=%s AND status='ANTRE'",
                    (t, ref),
                ).rowcount
                != 1
            ):
                continue
        try:
            if not boleh(db, t, d["kanal"], d["tujuan"]):
                st = "BATAL"
            else:
                (pengirim or PENGIRIM[d["kanal"]])(t, d)
                st = "TERKIRIM"
        except Exception as e:
            st = "PERIKSA"
            print("kirim gagal", ref, type(e).__name__, file=sys.stderr)
        with KUNCI_DB, db.tx():
            db.execute("UPDATE deal SET status=%s WHERE tenant=%s AND ref=%s", (st, t, ref))
            catat(db, t, st, ref)
        hasil[ref] = st
    return hasil


#  Portal pembeli: token berlaku 7 hari
def token(t, ref, kini=None):
    b = base64.urlsafe_b64encode(
        canon([t, ref, int(kini or time.time()) + 604800]).encode()
    ).decode()
    return b + "." + ttd("portal" + b)


def baca_token(s, kini=None):
    b, _, h = s.partition(".")
    if not hmac.compare_digest(h.encode(), ttd("portal" + b).encode()):
        return None
    t, ref, exp = json.loads(base64.urlsafe_b64decode(b))
    return (t, ref) if (kini or time.time()) < exp else None


#  Ide baru 1: paspor deal
def paspor(isi):
    return {"isi": isi, "ttd": ttd("paspor" + canon(isi))}


def paspor_sah(p):
    return hmac.compare_digest(p["ttd"], ttd("paspor" + canon(p["isi"])))


#  Ide 2: nego antar-agen, konsesi Boulware (beta>1 = pelit di awal), tidak pernah di bawah lantai
def tawar(buka, lantai, ronde, maks, beta=2.0, bid=0.0):
    h = max(lantai, buka - (buka - lantai) * min(1, ronde / maks) ** beta)
    return {"terima": bid >= h, "harga": round(max(bid, h), 2)}


#  Ide 3: radar guncangan, order yang marginnya jebol bila kurs biaya naik
def guncangan(order, naik, min_margin=0.1):
    return [
        o["ref"]
        for o in order
        if o["jual"] <= 0
        or (o["jual"] - o["biaya"] * (1 + naik * o["porsi_valas"])) / o["jual"] < min_margin
    ]


#  Ide 4: perkiraan RFQ berikutnya dari jeda antar pesanan (hari epoch)
def rfq_berikutnya(hari):
    j = sorted(b - a for a, b in zip(hari, hari[1:]))
    return hari[-1] + j[len(j) // 2] if len(j) >= 3 else None


FUNGSI = {
    f.__name__: f
    for f in (
        H.bangunkan,
        H.diskon_tunggu,
        H.peluang_moq,
        H.skor_hilang,
        H.domino,
        H.selamatkan,
        H.nilai_informasi,
        H.usaha_baru,
        paspor,
        tawar,
        guncangan,
        rfq_berikutnya,
        E.einvois,
    )
}


def pasang(app, db=None) -> None:
    from fastapi import HTTPException, Request
    from fastapi.responses import PlainTextResponse

    rahasia()
    if db is None:
        import db as pg

        db = pg.connect("kanal.db")
    siapkan(db)
    kunci = [x.split(":", 2) for x in os.getenv("KANAL_KEYS", "").split(",") if x.count(":") >= 2]

    def siapa(r, owner=False):
        k = r.headers.get("x-api-key", "").encode()
        for t, peran, v in kunci:
            if hmac.compare_digest(k, v.encode()):
                if owner and peran != "owner":
                    raise HTTPException(403, "hanya untuk pemilik")
                return t
        raise HTTPException(401, "kunci tidak sesuai")

    @app.post("/kanal/{aksi}")
    async def aksi_(aksi: str, r: Request):
        t = siapa(r, owner=aksi in ("setujui", "izin", "kirim", "paspor"))
        raw = await r.body()
        if len(raw) > 100_000:
            raise HTTPException(413, "terlalu besar")
        import asyncio

        def jalan():
            d = json.loads(raw or b"{}")
            if aksi == "usul":
                return usul(db, t, d)
            if aksi == "setujui":
                if not setujui(db, t, d["ref"]):
                    return {"ok": False}
                return {
                    "ok": True,
                    "portal": os.getenv("PUBLIC_URL", "") + "/portal/" + token(t, d["ref"]),
                }
            if aksi == "izin":
                return atur_izin(db, t, d["kanal"], d["tujuan"], d["boleh"])
            if aksi == "kirim":
                return kirim(db, t)
            if aksi == "jejak":
                return {"sah": jejak_sah(db, t)}
            if aksi == "paspor":
                return paspor(d | {"tenant": t})
            return FUNGSI[aksi](**d)

        try:
            return await asyncio.to_thread(jalan)
        except (KeyError, ValueError, TypeError, AttributeError) as e:
            raise HTTPException(400, type(e).__name__) from e

    @app.get("/portal/{s}")
    def lihat(s: str):
        x = baca_token(s)
        with KUNCI_DB:
            r = (
                x
                and db.execute(
                    "SELECT isi,status FROM deal WHERE tenant=%s AND ref=%s", x
                ).fetchone()
            )
        if not r or r[1] not in ("ANTRE", "KIRIM", "TERKIRIM"):
            raise HTTPException(404, "tidak ada")
        d = json.loads(r[0])
        return PlainTextResponse(d["judul"] + "\n\n" + d["teks"])


def tes() -> None:
    import sqlite3
    import contextlib

    os.environ["KANAL_HMAC"] = "x" * 32

    class Uji:
        def __init__(s) -> None:
            s.c = sqlite3.connect(":memory:", isolation_level=None)

        def execute(s, q, a=()):
            c = s.c.execute(q.replace("%s", "?"), a)
            rows = c.fetchall()
            h = type(
                "R",
                (),
                {
                    "rowcount": c.rowcount,
                    "fetchone": lambda _: rows[0] if rows else None,
                    "fetchall": lambda _: rows,
                },
            )
            return h()

        @contextlib.contextmanager
        def tx(s):
            yield

    db = Uji()
    siapkan(db)
    d = {
        "ref": "R1",
        "kanal": "email",
        "tujuan": "a@b.co",
        "judul": "j",
        "teks": "t",
        "untung": 100,
        "rugi": 20,
        "suara": {"a": 0.8},
    }
    assert usul(db, "A", d)["putusan"] == "TOLAK"
    atur_izin(db, "A", "email", "a@b.co", True)
    assert (
        usul(db, "A", d)["putusan"] == "MENUNGGU_OWNER"
        and usul(db, "A", d)["putusan"] == "DUPLIKAT"
    )
    assert kirim(db, "A", 4e9) == {} and not setujui(db, "B", "R1") and setujui(db, "A", "R1")
    assert (
        kirim(db, "A", 4e9, lambda t, d: None) == {"R1": "TERKIRIM"} and kirim(db, "A", 4e9) == {}
    )
    assert jejak_sah(db, "A")
    db.execute("UPDATE jejak SET isi='x' WHERE n=2")
    assert not jejak_sah(db, "A")
    k = token("A", "R1", 1)
    assert baca_token(k, 2) == ("A", "R1") and not baca_token(k, 7e5) and not baca_token(k + "0", 2)
    assert paspor_sah(paspor({"a": 1})) and tawar(100, 80, 10, 10, bid=70) == {
        "terima": False,
        "harga": 80,
    }
    assert guncangan([{"ref": 1, "jual": 100, "biaya": 85, "porsi_valas": 1}], 0.1) == [1]
    assert (
        rfq_berikutnya([0, 7, 14, 21]) == 28
        and datetime.fromtimestamp(jadwal(0, 0), timezone.utc).hour == 9
    )
    print("KANAL TES LULUS")


if __name__ == "__main__":
    tes()

