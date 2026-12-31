"""Pengaturan dari web (khusus owner): mata uang tampilan, media, webhook keluar, API key."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.request

from fastapi import Header, HTTPException

import vexra_v31_base as v
import vexra_v31_erp as erp
from vexra_v31_url import buka, periksa

SKEMA = """CREATE TABLE IF NOT EXISTS web_passkey(id TEXT PRIMARY KEY, name TEXT, pub TEXT, hitung BIGINT);
CREATE TABLE IF NOT EXISTS web_media(id TEXT PRIMARY KEY, nama TEXT, mime TEXT, data TEXT, waktu BIGINT)"""
MEDIA = re.compile(r"data:(image/(?:jpeg|png|webp)|video/(?:mp4|webm)|application/pdf);base64,([A-Za-z0-9+/=]+)")


def _kv(k, bawaan):
    return json.loads(v.kv_get("web:" + k) or json.dumps(bawaan))


def _simpan(k, x):
    v.kv_set("web:" + k, json.dumps(x))


def uang_get(d, u):
    import vexra_v31_lokal as lk

    return {"kode": lk.mata_uang(), "kurs": 1}


def media_list(d, u):
    return [dict(r) for r in erp.all_("SELECT id,nama,mime,data FROM web_media ORDER BY waktu DESC LIMIT 12")]


def media_unggah(d, u):
    isi = str(d.get("isi", ""))
    m = MEDIA.fullmatch(isi)
    if not m:
        raise erp.Bad("Only JPG, PNG, WebP, MP4, WebM or PDF")
    base64.b64decode(m[2], validate=True)
    v.sql("INSERT INTO web_media VALUES(%s,%s,%s,%s,%s)",
          (secrets.token_hex(8), str(d.get("nama", ""))[:80], m[1], isi, int(time.time())))
    return "Media saved"


def media_hapus(d, u):
    v.sql("DELETE FROM web_media WHERE id=%s", (str(d.get("id", "")),))
    return "Media deleted"


def hook_get(d, u):
    return [{"url": h["url"]} for h in [_kv("hook", None)] if h]


def hook_simpan(d, u):
    url = str(d.get("url", "")).strip()
    if not url:
        _simpan("hook", None)
        return "Webhook disabled"
    try:
        periksa(url, False, True)  # tolak http dan alamat internal (anti-SSRF)
    except Exception as err:
        raise erp.Bad("URL must be public https") from err
    rahasia = "whsec_" + secrets.token_urlsafe(24)
    _simpan("hook", {"url": url, "rahasia": rahasia})
    return "Save this secret (shown once): " + rahasia


def kirim_hook(peristiwa):
    h = _kv("hook", None)
    if not h:
        return "Webhook not set"
    ts = str(int(time.time()))
    badan = json.dumps({"peristiwa": peristiwa, "waktu": int(ts)}).encode()
    sig = hmac.new(h["rahasia"].encode(), ts.encode() + b"." + badan, hashlib.sha256).hexdigest()
    req = urllib.request.Request(h["url"], badan, {"Content-Type": "application/json", "X-Vexra-Ts": ts, "X-Vexra-Sig": sig})
    try:
        with buka(req, 8, hanya_https=True) as r:
            return f"Delivered {r.status}"
    except Exception as e:
        return "Failed " + type(e).__name__


def hook_uji(d, u):
    return kirim_hook("uji")


MAKS_HARI = 365


def kunci_list(d, u):
    return [
        {"id": r["h"][:16], "nama": r["label"], "pemakai": r["name"], "tulis": bool(r["tulis"]),
         "aksi": r["aksi"].split(",") if r["aksi"] else [], "kedaluwarsa": int(r["expires"])}
        for r in erp.all_("SELECT * FROM erp_api_key ORDER BY expires")
    ]


def kunci_buat(d, u):
    pemakai = str(d.get("pemakai") or u["name"]).strip().lower()
    hari = erp.whole(d.get("hari") or 90)
    tulis, aksi = d.get("tulis", False), d.get("aksi") or []
    if not v.sql("SELECT 1 FROM erp_users WHERE name=%s", (pemakai,)).fetchone():
        raise erp.Bad("pemakai tidak ada")
    if not 1 <= hari <= MAKS_HARI:
        raise erp.Bad(f"hari 1-{MAKS_HARI}")
    if not isinstance(tulis, bool) or not isinstance(aksi, list) or any(a not in erp.API for a in aksi):
        raise erp.Bad("tulis: true/false; aksi: daftar nama aksi yang ada")
    if tulis and not aksi:
        raise erp.Bad("kunci tulis wajib menyebut daftar aksinya")
    if any(erp.kunci_terlarang(a) for a in aksi):
        raise erp.Bad("aksi akun dan keamanan tidak boleh diberikan ke API key")
    k = "vxk_" + secrets.token_urlsafe(32)
    v.sql("INSERT INTO erp_api_key(h,name,label,tulis,aksi,expires) VALUES(%s,%s,%s,%s,%s,%s)",
          (hashlib.sha256(k.encode()).hexdigest(), pemakai, str(d.get("nama", "")).strip()[:60] or "kunci",
           int(tulis), ",".join(aksi), time.time() + hari * 86400))
    return "Copy now (shown once): " + k


def kunci_cabut(d, u):
    kid = str(d.get("id", ""))
    if len(kid) != 16 or not v.sql("DELETE FROM erp_api_key WHERE substr(h,1,16)=%s", (kid,)).rowcount:
        raise erp.Bad("kunci tidak ditemukan")
    return "Key revoked"


def pasang(app):
    for q in SKEMA.split(";"):
        v.sql(q)
    baca = {"uang_get": uang_get, "media_list": media_list, "hook_get": hook_get, "kunci_list": kunci_list}
    tulis = {f.__name__: f for f in (media_unggah, media_hapus, hook_simpan, hook_uji, kunci_buat, kunci_cabut)}

    #  setiap aksi ubah data yang sukses memberi tahu webhook (tanpa isi data)
    def lapor(nama):
        if _kv("hook", None):
            threading.Timer(1, kirim_hook, (nama,)).start()

    erp.kait_aksi("sesudah", "webhook", [n for n in erp.API if n not in erp.READS], lapor)
    import vexra_v31_passkey as pk

    erp.daftarkan_aksi({"passkey_options": ("self", pk.register_options), "passkey_register": ("self", pk.register)})
    erp.daftarkan_aksi({n: ("owner", f) for n, f in (baca | tulis).items()}, baca=set(baca))

    @app.get("/ext/ringkas")
    def ext(x_api_key: str = Header("")):
        u, tolak = erp.gerbang("report", erp.API.get("report"), x_api_key)
        if tolak or not u.get("kunci"):
            raise HTTPException(tolak[0] if tolak else 401, "kunci tidak sah atau di luar izin")
        return {"omzet_rm": erp.all_("SELECT COALESCE(SUM(credit-debit),0) AS s FROM gl_lines WHERE account='4000'")[0]["s"] / 100,
                "uang": uang_get({}, None)}

