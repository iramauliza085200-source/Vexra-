#!/usr/bin/env python3
#  pemburu.py - PEMBURU CELAH: 20 ide dalam satu logika, diuji di perusahaan SIMULASI (bukan data nyata).
#  Jalankan: python pemburu.py
import random
import math
import hashlib
import statistics as st
from dataclasses import dataclass


@dataclass(frozen=True)  # DNA: tidak bisa diubah saat jalan
class DNA:
    wmin: float = 2000.0
    gamma: float = 0.08
    maks_terbuka: float = 0.5
    z: float = 2.0
    min_n: int = 25
    runway_min: int = 60
    stop_stok: float = 0.15
    biaya_hari: float = 8.0
    biaya_fitur: float = 0.3


def rata(x):
    return sum(x) / len(x)


def simpangan(x):
    m = rata(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))


TIPE = [
    "pemasok",
    "stok",
    "tempo",
    "ongkir",
    "harga",
    "pasar",
    "limbah",
    "preorder",
    "barter",
    "plasebo",
]


class Dunia:  # krisis acak; celah & jebakan tersembunyi
    def __init__(s, seed) -> None:
        r = s.r = random.Random(seed)
        s.edge = {t: r.choice([0.08, 0.05, -0.06, -0.10, 0.0]) for t in TIPE}
        s.edge["plasebo"] = 0.0
        s.klaim = {
            t: r.uniform(0.15, 0.30) if s.edge[t] < 0 else r.uniform(0.03, 0.18) for t in TIPE
        }
        s.bayar = [r.choice([0.99, 0.98, 0.97, 0.60]) for _ in range(12)]
        s.krisis, s.no = 0, 0

    def hari(s):
        r = s.r
        if s.krisis:
            s.krisis -= 1
        elif r.random() < 0.005:
            s.krisis = r.randint(5, 20)
        out = []
        for t in r.sample(TIPE, 5):
            s.no += 1
            inv = s.no if r.random() > 0.03 else max(1, s.no - r.randint(1, 20))  # invoice dobel
            b = r.randrange(12)
            lunas = r.random() < s.bayar[b] ** (3 if s.krisis else 1)
            ret = r.gauss(s.edge[t] - (0.12 if s.krisis else 0), 0.15)
            out.append(
                dict(
                    tipe=t,
                    inv=inv,
                    pembeli=b,
                    biaya=r.uniform(50, 600),
                    klaim=s.klaim[t] + r.gauss(0, 0.02),
                    lama=r.randint(3, 30),
                    _ret=ret,
                    _lunas=lunas,
                )
            )
        return out


#  stop-loss stok (asumsi simulasi: obral memotong rugi)
def hasil(o, d):
    if not o["_lunas"]:
        return -1.0
    x = max(-1.0, o["_ret"])
    return max(x, -d.stop_stok) if o["tipe"] == "stok" else x


class Pemburu:
    def __init__(s, kas=10000.0, dna=DNA()) -> None:
        s.d, s.kas = dna, kas
        s.bukti = {t: [] for t in TIPE}
        s.kubur = {}  # kuburan strategi
        s.skor = [[1, 1] for _ in range(12)]
        s.inv = set()
        s.buka = []
        s.log = []
        s.rantai = "0" * 64
        s.level = 1
        s.nyata = []  # [45][96]
        s.cf = {"rugi_dicegah": 0.0, "untung_terlewat": 0.0}
        s.dobel = s.plasebo_lolos = 0

    def batas_bawah(s, t):  # tanpa bukti = nol
        h = s.bukti[t][-120:]
        if len(h) < s.d.min_n:
            return 0.0
        return rata(h) - s.d.z * max(simpangan(h), 0.05) / math.sqrt(len(h))

    def layak(s, b):  # skor bayar; bukti tipe hanya dari pembeli layak
        a, c = s.skor[b]
        return not (a / (a + c) < 0.80 and a + c > 8)

    def demam(s):  #
        x = s.nyata[-20:]
        return len(x) >= 10 and sum(p[1] for p in x) / len(x) < -0.02

    def runway(s):
        return s.kas / s.d.biaya_hari  #

    def putuskan(s, o, hari):
        t, h = o["tipe"], s.kas - s.d.wmin
        if o["inv"] in s.inv:
            s.dobel += 1
            return 0, "INVOICE_DOBEL"  #
        s.inv.add(o["inv"])
        if not s.layak(o["pembeli"]):
            return 0, "PEMBAYAR_BURUK"
        if s.kubur.get(t, 0) > hari:
            return 0, "DIKUBUR"
        if len(s.bukti[t]) < s.d.min_n:
            return 0, "SHADOW"  #
        lb = s.batas_bawah(t)
        if lb <= 0:
            return 0, "BUKTI_KURANG"
        g = s.d.gamma * s.level / 3
        if s.demam():
            g /= 2
        if s.runway() < s.d.runway_min + s.d.wmin / s.d.biaya_hari:
            g /= 3  # mode bertahan
        terbuka = sum(x[1] for x in s.buka)
        m = min(o["biaya"], g * h, s.d.maks_terbuka * h - terbuka)  # CBF
        return (m, "LOLOS") if m >= 20 else (0, "CBF")

    def langkah(s, dunia, hari) -> None:
        s.kas -= s.d.biaya_hari + s.d.biaya_fitur * sum(s.batas_bawah(t) > 0 for t in TIPE)  #
        sisa = []
        for jatuh, m, x, o, pred in s.buka:
            if jatuh > hari:
                sisa.append((jatuh, m, x, o, pred))
                continue
            s.kas += m * (1 + x)
            (s.layak(o["pembeli"]) and s.bukti[o["tipe"]].append(x))
            s.skor[o["pembeli"]][0 if o["_lunas"] else 1] += 1
            if m:
                s.nyata.append((pred, x))  # hanya order sungguhan
        s.buka = sisa
        for o in dunia.hari():
            pred = s.batas_bawah(o["tipe"])
            s.rantai = hashlib.sha256(
                f"{s.rantai}|{hari}|{o['inv']}|{o['tipe']}|{pred:.6f}".encode()
            ).hexdigest()
            m, sebab = s.putuskan(o, hari)
            x = hasil(o, s.d)
            s.log.append((hari, o["tipe"], round(m, 2), sebab, s.rantai[:12]))
            if m:
                s.kas -= m
                s.buka.append((hari + o["lama"], m, x, o, pred))
                s.plasebo_lolos += o["tipe"] == "plasebo"  #
            elif sebab != "INVOICE_DOBEL":  # semesta paralel
                v = o["biaya"] * x
                s.cf["rugi_dicegah" if v < 0 else "untung_terlewat"] += abs(v)
                s.buka.append((hari + o["lama"], 0.0, x, o, pred))  # bukti bayangan
        for t in TIPE:  # pensiun otomatis
            h = s.bukti[t][-30:]
            if (
                len(h) == 30
                and rata(h) + 2 * simpangan(h) / math.sqrt(30) < 0
                and s.kubur.get(t, 0) <= hari
            ):
                s.kubur[t] = hari + 60
        if hari % 30 == 0:  # otonomi naik bertahap
            x = [p[1] for p in s.nyata[-40:]]
            if len(x) >= 20:
                s.level = min(3, s.level + 1) if rata(x) > 0 else 1

    def rapor(s):
        x = s.nyata[-200:]
        sombong = rata([p for p, _ in x]) - rata([r for _, r in x]) if x else 0.0  #
        return dict(
            kas=round(s.kas),
            level=s.level,
            dobel_ditolak=s.dobel,
            plasebo_lolos=s.plasebo_lolos,
            kesombongan=round(sombong, 4),
            **{k: round(v) for k, v in s.cf.items()},
        )


def jalan(seed, hari=720):
    d, p = Dunia(seed), Pemburu()
    for h in range(1, hari + 1):
        p.langkah(d, h)
        if p.kas + sum(x[1] for x in p.buka) < p.d.wmin:
            break
    return p.kas + sum(x[1] for x in p.buka), p


def bot_bodoh(seed, hari=720):  # lawan: ambil klaim tertinggi, tanpa rem
    d, kas, buka, c = Dunia(seed), 10000.0, [], DNA()
    for h in range(1, hari + 1):
        kas -= c.biaya_hari
        kas += sum(m * (1 + x) for j, m, x in buka if j <= h)
        buka = [b for b in buka if b[0] > h]
        o = max(d.hari(), key=lambda o: o["klaim"])
        m = min(o["biaya"], kas)
        if m > 0:
            kas -= m
            buka.append((h + o["lama"], m, max(-1.0, o["_ret"]) if o["_lunas"] else -1.0))
        if kas + sum(b[1] for b in buka) < c.wmin:
            break
    return kas + sum(b[1] for b in buka)


if __name__ == "__main__":
    a, p = jalan(1)
    b, q = jalan(1)
    assert a == b and p.rantai == q.rantai, "tidak deterministik"
    n = 200
    P = [jalan(i) for i in range(5000, 5000 + n)]
    B = [bot_bodoh(i) for i in range(5000, 5000 + n)]  # seed yang tak dipakai saat menyetel
    for nama, v in (
        ("PEMBURU", [x for x, _ in P]),
        ("BOT BODOH", B),
        ("DIAM SAJA", [10000 - 720 * 8] * n),
    ):
        print(
            f"{nama:10s} median {st.median(v):8.0f} | tembus batas {sum(x < 2100 for x in v) / n:5.1%} | untung {sum(x > 10000 for x in v) / n:5.1%}"
        )
    print("menang lawan bot:", f"{sum(x > y for (x, _), y in zip(P, B)) / n:.1%}")
    print(
        "plasebo lolos (total order):",
        sum(z.plasebo_lolos for _, z in P),
        "dari",
        sum(sum(l[3] == "LOLOS" for l in z.log) for _, z in P),
    )
    print("contoh rapor:", p.rapor())

