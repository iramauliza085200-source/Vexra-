import math
import numpy as np
from vexra_v31_mesin import (
    gerbang_cbf,
    barbell_cvar,
    limit_kredit,
    limit_dari_riwayat,
    pd_dari_riwayat,
    modal_irb,
    es,
    kalibrasi_merton,
    lompatan_lee_mykland,
)


def ditolak(f):
    try:
        f()
    except ValueError:
        return True
    return False


#  #31
h = {"kas": 100.0, "eksposur": 50.0}
aksi = [
    {"nama": "besar", "nilai": 9, "h": {"kas": 60, "eksposur": 40}},
    {"nama": "kecil", "nilai": 5, "h": {"kas": 80, "eksposur": 45}},
    {"nama": "diam", "nilai": 0, "h": dict(h)},
]
r = gerbang_cbf(h, aksi, 0.3)
assert r["aksi"] == "kecil" and r["ditolak"] == {"besar": ["kas"]} and not r["mati"]
assert gerbang_cbf(h, aksi[:1], 0.3)["mati"] and gerbang_cbf(h, aksi[:1], 0.5)["aksi"] == "besar"
assert gerbang_cbf({"kas": 1}, [{"nama": "x", "nilai": 1, "h": {"kas": float("nan")}}])["mati"]
#  harus memperbaiki
assert gerbang_cbf({"kas": -10}, [{"nama": "tetap", "nilai": 1, "h": {"kas": -10}}], 0.3)["mati"]
x = 100.0
#  dijalankan berulang: tak pernah tembus batas
for _ in range(50):
    r = gerbang_cbf(
        {"kas": x},
        [{"nama": str(u), "nilai": u, "h": {"kas": x - u}} for u in range(0, 101, 1)],
        0.2,
    )
    x -= int(r["aksi"])
    assert x >= 0

#  #47: angka acuan risk weight Basel untuk korporasi, LGD 45%, M 2.5
for pd, rw in ((0.0003, 0.1444), (0.01, 0.9232)):
    m = modal_irb(pd, 0.45, 100)
    assert abs(m["rwa"] / 100 - rw) < 5e-4, (pd, m["rwa"])
assert (
    modal_irb(0.01, 0.45, 100, omzet_juta_eur=5)["rwa"]
    < modal_irb(0.01, 0.45, 100, omzet_juta_eur=50)["rwa"]
    == modal_irb(0.01, 0.45, 100)["rwa"]
)
k = limit_kredit(1e6, 0.05, 0.2, 0.6)
assert abs(k["kerugian_diharapkan"] - 0.05 * 0.6 * k["limit"]) < 1e-9 and k["modal_basel"] > 0
assert limit_dari_riwayat(2, 0, 0.2, 1000) == 0.0 and pd_dari_riwayat(8, 0) == 0.1
#  perilaku versi lama
lama = lambda l, g, u, m, c=0.25, mk=0.05: round(
    m * max(0.0, min(mk, c * ((1 + l) / (2 + l + g) * u - (1 - (1 + l) / (2 + l + g))) / u)), 2
)
for l in (3, 10, 50):
    for gg in (0, 1, 5):
        for u in (0.05, 0.3, 1.0):
            assert abs(limit_dari_riwayat(l, gg, u, 10000) - lama(l, gg, u, 10000)) <= 0.011, (
                l,
                gg,
                u,
            )
assert ditolak(lambda: limit_kredit(100, 1.5, 0.1, 0.5))

#  #46: dibanding pencarian kisi
g = np.random.default_rng(4)
for _ in range(20):
    X = g.standard_t(4, (200, 2)) * np.array([0.1, 0.2]) + np.array([0.05, 0.09])
    batas = float(g.uniform(0.01, 0.2))
    r = barbell_cvar(1.0, batas, X, aman=0.02, alpha=0.1)
    assert r["layak"] and r["cvar"] <= batas + 1e-8 and r["aman"] >= -1e-9
    terbaik = max(
        0.02 + (X.mean(0) - 0.02) @ w
        for a in np.linspace(0, 1, 41)
        for b in np.linspace(0, 1 - a, 41)
        for w in [np.array([a, b])]
        if es(0.02 + (X - 0.02) @ w, 0.1)["es"] <= batas
    )
    assert r["imbal_harapan"] >= terbaik - 1e-9 and r["imbal_harapan"] - terbaik < 0.01
    w = np.array(r["berisiko"])
    assert (
        abs(es(0.02 + (X - 0.02) @ w, 0.1)["es"] - r["cvar"]) < 1e-7
        or r["cvar"] >= es(0.02 + (X - 0.02) @ w, 0.1)["es"] - 1e-7
    )
assert not barbell_cvar(1.0, 0.0, [-0.5, 0.5], aman=-0.01)["layak"]


#  #24: pulihkan parameter dari data simulasi
def simulasi(g, n, mu, sig, lam, jm, js, dt=1 / 252):
    k = g.poisson(lam * dt, n)
    r = (
        (mu - sig * sig / 2) * dt
        + sig * math.sqrt(dt) * g.standard_normal(n)
        + k * jm
        + np.sqrt(k) * js * g.standard_normal(n)
    )
    return 4.5 * np.exp(np.r_[0, np.cumsum(r)])


h = simulasi(np.random.default_rng(5), 5000, 0.02, 0.06, 12, 0.004, 0.015)
p = kalibrasi_merton(h)
assert (
    abs(p["sig"] - 0.06) < 0.006
    and 8 < p["lam"] < 18
    and abs(p["js"] - 0.015) < 0.004
    and p["aic"] < p["aic_tanpa_lompatan"]
), p
polos = simulasi(np.random.default_rng(6), 3000, 0, 0.06, 0, 0, 0)
positif = sum(
    bool(
        lompatan_lee_mykland(
            simulasi(np.random.default_rng(100 + i), 500, 0, 0.1, 0, 0, 0), K=78, alpha=0.01
        )["indeks_harga"]
    )
    for i in range(300)
)
assert positif <= 18, positif  # nominal 1% per deret; toleransi sampel hingga
r = np.diff(np.log(polos))
tanam = [500, 1500, 2500]
for i in tanam:
    r[i] += 0.05
kena = lompatan_lee_mykland(4.5 * np.exp(np.r_[0, np.cumsum(r)]), K=16)["indeks_harga"]
assert all(i + 1 in kena for i in tanam) and len(kena) <= 8, kena
assert ditolak(lambda: kalibrasi_merton([1, 2, 3]))
print(
    "LULUS gelombang 2: CBF, IRB Basel, barbell CVaR 20 kasus, Merton MLE, Lee-Mykland (positif palsu %d/300)"
    % positif
)

