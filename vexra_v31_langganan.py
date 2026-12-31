"""Langganan SaaS lewat Creem (Merchant of Record): webhook bertanda tangan dan mode baca-saja.

Acuan: https://docs.creem.io/api-reference/introduction (header creem-signature, HMAC-SHA256 heksa).
Aktif hanya bila LANGGANAN_PROVIDER=creem. Model silo: satu deployment melayani satu pelanggan.
Wajib: CREEM_WEBHOOK_SECRET. Checkout harus membawa metadata tenant_id = VEXRA_TENANT pelanggan.
Opsional: CREEM_PRODUCT_ID, LANGGANAN_TRIAL_HARI (14), LANGGANAN_TENGGANG_HARI (3).
"""

import hashlib
import hmac
import json
import os
import sys
import time
from datetime import datetime

RUTE = "/webhook/creem"
BEBAS = ("/webhook/", "/bank/")  # pesan pembeli dan mutasi uang tidak boleh hilang
HARI = 86400


def sah(mentah: bytes, tanda: str, rahasia: str) -> bool:
    if not rahasia or not tanda:
        return False
    harap = hmac.new(rahasia.encode(), mentah, hashlib.sha256).hexdigest()
    return hmac.compare_digest(harap.encode(), tanda.strip().lower().encode())


def _detik(iso) -> float:
    return datetime.fromisoformat(iso).timestamp() if iso else 0.0


def aksi_baca(path: str) -> bool:
    """Masuk, keluar, dan aksi baca dasbor memakai POST /api/{aksi}; semuanya tetap boleh saat baca-saja."""
    if not path.startswith("/api/"):
        return False
    erp = sys.modules.get("vexra_v31_erp")
    aksi = path[5:]
    return aksi in ("login", "logout") or bool(erp and aksi in erp.READS)


def _ms(x) -> int:
    """created_at: milidetik (contoh dokumen Creem) atau teks ISO 8601."""
    return int(_detik(x) * 1000) if isinstance(x, str) and not x.isdigit() else int(x or 0)


def putuskan(jenis: str, obj: dict, sampai: float, kini: float, tenggang: float):
    """Mengembalikan (status, berlaku_sampai) atau None bila peristiwa tidak mengubah akses."""
    akhir = _detik(obj.get("current_period_end_date")) or sampai
    if jenis in ("subscription.paid", "subscription.trialing"):
        return "aktif", akhir
    if jenis == "subscription.scheduled_cancel":
        return "akan_batal", akhir
    if jenis in ("subscription.past_due", "subscription.unpaid"):
        #  Periode pada muatan bisa sudah maju walau belum dibayar: jangan perpanjang darinya.
        return "tunggakan", max(sampai, kini) + tenggang if sampai else kini + tenggang
    if jenis == "subscription.expired":
        return "kedaluwarsa", min(sampai or kini, kini + tenggang)
    if jenis in (
        "subscription.canceled",
        "subscription.paused",
        "refund.created",
        "dispute.created",
    ):
        return "berhenti", kini
    return None


def pasang(app, bot) -> None:
    if os.getenv("LANGGANAN_PROVIDER", "").lower() != "creem":
        return
    rahasia = os.getenv("CREEM_WEBHOOK_SECRET", "")
    if not rahasia:
        raise SystemExit("LANGGANAN_PROVIDER=creem butuh CREEM_WEBHOOK_SECRET")
    produk = os.getenv("CREEM_PRODUCT_ID", "")
    uji = float(os.getenv("LANGGANAN_TRIAL_HARI", "14")) * HARI
    tenggang = float(os.getenv("LANGGANAN_TENGGANG_HARI", "3")) * HARI

    from fastapi import Header, HTTPException, Request
    from fastapi.responses import JSONResponse

    sql = bot.sql
    sql(
        "CREATE TABLE IF NOT EXISTS langganan(tenant_id TEXT PRIMARY KEY, status TEXT, sampai DOUBLE PRECISION, "
        "sub_id TEXT DEFAULT '', peristiwa_ms BIGINT DEFAULT 0)"
    )
    sql(
        "CREATE TABLE IF NOT EXISTS langganan_peristiwa(id TEXT PRIMARY KEY, jenis TEXT, diterima DOUBLE PRECISION)"
    )
    sql(
        "INSERT INTO langganan(tenant_id,status,sampai) VALUES(%s,'uji_coba',%s) ON CONFLICT DO NOTHING",
        (bot.TENANT, time.time() + uji),
    )

    def baca():
        return sql(
            "SELECT status,sampai,sub_id,peristiwa_ms FROM langganan WHERE tenant_id=%s",
            (bot.TENANT,),
        ).fetchone()

    def terapkan(p: dict) -> str:
        pid, jenis, obj = (
            str(p.get("id") or ""),
            str(p.get("eventType") or ""),
            p.get("object") or {},
        )
        if not pid or not isinstance(obj, dict):
            raise ValueError("muatan tidak lengkap")
        langganan = obj if obj.get("object") == "subscription" else obj.get("subscription") or {}
        if isinstance(langganan, str):
            langganan = {"id": langganan}
        with bot.tx():
            _status, sampai, sub_id, terakhir = baca()
            sid = langganan.get("id") or ""
            meta = langganan.get("metadata") or obj.get("metadata") or {}
            milik = meta.get("tenant_id") == bot.TENANT or bool(sid and sid == sub_id)
            barang = langganan.get("product")
            barang = barang.get("id") if isinstance(barang, dict) else barang
            if not milik or (produk and jenis.startswith("subscription.") and barang != produk):
                return "BUKAN_MILIK"
            if sql("SELECT 1 FROM langganan_peristiwa WHERE id=%s", (pid,)).fetchone():
                return "ULANGAN"
            sql("INSERT INTO langganan_peristiwa VALUES(%s,%s,%s)", (pid, jenis, time.time()))
            ms = _ms(p.get("created_at"))
            if ms < terakhir:
                return "USANG"
            hasil = putuskan(
                jenis, obj if obj is langganan else langganan, sampai, time.time(), tenggang
            )
            if hasil is None:
                return "DIABAIKAN"
            sql(
                "UPDATE langganan SET status=%s,sampai=%s,sub_id=%s,peristiwa_ms=%s WHERE tenant_id=%s",
                (*hasil, sid or sub_id, ms, bot.TENANT),
            )
        return "DITERAPKAN"

    @app.post(RUTE)
    async def creem(request: Request):
        mentah = await request.body()
        if not sah(mentah, request.headers.get("creem-signature", ""), rahasia):
            raise HTTPException(401, "tanda tangan tidak sah")
        try:
            return {"status": terapkan(json.loads(mentah))}
        except (ValueError, AttributeError, TypeError):
            raise HTTPException(400, "muatan tidak sah") from None

    @app.get("/v31/langganan")
    def keadaan(x_api_key: str = Header("")):
        kunci_admin = os.getenv("ADMIN_API_KEY", "")
        if not kunci_admin or not hmac.compare_digest(x_api_key.encode(), kunci_admin.encode()):
            raise HTTPException(401, "kunci tidak dikenal")
        status, sampai = baca()[:2]
        return {"status": status, "sampai": sampai, "aktif": time.time() < sampai}

    @app.middleware("http")
    async def kunci(request: Request, lanjut):
        tulis = request.method not in (
            "GET",
            "HEAD",
            "OPTIONS",
        ) and not (request.url.path.startswith(BEBAS) or aksi_baca(request.url.path))
        if tulis and time.time() >= baca()[1]:
            return JSONResponse({"detail": "Langganan berakhir: mode baca-saja"}, status_code=402)
        return await lanjut(request)

