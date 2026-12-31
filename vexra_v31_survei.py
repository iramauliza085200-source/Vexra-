"""Survei CSAT (1-5) dan NPS (0-10) sesudah tiket selesai. Tautan sekali pakai, 14 hari; hanya sidik token yang disimpan.

CSAT = persen jawaban 4-5. NPS = % promotor (9-10) - % pencela (0-6): nps.bain.com/about/measuring-your-net-promoter-score.
Bila tiket punya kontak, tautan masuk kotak keluar (outbox) dalam transaksi penutupan: hanya untuk pelanggan yang
pernah chat dan tidak opt-out; WhatsApp hanya di dalam jendela layanan 24 jam (developers.facebook.com, Cloud API
"Send messages"; di luar itu wajib template). Selain itu tautan dikirim petugas secara manual. Tes: python test_survei.py
"""
import hashlib
import os
import secrets
import time
from urllib.parse import parse_qs

import vexra_v31_base as v
import vexra_v31_erp as erp
from vexra_v31_billplz import nomor as nomor_telp

UMUR = 14 * 86400
SKEMA = """
CREATE TABLE IF NOT EXISTS survei(tenant_id TEXT NOT NULL, tiket BIGINT NOT NULL, sidik TEXT NOT NULL UNIQUE,
 sampai DOUBLE PRECISION NOT NULL, csat BIGINT CHECK(csat BETWEEN 1 AND 5), nps BIGINT CHECK(nps BETWEEN 0 AND 10),
 dijawab DOUBLE PRECISION, PRIMARY KEY(tenant_id, tiket));
CREATE TABLE IF NOT EXISTS survei_kontak(tenant_id TEXT NOT NULL, tiket BIGINT NOT NULL, kontak TEXT NOT NULL,
 PRIMARY KEY(tenant_id, tiket));
"""


def _sidik(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def terbit(tiket: int) -> str:
    """Dipanggil saat tiket ditutup, dalam transaksi yang sama. Mengembalikan jalur tautan survei."""
    token = secrets.token_urlsafe(24)
    v.sql("INSERT INTO survei(tenant_id,tiket,sidik,sampai) VALUES(%s,%s,%s,%s)",
          (erp.TENANT, tiket, _sidik(token), time.time() + UMUR))
    return "/survei/" + token


def jawab(token: str, csat, nps) -> bool:
    """False bila tautan tidak dikenal, kedaluwarsa, atau sudah dijawab."""
    try:
        c, n = int(csat), int(nps)
    except (TypeError, ValueError):
        return False
    if not (1 <= c <= 5 and 0 <= n <= 10):
        return False
    with v.tx():
        return bool(v.sql("UPDATE survei SET csat=%s, nps=%s, dijawab=%s WHERE tenant_id=%s AND sidik=%s "
                          "AND dijawab IS NULL AND sampai>=%s RETURNING tiket",
                          (c, n, time.time(), erp.TENANT, _sidik(token), time.time())).fetchone())


def simpan_kontak(tiket: int, kontak) -> None:
    """Nomor WA atau tg_<id>; kosong diabaikan. Panggil dalam transaksi pembuatan tiket."""
    k = str(kontak or "").strip()
    if not k:
        return
    if not (k.startswith("tg_") and k[3:].isdigit()):
        k = nomor_telp(k)
        if not 8 <= len(k) <= 15:
            raise erp.Bad("kontak: nomor WA atau tg_<id>")
    v.sql("INSERT INTO survei_kontak VALUES(%s,%s,%s)", (erp.TENANT, tiket, k))


def antre(tiket: int, jalur: str) -> str:
    """"ANTRE" atau alasan tidak dikirim. Panggil dalam transaksi yang menerbitkan tautan."""
    r = v.sql("SELECT kontak FROM survei_kontak WHERE tenant_id=%s AND tiket=%s", (erp.TENANT, tiket)).fetchone()
    if not r:
        return "tiket tanpa kontak"
    dasar = (os.getenv("PAY_PUBLIC_URL") or os.getenv("PUBLIC_URL") or "").rstrip("/")
    if not dasar.startswith("https://"):
        return "PAY_PUBLIC_URL (https) belum diisi"
    c = v.sql("SELECT optout,last_inbound FROM customers WHERE tenant_id=%s AND buyer_id=%s", (erp.TENANT, r["kontak"])).fetchone()
    if not c:
        return "kontak belum pernah chat"
    if c["optout"]:
        return "pelanggan opt-out"
    if not r["kontak"].startswith("tg_") and time.time() - (c["last_inbound"] or 0) > 86400 - 300:
        return "di luar jendela WhatsApp 24 jam"
    v.ob_add({"to": r["kontak"], "type": "text",
              "text": {"body": "Mohon nilai layanan kami: " + dasar + jalur, "preview_url": False}})
    return "ANTRE"


def a_ringkas(d, u):
    r = v.sql("SELECT COUNT(*) terbit, COUNT(dijawab) jawab, COUNT(*) FILTER(WHERE csat>=4) puas, "
              "COUNT(*) FILTER(WHERE nps>=9) promotor, COUNT(*) FILTER(WHERE nps<=6) pencela "
              "FROM survei WHERE tenant_id=%s", (erp.TENANT,)).fetchone()
    n = r["jawab"]
    return {"terbit": r["terbit"], "dijawab": n, "csat_persen": round(100 * r["puas"] / n, 1) if n else None,
            "nps": round(100 * (r["promotor"] - r["pencela"]) / n) if n else None}


def _halaman(isi: str) -> str:
    return ('<!doctype html><html lang="id"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Survei</title><body style="font:16px system-ui;max-width:420px;margin:24px auto;padding:0 16px">' + isi)


def _pilih(nama: str, awal: int, akhir: int) -> str:
    return "".join(f'<label style="display:inline-block;padding:8px"><input type="radio" name="{nama}" value="{i}" required> {i}</label>'
                   for i in range(awal, akhir + 1))


def pasang(app) -> None:
    from fastapi import Request
    from fastapi.responses import HTMLResponse

    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"survei_ringkas": ("mkt", a_ringkas)}, baca={"survei_ringkas"})

    #  GET tidak mengubah apa pun: pratinjau tautan di aplikasi chat tidak boleh dihitung sebagai jawaban
    @app.get("/survei/{token}")
    async def formulir(token: str):
        return HTMLResponse(_halaman('<form method="post"><p>Seberapa puas Anda? (1 = tidak puas, 5 = sangat puas)</p>'
                                     + _pilih("csat", 1, 5) + "<p>Seberapa mungkin Anda merekomendasikan kami? (0-10)</p>"
                                     + _pilih("nps", 0, 10) + "<p><button>Kirim</button></p></form>"))

    @app.post("/survei/{token}")
    async def terima(token: str, request: Request):
        isi = parse_qs((await request.body())[:200].decode("ascii", "ignore"))
        ok = jawab(token, isi.get("csat", [""])[0], isi.get("nps", [""])[0])
        return HTMLResponse(_halaman("<p>Terima kasih.</p>" if ok else "<p>Tautan tidak berlaku atau sudah dijawab.</p>"),
                            status_code=200 if ok else 410)

