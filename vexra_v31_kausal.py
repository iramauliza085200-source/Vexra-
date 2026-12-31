"""VEXRA v31 kausal dan survival: Persistent Homology (Rips H0/H1), Double ML (cross-fitting), Cox PH (Breslow, Newton), Weibull PH (MLE). stdlib saja.
Tes: python vexra_v31_kausal.py --selftest"""

import sys
import random
import itertools
from math import exp, log, sqrt
from vexra_v31_blueprint import solve, dot


def persistent_homology(P, eps_max=None):
    """Filtrasi Vietoris-Rips sampai dimensi 2, reduksi matriks batas Z2. Hasil: interval (lahir, mati) H0 dan H1; mati=inf bila esensial."""
    n = len(P)
    D = {
        (i, j): sqrt(sum((a - b) ** 2 for a, b in zip(P[i], P[j])))
        for i in range(n)
        for j in range(i + 1, n)
    }
    mx = float("inf") if eps_max is None else eps_max
    S = [(0.0, 0, (i,)) for i in range(n)] + [(w, 1, e) for e, w in D.items() if w <= mx]
    for a, b, c in itertools.combinations(range(n), 3):
        w = max(D[a, b], D[a, c], D[b, c])
        if w <= mx:
            S.append((w, 2, (a, b, c)))
    S.sort()
    idx = {s[2]: i for i, s in enumerate(S)}
    cols = [{idx[s[:k] + s[k + 1 :]] for k in range(len(s))} if dm else set() for _, dm, s in S]
    low, pair, used = {}, [], set()
    for j, c in enumerate(cols):
        while c and max(c) in low:
            c ^= cols[low[max(c)]]
        if c:
            i = max(c)
            low[i] = j
            pair.append((S[i][1], S[i][0], S[j][0]))
            used.update((i, j))
    inf = float("inf")
    H = {0: [], 1: []}
    for dm, b, d in pair:
        if dm in H and d > b:
            H[dm].append((b, d))
    for i, (f, dm, _) in enumerate(S):
        if i not in used and not cols[i] and dm in H:
            H[dm].append((f, inf))
    return {
        "H0": sorted(H[0]),
        "H1": sorted(H[1]),
        "umur_H1_maks": max([d - b for b, d in H[1] if d < inf], default=0.0),
    }


def double_ml(Y, T, X, K=5, seed=1, lam=1e-3):
    """Model linear parsial Y = theta*T + g(X) + e. Penyaring pengganggu: ridge pada [1,x,x^2], cross-fitting K lipatan, galat baku robust (sandwich)."""
    n = len(Y)

    def F(x):
        return [1.0] + list(x) + [v * v for v in x]

    idx = list(range(n))
    random.Random(seed).shuffle(idx)
    ry, rt = [0.0] * n, [0.0] * n

    def fit(tr, z):
        Ft = [F(X[i]) for i in tr]
        m = len(Ft[0])
        return solve(
            [[sum(r[a] * r[c] for r in Ft) for c in range(m)] for a in range(m)],
            [sum(r[a] * z[i] for r, i in zip(Ft, tr)) for a in range(m)],
            lam,
        )

    for k in range(K):
        fs = set(idx[k::K])
        tr = [i for i in range(n) if i not in fs]
        wy, wt = fit(tr, Y), fit(tr, T)
        for i in fs:
            f = F(X[i])
            ry[i] = Y[i] - dot(wy, f)
            rt[i] = T[i] - dot(wt, f)
    th = dot(rt, ry) / dot(rt, rt)
    J = dot(rt, rt) / n
    se = sqrt(sum(((a - th * b) * b) ** 2 for a, b in zip(ry, rt)) / n / n) / J
    return {"theta": th, "se": se, "ci95": (th - 1.96 * se, th + 1.96 * se)}


def _inv(H):
    n = len(H)
    c = [solve(H, [float(i == j) for i in range(n)]) for j in range(n)]
    return [[c[j][i] for j in range(n)] for i in range(n)]


def cox_ph(t, e, X, it=40):
    """Cox proportional hazards (Breslow). Satu implementasi di vexra_v31_mesin; di sini hanya bentuk keluaran: beta, se, loglik, hazard dasar kumulatif."""
    from vexra_v31_mesin import cox_ph as _cox

    r = _cox(t, e, X, maxit=it)
    te, H0 = r["cum_baseline_hazard"]
    return {
        "beta": [float(b) for b in r["beta"]],
        "se": [float(s) for s in r["se"]],
        "loglik": r["loglik"],
        "hazard_dasar": [(float(a), float(b)) for a, b in zip(te, H0)],
    }


def cox_survival(m, x, tt):
    H0 = 0.0
    for ti, h in m["hazard_dasar"]:
        if ti <= tt:
            H0 = h
        else:
            break
    return exp(-H0 * exp(dot(m["beta"], x)))


def weibull_ph(t, e, X=None):
    """Weibull PH, MLE. Satu implementasi di vexra_v31_mesin; di sini hanya bentuk keluaran: k, log_lambda, beta."""
    from vexra_v31_mesin import weibull_ph as _wb

    r = _wb(t, e, X)
    return {
        "k": float(r["shape"]),
        "log_lambda": float(r["intercept"]),
        "beta": [float(b) for b in r["beta"]],
    }


def weibull_survival(m, x, tt):
    return exp(-exp(m["log_lambda"] + dot(m["beta"], x)) * tt ** m["k"])


K = {
    "persistent_homology": persistent_homology,
    "double_ml_penuh": double_ml,
    "cox_ph": cox_ph,
    "cox_survival": cox_survival,
    "weibull_ph": weibull_ph,
    "weibull_survival": weibull_survival,
}


def pasang() -> None:
    import vexra_v31_riset as r

    r.daftarkan_rumus(K)


def selftest():
    n = 0

    def T(ok, nama) -> None:
        nonlocal n
        assert ok, "GAGAL: " + nama
        n += 1

    import math

    g = random.Random(3)
    ph = persistent_homology(
        [[math.cos(2 * math.pi * i / 12), math.sin(2 * math.pi * i / 12)] for i in range(12)]
    )
    T(
        len([1 for b, d in ph["H0"] if d == float("inf")]) == 1
        and len(ph["H0"]) == 12
        and ph["umur_H1_maks"] > 0.8
        and len(ph["H1"]) == 1,
        "persistent_homology lingkaran: 1 komponen, 1 siklus panjang",
    )
    X = [[g.gauss(0, 1), g.gauss(0, 1)] for _ in range(1500)]
    Tr = [0.5 * x[0] ** 2 + 0.5 * x[1] + g.gauss(0, 1) for x in X]
    Y = [2 * t + 1.5 * x[0] ** 2 + x[1] + g.gauss(0, 1) for t, x in zip(Tr, X)]
    d = double_ml(Y, Tr, X)
    T(abs(d["theta"] - 2) < 0.15 and d["ci95"][0] < 2 < d["ci95"][1] + 0.1, "double_ml theta=2")
    xs = [[g.gauss(0, 1)] for _ in range(1500)]
    tt = [-log(g.random()) / exp(0.7 * x[0]) for x in xs]
    ce = [g.expovariate(0.3) for _ in xs]
    c = cox_ph([min(a, b) for a, b in zip(tt, ce)], [int(a <= b) for a, b in zip(tt, ce)], xs)
    T(abs(c["beta"][0] - 0.7) < 0.12 and c["se"][0] < 0.1, "cox beta=0.7")
    T(
        cox_survival(c, [0.0], 1.0) > cox_survival(c, [2.0], 1.0),
        "cox survival menurun terhadap risiko",
    )
    tw = [(-log(g.random()) / exp(0.5 * x[0])) ** (1 / 1.5) for x in xs]
    w = weibull_ph(tw, [1] * len(tw), xs)
    T(abs(w["k"] - 1.5) < 0.12 and abs(w["beta"][0] - 0.5) < 0.12, "weibull k=1.5 beta=0.5")
    return n


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        print("OK", selftest(), "tes lulus")

