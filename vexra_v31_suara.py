"""Voice note -> teks lewat endpoint transkripsi kompatibel OpenAI (POST /v1/audio/transcriptions).
ENV: STT_URL (wajib https), STT_KEY (atau STT_KEY_FILE), STT_MODEL (default whisper-1), STT_LANG (opsional, mis. id/ms).
Hasil transkripsi adalah data tak tepercaya, diperlakukan sama seperti teks yang diketik pembeli.
Tanpa konfigurasi: aktif() False dan pemanggil menyerahkan VN ke staf, tidak pernah membuangnya."""

import os
import re

import httpx

BATAS_BYTE = 10_000_000
MAKS_TEKS = 1000
EKSTENSI = {
    "audio/ogg": "ogg",
    "audio/opus": "ogg",
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
    "audio/aac": "m4a",
    "audio/x-m4a": "m4a",
    "audio/amr": "amr",
    "audio/webm": "webm",
    "audio/wav": "wav",
    "video/mp4": "mp4",
}


def url() -> str:
    return os.getenv("STT_URL", "").strip()


def aktif() -> bool:
    return url().startswith("https://") and bool(os.getenv("STT_KEY"))


def mime_dasar(mime: str) -> str:
    return str(mime or "audio/ogg").split(";")[0].strip().lower() or "audio/ogg"


def nama_berkas(mime: str) -> str:
    return "vn." + EKSTENSI.get(mime_dasar(mime), "ogg")


def bersihkan(teks) -> str:
    """Buang karakter kontrol, rapikan spasi, batasi panjang."""
    t = re.sub(r"[\x00-\x1f\x7f]+", " ", str(teks or ""))
    return " ".join(t.split())[:MAKS_TEKS]


async def panggil(data: bytes, mime: str) -> str:
    form = {"model": os.getenv("STT_MODEL", "whisper-1"), "response_format": "json"}
    if os.getenv("STT_LANG"):
        form["language"] = os.getenv("STT_LANG")
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(
            url(),
            headers={"Authorization": "Bearer " + os.environ["STT_KEY"]},
            files={"file": (nama_berkas(mime), data, mime_dasar(mime))},
            data=form,
        )
    if r.status_code >= 300:
        raise ValueError(f"STT ditolak {r.status_code}")
    return str(r.json().get("text", ""))


async def transkrip(data: bytes, mime: str) -> str:
    if not aktif():
        raise RuntimeError("STT belum dikonfigurasi")
    if not data or len(data) > BATAS_BYTE:
        raise ValueError("berkas VN kosong atau terlalu besar")
    return bersihkan(await panggil(data, mime))

