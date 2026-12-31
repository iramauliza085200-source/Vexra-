"""vexra_v31_manusiawi.py - AI penjual setara manusia: cermin gaya pelanggan, hitungan uang diputus mesin, klaim diperiksa.
Murni fungsi (tanpa DB/jaringan/LLM). Tes: python test_manusiawi.py
Dasar data (sumber tingkat-1, dicek 20 Des 2026):
 - Taylor & Thomas 2008 (Negotiation & Conflict Mgmt Research 1(3)): negosiasi sukses punya Linguistic Style Matching lebih tinggi.
 - Ireland & Henderson 2014 (NCMR 7(1)): kecocokan gaya AWAL memprediksi interaksi positif; kecocokan tinggi sepanjang waktu
   membuat fokus tugas turun dan impasse naik -> cermin penuh di 4 giliran pertama, lalu 0.75 dan SELALU bawa ke langkah berikut.
 - Faratin, Sierra & Jennings 1998 (Robotics & Autonomous Systems 24): konsesi a(t)=(t/T)^(1/beta); beta<1 = Boulware (tahan), beta>1 = Conceder.
20 ide: 1 gaya_dna  2 kekuatan_cermin  3 norm_slang  4 parse_budget  5 mampu_beli  6 opsi_sesuai_bajet  7 periksa_klaim(tier)
 8 periksa_klaim(mampu)  9 tukar_konsesi  10 sinyal_beli  11 redakan  12 bukti_sosial  13 terlalu_mirip  14 pecah_gelembung
 15 jeda_mengetik  16 ingat_fakta  17 mode_malam  18 jam_aktif  19 selamatkan_deal  20 langkah_kecil"""

import re
import statistics
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

MYT = timezone(timedelta(hours=8))
FORMAL = {"saya", "anda", "tuan", "puan", "encik", "cik", "mohon", "sila", "terima", "kasih", "bapak", "ibu", "apakah",
          "bolehkah", "dapatkah", "harap", "selamat", "kindly", "regards", "please", "would", "could"}
SANTAI = {"je", "jer", "la", "lah", "nak", "x", "tak", "ade", "ape", "bos", "bro", "sis", "gak", "nggak", "dong", "deh",
          "sih", "banget", "aja", "wkwk", "haha", "kot", "mcm", "sy", "utk", "dgn", "tq", "lu", "gw", "aku", "kau", "bhai"}
DIRI = ("saya", "sy", "aku", "gw", "gue", "i", "kami")
SAPA = ("bos", "boss", "bro", "sis", "abang", "kak", "encik", "tuan", "puan", "bapak", "pak", "bu", "ibu", "cik")
SLANG = {"ape": "apa", "ade": "ada", "x": "tak", "xde": "tiada", "takde": "tiada", "je": "saja", "jer": "saja", "mcm": "macam",
         "tgk": "tengok", "sy": "saya", "utk": "untuk", "dgn": "dengan", "tq": "terima kasih", "brp": "berapa", "brapa": "berapa",
         "bal": "bale", "kurg": "kurang", "mura": "murah", "gak": "tidak", "nggak": "tidak", "bru": "baru", "dah": "sudah"}
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
TAWA = re.compile(r"\b(wk(wk)+|haha+|hehe+|lol)\b", re.I)


def _kata(t):
    return re.findall(r"[a-z']+", (t or "").lower())


def norm_slang(t):  # ide 3: untuk membaca maksud (bukan untuk membalas)
    return " ".join(SLANG.get(w, w) for w in _kata(t))


def _skor_satu(t):
    w = _kata(t)
    f, s = sum(x in FORMAL for x in w), sum(x in SANTAI for x in w)
    huruf = [c for c in (t or "") if c.isalpha()]
    s += bool(huruf) and t == t.lower() and "." not in t and "," not in t  # tanpa huruf besar dan tanda baca
    s += bool(EMOJI.search(t or "")) + bool(TAWA.search(t or ""))
    f += bool(re.search(r"[A-Z][a-z]+.*[.!?]\s*$", t or ""))
    return max(0.0, min(1.0, 0.5 + 0.2 * f - 0.2 * s))


def gaya_dna(pesan):  # ide 1: sidik jari gaya dari pesan pelanggan (EWMA, pesan terbaru lebih berbobot)
    pesan = [p for p in pesan[-8:] if p and p.strip()]
    if not pesan:
        return {"registri": "semi", "formal": 0.5, "diri": "", "sapaan": "", "median_kata": 8, "emoji": False, "giliran": 0}
    f = 0.5
    for p in pesan:
        f = 0.5 * f + 0.5 * _skor_satu(p)
    semua = [w for p in pesan for w in _kata(p)]
    diri = next((w for w in semua if w in DIRI), "")
    sapa = next((w for w in reversed(semua) if w in SAPA), "")
    berat = sum(w in SANTAI for w in semua) >= max(2, 0.25 * len(semua))
    reg = "slang_berat" if berat and f < 0.35 else "formal" if f >= 0.65 else "santai" if f < 0.4 else "semi"
    return {"registri": reg, "formal": round(f, 2), "diri": diri, "sapaan": sapa,
            "median_kata": int(statistics.median(len(_kata(p)) or 1 for p in pesan)),
            "emoji": any(EMOJI.search(p) for p in pesan), "giliran": len(pesan)}


def kekuatan_cermin(giliran):  # ide 2: data Ireland & Henderson 2014
    return 1.0 if giliran <= 4 else 0.75


_FORMALKAN = [(r"\bawak\b", "anda"), (r"\bkau\b", "anda"), (r"\bnak\b", "hendak"), (r"\bje\b|\bjer\b", "sahaja"),
              (r"\btak\b", "tidak"), (r"\bboleh la\b", "boleh"), (r"\bok\b", "baik")]
_SANTAIKAN = [(r"\banda\b", "awak"), (r"\bsahaja\b", "je"), (r"\btidak\b", "tak"), (r"\bhendak\b", "nak"), (r"\bbaik,", "ok,")]


def selaraskan(teks, g):  # ide 1b: adaptor registri deterministik (jalur tanpa LLM); angka tidak pernah berubah
    if not g or g.get("registri") == "semi":
        return teks
    aturan = _FORMALKAN if g["registri"] == "formal" else _SANTAIKAN
    out = teks
    for rx, ganti in aturan:
        out = re.sub(rx, lambda m, x=ganti: x.capitalize() if m.group(0)[0].isupper() else x, out, flags=re.I)
    return out if re.findall(r"\d+(?:[.,]\d+)?", out) == re.findall(r"\d+(?:[.,]\d+)?", teks) else teks


def parse_budget(text):  # ide 4
    t = (text or "").lower().replace(",", ".")
    m = re.search(r"\b(?:modal|budget|bajet|duit|dana)\b\D{0,14}?(?:rm|rp|myr)?\s*(\d+(?:\.\d+)?)\s*(rb|ribu|k)?\b", t) or \
        re.search(r"\b(?:rm|myr|rp)\s*(\d+(?:\.\d+)?)\s*(rb|ribu|k)?\s*(?:je|jer|saja|sahaja|aja|only)\b", t) or \
        re.search(r"\b(\d+(?:\.\d+)?)\s*(rb|ribu|k)?\s*(?:ringgit|rm)\s*(?:je|jer|saja|sahaja|aja)?\b", t)
    if not m:
        return None
    x = float(m.group(1)) * (1000 if m.group(2) else 1)
    return x if 0 < x <= 10_000_000 else None


def mampu_beli(budget, katalog, tiers, total_fn=None):  # ide 5: aritmetika uang bukan urusan LLM
    """katalog {kode: {price, stok}}; total_fn(kode, qty) -> total nyata (bila ada); tiers ((min_qty, pct), ...).
    Pencarian biner per segmen tier (total naik monoton di dalam satu segmen): sedikit panggilan total_fn, tanpa menyisir 1..stok."""
    def hit(k, x):
        cache = {}

        def total(q):
            if q not in cache:
                if total_fn:
                    cache[q] = total_fn(k, q)
                else:
                    p = next((p for n, p in sorted(tiers, reverse=True) if q >= n), 0.0)
                    cache[q] = round(x["price"] * q * (1 - p), 2)
            return cache[q]

        stok = min(int(x["stok"]), 10_000)
        batas = sorted({1, *[n for n, _ in tiers if 1 < n <= stok]}) + [stok + 1]
        maks = 0
        for a, b in zip(batas, batas[1:]):
            lo, hi = a, min(b - 1, stok)
            if lo > hi or total(lo) > budget + 1e-9:
                continue
            while lo < hi:
                mid = (lo + hi + 1) // 2
                lo, hi = (mid, hi) if total(mid) <= budget + 1e-9 else (lo, mid - 1)
            maks = max(maks, lo)
        satu = total(1)
        return {"maks_unit": maks, "harga_1_unit": satu, "kurang_untuk_1": round(max(0.0, satu - budget), 2),
                "total_maks": total(maks) if maks else 0.0}

    return {k: hit(k, x) for k, x in katalog.items()}


def opsi_sesuai_bajet(mampu, budget):  # ide 6: arsitektur pilihan, dua opsi nyata, termahal yang cukup dulu (jangkar jujur)
    ada = sorted(((k, v) for k, v in mampu.items() if v["maks_unit"] > 0), key=lambda kv: -kv[1]["harga_1_unit"])
    return [{"produk": k, "unit": v["maks_unit"], "total": v["total_maks"], "sisa_bajet": round(budget - v["total_maks"], 2)}
            for k, v in ada[:2]]


def periksa_klaim(teks, tiers, mampu=None):  # ide 7 dan 8: hubungan antar angka, bukan sekadar himpunan angka
    sah = {(int(n), round(p * 100)) for n, p in tiers}
    for kal in re.split(r"(?<=[.!?\n])\s+", teks or ""):
        pasang = re.findall(r"\b(\d+)\s*(?:unit|bale|bal|pcs)\b[^.\n%]{0,40}?(\d+(?:[.,]\d+)?)\s*(?:%|persen|peratus)", kal, re.I)
        if not pasang and len(re.findall(r"%|persen|peratus", kal, re.I)) == 1:  # arah terbalik hanya bila tak ambigu
            pasang = [(y, x) for x, y in re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:%|persen|peratus)[^.\n]{0,30}?\b(\d+)\s*(?:unit|bale|bal|pcs)\b", kal, re.I)]
        for a, b in pasang:
            if (int(a), round(float(b.replace(",", ".")))) not in sah:
                tabel = ", ".join(f"{n} unit {round(p * 100)}%" for n, p in sorted(tiers))
                return f"pasangan unit-diskon {a} unit/{b}% salah; yang sah: {tabel}"
        if mampu:
            for n in re.findall(r"\b(?:boleh|mampu|dapat|cukup)\s+(?:untuk\s+)?(?:beli|ambil)\s+(\d+)\s*(?:unit|bale)", kal, re.I):
                g = re.search(r"\bgr(?:ed|ade)\s*([A-Za-z0-9_]+)", kal, re.I)
                k = g.group(1).upper() if g and g.group(1).upper() in mampu else None
                batas = mampu[k]["maks_unit"] if k else max(v["maks_unit"] for v in mampu.values())
                if int(n) > batas:
                    return f"klaim mampu beli {n} unit salah: batas hitungan mesin {batas} unit" + (f" untuk Gred {k}" if k else "")
    return ""


def tukar_konsesi(ronde):  # ide 9: setiap konsesi harga dibalas komitmen (Faratin: perilaku timbal balik)
    return ["jumlah lebih besar", "bayar hari ini", "ambil dua gred sekaligus"][min(max(ronde, 1), 3) - 1]


BELI = re.compile(r"\b(macam mana|cara|nak|mau|ambil|jadi|deal|ok(?:e|ey)?|setuju|bayar|transfer|akaun|rekening|alamat|hantar|kirim|bila sampai|stok ada)\b", re.I)


def sinyal_beli(text):  # ide 10
    return len(BELI.findall(text or "")) + 2 * bool(re.search(r"\b(bayar|transfer|akaun|rekening|alamat)\b", text or "", re.I))


def redakan(emosi):  # ide 11
    return {"marah": "akui kesalahan/kekecewaan dulu satu kalimat, jangan jual, tawarkan staf",
            "ragu": "jangan desak; beri satu bukti nyata (kondisi jujur gred) lalu satu langkah kecil",
            "bergegas": "jawab inti dulu, singkat, tanpa basa-basi"}.get(emosi, "")


def bukti_sosial(n_pesanan_30h):  # ide 12: hanya angka nyata dari buku
    return f"boleh sebut tepat: {n_pesanan_30h} pesanan 30 hari terakhir" if n_pesanan_30h >= 5 else "dilarang menyebut jumlah pembeli/popularitas"


def terlalu_mirip(teks, sebelumnya, ambang=0.82):  # ide 13: anti pengulangan isi, bukan hanya 4 kata pembuka
    return any(SequenceMatcher(None, (teks or "").lower(), (t or "").lower()).ratio() >= ambang for t in sebelumnya[-6:])


def pecah_gelembung(teks, maks_kata):  # ide 14: gelembung ikut panjang pelanggan; kalimat tidak dipotong tengah
    kal, out, cur = re.split(r"(?<=[.!?])\s+", (teks or "").strip()), [], ""
    for k in kal:
        if cur and len((cur + " " + k).split()) > maks_kata:
            out.append(cur)
            cur = k
        else:
            cur = (cur + " " + k).strip()
    return (out + [cur])[:4] if cur else out[:4]


def jeda_mengetik(teks, g=None):  # ide 15: pengetik cepat (santai) tidak ditunggu lama
    k = 0.8 if g and g.get("registri") in ("santai", "slang_berat") else 1.0
    return round(min(3.5, max(0.6, 0.4 + 0.12 * len((teks or "").split()) * k)), 2)


def ingat_fakta(text):  # ide 16
    t = (text or "").lower()
    f = {}
    if b := parse_budget(text):
        f["bajet"] = b
    if m := re.search(r"\b(\d{1,4})\s*(?:unit|bale|bal)\b", t):
        f["qty"] = int(m.group(1))
    if m := re.search(r"\bgr(?:ed|ade)\s*([abc])\b", t):
        f["gred"] = m.group(1).upper()
    if re.search(r"\b(esok|besok|hari ini|minggu ni|minggu ini|urgent)\b", t):
        f["tenggat"] = "dekat"
    return f


def mode_malam(now):  # ide 17
    h = datetime.fromtimestamp(now, MYT).hour
    return h >= 23 or h < 6


def jam_aktif(stempel):  # ide 18: jam balasan tindak lanjut = jam tersering pelanggan menulis
    jam = [datetime.fromtimestamp(t, MYT).hour for t in stempel[-10:]]
    return int(statistics.median(jam)) if len(jam) >= 3 else None


def selamatkan_deal(budget, lantai_unit):  # ide 19: jangan turun di bawah lantai; ubah bentuk deal
    if budget >= lantai_unit:
        return ""
    return ("bajet di bawah lantai harga: JANGAN diskon di bawah lantai; tawarkan gred lebih murah yang cukup, kuantiti lebih kecil, "
            "atau simpan kontak untuk kabar stok/promo (hanya bila dia setuju)")


def langkah_kecil(tahap):  # ide 20
    return {"": "tanya satu hal: gred atau jumlah", "QUOTE": "minta satu konfirmasi kecil: jumlah unit",
            "NEGOTIATE": "tanya: kalau harga ini cocok, mau diterbitkan invois sekarang?"}.get(tahap, "pastikan satu langkah berikutnya")


def arahan(text, pesan_pelanggan, mampu=None, budget=None, tahap="", ronde=0, now=0, n_pesanan_30h=0, emosi="netral"):
    """Satu kamus untuk STRATEGI di prompt: semua ide yang berupa perilaku."""
    g = gaya_dna(pesan_pelanggan + [text])
    p = {"gaya_pelanggan": g, "kekuatan_cermin": kekuatan_cermin(g["giliran"]),
         "aturan_gaya": ("cerminkan registri, kata ganti diri dan sapaan pelanggan; formal dibalas formal, santai dibalas santai; "
                         "setelah giliran ke-4 tetap bawa ke satu langkah berikutnya"),
         "maks_kata": min(60, max(14, 3 * g["median_kata"] + 6)), "niat_terbaca": norm_slang(text)[:80],
         "langkah_berikut": langkah_kecil(tahap), "bukti_sosial": bukti_sosial(n_pesanan_30h), "konsesi_ditukar_dengan": tukar_konsesi(ronde)}
    if mode_malam(now):
        p["malam"] = "larut malam: maksimal dua kalimat"
    if sinyal_beli(text) >= 2:
        p["sinyal_beli"] = "pelanggan siap: konfirmasi detail terakhir lalu terbitkan invois, jangan menahan dengan diskon baru"
    if r := redakan(emosi):
        p["redakan"] = r
    if budget and mampu:
        p["bajet_pelanggan"] = budget
        tak = [k for k, v in mampu.items() if v["maks_unit"] == 0]
        if len(tak) == len(mampu):
            p["bajet_tak_cukup"] = "bajet tak cukup untuk 1 unit gred apa pun: katakan jujur kurangnya, tawarkan simpan kontak"
        elif tak:
            p["bajet_gred_tak_cukup"] = tak
        if o := opsi_sesuai_bajet(mampu, budget):
            p["opsi_sesuai_bajet"] = o
        if sd := selamatkan_deal(budget, min(v["harga_1_unit"] for v in mampu.values())):
            p["selamatkan_deal"] = sd
        p["hitungan"] = "jumlah unit dan total hanya dari mampu_beli/opsi_sesuai_bajet; jangan hitung sendiri"
    return p

