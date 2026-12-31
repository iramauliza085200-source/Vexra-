"""VEXRA MESIN-1. Spesifikasi dan bukti: test_v31_mesin1.py.
Sumber literatur per bagian ([cek] = halaman sumber sudah diperiksa daring; lainnya rujukan baku, belum diperiksa daring):
 CFR+     Tammelin 2014, arXiv:1407.5042; nilai Kuhn -1/18: Kuhn 1950
 SDDP     Pereira & Pinto 1991, Math. Programming 52
 ERC      Maillard, Roncalli, Teiletche 2010; Spinu 2013 (formulasi log-barrier)
 KMV      Merton 1974, J. Finance 29; Vassalou & Xing 2004
 GK       Garman & Kohlhagen 1983
 MP/BBP   Marchenko & Pastur 1967; Baik, Ben Arous, Peche 2005
 CQR      [cek] Romano, Patterson, Candes 2019, NeurIPS, arXiv:1905.03222
 Shapley  Shapley 1953; Castro dkk. 2009 (sampling)
 Sinkhorn Cuturi 2013, NeurIPS
 PSRL     Osband, Russo, Van Roy 2013
 LTC      Hasani dkk. 2021, AAAI
 Cincin   heuristik graf buatan sendiri (TIDAK berasal dari paper; wajib divalidasi pada data nyata)"""

import math
import itertools
import numpy as np
from scipy.optimize import linprog, fsolve, brentq
from scipy.special import ndtr, logsumexp
import vexra_v31_mesin as dasar


#  CFR+
class Kuhn:
    TERMINAL = ("pp", "pbp", "pbb", "bp", "bb")
    awal = [((a, b), 1 / 6) for a in range(3) for b in range(3) if a != b]

    def utilitas(s, k, h):  # sudut pandang pemain 0
        m = 1 if k[0] > k[1] else -1
        if h == "bp":
            return 1
        if h == "pbp":
            return -1
        return m if h == "pp" else 2 * m


def _sigma(s, key):
    return np.asarray(s.get(key, (0.5, 0.5)), float)


def _nilai(g, k, h, s):
    if h in g.TERMINAL:
        return g.utilitas(k, h)
    p = len(h) % 2
    q = _sigma(s, (p, k[p], h))
    return sum(q[i] * _nilai(g, k, h + a, s) for i, a in enumerate("pb"))


def exploitability(g, s):
    """Rata-rata keuntungan best response; enumerasi semua strategi murni (eksak untuk Kuhn)."""
    total = 0.0
    for p in (0, 1):
        keys = [(p, c, h) for c in range(3) for h in (("", "pb") if p == 0 else ("p", "b"))]
        best = -1e9
        for pil in itertools.product((0, 1), repeat=len(keys)):
            t = dict(s)
            t.update({k: (1 - a, a) for k, a in zip(keys, pil)})
            best = max(
                best, (1 if p == 0 else -1) * sum(w * _nilai(g, k, "", t) for k, w in g.awal)
            )
        total += best
    return total / 2


def cfr_solve(g, iterasi=1000, plus=True):
    R, S = {}, {}

    def jalan(k, h, reach, i, t):
        if h in g.TERMINAL:
            return g.utilitas(k, h) * (1 if i == 0 else -1)
        p = len(h) % 2
        key = (p, k[p], h)
        r = R.setdefault(key, np.zeros(2))
        pos = np.maximum(r, 0)
        q = pos / pos.sum() if pos.sum() > 0 else np.full(2, 0.5)
        u = np.zeros(2)
        for a, c in enumerate("pb"):
            rr = list(reach)
            rr[p] *= q[a]
            u[a] = jalan(k, h + c, rr, i, t)
        v = float(q @ u)
        if p == i:
            r += reach[2] * reach[1 - i] * (u - v)
            if plus:
                np.maximum(r, 0, out=r)
            S.setdefault(key, np.zeros(2))
            S[key] += (t if plus else 1) * reach[i] * q
        return v

    for t in range(1, iterasi + 1):
        for i in (0, 1):
            for k, w in g.awal:
                jalan(k, "", [1.0, 1.0, w], i, t)
    st = {k: v / v.sum() for k, v in S.items()}
    return {
        "infoset": len(st),
        "strategi": st,
        "nilai_p0": sum(w * _nilai(g, k, "", st) for k, w in g.awal),
        "exploitability": exploitability(g, st),
    }


#  SDDP: persediaan multi-periode, permintaan acak
def dp_eksak(K, c, p, h, sc, T):
    V = np.zeros(K + 1)
    for _ in range(T):
        Q = [
            -c * y + sum(w * (p * min(y, d) - h * max(y - d, 0) + V[max(y - d, 0)]) for d, w in sc)
            for y in range(K + 1)
        ]
        V = np.array([max(Q[x:]) + c * x for x in range(K + 1)])
    return V


class SDDP:
    def __init__(s, K, c, p, h, sc, T) -> None:
        s.K, s.c, s.p, s.h, s.sc, s.T = K, c, p, h, sc, T
        s.cut = [[((T - t) * p * K, 0.0)] for t in range(T)] + [[(0.0, 0.0)]]

    def tahap(s, t, x):  # variabel: y, lalu (jual, sisa, theta) per skenario
        n = len(s.sc)
        obj = np.zeros(1 + 3 * n)
        obj[0] = s.c
        Ae = np.zeros((n, 1 + 3 * n))
        A, b = [], []
        for i, (d, w) in enumerate(s.sc):
            j = 1 + 3 * i
            obj[j : j + 3] = -w * s.p, w * s.h, -w
            Ae[i, [0, j, j + 1]] = -1, 1, 1
            for a0, a1 in s.cut[t + 1]:
                row = np.zeros(1 + 3 * n)
                row[j + 2] = 1
                row[j + 1] = -a1
                A.append(row)
                b.append(a0)
        bd = [(x, s.K)] + [z for d, _ in s.sc for z in ((0, d), (0, s.K), (None, None))]
        r = linprog(obj, A_ub=A, b_ub=b, A_eq=Ae, b_eq=np.zeros(n), bounds=bd, method="highs")
        if r.status:
            raise RuntimeError(r.message)
        return -r.fun + s.c * x, s.c - r.lower.marginals[0], r.x[0]

    def solve(s, iterasi=50, maju=2, sim=300, seed=0):
        g = np.random.default_rng(seed)
        d = [z[0] for z in s.sc]
        w = [z[1] for z in s.sc]

        def lintas():
            x, laba, xs = 0.0, 0.0, []
            for t in range(s.T):
                xs.append(x)
                y = s.tahap(t, x)[2]
                q = g.choice(d, p=w)
                sisa = max(y - q, 0)
                laba += -s.c * (y - x) + s.p * min(y, q) - s.h * sisa
                x = sisa
            return xs, laba

        for _ in range(iterasi):
            jejak = [lintas()[0] for _ in range(maju)]
            for t in range(s.T - 1, 0, -1):
                for x in {round(float(j[t]), 8) for j in jejak}:
                    v, m, _ = s.tahap(t, x)
                    s.cut[t].append((v - m * x, m))
        v = s.tahap(0, 0.0)[0]
        u = np.array([lintas()[1] for _ in range(sim)])
        return {
            "nilai_profit": v,
            "batas_bawah": -v,
            "batas_atas": -u.mean(),
            "se_atas": u.std(ddof=1) / math.sqrt(sim),
        }


#  Equal risk contribution
def risk_parity(S, anggaran=None):
    S = np.asarray(S, float)
    n = len(S)
    if np.linalg.eigvalsh(S)[0] <= 0:
        raise ValueError("kovarians harus definit positif")
    b = np.full(n, 1 / n) if anggaran is None else np.asarray(anggaran, float) / np.sum(anggaran)
    y = 1 / np.sqrt(np.diag(S))
    y /= math.sqrt(y @ S @ y)
    for _ in range(200):
        gr = S @ y - b / y
        if np.abs(gr * y).max() < 1e-13:
            break
        dy = np.linalg.solve(S + np.diag(b / y**2), gr)
        a = 1.0
        while np.any(y - a * dy <= 0):
            a /= 2
        y -= a * dy
    w = y / y.sum()
    rc = w * (S @ w) / (w @ S @ w)
    return {"bobot": w, "galat_maks": float(np.abs(rc - b).max())}


#  Merton / KMV
def merton_ekuitas(V, sV, D, r, T):
    d1 = (math.log(V / D) + (r + sV * sV / 2) * T) / (sV * math.sqrt(T))
    d2 = d1 - sV * math.sqrt(T)
    E = V * ndtr(d1) - D * math.exp(-r * T) * ndtr(d2)
    return float(E), float(ndtr(d1) * sV * V / E), float(d1), float(d2)


def kmv(E, sE, D, r, T, mu=None):
    def f(z):
        e, se, _, _ = merton_ekuitas(math.exp(z[0]), math.exp(z[1]), D, r, T)
        return [e / E - 1, se / sE - 1]

    z = fsolve(f, [math.log(E + D * math.exp(-r * T)), math.log(sE * E / (E + D))], xtol=1e-13)
    if max(map(abs, f(z))) > 1e-8:
        raise ValueError("KMV tidak konvergen")
    V, sV = math.exp(z[0]), math.exp(z[1])

    def pd(m):
        return float(ndtr(-(math.log(V / D) + (m - sV * sV / 2) * T) / (sV * math.sqrt(T))))

    utang = V - E
    return {
        "V": V,
        "sigma_V": sV,
        "PD_fisik": pd(r if mu is None else mu),
        "PD_risiko_netral": pd(r),
        "spread_kredit": -math.log(utang / D) / T - r,
    }


#  Garman-Kohlhagen
def gk(S, K, T, rd, rf, s, jenis="call"):
    w = 1 if jenis == "call" else -1
    q = s * math.sqrt(T)
    d1 = (math.log(S / K) + (rd - rf + s * s / 2) * T) / q
    d2 = d1 - q
    a, b = S * math.exp(-rf * T), K * math.exp(-rd * T)
    n = math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi)
    N1, N2 = ndtr(w * d1), ndtr(w * d2)
    return {
        "harga": float(w * (a * N1 - b * N2)),
        "delta": float(w * math.exp(-rf * T) * N1),
        "vega": float(a * n * math.sqrt(T)),
        "theta": float(-a * n * s / (2 * math.sqrt(T)) + w * (rf * a * N1 - rd * b * N2)),
        "rho_domestik": float(w * T * b * N2),
        "rho_asing": float(-w * T * a * N1),
    }


def vol_implisit(harga, S, K, T, rd, rf, jenis="call"):
    def f(s):
        return gk(S, K, T, rd, rf, s, jenis)["harga"] - harga

    if f(1e-6) * f(10.0) > 0:
        raise ValueError("harga di luar batas tanpa-arbitrase")
    return brentq(f, 1e-6, 10.0, xtol=1e-14)


#  Marchenko-Pastur / BBP. X berukuran N variabel x T observasi.
def marchenko_pastur(X, standar=True):
    X = np.asarray(X, float)
    N, T = X.shape
    if standar:
        r = dasar.marchenko_pastur(X.T)  # satu sumber logika dengan MESIN dasar
        return {
            "sinyal": r["n_signal"],
            "korelasi_bersih": r["clean_corr"],
            "eigen": r["eigenvalues"],
        }
    ev = np.linalg.eigvalsh(X @ X.T / T)
    tepi = dasar.mp_edges(N / T)[1] + 2 * N ** (-2 / 3)  # margin fluktuasi tepi
    return {"sinyal": int((ev > tepi).sum()), "eigen": ev}


def bbp_eigen(spike, q):
    return (1 + spike) * (1 + q / spike) if spike > math.sqrt(q) else (1 + math.sqrt(q)) ** 2


#  Konformal
def _kuantil(x, y, tau):  # regresi kuantil linear (pinball loss) sebagai LP
    n = len(x)
    A = np.c_[np.ones(n), x]
    r = linprog(
        np.r_[0, 0, np.full(n, tau), np.full(n, 1 - tau)],
        A_eq=np.c_[A, np.eye(n), -np.eye(n)],
        b_eq=y,
        bounds=[(None, None)] * 2 + [(0, None)] * (2 * n),
        method="highs",
    )
    return r.x[:2]


class CQR:
    def __init__(s, alpha=0.1) -> None:
        s.alpha = alpha

    def _belah(s, x, y, seed):
        i = np.random.default_rng(seed).permutation(len(x))
        m = len(x) // 2
        return x[i[:m]], y[i[:m]], x[i[m:]], y[i[m:]]

    def _q(s, skor):
        k = math.ceil((len(skor) + 1) * (1 - s.alpha))
        return math.inf if k > len(skor) else np.sort(skor)[k - 1]

    def _dasar(s, x):
        return [b[0] + b[1] * x for b in s.b]

    def fit(s, x, y, seed=0):
        a, b, c, d = s._belah(x, y, seed)
        s.b = [_kuantil(a, b, s.alpha / 2), _kuantil(a, b, 1 - s.alpha / 2)]
        lo, hi = s._dasar(c)
        s.q = s._q(np.maximum(lo - d, d - hi))
        return s

    def predict(s, x):
        lo, hi = s._dasar(x)
        return lo - s.q, hi + s.q


class SplitKonformal(CQR):
    def fit(s, x, y, seed=0):
        a, b, c, d = s._belah(x, y, seed)
        s.k = np.polyfit(a, b, 1)
        s.q = s._q(np.abs(d - np.polyval(s.k, c)))
        return s

    def predict(s, x):
        m = np.polyval(s.k, x)
        return m - s.q, m + s.q


#  Shapley
def shapley_eksak(n, v):
    m = np.arange(1 << n)
    val = np.array([v(int(i)) for i in m], float)
    besar = sum((m >> i) & 1 for i in range(n))
    w = np.array(
        [math.factorial(k) * math.factorial(n - k - 1) / math.factorial(n) for k in range(n)]
    )
    phi = np.empty(n)
    for i in range(n):
        t = m[((m >> i) & 1) == 0]
        phi[i] = np.dot(w[besar[t]], val[t | (1 << i)] - val[t])
    phi = np.round(phi, 12)
    return {
        "phi": phi,
        "efisien": bool(abs(phi.sum() - val[-1] + val[0]) < 1e-8 * max(1, abs(val[-1]))),
    }


def shapley_sampling(n, v, sampel=2000, seed=0):
    g = np.random.default_rng(seed)
    memo = {}

    def f(m):
        return memo[m] if m in memo else memo.setdefault(m, v(m))

    X = np.empty((sampel, n))
    for r in range(sampel):
        m = 0
        for i in g.permutation(n):
            i = int(i)
            X[r, i] = f(m | 1 << i) - f(m)
            m |= 1 << i
    phi = X.mean(0)
    return {
        "phi": phi,
        "se": X.std(0, ddof=1) / math.sqrt(sampel),
        "efisien": bool(abs(phi.sum() - f((1 << n) - 1) + f(0)) < 1e-6),
    }


#  Optimal transport
def ot_eksak(a, b, C):
    n, m = C.shape
    A = np.vstack([np.kron(np.eye(n), np.ones(m)), np.kron(np.ones(n), np.eye(m))])
    r = linprog(C.ravel(), A_eq=A[:-1], b_eq=np.r_[a, b][:-1], method="highs")
    return float(r.fun), r.x.reshape(n, m)


def sinkhorn_log(a, b, C, eps):
    """Sinkhorn domain-log dengan annealing, lalu Newton pada dual agar konvergen untuk eps kecil."""
    n, m = C.shape
    f = np.zeros(n)
    g = np.zeros(m)
    e = max(eps, float(np.ptp(C)))
    while True:
        for _ in range(200):
            f = e * (np.log(a) - logsumexp((g[None, :] - C) / e, axis=1))
            g = e * (np.log(b) - logsumexp((f[:, None] - C) / e, axis=0))
        if e <= eps:
            break
        e = max(eps, e / 2)

    def plan(f, g):
        return np.exp((f[:, None] + g[None, :] - C) / eps)

    def dual(f, g):
        return a @ f + b @ g - eps * plan(f, g).sum()

    for _ in range(100):
        P = plan(f, g)
        gr = np.r_[a - P.sum(1), b - P.sum(0)]
        if np.abs(gr).max() < 1e-9:
            break
        H = np.block([[np.diag(P.sum(1)), P], [P.T, np.diag(P.sum(0))]]) / eps
        d = np.linalg.lstsq(H + 1e-12 * np.eye(n + m), gr, rcond=None)[0]
        t = 1.0
        d0 = dual(f, g)
        while t > 1e-6 and not dual(f + t * d[:n], g + t * d[n:]) >= d0:
            t /= 2
        f, g = f + t * d[:n], g + t * d[n:]
    P = plan(f, g)
    return {
        "plan": P,
        "biaya": float((P * C).sum()),
        "galat_marginal": float(max(np.abs(P.sum(1) - a).max(), np.abs(P.sum(0) - b).max())),
    }


#  PSRL (MDP episodik)
def riverswim(n=6):
    P = np.zeros((n, 2, n))
    R = np.zeros((n, 2))
    for s in range(n):
        P[s, 0, max(s - 1, 0)] = 1
        maju, diam, mundur = (
            (0.6, 0.4, 0) if s == 0 else ((0, 0.6, 0.4) if s == n - 1 else (0.35, 0.6, 0.05))
        )
        P[s, 1, min(s + 1, n - 1)] += maju
        P[s, 1, s] += diam
        P[s, 1, max(s - 1, 0)] += mundur
    R[0, 0] = 0.005
    R[n - 1, 1] = 1
    return {"P": P, "R": R, "H": 20}


def _rencana(P, R, H):
    V = np.zeros(len(R))
    pi = []
    for _ in range(H):
        Q = R + P @ V
        pi.append(Q.argmax(1))
        V = Q.max(1)
    return pi[::-1], V


def psrl_jalankan(env, episode=200, mode="psrl", seed=0, eps=0.1):
    g = np.random.default_rng(seed)
    P, R, H = env["P"], env["R"], env["H"]
    nS, nA = R.shape
    N = np.zeros((nS, nA, nS))
    jum = np.zeros((nS, nA))
    opt = _rencana(P, R, H)[1][0]
    reg = []
    for _ in range(episode):
        n = N.sum(2)
        if mode == "psrl":
            Pm = g.gamma(N + 1 / nS)
            Pm /= Pm.sum(2, keepdims=True)
            Rm = g.normal(jum / (n + 1), 1 / np.sqrt(n + 1))
        else:
            Pm = (N + 1e-3) / (N + 1e-3).sum(2, keepdims=True)
            Rm = jum / np.maximum(n, 1)
        pi = _rencana(Pm, Rm, H)[0]
        V = np.zeros(nS)  # nilai kebijakan pada MDP asli (regret eksak)
        for h in range(H - 1, -1, -1):
            Q = R + P @ V
            V = (
                Q[np.arange(nS), pi[h]]
                if mode == "psrl"
                else (1 - eps) * Q[np.arange(nS), pi[h]] + eps * Q.mean(1)
            )
        reg.append(opt - V[0])
        s = 0
        for h in range(H):
            a = int(pi[h][s]) if mode == "psrl" or g.random() > eps else int(g.integers(nA))
            t = g.choice(nS, p=P[s, a])
            N[s, a, t] += 1
            jum[s, a] += R[s, a]
            s = t
    return {"regret_kumulatif": np.cumsum(reg)}


#  Cincin penipuan: atribut yang membentuk segitiga lintas akun
def deteksi_cincin(akun, derajat_maks=20, min_akun=3):
    pemilik = {}
    for a, at in akun.items():
        for x in at:
            pemilik.setdefault(x, set()).add(a)
    boleh = {x for x, o in pemilik.items() if 2 <= len(o) <= derajat_maks}
    tetangga = {x: {y for a in pemilik[x] for y in akun[a] if y in boleh and y != x} for x in boleh}
    induk = {}

    def akar(x):
        while induk.setdefault(x, x) != x:
            induk[x] = induk[induk[x]]
            x = induk[x]
        return x

    for x in boleh:
        for y in tetangga[x]:
            if len(pemilik[x] & pemilik[y]) >= 2:
                induk[akar(y)] = akar(x)
            for z in tetangga[x] & tetangga[y]:
                saksi = [pemilik[i] & pemilik[j] for i, j in ((x, y), (x, z), (y, z))]
                if len(set().union(*saksi)) >= 2:
                    induk[akar(y)] = akar(x)
                    induk[akar(z)] = akar(x)
    grup = {}
    for x in list(induk):
        grup.setdefault(akar(x), set()).add(x)
    hasil = [
        sorted(a for a in set().union(*(pemilik[x] for x in g)) if len(akun[a] & g) >= 2)
        for g in grup.values()
    ]
    return {"cincin": [{"akun": h} for h in hasil if len(h) >= min_akun]}


#  Liquid time-constant
class LTC:
    def __init__(s, n, m, tau=1.0, seed=0, skala=1.0) -> None:
        g = np.random.default_rng(seed)
        s.W = g.normal(0, skala / math.sqrt(n), (n, n))
        s.U = g.normal(0, skala, (n, m))
        s.b = g.normal(size=n)
        s.A = g.uniform(-1, 1, n)
        s.tau = tau

    def _f(s, x, I):
        return 1 / (1 + np.exp(-(s.W @ x + s.U @ I + s.b)))

    def _dx(s, x, I):
        f = s._f(x, I)
        return -(1 / s.tau + f) * x + f * s.A

    def rk4(s, x, I, dt):
        a = s._dx(x, I)
        b = s._dx(x + dt / 2 * a, I)
        c = s._dx(x + dt / 2 * b, I)
        d = s._dx(x + dt * c, I)
        return x + dt / 6 * (a + 2 * b + 2 * c + d)

    #  eksponensial titik-tengah: orde 2 dan selalu terbatas
    def langkah(s, x, I, dt, sub=4):
        h = dt / sub

        def maju(x, z, h):
            f = s._f(z, I)
            l = 1 / s.tau + f
            t = f * s.A / l
            return t + (x - t) * np.exp(-h * l)

        for _ in range(sub):
            x = maju(x, maju(x, x, h / 2), h)
        return x

