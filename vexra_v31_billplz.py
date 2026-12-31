"""Billplz API v3 untuk invois bot. Acuan: https://support.billplz.com/api (Create a Bill, X Signature Callback).
Setelan dibaca dari environment atau berkas .env (hanya kunci PAY_* dan VEXRA_NOMOR_UJI). Kunci tidak pernah ditulis di kode.
Wajib: PAY_PROVIDER=billplz, PAY_API_KEY, PAY_X_SIGNATURE, PAY_COLLECTION_ID, PAY_PUBLIC_URL (https, bisa dijangkau Billplz).
PAY_SANDBOX=1: uang tiruan, jadi HANYA nomor di VEXRA_NOMOR_UJI yang dikirimi tautan dan bisa dilunasi.
Uang masuk memakai satu jalur yang sudah ada: vexra_v31_plus.bank_mutation (idempoten, resit, stok)."""

import os
import re
import hmac
import hashlib
import logging
import time
import asyncio
from pathlib import Path
from urllib.parse import parse_qsl

log = logging.getLogger("vexra.billplz")
RUTE = "/webhook/billplz"


def muat_env(berkas=None) -> None:
    f = Path(berkas) if berkas else Path(__file__).with_name(".env")
    if not f.is_file():
        return
    for baris in f.read_text(encoding="utf-8-sig").splitlines():
        k, sama, v = baris.strip().partition("=")
        k = k.strip()
        if sama and (k.startswith("PAY_") or k == "VEXRA_NOMOR_UJI"):
            os.environ.setdefault(k, v.strip().strip("\"'"))


def setelan():
    def E(k):
        return os.environ.get(k, "").strip()

    #  ragu = sandbox
    c = {
        "aktif": E("PAY_PROVIDER").lower() == "billplz",
        "sandbox": E("PAY_SANDBOX") != "0",
        "key": E("PAY_API_KEY"),
        "xsig": E("PAY_X_SIGNATURE"),
        "koleksi": E("PAY_COLLECTION_ID"),
        "publik": E("PAY_PUBLIC_URL").rstrip("/"),
        "email": E("PAY_EMAIL"),
        "uji": {nomor(x) for x in E("VEXRA_NOMOR_UJI").split(",") if x.strip()},
    }
    c["kurang"] = [
        n
        for n, k in (
            ("PAY_API_KEY", "key"),
            ("PAY_X_SIGNATURE", "xsig"),
            ("PAY_COLLECTION_ID", "koleksi"),
        )
        if not c[k]
    ]
    if not c["publik"].startswith("https://"):
        c["kurang"].append("PAY_PUBLIC_URL (https://...)")
    return c


def nomor(x):
    if re.fullmatch(r"tg_\d+", str(x).strip()):
        return str(x).strip()  # pembeli Telegram: id obrolan, bukan nomor telepon
    d = re.sub(r"\D", "", str(x))
    return "6" + d if d.startswith("0") else d


def boleh(c, pembeli):
    return not c["sandbox"] or nomor(pembeli) in c["uji"]


def tanda(data, kunci):
    """X Signature: gabung kunci+nilai, urutkan tanpa membedakan huruf besar, sambung '|', HMAC-SHA256."""
    sumber = "|".join(
        sorted((f"{k}{v}" for k, v in data.items() if k != "x_signature"), key=str.lower)
    )
    return hmac.new(kunci.encode(), sumber.encode(), hashlib.sha256).hexdigest()


def baca_callback(mentah, c):
    """Kembalikan data bila tanda tangan dan koleksi benar, selain itu None."""
    data = dict(parse_qsl(mentah.decode("utf-8", "replace"), keep_blank_values=True))
    if not c["xsig"] or not hmac.compare_digest(
        data.get("x_signature", "").encode(), tanda(data, c["xsig"]).encode()
    ):
        return None
    return data if data.get("collection_id") == c["koleksi"] else None


def isi_bill(c, pembeli, order, sen):
    d = {
        "collection_id": c["koleksi"],
        "name": str(pembeli)[:255],
        "amount": int(sen),
        "description": f"Pesanan {order}"[:200],
        "callback_url": c["publik"] + RUTE,
        "reference_1_label": "Order",
        "reference_1": str(order)[:120],
    }
    hp = nomor(pembeli)
    if hp.isdigit() and 8 <= len(hp) <= 15:
        d["mobile"] = "+" + hp
    elif c["email"]:
        d["email"] = c["email"]
    else:
        raise ValueError("pembeli tanpa nomor HP: isi PAY_EMAIL")
    return d


async def buat_bill(c, data):
    import httpx

    asal = "https://www.billplz-sandbox.com" if c["sandbox"] else "https://www.billplz.com"
    async with httpx.AsyncClient(timeout=20) as h:
        r = await h.post(asal + "/api/v3/bills", data=data, auth=(c["key"], ""))
    if r.status_code != 200:
        raise RuntimeError(f"Billplz {r.status_code}: {r.text[:200]}")
    j = r.json()
    return j["id"], j["url"]


async def proses(c, data, cari, lunasi):
    """Callback yang SUDAH terverifikasi. cari(bill_id) -> (order, sen, pembeli) atau None."""
    if data.get("paid") != "true" or data.get("state") != "paid":
        return "BELUM_DIBAYAR"
    baris = cari(data.get("id", ""))
    if not baris:
        return "BILL_TIDAK_DIKENAL"
    order, sen, pembeli = baris
    if data.get("amount") != str(sen):
        return "NOMINAL_BEDA"
    #  paid_amount = yang benar-benar diterima. Bila dikirim, harus sama dengan tagihan: dana kurang tidak melunasi.
    if "paid_amount" in data and data["paid_amount"] != data["amount"]:
        return "NOMINAL_BEDA"
    if not boleh(c, pembeli):
        return "SANDBOX_BUKAN_NOMOR_UJI"
    return await lunasi(sen / 100, f"BP-{data['id']}", order)


def pasang(app, bot):
    muat_env()
    c = setelan()
    if not c["aktif"]:
        return False
    if c["kurang"]:
        log.error("Billplz TIDAK aktif, belum diisi: %s", ", ".join(c["kurang"]))
        return False
    if c["sandbox"] and not c["uji"]:
        log.warning("Billplz sandbox: VEXRA_NOMOR_UJI kosong, tidak ada tautan yang dikirim")
    from fastapi import HTTPException, Request

    sql = bot.sql
    sql(
        "CREATE TABLE IF NOT EXISTS billplz_bills(tenant_id TEXT, order_id TEXT, sen BIGINT, buyer_id TEXT, bill_id TEXT DEFAULT '', "
        "url TEXT DEFAULT '', status TEXT, created DOUBLE PRECISION, PRIMARY KEY(tenant_id,order_id,sen))"
    )

    def cari(bid):
        r = sql(
            "SELECT order_id,sen,buyer_id FROM billplz_bills WHERE tenant_id=%s AND bill_id=%s AND bill_id!=''",
            (bot.TENANT, bid),
        ).fetchone()
        return (r[0], int(r[1]), r[2]) if r else None

    async def lunasi(rm, txid, order):
        import vexra_v31_plus as plus

        return await plus.bank_mutation(bot.TENANT, rm, txid, order)

    @app.post(RUTE)
    async def callback(request: Request):
        data = baca_callback(await request.body(), c)
        if data is None:
            raise HTTPException(status_code=401, detail="Tanda tangan tidak valid")
        #  galat = 500, Billplz mengulang sendiri
        hasil = await proses(c, data, cari, lunasi)
        if hasil in ("BILL_TIDAK_DIKENAL", "NOMINAL_BEDA"):
            for a in bot.ADMINS:
                await bot.send_text(
                    a, f"Billplz {data.get('id')}: {hasil}. Semak di dashboard Billplz."
                )
        return {"status": hasil}

    @bot.daftar("billplz")
    async def tautan():
        """Tiap putaran penjadwal: invois OPEN yang belum punya bill dibuatkan, lalu tautannya dikirim."""
        import vexra_v31_lokal as lk

        if lk.mata_uang() != "MYR":  # Billplz hanya menagih ringgit
            return
        sql("DELETE FROM billplz_bills WHERE status='BARU' AND created<%s", (time.time() - 300,))
        rows = sql(
            "SELECT * FROM invoices WHERE tenant_id=%s AND status='OPEN' AND expires>%s",
            (bot.TENANT, time.time()),
        ).fetchall()
        for r in rows:
            order, pembeli, sen = r["order_id"], r["buyer_id"], bot.sisa_invois(r)
            if sen <= 0 or not boleh(c, pembeli):
                continue
            kunci = (bot.TENANT, order, sen)
            if sql(
                "INSERT INTO billplz_bills(tenant_id,order_id,sen,buyer_id,status,created) VALUES(%s,%s,%s,%s,'BARU',%s) ON CONFLICT DO NOTHING",
                kunci + (pembeli, time.time()),
            ).rowcount:
                try:
                    bid, url = await buat_bill(c, isi_bill(c, pembeli, order, sen))
                except Exception as e:
                    #  dicoba lagi nanti
                    sql(
                        "DELETE FROM billplz_bills WHERE tenant_id=%s AND order_id=%s AND sen=%s",
                        kunci,
                    )
                    log.error("bill %s gagal: %s", order, e)
                    continue
                sql(
                    "UPDATE billplz_bills SET bill_id=%s,url=%s,status='DIBUAT' WHERE tenant_id=%s AND order_id=%s AND sen=%s",
                    (bid, url) + kunci,
                )
            b = sql(
                "SELECT url,status FROM billplz_bills WHERE tenant_id=%s AND order_id=%s AND sen=%s",
                kunci,
            ).fetchone()
            if (
                b
                and b[1] == "DIBUAT"
                and await bot.send_text(
                    pembeli, f"Bayar RM{sen / 100:.2f} di sini (FPX/kad): {b[0]}"
                )
            ):
                sql(
                    "UPDATE billplz_bills SET status='TERKIRIM' WHERE tenant_id=%s AND order_id=%s AND sen=%s",
                    kunci,
                )

    return True

