"""Satu niat, satu kali jalan: header Idempotency-Key untuk aksi tulis (draf IETF httpapi-idempotency-key-header).

Kirim ulang sesudah selesai memutar ulang jawaban asli. Jawaban disimpan 24 jam, dimampatkan dan disandikan
AES-256-GCM dengan kunci turunan (HKDF) dari Idempotency-Key. Server hanya menyimpan hash kunci itu, jadi isi
database saja tidak bisa membukanya. Aksi penghasil rahasia sekali tampil dan jawaban terlalu besar tidak disimpan
(balasan ULANG). Ganti peran = tidak bisa diputar ulang. Galat di tengah: kunci tetap tertahan 24 jam.
Acuan: draft-ietf-httpapi-idempotency-key-header; RFC 5869 (HKDF); NIST SP 800-38D (GCM).
"""

import asyncio
import hashlib
import hmac
import json
import os
import zlib

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.encoders import jsonable_encoder

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi

v.sql(
    "CREATE TABLE IF NOT EXISTS web_sekali(tenant_id TEXT, pemakai TEXT, kunci TEXT, sidik TEXT NOT NULL,"
    " selesai INTEGER NOT NULL DEFAULT 0, dibuat TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(tenant_id,pemakai,kunci))"
)
migrasi.naik(v._db, "007_sekali_jawaban")
#  aksi yang jawabannya memuat rahasia sekali tampil: jangan pernah disimpan
TANPA_SIMPAN = frozenset({"mfa_enroll", "hook_simpan", "kunci_buat", "voucher_terbit", "agen_daftarkan"})
BATAS_SIMPAN = 256 * 1024
ULANG = "Sudah diproses sebelumnya, tidak dijalankan lagi. Periksa daftarnya."


def _sandi(kunci: str, baris: tuple, peran: str) -> AESGCM:
    info = json.dumps(["vexra-sekali", baris[0], baris[1], peran]).encode()
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(kunci.encode()))


def _bungkus(sandi: AESGCM, action: str, body: dict):
    """Teks sandi untuk disimpan, atau None bila jawaban tidak boleh atau tidak bisa disimpan."""
    if action in TANPA_SIMPAN:
        return None
    try:
        isi = json.dumps(jsonable_encoder(body), allow_nan=False).encode()
    except (TypeError, ValueError):
        return None
    if len(isi) > BATAS_SIMPAN:
        return None
    n = os.urandom(12)
    return (n + sandi.encrypt(n, zlib.compress(isi), action.encode())).hex()


def _putar(sandi: AESGCM, action: str, jawab):
    try:
        b = bytes.fromhex(jawab)
        return json.loads(zlib.decompress(sandi.decrypt(b[:12], b[12:], action.encode())))
    except Exception:  # belum disimpan, peran berubah, atau data rusak: jangan jalankan ulang
        return {"result": ULANG}


def _klaim(baris: tuple, sidik: str, sandi: AESGCM, action: str):
    v.sql("DELETE FROM web_sekali WHERE dibuat < now() - interval '24 hours'")
    if v.sql("INSERT INTO web_sekali(tenant_id,pemakai,kunci,sidik) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING", (*baris, sidik)).rowcount:
        return None
    lama = v.sql("SELECT sidik,selesai,jawab FROM web_sekali WHERE tenant_id=%s AND pemakai=%s AND kunci=%s", baris).fetchone()
    if not lama:
        return 409, {"error": "permintaan yang sama sedang diproses"}
    if lama[0] != sidik:
        return 422, {"error": "kunci yang sama dipakai untuk isi berbeda"}
    if lama[1]:
        return 200, _putar(sandi, action, lama[2])
    return 409, {"error": "permintaan yang sama belum ada hasilnya; periksa daftarnya sebelum mengulang"}


async def jalankan(kunci: str, pemakai: str, peran: str, action: str, data: dict, kerja) -> tuple:
    if not 16 <= len(kunci) <= 128:
        return 400, {"error": "Idempotency-Key 16-128 karakter"}
    baris = (v.TENANT, pemakai, hashlib.sha256(kunci.encode()).hexdigest())
    sidik = hmac.new(kunci.encode(), json.dumps([action, data], sort_keys=True).encode(), hashlib.sha256).hexdigest()
    sandi = _sandi(kunci, baris, peran)
    jawab = await asyncio.to_thread(_klaim, baris, sidik, sandi, action)
    if jawab:
        return jawab
    code, body = await kerja()
    syarat = " WHERE tenant_id=%s AND pemakai=%s AND kunci=%s"
    if code == 200:
        await asyncio.to_thread(v.sql, "UPDATE web_sekali SET selesai=1, jawab=%s" + syarat,
                                (_bungkus(sandi, action, body), *baris))
    else:
        await asyncio.to_thread(v.sql, "DELETE FROM web_sekali" + syarat, baris)
    return code, body

