"""Outbox modul 40: antre -> klaim -> kirim (di luar transaksi) -> catat hasil.
Satu-satunya pengirimnya adalah tugas "sambung" di aplikasi (vexra_v31_sambung.kirim_antrean).
Status: ANTRE, MENGIRIM, COBA_LAGI, TERKIRIM, MATI (gagal tetap), TAK_PASTI (mungkin sudah sampai; diputuskan manusia).
Pesan TAK_PASTI tidak pernah dikirim ulang otomatis, supaya pelanggan tidak menerima dobel."""

import os
import random
import re
import time

MAKS_COBA, DASAR, PLAFON, SEWA = 5, 5, 600, 120


def jeda(coba, acak=random.random):
    """Backoff eksponensial dengan full jitter (detik)."""
    return acak() * min(PLAFON, DASAR * 2**coba)


def nomor(t):
    """Samakan bentuk nomor (+kodenegara...). Yang bukan nomor telepon (mis. BSUID) dibiarkan."""
    s = str(t).strip()
    if not re.fullmatch(r"\+?[\d\s().-]{7,}", s):
        return s
    d = re.sub(r"\D", "", s)
    if d.startswith("00"):
        d = d[2:]
    elif d.startswith("0") and os.getenv("VEXRA_KODE_NEGARA"):
        d = os.environ["VEXRA_KODE_NEGARA"] + d[1:]
    return "+" + d


def rapikan(p):
    """Normalkan semua nomor di permintaan modul 40/61."""
    q = dict(p)
    if "tujuan" in q:
        q["tujuan"] = nomor(q["tujuan"])
    for k in ("repeat", "baru"):
        if k in q:
            q[k] = [nomor(x) for x in q[k]]
    return q


def terapkan_optout(toko, daftar) -> None:
    for t in map(nomor, daftar):
        if not toko.get("optout", t):
            toko.put("optout", t, True)


#  catatan pengirim lama (tanpa "status"): jangan pernah dikirim ulang otomatis
_LAMA = {"GAGAL": "MATI", "OPT_OUT": "MATI", "DICOBA": "TAK_PASTI"}


def status(v):
    if "status" in v:
        return v["status"]
    return _LAMA.get(v.get("hasil"), "TERKIRIM") if v.get("terkirim") else "ANTRE"


AMBANG, ISTIRAHAT = 5, 60


def sekring(c, nama):
    v = c.s.get("sekring", nama, {"gagal": 0, "buka_sampai": 0})
    keadaan = (
        "TERTUTUP" if v["gagal"] < AMBANG else "TERBUKA" if v["buka_sampai"] > c.now else "SETENGAH"
    )
    return keadaan, v


def lapor(c, nama, sukses):
    """Circuit breaker: 5 gagal beruntun membuka; setelah jeda, satu percobaan; sukses menutup."""
    v = sekring(c, nama)[1]
    v = (
        {"gagal": 0, "buka_sampai": 0}
        if sukses
        else {"gagal": v["gagal"] + 1, "buka_sampai": c.now + ISTIRAHAT}
    )
    c.s.put("sekring", nama, v)
    return sekring(c, nama)[0]


def periksa_lingkungan():
    """Periksa lingkungan proses yang SEDANG berjalan."""
    mode, salah = os.getenv("VEXRA_MODE", ""), []
    if mode not in ("sandbox", "staging", "live"):
        return ["VEXRA_MODE harus sandbox/staging/live"]
    db = os.getenv("DATABASE_URL", "").split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    if mode != "live":
        produksi = os.getenv("VEXRA_DB_PRODUKSI")
        if not produksi:
            salah.append("VEXRA_DB_PRODUKSI belum diisi")
        elif db == produksi:
            salah.append("mode uji memakai database produksi")
        if not os.getenv("VEXRA_NOMOR_UJI"):
            salah.append("VEXRA_NOMOR_UJI kosong")
    return salah


def klaim(c, maks=10):
    keadaan, sek = sekring(c, "wa")
    if keadaan == "TERBUKA":
        return []
    mode = os.getenv("VEXRA_MODE", "live")
    uji = {nomor(x) for x in os.getenv("VEXRA_NOMOR_UJI", "").split(",") if x.strip()}
    if keadaan == "SETENGAH":
        maks = 1
    jam = int((c.now / 3600 + float(os.getenv("VEXRA_TZ_JAM", "8"))) % 24)
    ambil = []
    for k, v in c.s.items("outbox"):
        if status(v) == "MENGIRIM" and v["sewa"] < c.now:  # pekerja mati di tengah kirim
            v["status"] = "TAK_PASTI"
            c.s.put("outbox", k, v)
            continue
        if (
            status(v) not in ("ANTRE", "COBA_LAGI")
            or v.get("lagi", 0) > c.now
            or len(ambil) >= maks
        ):
            continue
        if c.s.get("optout", v["tujuan"]):  # opt-out setelah diantrekan
            v["status"] = "MATI"
            v["galat"] = "OPT_OUT"
            c.s.put("outbox", k, v)
            continue
        if not 8 <= jam < 20:
            continue
        if mode != "live" and nomor(v["tujuan"]) not in uji:
            continue  # mode uji: hanya nomor uji
        v.update(status="MENGIRIM", sewa=c.now + SEWA, coba=v.get("coba", 0) + 1)
        c.s.put("outbox", k, v)
        ambil.append(
            {
                "id": k,
                "tujuan": v["tujuan"],
                "teks": v["teks"],
                "template": v.get("template"),
                "coba": v["coba"],
            }
        )
    if ambil and keadaan == "SETENGAH":
        sek["buka_sampai"] = c.now + SEWA
        c.s.put("sekring", "wa", sek)
    return ambil


def catat(c, id, hasil, galat=""):
    v = c.s.get("outbox", id)
    if not v or status(v) != "MENGIRIM":
        return "DIABAIKAN"
    if hasil == "OK":
        v.update(status="TERKIRIM", terkirim=True, waktu_kirim=c.now)
    elif hasil == "ULANG":
        v.update(
            status="MATI" if v["coba"] >= MAKS_COBA else "COBA_LAGI", lagi=c.now + jeda(v["coba"])
        )
    elif hasil in ("MATI", "TAK_PASTI"):
        v["status"] = hasil
    else:
        raise ValueError("hasil: OK/ULANG/MATI/TAK_PASTI")
    v["galat"] = str(galat)[:200]
    c.s.put("outbox", id, v)
    lapor(c, "wa", hasil in ("OK", "MATI"))  # MATI = server menjawab, pesannya yang salah
    return v["status"]


def ringkas(c):
    n = {}
    for _, v in c.s.items("outbox"):
        n[status(v)] = n.get(status(v), 0) + 1
    return n


def isi_pesan(pesan):
    """Badan pesan berbentuk WhatsApp: templat bila ada, selain itu teks."""
    t = pesan.get("template")
    if t:
        return {"type": "template", "template": {"name": t["nama"], "language": {"code": t["bahasa"]}}}
    return {"type": "text", "text": {"body": pesan["teks"]}}


def kirim_whatsapp(pesan, token="", nomor_id="", graph=""):
    """Kembalikan (hasil, galat). Teks bebas hanya sah dalam jendela 24 jam WhatsApp.
    token/nomor_id/graph: setelan aplikasi; kosong berarti dari lingkungan."""
    import httpx

    import vexra_v31_telegram as tg

    if tg.untuk_tg(pesan["tujuan"]):
        return kirim_telegram(pesan)
    token, nomor_id = token or os.getenv("WA_ACCESS_TOKEN", ""), nomor_id or os.getenv("WA_PHONE_NUMBER_ID", "")
    if not (token and nomor_id):
        return "ULANG", "WhatsApp belum dikonfigurasi"
    graph = graph or f"https://graph.facebook.com/{os.getenv('WA_API_VERSION', 'v23.0')}"
    url = f"{graph}/{nomor_id}/messages"
    isi = isi_pesan(pesan)
    try:
        r = httpx.post(
            url,
            headers={"Authorization": "Bearer " + token},
            timeout=20,
            json={"messaging_product": "whatsapp", "to": pesan["tujuan"], **isi},
        )
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        return "ULANG", type(e).__name__  # belum sampai server
    except httpx.HTTPError as e:
        return "TAK_PASTI", type(e).__name__
    if r.status_code < 300:
        return "OK", ""
    if r.status_code in (401, 403, 429):
        return "ULANG", str(r.status_code)  # token/kuota: jangan hanguskan pesan
    if r.status_code >= 500:
        return "TAK_PASTI", str(r.status_code)
    return "MATI", f"{r.status_code} {r.text[:150]}"


def kirim_telegram(pesan):
    """Jalur Telegram untuk antrean modul 40; kembalian sama dengan kirim_whatsapp. Tanpa templat dan tanpa jendela 24 jam."""
    import httpx

    import vexra_v31_telegram as tg

    if not tg.token():
        return "ULANG", "TG_BOT_TOKEN kosong"
    t = pesan.get("template")
    teks = tg._teks_templat({"name": t["nama"]}) if t else pesan["teks"]
    r = None
    try:
        for bagian in tg.pecah(teks):
            r = httpx.post(
                f"{tg.api()}/bot{tg.token()}/sendMessage",
                timeout=20,
                json={"chat_id": tg.chat_id(pesan["tujuan"]), "text": bagian},
            )
            if r.status_code >= 300:
                break
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        return "ULANG", type(e).__name__
    except httpx.HTTPError as e:
        return "TAK_PASTI", type(e).__name__
    if r is None:
        return "MATI", "teks kosong"
    if r.status_code < 300:
        return "OK", ""
    if r.status_code == 429:
        return "ULANG", "429"
    if r.status_code >= 500:
        return "TAK_PASTI", str(r.status_code)
    return "MATI", f"{r.status_code} {r.text[:150]}"


def putaran(panggil, pengirim=kirim_whatsapp, maks=20):
    """panggil(n, data) = pintu modul; tiap panggilan adalah transaksi sendiri. Satu pesan per klaim.
    Mengembalikan daftar (pesan, status akhir, galat)."""
    selesai = []
    while len(selesai) < maks:
        r = panggil(40, {"aksi": "klaim", "maks": 1})
        if not r.get("ok") or not r["pesan"]:
            break
        p = r["pesan"][0]
        try:
            hasil, galat = pengirim(p)
        except Exception as e:
            hasil, galat = "TAK_PASTI", type(e).__name__
        akhir = panggil(40, {"aksi": "hasil", "id": p["id"], "hasil": hasil, "galat": galat})["status"]
        selesai.append((p, akhir, galat))
    return selesai

