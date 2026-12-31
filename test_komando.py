"""Logika tanda tangan ganda, hold 24 jam, dan stempel HMAC. Tanpa database."""

import vexra_v31_komando as K

assert K.status_dual([], 0, 100) == "PENDING 0/2" and K.status_dual(["a"], 0, 100) == "PENDING 1/2"
assert K.status_dual(["a", " A "], 0, 100) == "PENDING 1/2", (
    "orang yang sama dua kali tidak dihitung dua"
)
assert K.status_dual(["a", "b"], 0, 100) == "DUAL-SIGNED"
assert (
    K.status_dual(["a", "b"], 200, 100) == "HOLD_24H"
    and K.status_dual(["a", "b"], 50, 100) == "DUAL-SIGNED"
)
b = {"id": "T1", "nilai": "10", "ttd": ["a"]}
assert K.stempel(b"k", b) == K.stempel(b"k", dict(reversed(list(b.items())))) and K.stempel(
    b"k", b
) != K.stempel(b"k", dict(b, ttd=["a", "b"]))
assert K.stempel(b"k", b) != K.stempel(b"x", b) and K.stempel(b"", b) == "KUNCI_BELUM_DIISI"

#  tren bulanan: periode, tanda debit/kredit, selisih kumulatif, dan "tidak menebak"
assert K.periode_mundur("2026-12", 3) == ["2026-10", "2026-11", "2026-12"]
assert K.periode_mundur("2026-02", 4) == ["2025-11", "2025-12", "2026-01", "2026-02"]
J = {"1000": "A", "4000": "R", "4100": "R", "5000": "X", "5200": "X", "3000": "E"}
r = K.ringkas(
    [
        ["1000", "Bank", 900.0],
        ["3000", "Modal", -500.0],
        ["4000", "Jualan", -1000.0],
        ["4100", "Caj", -50.0],
        ["5000", "HPP", 600.0],
        ["5200", "Ops", 100.0],
    ],
    J,
)
assert r == {"omzet": 1050.0, "laba": 350.0, "kas": 900.0}, r
k1, k2, k3 = (
    {"omzet": 100.0, "laba": 20.0, "kas": 50.0},
    {"omzet": 250.0, "laba": 60.0, "kas": 80.0},
    {"omzet": 330.0, "laba": 80.0, "kas": 70.0},
)
s = K.bulanan([("2026-09", k1), ("2026-10", k2), ("2026-11", k3), ("2026-12", None)])
assert (
    s[0] == {"periode": "2026-10", "omzet": 150.0, "laba": 40.0, "kas": 80.0}
    and s[1]["omzet"] == 80.0
)
assert s[2] == {"periode": "2026-12", "omzet": None, "laba": None, "kas": None}, (
    "kurs hilang: kosong, bukan nol"
)
assert (
    K.perubahan(110, 100) == 10.0
    and K.perubahan(90, 100) == -10.0
    and K.perubahan(5, 0) is None
    and K.perubahan(None, 5) is None
    and K.perubahan(-50, -100) == 50.0
)
seri = [
    {"periode": "2026-10", "omzet": 150.0, "laba": 30.0, "kas": 80.0},
    {"periode": "2026-11", "omzet": 200.0, "laba": 60.0, "kas": 95.0},
    {"periode": "2026-12", "omzet": 10.0, "laba": 1.0, "kas": 99.0},
]
b = K.banding(seri)
assert b == {
    "bulan": "2026-11",
    "pembanding": "2026-10",
    "omzet": 33.3,
    "marjin_pt": 10.0,
    "kas": 15.0,
}, b
assert (
    K.banding(seri[:2])["omzet"] is None
    and K.banding([dict(x, omzet=None) for x in seri])["marjin_pt"] is None
)
#  arus selat IMF PortWatch: normal = rata-rata harian 2025, kini = 7 hari terakhir; data kurang = None (tidak menebak)
import calendar


def ms(y, m, d):
    return calendar.timegm((y, m, d, 0, 0, 0)) * 1000


dasar = [
    {"portname": "Strait of Hormuz", "date": ms(2025, 1, 1) + i * 86400000, "n_total": 100}
    for i in range(365)
]
kini = [
    {"portname": "Strait of Hormuz", "date": ms(2026, 12, 1) + i * 86400000, "n_total": 10}
    for i in range(7)
]
h = K.hitung_selat(dasar + kini + [{"portname": "Lain", "date": ms(2026, 12, 1), "n_total": 999}])
assert h == {"nama": "Strait of Hormuz", "n": 10.0, "b": 100.0, "p": 0.1, "sampai": "2026-12-07"}, h
assert K.hitung_selat(dasar[:100] + kini) is None and K.hitung_selat([]) is None
urls = []


def palsu(u):
    urls.append(u)
    return {"features": [{"attributes": r} for r in dasar + kini]}


assert (
    K.ambil_selat("HRM", palsu) == dasar + kini
    and "Hormuz" in urls[0]
    and "2025-01-01" in urls[0]
    and len(urls) == 1
)
r = K.selat_segarkan(palsu)
assert set(r["selat"]) == {"HRM", "BAM", "SUZ", "MLC"} and all(
    v["p"] == 0.1 for v in r["selat"].values()
), r
r = K.selat_segarkan(lambda u: {"error": {"message": "x"}})
assert all("galat" in v for v in r["selat"].values()), (
    "gagal harus jadi galat terbaca, bukan angka karangan"
)
try:
    K.ambil_selat("SUZ", lambda u: {"error": {"message": "x"}})
    raise SystemExit("harus gagal")
except ValueError:
    pass

#  paginasi PortWatch: halaman penuh (1000 baris) berarti masih ada yang lebih lama
hal = {
    0: [
        {"portname": "Suez", "date": ms(2026, 1, 1) - i * 86400000, "n_total": 5}
        for i in range(1000)
    ],
    1000: [
        {"portname": "Suez", "date": ms(2024, 1, 1) - i * 86400000, "n_total": 7} for i in range(37)
    ],
}
dipanggil = []


def bertingkat(u):
    o = int(u.split("resultOffset=")[1]) if "resultOffset=" in u else 0
    dipanggil.append(o)
    return {"features": [{"attributes": r} for r in hal[o]]}


assert len(K.ambil_selat("SUZ", bertingkat)) == 1037 and dipanggil == [0, 1000]
#  satu definisi harian + normal (dipakai hitung_selat DAN wargame)
nama, hh = K.harian_selat(
    dasar + kini + [{"portname": "Lain", "date": ms(2026, 12, 1), "n_total": 999}]
)
assert (
    nama == "Strait of Hormuz"
    and len(hh) == 372
    and K.normal_selat(hh) == 100.0
    and K.normal_selat({d: 1.0 for d in list(hh)[:100]}) is None
)
rasio, lewat = K.rasio_dari_baris({"HRM": dasar + kini, "SUZ": dasar[:50]})
assert (
    "SUZ" in lewat
    and "HRM" in rasio
    and abs(rasio["HRM"]["2026-12-07"] - 0.1) < 1e-12
    and abs(rasio["HRM"]["2025-06-01"] - 1) < 1e-12
)
#  aksi wargame: validasi masukan (tanpa DB)
q = K.parameter_wargame({}, 60)
assert (
    q["n"] == 10000
    and q["horizon"] == 120
    and q["hari_bayar"] == 60
    and q["ambang_tutup"] == 0.5
    and q["jalur"] == {}
    and q["biaya_lindung"] is None
)
q = K.parameter_wargame(
    {
        "n": "2000",
        "jalur": {"T1": {"hrm": None, "suz": "11"}},
        "kejutan": {"kurs": {"usd": -0.2}, "selat_tutup": {"hrm": 30}, "batal": {"T1": "sanksi"}},
        "biaya_lindung": {"usd": 1.5},
    },
    60,
)
assert (
    q["jalur"] == {"T1": {"HRM": None, "SUZ": 11.0}}
    and q["kejutan"]["kurs"] == {"USD": -0.2}
    and q["kejutan"]["selat_tutup"] == {"HRM": 30}
    and q["biaya_lindung"] == {"USD": 1.5}
)
for buruk in (
    {"n": 10},
    {"horizon": "x"},
    {"ambang_tutup": 2},
    {"jalur": {"T1": {"SUZ": -3}}},
    {"kejutan": {"kurs": {"USD": 9}}},
    {"hari_lewat": 999},
):
    try:
        K.parameter_wargame(buruk, 60)
        raise SystemExit("harus ditolak: %s" % buruk)
    except ValueError:
        pass
#  dari baris PortWatch + kurs perusahaan sampai kalibrasi Wargame (kegagalan data = galat terbaca)
import numpy as np
import vexra_v31_wargame as W
import datetime

rng = np.random.default_rng(3)
tg = [datetime.date(2025, 1, 1) + datetime.timedelta(days=i) for i in range(700)]
pw = [
    {
        "portname": "Suez",
        "date": calendar.timegm((d.year, d.month, d.day, 0, 0, 0)) * 1000,
        "n_total": float(60 + rng.normal(0, 5)),
    }
    for d in tg
]
kr = {
    "USD": [
        (d.isoformat(), 4.2 * float(np.exp(np.cumsum(rng.standard_t(4, 700) * 0.003)[i])))
        for i, d in enumerate(tg)
        if d.weekday() < 5
    ]
}
rasio, _ = K.rasio_dari_baris({"SUZ": pw})
kal, sampai = W.kalibrasi(kr, rasio)
assert (
    kal["fx"]["mu"] == ["USD"]
    and kal["selat"]["kode"] == ["SUZ"]
    and sampai == min(kr["USD"][-1][0], max(rasio["SUZ"]))
)
try:
    W.kalibrasi(kr, {})
    raise SystemExit("harus ditolak")
except W.DataKurang:
    pass
kal0, _ = W.kalibrasi({}, rasio)
assert (
    kal0["fx"]["mu"] == []
    and W.simulasi(
        W.bangun_model([], 100, "2026-12-16", {}, "MYR")
        | {"kontrak": [{"id": "T", "mu": "MYR", "nilai": 10.0, "biaya": 4.0, "selat": {}}]},
        kal0,
        n=100,
    )["akhir"].min()
    > 105.9
)
print("TES KOMANDO OK")

