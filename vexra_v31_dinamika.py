"""VEXRA v31 - Komponen 4 (Hawkes) dan 5 (Mutual Information), versi penuh. Hanya numpy+scipy, tanpa DB/jaringan.
Hawkes: simulasi Ogata thinning, MLE eksak O(n) kernel eksponensial, galat baku (Hessian numerik), uji kecocokan time-rescaling, ramalan kondisional.
Mutual Info: plug-in diskret (+koreksi Miller-Madow), estimator KSG kontinu (algoritma 1), uji permutasi."""

from __future__ import annotations
import numpy as np
from scipy import optimize, stats, special
from scipy.spatial import cKDTree


#  HAWKES (kernel eksponensial)
#  lambda(t) = mu + alpha*beta*sum_{ti<t} exp(-beta (t-ti)); alpha = rasio percabangan (stasioner bila < 1)
def hawkes_simulasi(mu, alpha, beta, T, seed=0, riwayat=(), t0=0.0):
    """Ogata thinning. riwayat = waktu kejadian sebelum t0 (kondisional). Mengembalikan kejadian di (t0, T]."""
    if mu <= 0 or beta <= 0 or alpha < 0:
        raise ValueError("mu,beta > 0 dan alpha >= 0")
    rng = np.random.default_rng(seed)
    ev = list(riwayat)
    keluar = []
    t = t0
    lam = lambda s: (
        mu + alpha * beta * sum(np.exp(-beta * (s - x)) for x in ev[-200:] if x < s) if ev else mu
    )
    while True:
        #  batas atas: intensitas segera setelah kejadian terakhir tak lebih dari lam+alpha*beta
        M = lam(t) + (alpha * beta if ev else 0.0)
        t += rng.exponential(1 / M)
        if t > T:
            break
        if rng.uniform() * M <= lam(t):
            ev.append(t)
            keluar.append(t)
    return np.array(keluar)


def _nll(p, t, T):
    mu, a, b = p
    n = len(t)
    A = np.zeros(n)
    dt = np.diff(t)
    for i in range(1, n):
        A[i] = np.exp(-b * dt[i - 1]) * (1 + A[i - 1])
    lam = mu + a * b * A
    if (lam <= 0).any():
        return 1e18
    return -(np.log(lam).sum() - mu * T - a * (1 - np.exp(-b * (T - t))).sum())


def hawkes_fit(t, T=None):
    """MLE (mu, alpha, beta) + galat baku + uji time-rescaling (KS). t = waktu kejadian terurut, mulai >= 0."""
    t = np.sort(np.asarray(t, float))
    n = len(t)
    if n < 30:
        raise ValueError("butuh >= 30 kejadian untuk estimasi yang bermakna")
    T = float(T if T is not None else t[-1] + 1e-9)
    if t[-1] > T:
        raise ValueError("T harus >= kejadian terakhir")
    rate = n / T
    best = None
    for a0 in (0.2, 0.5, 0.8):
        for b0 in (
            0.5 / np.median(np.diff(t)).clip(1e-9) * 0.1,
            1.0 / np.mean(np.diff(t)),
            5.0 / np.mean(np.diff(t)),
        ):
            r = optimize.minimize(
                _nll,
                [rate * (1 - a0), a0, b0],
                args=(t, T),
                method="L-BFGS-B",
                bounds=[(1e-9, None), (1e-9, 0.9999), (1e-6, None)],
            )
            if best is None or r.fun < best.fun:
                best = r
    mu, a, b = best.x
    H = _hess(lambda p: _nll(p, t, T), best.x)
    try:
        se = np.sqrt(np.clip(np.diag(np.linalg.inv(H)), 0, None))
    except np.linalg.LinAlgError:
        se = np.full(3, np.nan)
    #  time-rescaling: selisih kompensator antar kejadian ~ Exp(1) bila model benar
    A = np.zeros(n)
    for i in range(1, n):
        A[i] = np.exp(-b * (t[i] - t[i - 1])) * (1 + A[i - 1])
    Lam = mu * t + a * (np.arange(n) - A)  # sum_{j<i}(1-exp(-b(ti-tj))) = i - A_i
    u = np.diff(np.concatenate([[0.0], Lam]))
    ks = stats.kstest(u, "expon")
    return {
        "mu": mu,
        "alpha": a,
        "beta": b,
        "se": dict(zip(("mu", "alpha", "beta"), se)),
        "nll": best.fun,
        "n": n,
        "T": T,
        "aic": 2 * best.fun + 6,
        "ks_p": float(ks.pvalue),
        "stasioner": a < 1,
        "setengah_umur": float(np.log(2) / b),
        "laju_rata2": mu / (1 - a),
    }


def _hess(f, x, h=1e-4):
    k = len(x)
    H = np.zeros((k, k))
    x = np.asarray(x, float)
    for i in range(k):
        for j in range(k):
            ei, ej = np.zeros(k), np.zeros(k)
            hi, hj = h * max(1, abs(x[i])), h * max(1, abs(x[j]))
            ei[i], ej[j] = hi, hj
            H[i, j] = (f(x + ei + ej) - f(x + ei - ej) - f(x - ei + ej) + f(x - ei - ej)) / (
                4 * hi * hj
            )
    return H


def hawkes_ramal(par, t, T, horizon, n_jalur=400, seed=1):
    """Ramalan jumlah kejadian di (T, T+horizon] kondisional pada riwayat t; mean + kuantil 5/95 dari simulasi."""
    c = [
        len(
            hawkes_simulasi(
                par["mu"], par["alpha"], par["beta"], T + horizon, seed + i, riwayat=list(t), t0=T
            )
        )
        for i in range(n_jalur)
    ]
    return {
        "mean": float(np.mean(c)),
        "q05": float(np.quantile(c, 0.05)),
        "q95": float(np.quantile(c, 0.95)),
        "dasar_poisson": par["laju_rata2"] * horizon,
    }


#  MUTUAL INFORMATION
def mi_diskret(x, y, miller_madow=True):
    """MI plug-in (nat) untuk variabel diskret, koreksi bias Miller-Madow: +(Kxy-Kx-Ky+1)/(2N)."""
    x, y = np.asarray(x), np.asarray(y)
    if len(x) != len(y) or len(x) < 2:
        raise ValueError("panjang x,y harus sama dan >= 2")
    _, xi = np.unique(x, return_inverse=True)
    _, yi = np.unique(y, return_inverse=True)
    C = np.zeros((xi.max() + 1, yi.max() + 1))
    np.add.at(C, (xi, yi), 1)
    N = C.sum()
    P = C / N
    px, py = P.sum(1), P.sum(0)
    nz = P > 0
    mi = float((P[nz] * np.log(P[nz] / np.outer(px, py)[nz])).sum())
    if miller_madow:
        mi += ((C > 0).sum() - (px > 0).sum() - (py > 0).sum() + 1) / (2 * N)
    return max(mi, 0.0)


def mi_ksg(x, y, k=5, seed=0):
    """KSG (Kraskov-Stogbauer-Grassberger 2004) algoritma 1, norma Chebyshev; MI dalam nat. Derau kecil mematahkan ikatan."""
    x = np.asarray(x, float).reshape(len(x), -1)
    y = np.asarray(y, float).reshape(len(y), -1)
    n = len(x)
    if n != len(y) or n <= k + 1:
        raise ValueError("butuh n > k+1 dan panjang sama")
    rng = np.random.default_rng(seed)
    x = x + 1e-10 * rng.standard_normal(x.shape)
    y = y + 1e-10 * rng.standard_normal(y.shape)

    def sd(z):
        return z / (z.std(0, keepdims=True) + 1e-12)

    x, y = sd(x), sd(y)
    z = np.hstack([x, y])
    eps = cKDTree(z).query(z, k + 1, p=np.inf)[0][:, -1]
    tx, ty = cKDTree(x), cKDTree(y)
    nx = np.array([len(tx.query_ball_point(x[i], eps[i] - 1e-15, p=np.inf)) - 1 for i in range(n)])
    ny = np.array([len(ty.query_ball_point(y[i], eps[i] - 1e-15, p=np.inf)) - 1 for i in range(n)])
    return float(
        max(
            special.digamma(k)
            + special.digamma(n)
            - np.mean(special.digamma(nx + 1) + special.digamma(ny + 1)),
            0.0,
        )
    )


def mi_uji(x, y, k=5, n_perm=100, seed=0):
    """Uji independensi dengan permutasi: p = (1 + #{MI_perm >= MI_obs}) / (n_perm + 1)."""
    rng = np.random.default_rng(seed)
    obs = mi_ksg(x, y, k)
    y = np.asarray(y)
    perm = [mi_ksg(x, y[rng.permutation(len(y))], k) for _ in range(n_perm)]
    return {
        "mi_nat": obs,
        "mi_bit": obs / np.log(2),
        "p": (1 + sum(m >= obs for m in perm)) / (n_perm + 1),
        "mi_acak_rata2": float(np.mean(perm)),
    }

