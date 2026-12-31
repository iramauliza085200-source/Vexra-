#!/usr/bin/env python3
"""VEXRA HANTU: 10 mesin pencari deal (stdlib). Hanya MENGUSULKAN; uang dan pesan tetap lewat persetujuan Owner.
Bobot dan ambang adalah asumsi awal: kalibrasi dari hasil nyata.  Tes: python vexra_v31_hantu.py --selftest"""

import math
import random
import statistics
import sys


def wilson(s, n, z=1.64):
    """Batas bawah peluang sukses; data sedikit = nilai rendah."""
    if n <= 0:
        return 0.0
    p = s / n
    return max(
        0.0,
        (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)))
        / (1 + z * z / n),
    )


def nilai(p, untung, rugi):
    return p * untung - (1 - p) * rugi


#  1 Toko bayangan: skenario acak yang sama untuk semua strategi; skor = rata2 - lam * rugi ekor 5%
def toko_bayangan(harga_list, modal, permintaan, stok, sisa=0.0, lam=0.5, n=4000, seed=7):
    """permintaan(harga, rng) -> unit diminta."""
    hasil = []
    for h in harga_list:
        r = random.Random(seed)
        x = []
        for _ in range(n):
            j = min(stok, max(0, permintaan(h, r)))
            x.append(j * h + (stok - j) * sisa - stok * modal)
        x.sort()
        rata, ekor = statistics.fmean(x), statistics.fmean(x[: max(1, n // 20)])
        hasil.append((rata - lam * max(0, -ekor), h, rata, ekor))
    return max(hasil)


#  2 Deal tidur: syarat = {nama: (">=" atau "<=", batas)}
def bangunkan(deals, fakta, sekarang):
    def ok(k, op, b):
        return k in fakta and (fakta[k] >= b if op == ">=" else fakta[k] <= b)

    return [
        d["id"]
        for d in deals
        if d["syarat"]
        and sekarang <= d["kedaluwarsa"]
        and all(ok(k, *v) for k, v in d["syarat"].items())
    ]


#  3 Jual ketidakpastian: kedatangan muatan searah ~ Poisson; diskon = bagian alfa dari hemat harapan
def diskon_tunggu(hari, muatan_per_hari, hemat, alfa=0.5):
    return alfa * hemat * (1 - math.exp(-muatan_per_hari * max(0, hari)))


#  4 Pesanan terbalik: peluang PERSIS (Poisson-binomial) unit yang ditepati >= MOQ
def peluang_moq(komitmen, moq):
    """komitmen = [(unit, peluang_menepati)]"""
    dist = {0: 1.0}
    for q, p in komitmen:
        baru = {}
        for u, pr in dist.items():
            baru[u] = baru.get(u, 0) + pr * (1 - p)
            k = min(moq, u + q)
            baru[k] = baru.get(k, 0) + pr * p
        dist = baru
    return dist.get(moq, 0.0)


#  5 Pemburu yang hilang: z robust (median + MAD) atas jeda antar pesanan (hari)
def skor_hilang(jeda, hari_sejak):
    if len(jeda) < 3:
        return None
    med = statistics.median(jeda)
    mad = statistics.median(abs(j - med) for j in jeda)
    return (hari_sejak - med) / max(1.4826 * mad, 0.1 * med, 1.0)


#  6 Rantai domino: peluang jalur terbaik dari satu order; berhenti di bawah ambang
def domino(graf, awal, ambang=0.2):
    terbaik, antre = {awal: 1.0}, [awal]
    while antre:
        a = antre.pop()
        for b, p in graf.get(a, []):
            q = terbaik[a] * min(1.0, max(0.0, p))
            if q >= ambang and q > terbaik.get(b, 0):
                terbaik[b] = q
                antre.append(b)
    terbaik.pop(awal)
    return sorted(terbaik.items(), key=lambda x: -x[1])


#  7 Pasar kegagalan: kiriman batal -> pembeli dengan nilai harapan tertinggi yang masih sempat
def km(a, b):
    la, lo, lb, lp = map(math.radians, (*a, *b))
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin((lp - lo) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def selamatkan(posisi, pembeli, ongkos_km, sisa_jam, kmh=35):
    calon = []
    for b in pembeli:
        d = 1.3 * km(posisi, b["pos"])  # 1.3 = faktor jalan (asumsi)
        if d / kmh <= sisa_jam:
            p = wilson(b["tepat"], b["total"])
            calon.append((p * b["bayar"] - ongkos_km * d, b["id"]))  # ongkos hangus walau gagal
    terbaik = max(calon, default=None)
    return terbaik if terbaik and terbaik[0] > 0 else None


#  8 Beli informasi: EVPI = E[untung terbaik bila tahu] - untung terbaik sekarang (batas atas harga data)
def nilai_informasi(prob, untung):
    """prob[s]; untung[aksi][s]"""
    if abs(sum(prob) - 1) > 1e-6:
        raise ValueError("peluang harus berjumlah 1")
    kini = max(sum(p * u for p, u in zip(prob, baris)) for baris in untung.values())
    tahu = sum(p * max(b[s] for b in untung.values()) for s, p in enumerate(prob))
    return tahu - kini


#  9 Pengadilan deal: gabungan log-odds berbobot; larangan keras mengalahkan skor
def pengadilan(suara, bobot, untung, rugi, larangan=()):
    if larangan:
        return {"putusan": "TOLAK", "alasan": list(larangan)}
    if not suara:
        return {"putusan": "TOLAK", "alasan": ["tanpa data"]}
    tot = sum(bobot[a] for a in suara)
    z = sum(
        bobot[a] / tot * math.log(c / (1 - c))
        for a, c in ((a, min(0.99, max(0.01, v))) for a, v in suara.items())
    )
    p = 1 / (1 + math.exp(-z))
    ev = nilai(p, untung, rugi)
    return {"putusan": "MENUNGGU_OWNER" if ev > 0 else "TOLAK", "p": p, "nilai": ev}


def belajar_bobot(bobot, suara, berhasil, eta=1.0):
    """Setelah hasil nyata: agen dengan galat Brier besar turun bobotnya (lantai 0.02)."""
    w = {a: bobot[a] * math.exp(-eta * (suara.get(a, 0.5) - berhasil) ** 2) for a in bobot}
    t = sum(w.values())
    w = {a: max(0.02, v / t) for a, v in w.items()}
    t = sum(w.values())
    return {a: v / t for a, v in w.items()}


#  10 Pencipta bisnis: permintaan tak terlayani -> balik modal dengan permintaan pesimis
def usaha_baru(permintaan_bulanan, margin_unit, biaya_tetap, modal, tangkap=0.2):
    if len(permintaan_bulanan) < 3:
        return None
    se = statistics.stdev(permintaan_bulanan) / math.sqrt(len(permintaan_bulanan))
    d = max(0.0, statistics.fmean(permintaan_bulanan) - 1.64 * se) * tangkap
    laba = d * margin_unit - biaya_tetap
    return {"laba_bulanan": laba, "balik_modal_bulan": modal / laba if laba > 0 else None}


def tes() -> None:
    assert wilson(0, 0) == 0 and wilson(9, 10) < wilson(90, 100) < 0.9
    assert (
        toko_bayangan([12, 30], 10, lambda h, r: r.randint(80, 100) if h < 20 else 0, 90)[1] == 12
    )
    d = [{"id": 1, "kedaluwarsa": 9, "syarat": {"stok": (">=", 5)}}]
    assert (
        bangunkan(d, {"stok": 6}, 1) == [1]
        and not bangunkan(d, {}, 1)
        and not bangunkan(d, {"stok": 6}, 10)
    )
    assert diskon_tunggu(0, 1, 100) == 0 and 0 < diskon_tunggu(3, 1, 100) < 50
    assert abs(peluang_moq([(5, 0.5), (5, 0.5)], 10) - 0.25) < 1e-9
    assert skor_hilang([7, 7, 8, 7], 30) > 3 and skor_hilang([7], 30) is None
    assert domino({"a": [("b", 0.5)], "b": [("c", 0.5), ("a", 1)]}, "a") == [
        ("b", 0.5),
        ("c", 0.25),
    ]
    b = [{"id": "x", "pos": (3.1, 101.6), "tepat": 20, "total": 20, "bayar": 500}]
    assert selamatkan((3.0, 101.5), b, 1, 5)[1] == "x" and selamatkan((3.0, 101.5), b, 1, 0) is None
    assert abs(nilai_informasi([0.5, 0.5], {"beli": [100, -80], "diam": [0, 0]}) - 40) < 1e-9
    w = {"a": 0.5, "b": 0.5}
    assert pengadilan({"a": 0.9}, w, 100, 50)["putusan"] == "MENUNGGU_OWNER"
    assert pengadilan({"a": 0.9}, w, 100, 50, ["sanksi"])["putusan"] == "TOLAK"
    w2 = belajar_bobot(w, {"a": 0.9, "b": 0.1}, 1)
    assert w2["a"] > w2["b"]
    assert usaha_baru([100, 100, 100], 10, 50, 600)["balik_modal_bulan"] == 4
    print("HANTU TES LULUS")


if __name__ == "__main__":
    tes()

