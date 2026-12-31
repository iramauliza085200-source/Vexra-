"""Enkripsi kolom (AES-256-GCM). FIELD_KEY = base64 dari 32 byte acak. Kosong: nilai disimpan apa adanya.
Rotasi: FIELD_KEY_LAMA = kunci lama (pisahkan koma) yang masih boleh MEMBACA; menulis selalu dengan FIELD_KEY.
Data lama dipindahkan dengan vexra_v31_putar_kunci.py."""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def _kunci():
    k = os.getenv("FIELD_KEY", "")
    return AESGCM(base64.b64decode(k)) if k else None


def _lama() -> list:
    return [AESGCM(base64.b64decode(k.strip())) for k in os.getenv("FIELD_KEY_LAMA", "").split(",") if k.strip()]


def _aad() -> bytes:
    return (os.getenv("VEXRA_TENANT") or os.getenv("WA_PHONE_NUMBER_ID") or "default").encode()


def sandi(teks: str) -> str:
    k = _kunci()
    if not k or not teks or teks.startswith("enc1:"):
        return teks
    n = os.urandom(12)
    return "enc1:" + base64.b64encode(n + k.encrypt(n, teks.encode(), _aad())).decode()


def buka(nilai: str) -> str:
    if not nilai or not nilai.startswith("enc1:"):
        return nilai  # baris lama sebelum enkripsi
    k = _kunci()
    if not k:
        raise ValueError("FIELD_KEY diperlukan untuk membaca data terenkripsi")
    b = base64.b64decode(nilai[5:])
    for kunci in (k, *_lama()):
        try:
            return kunci.decrypt(b[:12], b[12:], _aad()).decode()
        except InvalidTag:
            continue
    raise InvalidTag("tidak ada kunci yang cocok; periksa FIELD_KEY dan FIELD_KEY_LAMA")


def kunci_aktif(nilai: str) -> bool:
    """True bila nilai sudah tersandi dengan FIELD_KEY yang sekarang."""
    k = _kunci()
    if not k or not nilai.startswith("enc1:"):
        return False
    b = base64.b64decode(nilai[5:])
    try:
        k.decrypt(b[:12], b[12:], _aad())
    except InvalidTag:
        return False
    return True

