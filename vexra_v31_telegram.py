"""Kanal Telegram untuk bot VEXRA, dua arah, memakai SATU jalur logika yang sama dengan WhatsApp.

Prinsip: tidak ada mesin percakapan kedua. Pembeli Telegram diberi id ``tg_<chat_id>`` dan pesannya diubah
ke bentuk pesan WhatsApp (id, from, type, text/image/...), lalu masuk ke jalur yang sama (``wa_pending`` ->
``safe_handle`` -> ``handle`` -> ``process``). Balasan keluar lewat ``wa_post`` yang mengenali awalan ``tg_`` dan
meneruskannya ke Bot API. Karena itu negosiasi, penawaran, invois, bukti bayar, Billplz, tindak lanjut, kotak
keluar, perintah admin, dan pelunasan bank memakai kode yang persis sama untuk kedua kanal.

Modul ini murni (tanpa impor dari modul bot) agar tidak ada impor melingkar.

Variabel lingkungan:
  TELEGRAM_BOT_TOKEN        token dari @BotFather (kosong = kanal Telegram mati, WhatsApp tetap jalan)
  TELEGRAM_WEBHOOK_SECRET   rahasia webhook, 16-256 karakter [A-Za-z0-9_-]; wajib di produksi
  ADMIN_TELEGRAM_IDS        id numerik pengguna Telegram yang menjadi administrator, dipisahkan koma
  TELEGRAM_API_URL          bawaan https://api.telegram.org
Acuan: https://core.telegram.org/bots/api (sendMessage, sendDocument, sendChatAction, getFile, setWebhook).
"""

import os
import re
import asyncio
import mimetypes
from typing import Any, Dict, List, Optional, Tuple

AWALAN = "tg_"
BATAS_TEKS = 4096
BATAS_UNDUH = 10_000_000  # sama dengan batas media WhatsApp di bot
BATAS_CALLBACK = 64  # byte, batas Bot API untuk callback_data
_RAHASIA = re.compile(r"^[A-Za-z0-9_-]{16,256}$")


OVERRIDE: dict = {}  # diisi dari Setelan web (vexra_v31_setelan.terapkan): token, rahasia, admin


def token() -> str:
    """Satu sumber token untuk seluruh kode; TELEGRAM_TOKEN adalah nama lama konektor kanal."""
    return (OVERRIDE.get("token") or os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("TELEGRAM_TOKEN") or "").strip()


def rahasia() -> str:
    return (OVERRIDE.get("rahasia") or os.getenv("TELEGRAM_WEBHOOK_SECRET", "")).strip()


def api() -> str:
    return os.getenv("TELEGRAM_API_URL", "https://api.telegram.org").strip().rstrip("/")


def aktif() -> bool:
    return bool(token())


def rahasia_sah(nilai: str) -> bool:
    return bool(_RAHASIA.match(nilai or ""))


def admin_ids() -> set:
    return {AWALAN + x for x in re.split(r"[,\s]+", os.getenv("ADMIN_TELEGRAM_IDS", "")) if x.isdigit()} | {AWALAN + x for x in OVERRIDE.get("admin", [])}


def untuk_tg(tujuan: Any) -> bool:
    """True bila tujuan adalah pembeli/administrator Telegram (``tg_<angka>``)."""
    return bool(re.fullmatch(AWALAN + r"\d{1,20}", str(tujuan or "")))


def rujukan(tujuan: Any) -> Any:
    """chat_id untuk konektor satu arah: tg_<angka> -> angka; selain itu (mis. @kanal, angka mentah) apa adanya."""
    return chat_id(tujuan) if untuk_tg(tujuan) else tujuan


def chat_id(tujuan: str) -> int:
    if not untuk_tg(tujuan):
        raise ValueError("bukan id Telegram")
    return int(str(tujuan)[len(AWALAN):])


def _potong_byte(s: str, n: int) -> str:
    return s.encode("utf-8")[:n].decode("utf-8", "ignore")


def pecah(teks: str, maks: int = BATAS_TEKS) -> List[str]:
    """Memecah teks panjang pada baris/spasi agar tiap bagian muat dalam satu pesan Telegram."""
    teks = str(teks or "")
    if not teks.strip():
        return []
    out: List[str] = []
    while len(teks) > maks:
        i = max(teks.rfind("\n", 0, maks), teks.rfind(" ", 0, maks))
        i = i if i > maks // 2 else maks
        out.append(teks[:i].rstrip())
        teks = teks[i:].lstrip("\n ")
    if teks.strip():
        out.append(teks)
    return out


#  ---- masuk: update Telegram -> pesan berbentuk WhatsApp ----
def _perintah(t: str) -> str:
    """'/net@NamaBot x' -> '/net x'; '/start' -> 'hai' (tombol Mulai di Telegram)."""
    if not t.startswith("/"):
        return t
    kepala, _, sisa = t.partition(" ")
    kepala = kepala.partition("@")[0]
    if kepala.lower() == "/start":
        return ("hai " + sisa.strip()).strip()
    return (kepala + " " + sisa).strip()


def ke_pesan(update: Dict[str, Any]) -> Optional[Tuple[Dict[str, Any], str, str]]:
    """Mengubah satu update menjadi (pesan_bentuk_WA, nama, id_callback) atau None bila diabaikan.

    Hanya obrolan pribadi yang dilayani: grup/kanal ditolak sehingga id obrolan selalu positif dan sama
    dengan id pengguna.
    """
    if not isinstance(update, dict) or not isinstance(update.get("update_id"), int):
        return None
    uid = f"{AWALAN}{update['update_id']}"
    cb = update.get("callback_query")
    if isinstance(cb, dict):
        pesan = cb.get("message") or {}
        asal = cb.get("from") or {}
        chat = pesan.get("chat") or {}
        data = cb.get("data")
        if chat.get("type") != "private" or not isinstance(asal.get("id"), int) or not data:
            return None
        nama = " ".join(x for x in (asal.get("first_name"), asal.get("last_name")) if x)
        return (
            {
                "id": uid,
                "from": f"{AWALAN}{chat['id']}",
                "type": "interactive",
                "interactive": {"button_reply": {"id": str(data), "title": str(data)}},
            },
            nama,
            str(cb.get("id", "")),
        )
    msg = update.get("message")
    if not isinstance(msg, dict):
        return None
    chat, asal = msg.get("chat") or {}, msg.get("from") or {}
    if chat.get("type") != "private" or asal.get("is_bot") or not isinstance(chat.get("id"), int):
        return None
    nama = " ".join(x for x in (asal.get("first_name"), asal.get("last_name")) if x)
    m: Dict[str, Any] = {"id": uid, "from": f"{AWALAN}{chat['id']}"}
    if isinstance(msg.get("text"), str):
        m.update(type="text", text={"body": _perintah(msg["text"])})
    elif msg.get("photo"):
        besar = max(msg["photo"], key=lambda p: (p.get("file_size") or 0, p.get("width") or 0))
        m.update(type="image", image={"id": "tgf:" + besar["file_id"], "caption": msg.get("caption", "")})
    elif isinstance(msg.get("document"), dict):
        m.update(
            type="document",
            document={"id": "tgf:" + msg["document"]["file_id"], "caption": msg.get("caption", "")},
        )
    elif msg.get("voice") or msg.get("audio") or msg.get("video_note"):
        a = msg.get("voice") or msg.get("audio") or msg.get("video_note")
        fid = a.get("file_id") if isinstance(a, dict) else None
        m.update(type="audio", audio={"id": "tgf:" + fid} if fid else {})
    elif isinstance(msg.get("venue"), dict):
        v = msg["venue"]
        m.update(type="location", location={"address": v.get("address", ""), "name": v.get("title", "")})
    elif isinstance(msg.get("location"), dict):
        lo = msg["location"]
        m.update(type="location", location={"address": f"{lo.get('latitude')},{lo.get('longitude')}"})
    else:
        return None
    return m, nama, ""


#  ---- keluar: badan pesan berbentuk WhatsApp -> panggilan Bot API ----
async def panggil(metode: str, data: Optional[dict] = None, files: Optional[dict] = None) -> Tuple[int, dict]:
    import httpx

    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(f"{api()}/bot{token()}/{metode}", json=None if files else data, data=data if files else None, files=files)
    try:
        j = r.json()
    except ValueError:
        j = {}
    return r.status_code, j if isinstance(j, dict) else {}


def _teks_templat(t: dict) -> str:
    """Telegram tidak mengenal templat Meta: pakai teks dari TELEGRAM_TEMPLATE_TEXT_<NAMA> bila ada."""
    nama = str(t.get("name", ""))
    isi = os.getenv("TELEGRAM_TEMPLATE_TEXT_" + re.sub(r"\W", "_", nama).upper(), "")
    par = [p.get("text", "") for c in t.get("components", []) for p in c.get("parameters", [])]
    if isi:
        for i, x in enumerate(par, 1):
            isi = isi.replace("{" + str(i) + "}", str(x))
        return isi
    return " ".join(x for x in par if x) or nama


def rancang(body: Dict[str, Any]) -> List[Tuple[str, dict]]:
    """Daftar (metode, muatan) untuk satu badan pesan WA. Kosong bila tidak ada yang bisa dikirim."""
    cid = chat_id(body["to"])
    jenis = body.get("type")
    if jenis == "text":
        return [("sendMessage", {"chat_id": cid, "text": t, "link_preview_options": {"is_disabled": True}}) for t in pecah((body.get("text") or {}).get("body", ""))]
    if jenis == "interactive":
        i = body.get("interactive") or {}
        teks = (i.get("body") or {}).get("text", "")
        tombol = [
            [{"text": str(b["reply"]["title"])[:64], "callback_data": _potong_byte(str(b["reply"]["title"]), BATAS_CALLBACK)}]
            for b in (i.get("action") or {}).get("buttons", [])
            if b.get("type") == "reply"
        ]
        if not teks.strip():
            return []
        return [("sendMessage", {"chat_id": cid, "text": teks[:BATAS_TEKS], "reply_markup": {"inline_keyboard": tombol}})]
    if jenis == "template":
        return [("sendMessage", {"chat_id": cid, "text": t}) for t in pecah(_teks_templat(body.get("template") or {}))]
    return []


async def kirim(body: Dict[str, Any]) -> Tuple[bool, bool]:
    """Mengirim satu badan pesan ke Telegram. Kembalian: (berhasil, permanen_gagal).

    Percobaan ulang untuk 429/5xx/jaringan dilakukan pemanggil (wa_post) agar kotak keluar bersama dipakai.
    """
    if not token():
        return False, True
    try:
        langkah = rancang(body)
    except (ValueError, KeyError, TypeError):
        return False, True
    if not langkah:
        return True, False
    for metode, isi in langkah:
        try:
            st, j = await panggil(metode, isi)
        except Exception:
            return False, False
        if st == 429:
            await asyncio.sleep(min(30, int((j.get("parameters") or {}).get("retry_after", 1)) + 1))
            return False, False
        if st >= 500:
            return False, False
        if st >= 300:
            return False, True  # 400/403 (bot diblokir)/404: percobaan ulang tidak berguna
    return True, False


async def mengetik(tujuan: str) -> None:
    """Indikator 'sedang mengetik' (pengganti tanda dibaca WhatsApp). Kegagalan tidak penting."""
    if not (token() and untuk_tg(tujuan)):
        return
    try:
        await panggil("sendChatAction", {"chat_id": chat_id(tujuan), "action": "typing"})
    except Exception:
        pass


async def jawab_callback(cb_id: str) -> None:
    """Menutup indikator muat pada tombol yang ditekan."""
    if cb_id and token():
        try:
            await panggil("answerCallbackQuery", {"callback_query_id": cb_id})
        except Exception:
            pass


async def kirim_dokumen(tujuan: str, path: str) -> bool:
    if not (token() and untuk_tg(tujuan) and path.endswith(".pdf")):
        return False
    try:
        with open(path, "rb") as fh:
            st, _ = await panggil(
                "sendDocument",
                {"chat_id": chat_id(tujuan)},
                {"document": (os.path.basename(path), fh, "application/pdf")},
            )
    except Exception:
        return False
    return st < 300


async def kirim_foto(tujuan: str, data: bytes, keterangan: str = "") -> bool:
    if not (token() and untuk_tg(tujuan) and data):
        return False
    try:
        st, _ = await panggil(
            "sendPhoto",
            {"chat_id": chat_id(tujuan), "caption": keterangan[:1000]},
            {"photo": ("produk.jpg", data, "image/jpeg")},
        )
    except Exception:
        return False
    return st < 300


async def unduh(file_id: str) -> Tuple[bytes, str]:
    """Mengunduh media masuk (batas 10 MB, diukur dari isi sebenarnya) -> (isi, mime)."""
    import httpx

    st, j = await panggil("getFile", {"file_id": file_id})
    hasil = j.get("result") or {}
    if st >= 300 or not hasil.get("file_path") or int(hasil.get("file_size") or 0) > BATAS_UNDUH:
        raise ValueError("berkas terlalu besar atau tidak tersedia")
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{api()}/file/bot{token()}/{hasil['file_path']}")
    if r.status_code >= 300 or len(r.content) > BATAS_UNDUH:
        raise ValueError("berkas ditolak")
    mime = mimetypes.guess_type(hasil["file_path"])[0] or "image/jpeg"
    return r.content, mime


async def pasang_webhook(url_publik: str) -> Tuple[bool, str]:
    """Mendaftarkan webhook ke Telegram dengan rahasia dan hanya jenis update yang dipakai bot."""
    if not token():
        return False, "TELEGRAM_BOT_TOKEN kosong"
    if not rahasia_sah(rahasia()):
        return False, "TELEGRAM_WEBHOOK_SECRET harus 16-256 karakter [A-Za-z0-9_-]"
    if not url_publik.startswith("https://"):
        return False, "URL publik harus https"
    st, j = await panggil(
        "setWebhook",
        {
            "url": url_publik.rstrip("/") + "/webhook/telegram",
            "secret_token": rahasia(),
            "allowed_updates": ["message", "callback_query"],
            "drop_pending_updates": False,
        },
    )
    return st < 300 and bool(j.get("ok")), str(j.get("description", st))


async def periksa() -> str:
    """Status token untuk /diag: TIADA / OK / GAGAL <kode>."""
    if not token():
        return "TIADA"
    try:
        st, j = await panggil("getMe")
    except Exception as e:
        return "GAGAL " + type(e).__name__
    return "OK" if st < 300 and j.get("ok") else f"GAGAL {st}"

