"""vexra_v31_manusia.py - 10 ide supaya AI penjual terasa seperti manusia. Murni fungsi (tanpa DB/jaringan/LLM),
dipakai vexra_v31_akal. Tes: python test_manusia.py
 1 cermin bahasa+registri (Melayu/Indonesia/English)   6 anti-sapaan & pembuka berulang
 2 kamus singkatan chat (nak, je, ade, x, tq ...)       7 sadar waktu Malaysia (pagi/petang/luar jam)
 3 panjang balasan meniru panjang pelanggan             8 minta gambar/QR: jujur + staf diberi tahu
 4 baca emosi (marah, ragu, teruja, bergegas)           9 jeda mengetik sebanding panjang balasan
 5 satu celah kosong -> satu pertanyaan                 10 lokalisasi Melayu + buang markdown mentah"""

import re
from datetime import datetime, timedelta, timezone
import vexra_v31_manusiawi as MW

MYT = timezone(timedelta(hours=8))
MS = {"nak", "tak", "takde", "xde", "je", "ade", "boleh", "awak", "kita", "la", "lah", "sikit", "macam", "mcm", "tgk", "dah", "x", "kerana", "hantar", "berapa", "murah", "mahal", "kot", "jer", "sy", "utk", "dgn"}
IDN = {"gak", "nggak", "ngga", "banget", "aja", "deh", "dong", "sih", "bisa", "mau", "kamu", "kirim", "karena", "udah", "dikirim", "murah", "gimana", "bagaimana", "tidak", "saya"}
EN = {"the", "is", "how", "much", "price", "can", "send", "please", "want", "need", "you", "pic", "photo", "hello", "hi"}
KAMUS = "nak=mahu, x/tak/takde/xde=tiada, je/jer=sahaja, ade=ada, la/lah=partikel, tq=terima kasih, dgn=dengan, utk=untuk, mcm=macam, tgk=tengok, sy=saya, bale=satu bungkusan stok, hantar kan=hantarkan"
MELAYUKAN = [(r"\bkarena\b", "kerana"), (r"\bmau\b", "nak"), (r"\bbisa\b", "boleh"), (r"\bkirim\b", "hantar"), (r"\bharga standar\b", "harga biasa"), (r"\btidak\b", "tak"), (r"\bsekarang juga\b", "sekarang"), (r"\bAnda\b", "awak"), (r"\banda\b", "awak")]
EMOSI = [
    ("marah", r"marah|kecewa|tipu|scam|teruk|lambat sangat|complain|komplen|bodoh|useless|rubbish"),
    ("bergegas", r"cepat|segera|urgent|sekarang|asap|hari ini|today"),
    ("ragu", r"mahal|nanti|fikir dulu|pikir dulu|tengok dulu|tak pasti|ragu|expensive|think about"),
    ("teruja", r"haha|wah|mantap|best|bagus|nice|great|!!"),
]
MEDIA = re.compile(r"\b(gambar|foto|photo|pic|picture|video|sample|contoh gambar|tengok barang)\b", re.I)
QR = re.compile(r"\b(qr|duitnow|scan)\b", re.I)


def _kata(t):
    return re.findall(r"[a-z']+", (t or "").lower())


def bahasa(text, terakhir=""):
    """Ide 1. 'ms' | 'id' | 'en'; seri -> pakai bahasa pelanggan sebelumnya, lalu Melayu (pasar RM)."""
    w = set(_kata(text))
    n = {"ms": len(w & MS), "id": len(w & IDN), "en": len(w & EN)}
    atas = max(n.values())
    if atas == 0:
        return terakhir if terakhir in n else "ms"
    menang = [k for k, x in n.items() if x == atas]
    return terakhir if terakhir in menang else menang[0]


def emosi(text):
    """Ide 4."""
    t = (text or "").lower()
    return next((k for k, rx in EMOSI if re.search(rx, t)), "netral")


def maks_kata(text):
    """Ide 3. Pelanggan menulis 5 kata -> balasan tidak lebih dari ~20; tidak pernah menyerupai surat."""
    return min(60, max(18, 3 * len(_kata(text))))


def slot_kosong(s):
    """Ide 5. Celah paling penting yang belum diketahui; AI boleh bertanya SATU hal itu saja."""
    if not getattr(s, "grade", None):
        return "gred/jenis bale"
    if not getattr(s, "qty", 0):
        return "jumlah bale"
    return ""


def waktu(now):
    """Ide 7. now = epoch detik."""
    j = datetime.fromtimestamp(now, MYT).hour
    sesi = "pagi" if 5 <= j < 12 else "tengah hari" if 12 <= j < 15 else "petang" if 15 <= j < 19 else "malam"
    return {"sesi": sesi, "luar_jam": j >= 22 or j < 7}


def minta_media(text, buyer):
    """Ide 8. Pemberitahuan ke staf; AI tidak mampu mengirim gambar/QR sendiri dan tidak boleh berpura-pura."""
    a = []
    if MEDIA.search(text or ""):
        a.append(f"{buyer} minta gambar/foto/video barang: kirim manual")
    if QR.search(text or ""):
        a.append(f"{buyer} minta QR bayar: beri QR rasmi manual, jangan biarkan AI mengarang")
    return a


def petunjuk(s, text, h, now, g=None):
    """Dimasukkan ke STRATEGI sistem prompt: semua ide yang berupa arahan perilaku."""
    pernah = any(w == "toko" for w, _ in h)
    p = {
        "bahasa_balas": {"ms": "Melayu Malaysia (kerana, nak, boleh, hantar)", "id": "Indonesia", "en": "English"}[bahasa(text, getattr(s, "lang", ""))]
        + (f", registri {g['registri']} (skor formal {g['formal']}), kata ganti diri '{g['diri'] or 'ikut pelanggan'}', sapaan '{g['sapaan'] or '-'}'" if g else " santai"),
        "kamus_chat": KAMUS,
        "maks_kata": maks_kata(text),
        "emosi_pelanggan": emosi(text),
        "sudah_menyapa": pernah,
        "waktu": waktu(now),
    }
    if k := slot_kosong(s):
        p["celah_kosong_tanya_satu"] = k
    if MEDIA.search(text or "") or QR.search(text or ""):
        p["permintaan_khusus"] = "gambar/QR dikirim staf, bukan kamu: katakan jujur, panggil_staf, lalu satu langkah berguna lain. Jangan ulang harga."
    return p


def giliran(h, text):
    """Riwayat sebagai giliran chat sungguhan (bukan satu blob JSON), berselang-seling user/assistant."""
    out = []
    for w, t in h[-12:]:
        r = "user" if w == "pelanggan" else "assistant"
        if out and out[-1]["role"] == r:
            out[-1]["content"] += "\n" + t
        else:
            out.append({"role": r, "content": t})
    while out and out[0]["role"] != "user":
        out.pop(0)
    if out and out[-1]["role"] == "user":
        out[-1]["content"] += "\n" + text
    else:
        out.append({"role": "user", "content": text})
    return out


def _buka(t, n=4):
    return " ".join(_kata(t)[:n])


def ulang(teks, h):
    """Ide 6. Alasan menolak (string) atau ''."""
    toko = [t for w, t in h if w == "toko"]
    if toko and re.match(r"\s*(terima kasih|thanks|thank you|hai|hi|hello|assalam|salam)", teks, re.I):
        return "pembuka/sapaan berulang: langsung jawab pertanyaan"
    pembuka = _buka(teks)
    if pembuka and any(_buka(t) == pembuka for t in toko[-8:]):
        return "kalimat pembuka sama dengan balasan sebelumnya: tulis ulang dengan isi baru"
    if teks.count("?") > 1:
        return "lebih dari satu pertanyaan: pilih satu"
    return ""


def satu_tanya(teks):
    """Sisakan paling banyak satu kalimat tanya; kalimat tanya berikutnya dibuang (aturan 'maksimal satu pertanyaan')."""
    sudah, baris_jadi = False, []
    for baris in teks.split("\n"):
        sisa = []
        for kalimat in re.split(r"(?<=[.!?])\s+", baris):
            if "?" in kalimat:
                if sudah:
                    continue
                sudah = True
            sisa.append(kalimat)
        baris_jadi.append(" ".join(sisa))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(baris_jadi)).strip()


def rapikan(teks, text, h, g=None):
    """Ide 10. Buang markdown mentah; Melayukan bila pelanggan berbahasa Melayu."""
    teks = re.sub(r"\*\*|__|^#{1,6}\s*|^\s*[-*]\s+", "", teks, flags=re.M).strip()
    teks = satu_tanya(teks)
    k = set(_kata(text))
    if k & MS and not k & IDN:
        for rx, ganti in [r for r in MELAYUKAN if not (g and g.get("registri") in ("formal", "semi") and "Anda" in r[0])]:
            teks = re.sub(rx, lambda m, g=ganti: g.capitalize() if m.group(0)[0].isupper() and g != "awak" else g, teks, flags=re.I)
    return teks


def jeda(jawab):
    """Ide 9. Detik menunggu sebelum kirim: manusia mengetik; dibatasi supaya webhook tidak kedaluwarsa."""
    return min(2.5, 0.35 + 0.025 * len(jawab[0])) if jawab else 0.0

