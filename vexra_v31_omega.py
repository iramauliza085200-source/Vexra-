"""VEXRA-Omega gelombang 1: rumus blueprint yang benar-benar menghitung. Tes: python vexra_v31_omega.py"""

import math
import random
import itertools
import statistics as S

N = S.NormalDist().cdf


def liquid(x, i, dt, tau=24.0, A=1.0):  # 3 minat cair (Euler)
    f = 1 / (1 + math.exp(-i))
    for _ in range(20):
        x += dt / 20 * (-(1 / tau + f / tau) * x + f / tau * A)
    return x


def hawkes(ts, t, mu=0.05, a=0.5, b=0.3):  # 4 intensitas balasan, t dalam jam
    return mu + sum(a * math.exp(-b * (t - u)) for u in ts if u < t)


#  6 sinyal optimal Kamenica-Gentzkow biner
def persuasi(prior, ambang):
    p = min(1.0, prior / ambang)
    return {
        "peluang_setuju": p,
        "bocor_saat_buruk": 0
        if prior >= ambang and p == 1
        else prior * (1 - ambang) / (ambang * (1 - prior)),
    }


def maut(w, u):
    return sum(a * b for a, b in zip(w, u)) / sum(w)  # 7


def kl_policy(p0, q, alpha=1.0):  # 8
    z = [p * math.exp((x - max(q)) / alpha) for p, x in zip(p0, q)]
    return [x / sum(z) for x in z]


def snell(tawaran, peluang):  # 9 U_t = max(g, E[U_t+1])
    u = tawaran[-1]
    keputusan = []
    for g, p in zip(reversed(tawaran[:-1]), reversed(peluang)):
        lanjut = p * u
        keputusan.append("tutup" if g >= lanjut else "tunggu")
        u = max(g, lanjut)
    return u, keputusan[::-1]


def myerson(vmax, modal):
    return (vmax + modal) / 2  # 12 harga optimal, nilai pembeli seragam [0,vmax]


def stackelberg(a, b, c):
    return {"harga": (a / b + c) / 2, "qty": (a - b * c) / 2}  # 14 permintaan a-b.p


def regret(util, strategi, cum):  # 15 regret matching
    ev = sum(u * s for u, s in zip(util, strategi))
    cum = [c + u - ev for c, u in zip(cum, util)]
    pos = [max(c, 0) for c in cum]
    return ([x / sum(pos) for x in pos] if sum(pos) else [1 / len(cum)] * len(cum)), cum


#  16 efek kausal diskon, cross-fit 2 lipat
def double_ml(x, t, y):
    def fit(a, b):
        l = S.linear_regression(a, b)
        return lambda z: l.slope * z + l.intercept

    rt, ry = [], []
    for tr, te in ((0, 1), (1, 0)):
        m, g = fit(x[tr::2], t[tr::2]), fit(x[tr::2], y[tr::2])
        for xi, ti, yi in zip(x[te::2], t[te::2], y[te::2]):
            rt.append(ti - m(xi))
            ry.append(yi - g(xi))
    return sum(a * b for a, b in zip(rt, ry)) / sum(a * a for a in rt)


def vcg(bids, slot):  # 17 slot identik, satu per pembeli
    r = sorted(bids.items(), key=lambda k: -k[1])
    harga = r[slot][1] if len(r) > slot else 0
    return {n: harga for n, _ in r[:slot]}


def shapley(pemain, nilai):  # 18
    from vexra_v31_mesin import shapley as _shapley

    pemain = list(pemain)
    phi = _shapley(lambda S_: nilai(frozenset(pemain[i] for i in S_)), len(pemain))
    return dict(zip(pemain, phi))


def wasserstein2(a, b):  # 19 satu dimensi, ukuran sama
    return math.sqrt(S.mean((x - y) ** 2 for x, y in zip(sorted(a), sorted(b))))


def sinkhorn(mu0, muT, biaya, eps=0.5, n=200):  # 21
    K = [[math.exp(-c / eps) for c in r] for r in biaya]
    u = [1] * len(mu0)
    v = [1] * len(muT)
    for _ in range(n):
        u = [m / sum(K[i][j] * v[j] for j in range(len(v))) for i, m in enumerate(mu0)]
        v = [m / sum(K[i][j] * u[i] for i in range(len(u))) for j, m in enumerate(muT)]
    return [[u[i] * K[i][j] * v[j] for j in range(len(v))] for i in range(len(u))]


def bft(suara, f):  # 35 trimmed mean, syarat N >= 3f+1
    if len(suara) < 3 * f + 1:
        raise ValueError("jumlah agen tidak mencukupi")
    s = sorted(suara)
    return S.mean(s[f : len(s) - f])


def conformal(galat, pred, alpha=0.1):  # 36 interval bebas distribusi
    s = sorted(map(abs, galat))
    k = math.ceil((len(s) + 1) * (1 - alpha))
    q = s[k - 1] if k <= len(s) else math.inf
    return pred - q, pred + q


def thompson(arm):
    return max(arm, key=lambda k: random.betavariate(arm[k][0] + 1, arm[k][1] + 1))  # 37


def npv_ccc(cf, wacc, dio, dso, dpo):  # 41
    return {"npv": sum(c / (1 + wacc) ** t for t, c in enumerate(cf)), "ccc": dio + dso - dpo}


def merton(V, D, mu, sig, T=1):  # 42
    dd = (math.log(V / D) + (mu - sig * sig / 2) * T) / (sig * math.sqrt(T))
    return {"dd": dd, "pd": N(-dd)}


def weibull(t, k, lam):
    return math.exp(-((t / lam) ** k))  # 44 peluang masih bertahan


def kelly(p, b, c=0.5):  # 47: taruhan biner, Kelly pecahan c
    from vexra_v31_mesin import kelly as _kelly

    return _kelly([b, -1.0], [p, 1 - p], c)["f"]


def garman_kohlhagen(S0, K, T, rd, rf, sig, call=True):  # 48
    from vexra_v31_mesin import garman_kohlhagen as _gk

    return _gk(S0, K, T, rd, rf, sig, "call" if call else "put")["price"]


SEMUA = {
    f.__name__: f
    for f in (
        liquid,
        hawkes,
        persuasi,
        maut,
        kl_policy,
        snell,
        myerson,
        stackelberg,
        regret,
        double_ml,
        vcg,
        wasserstein2,
        sinkhorn,
        bft,
        conformal,
        thompson,
        npv_ccc,
        merton,
        weibull,
        kelly,
        garman_kohlhagen,
    )
}


def untuk_chat(st, ronde, now):
    """Rumus yang hidup di setiap giliran chat."""
    jam = [(t - now) / 3600 for t in st["t"][:-1]]
    p = st["m"]
    _, k = snell([1, 0.97, 0.94], [p, p])
    gaya = st.setdefault("gaya", thompson({"manfaat": (0, 0), "bukti": (0, 0), "ringkas": (0, 0)}))
    return {
        "intensitas_balas": round(hawkes(jam, 0), 3),
        "saran_waktu": k[min(ronde, 1)],
        "gaya_coba": gaya,
    }


if __name__ == "__main__":
    assert abs(sum(shapley("ab", len).values()) - 2) < 1e-9 and myerson(100, 40) == 70
    assert (
        abs(
            double_ml(
                list(range(40)),
                [i % 3 + i for i in range(40)],
                [2 * (i % 3 + i) + 5 * i for i in range(40)],
            )
            - 2
        )
        < 1e-6
    )
    assert vcg({"a": 9, "b": 7, "c": 4}, 2) == {"a": 4, "b": 4}
    assert abs(sum(map(sum, sinkhorn([0.5, 0.5], [0.3, 0.7], [[0, 1], [1, 0]]))) - 1) < 1e-6
    assert (
        0.5 < persuasi(0.3, 0.5)["peluang_setuju"] < 0.7
        and abs(garman_kohlhagen(1, 1, 1, 0.05, 0.05, 0.2) - 0.0758) < 1e-3
    )
    assert (
        bft([1, 2, 3, 100], 1) == 2.5 and conformal([1] * 20, 10) == (9, 11) and kelly(0.6, 1) > 0
    )
    for f in (
        liquid(0.3, 1, 5),
        hawkes([0], 1),
        maut([1], [1]),
        merton(2, 1, 0, 0.3)["pd"],
        weibull(1, 1, 2),
        wasserstein2([1], [2]),
    ):
        assert f >= 0
    print("OMEGA LULUS:", len(SEMUA), "rumus")

