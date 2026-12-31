"""Versi lebih dalam untuk modul 6 dan 7. Faktor aman & ambang adalah asumsi awal."""

import math
from datetime import timedelta
from vexra_v31_dasar import hari
from vexra_v31_dasar import D, U, positif, tak_negatif

def resep_bungkus(lanjut, c, p):
    r = lanjut(c, p)
    if all(k in p for k in ("ect_kn_m", "tebal_mm", "dim_cm")):  # rumus McKee
        pj, lb, _ = (float(positif(x)) * 10 for x in p["dim_cm"])
        bct = (
            5.87
            * float(positif(p["ect_kn_m"]))
            * math.sqrt(float(positif(p["tebal_mm"])) * 2 * (pj + lb))
        )
        beban = float(positif(p["kg"])) * 9.81 * max(0, int(p.get("tumpuk", 1)) - 1)
        aman = bct / {"laut": 5, "udara": 3, "darat": 4}[p["moda"]]
        r |= {
            "kuat_tekan_n": round(bct),
            "beban_tumpuk_n": round(beban),
            "status": "OK" if beban <= aman else "KARTON_KURANG_KUAT",
        }
    return r


def risiko_gagal_bayar(c, p):
    termin = {"TT_DIMUKA": 0, "LC": 10, "DP": 20, "TOP30": 30, "TOP60": 40}[p["termin"]]
    a, b = (
        1 + float(tak_negatif(p["transaksi_telat"])),
        1 + float(tak_negatif(p["transaksi_lunas"])),
    )
    rata = a / (a + b)
    #  data sedikit = lebih hati-hati
    atas = min(1.0, rata + 1.645 * math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1))))
    skor = (
        (1 - min(1.0, float(tak_negatif(p["profil_lengkap"])))) * 25
        + atas * 25
        + termin
        + min(10.0, float(tak_negatif(p["dokumen_rute"])))
    )
    return {
        "status": "BUTUH_VERIFIKASI" if skor >= 50 else "STANDAR",
        "skor_risiko": U(D(str(skor))),
        "peluang_telat": round(rata, 3),
        "batas_atas": round(atas, 3),
        "dp_disarankan_persen": 0 if p["termin"] == "TT_DIMUKA" else round(atas * 100),
    }



#  hasil audit 88 modul
import re
import statistics as st
from decimal import ROUND_CEILING
from vexra_v31_dasar import posting, tersedia
from vexra_v31_ab import bobot, pagar, HASIL, KEBERATAN
from vexra_v31_cd import KLAUSUL




def lantai(p):  # dibulatkan KE ATAS supaya lantai tidak melanggar pagarnya sendiri
    v = max(
        D(p["harga_min"]),
        D(p["biaya"]) / (1 - D(p["margin_min"]) / 100),
        D(p["daftar"]) * (1 - D(p["diskon_maks"]) / 100),
    )
    return v.quantize(D("0.01"), ROUND_CEILING)


#  bobot bisa naik DAN turun, total tetap 100
def pro_kalibrator(c, p, lama):
    baru = [r for r in p["hasil"] if not c.s.get("kalibrasi", r["id"])]
    w0 = dict(bobot(c))
    r = lama(c, p)
    data = [(c.s.get("peluang", x["id"]), x["hasil"] == "WON") for x in baru]
    data = [(v["faktor"], y) for v, y in data if v]
    if not data:
        return r
    w = {k: float(v) for k, v in w0.items()}
    for f, y in data:
        s = sum(w.values())
        q = sum(float(f[k]) * w[k] for k in w) / s
        w = {k: max(1.0, w[k] + 5 * (y - q) * (float(f[k]) - q)) for k in w}
        s = sum(w.values())
        w = {k: v * 100 / s for k, v in w.items()}
    c.s.put("sistem", "bobot", w)
    return r | {"bobot_baru": w}


def pro_copilot_nego(c, p, lama):
    return lama(c, p) | {"harga_terendah_aman": str(lantai(p))}


#  cocok per kata, abaikan yang dinegasikan ("tidak mahal")
def pro_keberatan(c, p, lama):
    teks = " . ".join(map(str, p["catatan"])).lower()
    t = sorted(
        k
        for k, ws in KEBERATAN.items()
        if any(
            not re.search(r"\b(tidak|tak|bukan|gak|nggak)\s+(terlalu\s+)?$", teks[: m.start()])
            for w in ws
            for m in re.finditer(rf"\b{w}(nya)?\b", teks)
        )
    )
    c.s.put("keberatan", p["id"], t)
    return {
        "status": "ADA_KEBERATAN" if t else "TIDAK_TERDETEKSI",
        "kategori": t,
        "tambahan_risiko": U(D("0.05") * len(t)),
    }


#  seluruh kalimat klausul harus utuh, bukan hanya awalnya
def pro_perisai_klausul(c, p, lama):
    hilang = [
        k
        for k, t in KLAUSUL.items()
        if not re.search(re.sub(r"\\\{\w+\\\}", lambda m: r"[A-Z0-9.]+", re.escape(t)), p["teks"])
    ]
    return {"status": "DITOLAK_KLAUSUL_HILANG" if hilang else "LENGKAP", "hilang": hilang}


#  stok aman dari naik-turunnya permintaan (layanan 95%)
def pro_titik_pesan_ulang(c, p, lama):
    h = p.get("harian")
    if not h or len(h) < 7:
        return lama(c, p)
    h = [float(tak_negatif(x)) for x in h]
    L = float(positif(p["lead_hari"]))
    aman = 1.645 * st.stdev(h) * math.sqrt(L)
    rop = D(str(st.mean(h) * L + aman))
    ada = tersedia(c, p["sku"])
    return {
        "status": "PESAN_ULANG" if ada <= rop else "CUKUP",
        "tersedia": U(ada),
        "titik_pesan": U(rop),
        "stok_aman": U(D(str(aman))),
    }


#  median: satu jeda aneh tidak merusak jadwal
def pro_repeat_buyer(c, p, lama):
    t = sorted({hari(x) for x in p["tanggal_order"]})
    r = lama(c, p)
    if len(t) < 2:
        return {"status": "DATA_KURANG"}
    med = st.median((b - a).days for a, b in zip(t, t[1:]))
    nxt = t[-1] + timedelta(days=round(med))
    ing = nxt - timedelta(days=int(p["ingatkan_sebelum"]))
    return {
        "status": "TAWARKAN_SEKARANG" if c.tanggal >= ing else "JADWALKAN",
        "median_hari": med,
        "order_berikut": nxt.isoformat(),
        "ingatkan": ing.isoformat(),
    }


#  tambah lift: >1 berarti benar-benar berkaitan, bukan sekadar laris
def pro_silang_jual(c, p, lama):
    r = lama(c, p)
    n = len(p["keranjang"])
    for s in r["saran"]:
        s["lift"] = round(s["keyakinan"] / (sum(s["produk"] in k for k in p["keranjang"]) / n), 2)
    return r


#  pajak adalah utang, bukan pendapatan
def pro_order_dan_tagihan(c, p, lama):
    r = lama(c, p)
    if r["status"] == "DIBUAT":
        pj = c.s.get("invois", r["invois"])["pajak"]
        if D(pj) > 0:
            posting(
                c,
                f"PJK-{p['order']}",
                [["Pendapatan:ongkir_kemasan", "D", pj], ["UtangPajak", "K", pj]],
                p["order"],
            )
    return r


#  tawaran balik tidak boleh di bawah tawaran pembeli
def pro_nego_buyer(c, p, lama):
    r = lama(c, p)
    if r["status"] == "TAWARAN_BALIK":
        if r["pelanggaran"] == ["VOLUME_KURANG"]:
            return {"status": "VOLUME_KURANG", "qty_min": p["qty_min"]}
        r["harga"] = U(max(D(r["harga"]), lantai(p)))
    return r


#  tangkap semua harga bermata uang di bawah batas
def pro_guardrail(c, p, lama):
    r = lama(c, p)
    teks = re.sub(r"(?<=\d),(?=\d{3}\b)", "", p.get("teks_llm", ""))
    liar = [
        x
        for x in re.findall(r"(?:RM|USD|\$|MYR)\s*(\d+(?:\.\d+)?)", teks, re.I)
        if D(x) < D(p["harga_min"])
    ]
    if liar and r["status"] == "LOLOS":
        return {
            "status": "DIBLOKIR",
            "pelanggaran": ["LLM_MENYEBUT_HARGA_DI_BAWAH_BATAS"],
            "angka_bermasalah": liar,
        }
    return r


#  potongan retur tidak boleh melebihi nilai order
def pro_retur_klaim(c, p, lama):
    o = c.s.get("order", p["order"])
    if o and p.get("keputusan") == "potong" and not c.s.get("klaim", p["klaim"]):
        sudah = sum(
            D(j["baris"][0][2])
            for _, j in c.s.items("jurnal")
            if j["deal"] == p["order"] and j["baris"][0][0] == "Pendapatan:retur"
        )
        if sudah + positif(p["qty_rusak"]) * positif(p["harga"]) > D(o["total"]):
            return {"status": "MELEBIHI_TAGIHAN"}
    return lama(c, p)

