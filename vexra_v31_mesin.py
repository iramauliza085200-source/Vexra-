"""VEXRA v31 MESIN - komponen algoritma dengan logika penuh + uji kebenaran-dasar.
Komponen: 9 Snell | 11 Rubinstein | 12 Myerson | 14 Stackelberg | 15 CFR | 17 VCG | 18 Shapley
          19 Wasserstein/OT | 41 NPV/IRR/CCC | 42 Merton | 43 ES | 47 Kelly (limit_kredit) | 48 Garman-Kohlhagen
Tanpa DB, tanpa jaringan. Butuh numpy + scipy.
Pasang: taruh di folder yang sama, lalu pada vexra_v31.py ubah MODS menjadi ("mesin",) + MODS
(_load memakai setdefault, jadi modul PERTAMA menang atas fungsi lama bernama sama).
Uji:  python vexra_v31_mesin.py --selftest"""

import math
import itertools
import sys
import numpy as np
from scipy.optimize import linprog as _linprog, linear_sum_assignment as _lsa, fsolve as _fsolve
from scipy.stats import norm as _norm


#  9. SNELL (penghentian optimal pada rantai Markov)
def snell(P, g, N=None, beta=1.0, tol=1e-13, maxit=200000):
    """Envelope Snell: V = max(g, beta*P V). N=langkah tersisa (hingga) atau None (tak hingga, butuh beta<1)."""
    P = np.asarray(P, float)
    g = np.asarray(g, float)
    n = len(g)
    if P.shape != (n, n) or (P < -1e-12).any() or not np.allclose(P.sum(1), 1, atol=1e-9):
        raise ValueError("P harus matriks stokastik n x n")
    if N is not None:
        V = g.copy()
        stops = []
        for _ in range(int(N)):
            C = beta * P @ V
            stops.append(g >= C - 1e-12)
            V = np.maximum(g, C)
        return {
            "value": V,
            "stop": stops[-1] if stops else np.ones(n, bool),
            "stop_by_steps_left": stops[::-1],
        }
    if beta >= 1:
        raise ValueError("horizon tak hingga butuh beta<1")
    V = g.copy()
    for _ in range(maxit):
        Vn = np.maximum(g, beta * P @ V)
        if np.abs(Vn - V).max() < tol:
            V = Vn
            break
        V = Vn
    return {"value": V, "stop": g >= beta * P @ V - 1e-12}


#  11. RUBINSTEIN (tawar-menawar bergiliran)
def rubinstein(d1, d2, n=None):
    """Bagian pemain 1 (penawar pertama). n=None: horizon tak hingga SPE = (1-d2)/(1-d1 d2). n hingga: induksi mundur."""
    if not (0 <= d1 <= 1 and 0 <= d2 <= 1):
        raise ValueError("faktor diskon di [0,1]")
    if n is None:
        if d1 * d2 == 1:
            raise ValueError("d1=d2=1 tak terdefinisi")
        x = (1 - d2) / (1 - d1 * d2)
        return {"p1": x, "p2": 1 - x}
    v = 1.0  # periode terakhir: penawar ambil semua
    #  t=periode (1-based) penawar; penjawab = penawar periode t+1
    for t in range(n - 1, 0, -1):
        resp_d = d2 if t % 2 == 1 else d1  # penawar ganjil=P1 -> penjawab P2
        v = 1 - resp_d * v
    return {"p1": v, "p2": 1 - v}


#  12. MYERSON (lelang optimal, nilai diskret iid)
def _myerson_rev(v, F, n, r):
    Fm = float(F[v < r][-1]) if (v < r).any() else 0.0
    cdfS = F**n + n * F ** (n - 1) * (1 - F)
    pmfS = np.diff(cdfS, prepend=1.0 if n == 1 else 0.0)
    return r * ((Fm**n + n * Fm ** (n - 1) * (1 - Fm)) - Fm**n) + float((v * pmfS)[v >= r].sum())


def myerson(vals, probs, n=2):
    """Harga cadangan optimal lelang harga-kedua n penawar iid. Mengembalikan nilai virtual, cadangan, pendapatan."""
    v = np.asarray(vals, float)
    p = np.asarray(probs, float)
    if (p < 0).any() or p.sum() <= 0 or n < 1:
        raise ValueError("probabilitas/n tidak valid")
    o = np.argsort(v)
    v, p = v[o], p[o] / p.sum()
    F = np.cumsum(p)
    F[-1] = 1.0
    phi = v - np.append(np.diff(v), 0.0) * (1 - F) / p
    cands = np.unique(np.append(v, 0.0))
    revs = np.array([_myerson_rev(v, F, n, r) for r in cands])
    k = int(np.argmax(revs))
    pos = np.nonzero(phi >= 0)[0]
    return {
        "reserve": float(cands[k]),
        "revenue": float(revs[k]),
        "revenue_no_reserve": _myerson_rev(v, F, n, float(v[0])),
        "virtual_values": phi,
        "reserve_virtual_rule": float(v[pos[0]]) if len(pos) else None,
    }


#  14. STACKELBERG (kuat, Conitzer-Sandholm LP)
def stackelberg(A, B):
    """A,B: matriks m x n (baris=aksi pemimpin, kolom=aksi pengikut). Pemimpin berkomitmen campuran; seri dipecah menguntungkan pemimpin."""
    A = np.asarray(A, float)
    B = np.asarray(B, float)
    m, n = A.shape
    best = None
    for j in range(n):
        ub = np.array([B[:, k] - B[:, j] for k in range(n) if k != j]) if n > 1 else None
        r = _linprog(
            -A[:, j],
            A_ub=ub,
            b_ub=np.zeros(n - 1) if n > 1 else None,
            A_eq=np.ones((1, m)),
            b_eq=[1],
            bounds=[(0, 1)] * m,
            method="highs",
        )
        if r.status == 0 and (best is None or -r.fun > best["leader"] + 1e-12):
            x = np.clip(r.x, 0, 1)
            x /= x.sum()
            best = {
                "leader": float(-r.fun),
                "x": x,
                "follower_action": j,
                "follower": float(x @ B[:, j]),
            }
    return best


#  15. CFR (Kuhn poker, vanila) + eksploitabilitas
def _kt(c, h):
    n = len(h)
    if n > 1:
        hi = c[n % 2] > c[1 - n % 2]
        if h[-1] == "p":
            return (1 if hi else -1) if h == "pp" else 1
        if h[-2:] == "bb":
            return 2 if hi else -2
    return None


def _kev(c, h, sg):  # utilitas pemain 0
    t = _kt(c, h)
    pl = len(h) % 2
    if t is not None:
        return t if pl == 0 else -t
    s = sg(str(c[pl]) + h)
    return s[0] * _kev(c, h + "p", sg) + s[1] * _kev(c, h + "b", sg)


_DEALS = list(itertools.permutations([1, 2, 3], 2))


def _ISETS(pl):
    return [str(c) + h for c in (1, 2, 3) for h in (("", "pb") if pl == 0 else ("p", "b"))]


def cfr(iters=4000):
    R, S = {}, {}

    def rec(c, h, p0, p1):
        t = _kt(c, h)
        if t is not None:
            return t
        pl = len(h) % 2
        I = str(c[pl]) + h
        r = R.setdefault(I, [0.0, 0.0])
        s = S.setdefault(I, [0.0, 0.0])
        pos = [max(x, 0) for x in r]
        z = sum(pos)
        st = [x / z for x in pos] if z > 0 else [0.5, 0.5]
        for a in (0, 1):
            s[a] += (p0 if pl == 0 else p1) * st[a]
        u = [0.0, 0.0]
        for a, ch in enumerate("pb"):
            u[a] = -rec(c, h + ch, p0 * st[a] if pl == 0 else p0, p1 * st[a] if pl == 1 else p1)
        nu = st[0] * u[0] + st[1] * u[1]
        for a in (0, 1):
            r[a] += (p1 if pl == 0 else p0) * (u[a] - nu)
        return nu

    for _ in range(iters):
        for c in _DEALS:
            rec(c, "", 1.0, 1.0)
    avg = {
        I: [x / (s[0] + s[1]) for x in s] if s[0] + s[1] > 0 else [0.5, 0.5] for I, s in S.items()
    }

    def sg(I):
        return avg.get(I, [0.5, 0.5])

    value = sum(_kev(c, "", sg) for c in _DEALS) / 6

    #  respons terbaik eksak lewat enumerasi strategi murni (64)
    def br(pl):
        isets = _ISETS(pl)
        bestv = -9
        for bits in itertools.product((0, 1), repeat=6):
            pure = dict(zip(isets, bits))

            def f(I):
                return [1 - pure[I], pure[I]] if I in pure else sg(I)

            u = sum(_kev(c, "", f) for c in _DEALS) / 6
            bestv = max(bestv, u if pl == 0 else -u)
        return bestv

    return {"value_p1": value, "exploitability": (br(0) + br(1)) / 2, "strategy": avg}


#  17. VCG (permintaan-satuan, Clarke pivot)
def vcg(V):
    """V[i][j]=nilai penawar i untuk barang j (maks 1 barang per penawar). Mengembalikan alokasi & bayaran pivot Clarke."""
    V = np.asarray(V, float)
    n, m = V.shape
    W = np.hstack([V, np.zeros((n, n))])

    def solve(idx):
        if not idx:
            return 0.0, {}
        r, c = _lsa(-W[idx])
        return float(W[idx][r, c].sum()), {idx[a]: int(b) for a, b in zip(r, c)}

    tot, al = solve(list(range(n)))
    alloc = {i: (j if j < m else None) for i, j in al.items()}
    pay = []
    for i in range(n):
        w_wo, _ = solve([k for k in range(n) if k != i])
        others = tot - (V[i, al[i]] if al[i] < m else 0.0)
        pay.append(float(w_wo - others))
    return {"welfare": tot, "alloc": alloc, "pay": pay}


#  18. SHAPLEY (eksak bitmask / Monte Carlo permutasi)
def shapley(v, n, exact_max=16, samples=20000, seed=0):
    """v(frozenset)->nilai koalisi. Eksak untuk n<=exact_max (2^n), selain itu rata-rata kontribusi marginal permutasi acak."""
    if n <= exact_max:
        val = [float(v(frozenset(i for i in range(n) if m >> i & 1))) for m in range(1 << n)]
        f = [math.factorial(k) for k in range(n + 1)]
        phi = [0.0] * n
        for m in range(1 << n):
            k = bin(m).count("1")
            w = f[k] * f[n - k - 1] / f[n] if k < n else 0
            for i in range(n):
                if not m >> i & 1:
                    phi[i] += w * (val[m | 1 << i] - val[m])
        return phi
    rng = np.random.default_rng(seed)
    phi = np.zeros(n)
    for _ in range(samples):
        cur = set()
        prev = float(v(frozenset()))
        for i in rng.permutation(n):
            cur.add(int(i))
            nv = float(v(frozenset(cur)))
            phi[i] += nv - prev
            prev = nv
    return list(phi / samples)


#  19. WASSERSTEIN / TRANSPOR OPTIMAL
def wasserstein1d(x, y, p=1, wx=None, wy=None):
    """W_p eksak 1D lewat kuantil (mendukung bobot)."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    wx = np.full(len(x), 1 / len(x)) if wx is None else np.asarray(wx, float) / np.sum(wx)
    wy = np.full(len(y), 1 / len(y)) if wy is None else np.asarray(wy, float) / np.sum(wy)
    ix, iy = np.argsort(x), np.argsort(y)
    xs, ys = x[ix], y[iy]
    cx, cy = np.cumsum(wx[ix]), np.cumsum(wy[iy])
    cx[-1] = cy[-1] = 1.0
    u = np.unique(np.concatenate([[0.0], cx, cy]))
    mid = (u[:-1] + u[1:]) / 2
    d = np.abs(xs[np.searchsorted(cx, mid, "right")] - ys[np.searchsorted(cy, mid, "right")]) ** p
    return float((np.diff(u) * d).sum() ** (1 / p))


def ot(C, a, b):
    """Transpor optimal diskret umum (LP). C biaya m x n, a,b massa."""
    C = np.asarray(C, float)
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    m, n = C.shape
    if abs(a.sum() - b.sum()) > 1e-9:
        raise ValueError("massa a dan b harus sama")
    Ae = np.zeros((m + n, m * n))
    for i in range(m):
        Ae[i, i * n : (i + 1) * n] = 1
    for j in range(n):
        Ae[m + j, j::n] = 1
    r = _linprog(C.ravel(), A_eq=Ae, b_eq=np.concatenate([a, b]), bounds=(0, None), method="highs")
    if r.status != 0:
        raise RuntimeError(r.message)
    return {"cost": float(r.fun), "plan": r.x.reshape(m, n)}


def wasserstein(x, y, p=1, wx=None, wy=None):
    return wasserstein1d(x, y, p, wx, wy)


#  41. NPV / IRR / CCC
def npv(rate, cfs, times=None):
    t = range(len(cfs)) if times is None else times
    return float(sum(c / (1 + rate) ** ti for c, ti in zip(cfs, t)))


def irr(cfs, times=None, lo=-0.99, hi=20.0, grid=4000):
    """Semua akar real NPV=0 di (lo,hi) (pindai perubahan tanda + bisection). irr=None jika tak unik."""
    if not (any(c > 0 for c in cfs) and any(c < 0 for c in cfs)):
        return {"irr": None, "roots": [], "note": "tanpa perubahan tanda"}
    xs = np.linspace(lo, hi, grid)
    ys = [npv(r, cfs, times) for r in xs]
    roots = []
    for k in range(grid - 1):
        a, b, fa, fb = xs[k], xs[k + 1], ys[k], ys[k + 1]
        if fa == 0:
            roots.append(float(a))
        elif fa * fb < 0:
            for _ in range(200):
                mdp = (a + b) / 2
                fm = npv(mdp, cfs, times)
                if fa * fm <= 0:
                    b, fb = mdp, fm
                else:
                    a, fa = mdp, fm
            roots.append((a + b) / 2)
    return {
        "irr": roots[0] if len(roots) == 1 else None,
        "roots": roots,
        "note": "banyak akar: IRR tidak unik, pakai NPV/MIRR" if len(roots) > 1 else "",
    }


def mirr(cfs, fin_rate, reinv_rate):
    n = len(cfs) - 1
    neg = sum(c / (1 + fin_rate) ** t for t, c in enumerate(cfs) if c < 0)
    pos = sum(c * (1 + reinv_rate) ** (n - t) for t, c in enumerate(cfs) if c > 0)
    return (-pos / neg) ** (1 / n) - 1


def ccc(inventory, cogs, receivable, sales, payable, days=365):
    dio, dso, dpo = days * inventory / cogs, days * receivable / sales, days * payable / cogs
    return {"dio": dio, "dso": dso, "dpo": dpo, "ccc": dio + dso - dpo}


#  42. MERTON (jarak ke default)
def merton_dd(E, sE, D, T, r, mu=None):
    """Dari ekuitas E, volatilitas ekuitas sE, utang D (jatuh tempo T): selesaikan V (aset) & sV, lalu DD dan PD."""

    def eq(z):
        V, sV = np.exp(z)
        d1 = (math.log(V / D) + (r + 0.5 * sV * sV) * T) / (sV * math.sqrt(T))
        d2 = d1 - sV * math.sqrt(T)
        return [
            V * _norm.cdf(d1) - D * math.exp(-r * T) * _norm.cdf(d2) - E,
            _norm.cdf(d1) * sV * V - sE * E,
        ]

    z, info, ier, msg = _fsolve(
        eq, [math.log(E + D), math.log(max(sE * E / (E + D), 1e-4))], full_output=True, xtol=1e-13
    )
    V, sV = np.exp(z)
    if ier != 1 or max(abs(x) for x in eq(z)) > 1e-7 * max(E, 1):
        raise RuntimeError("Merton tidak konvergen: " + msg)
    m = r if mu is None else mu
    dd = (math.log(V / D) + (m - 0.5 * sV * sV) * T) / (sV * math.sqrt(T))
    return {"V": float(V), "sigma_V": float(sV), "dd": float(dd), "pd": float(_norm.cdf(-dd))}


#  43. EXPECTED SHORTFALL
def es(returns=None, alpha=0.05, mu=0.0, sigma=1.0):
    """Tanpa returns: ES normal analitik. Dengan returns: ES historis (interpolasi pecahan ekor) + VaR + cek Rockafellar-Uryasev."""
    if not 0 < alpha < 1:
        raise ValueError("alpha di (0,1)")
    if returns is None:
        z = _norm.ppf(alpha)
        return {"var": -mu - sigma * z, "es": -mu + sigma * _norm.pdf(z) / alpha}
    L = np.sort(-np.asarray(returns, float))[::-1]
    n = len(L)
    t = alpha * n
    k = int(math.floor(t))
    tail = L[:k].sum() + (t - k) * (L[k] if k < n else 0.0)
    e = tail / t
    c = L[min(k, n - 1)]
    ru = c + np.maximum(L - c, 0).mean() / alpha
    return {
        "var": float(L[min(k, n - 1)]),
        "es": float(e),
        "es_ru_check": float(min(ru, e + 1e-12)),
    }


def es_likuiditas(es_penuh, es_per_horizon=None):
    """ES tersesuaikan likuiditas, Basel MAR33.4: akar[ ES_T(P)^2 + jumlah_{j>=2} (ES_T(P,j)*akar((LH_j-LH_{j-1})/10))^2 ].
    es_penuh: ES 97.5% horizon 10 hari semua faktor. es_per_horizon: {20:..,40:..,60:..,120:..} = ES 10 hari untuk
    faktor berhorizon likuiditas >= kunci."""
    d = {int(k): float(v) for k, v in (es_per_horizon or {}).items()}
    if set(d) - {20, 40, 60, 120}:
        raise ValueError("horizon Basel: 20, 40, 60, 120")
    if es_penuh < 0 or min(d.values(), default=0) < 0:
        raise ValueError("ES tidak boleh negatif")
    kuadrat, lalu = es_penuh**2, 10
    for lh in (20, 40, 60, 120):
        kuadrat += d.get(lh, 0.0) ** 2 * (lh - lalu) / 10
        lalu = lh
    return math.sqrt(kuadrat)


def uji_kupiec(pelanggaran, hari, p=0.01):
    """Uji proporsi kegagalan Kupiec (1995): LR ~ chi-kuadrat 1 derajat bebas. Ditolak 5% bila nilai_p < 0.05."""
    x, n = int(pelanggaran), int(hari)
    if not (n > 0 and 0 <= x <= n and 0 < p < 1):
        raise ValueError("argumen Kupiec tidak valid")

    def ll(q):
        return (x * math.log(q) if x else 0.0) + ((n - x) * math.log(1 - q) if n - x else 0.0)

    lr = max(0.0, -2 * (ll(p) - ll(x / n)))
    nilai_p = math.erfc(math.sqrt(lr / 2))
    return {"lr": lr, "nilai_p": nilai_p, "ditolak_5persen": nilai_p < 0.05}


def zona_basel(pelanggaran):
    """Zona lampu lalu lintas Basel MAR32.9 (250 hari, VaR 99%) beserta pengali modalnya."""
    x = int(pelanggaran)
    if x < 0:
        raise ValueError("pelanggaran >= 0")
    if x <= 4:
        return {"zona": "hijau", "pengali": 1.50}
    if x >= 10:
        return {"zona": "merah", "pengali": 2.00}
    return {"zona": "kuning", "pengali": {5: 1.70, 6: 1.76, 7: 1.83, 8: 1.88, 9: 1.92}[x]}


#  31. CONTROL BARRIER FUNCTION (gerbang aksi)
def gerbang_cbf(h_sekarang, aksi, gamma=0.3):
    """Syarat CBF waktu diskret: h(x_baru) >= (1-gamma)*h(x), 0<gamma<=1 (Zeng, Zhang, Sreenath, arXiv:2007.11718).
    h_sekarang: {nama_batas: sisa ruang aman, >=0 berarti aman}. aksi: [{"nama", "nilai", "h": {..sesudah aksi}}].
    Memilih aksi bernilai tertinggi yang memenuhi SEMUA batas; bila tak ada, mati=True (kill switch).
    Batas yang sudah dilanggar (h<0) hanya boleh dilewati aksi yang memperbaikinya."""
    if not 0 < gamma <= 1:
        raise ValueError("gamma di (0,1]")
    if not h_sekarang:
        raise ValueError("minimal satu batas")
    lolos, ditolak = [], {}
    for a in aksi:
        h = a["h"]
        if set(h) != set(h_sekarang):
            raise ValueError("batas pada aksi %s tidak lengkap" % a.get("nama"))
        #  NaN otomatis gagal
        gagal = [k for k, v in h_sekarang.items() if not h[k] >= (1 - gamma) * v]
        if gagal:
            ditolak[a["nama"]] = gagal
        else:
            lolos.append(a)
    pilih = max(lolos, key=lambda a: a["nilai"])["nama"] if lolos else None
    return {
        "aksi": pilih,
        "diizinkan": [a["nama"] for a in lolos],
        "ditolak": ditolak,
        "mati": pilih is None,
    }


#  46b. BARBELL DENGAN BATAS CVaR
def barbell_cvar(modal, rugi_maks, skenario, peluang=None, aman=0.02, alpha=0.05):
    """Alokasi kas-aman vs beberapa aset berisiko: maks imbal harapan dengan CVaR_alpha(rugi) <= rugi_maks*modal.
    Program linear Rockafellar & Uryasev (2000). skenario: tiap baris = imbal hasil semua aset berisiko."""
    from scipy.optimize import linprog

    X = np.asarray(skenario, float)
    if X.ndim == 1:
        X = X[:, None]
    n, k = X.shape
    p = np.full(n, 1 / n) if peluang is None else np.asarray(peluang, float)
    if not (
        modal >= 0
        and rugi_maks >= 0
        and 0 < alpha < 1
        and n
        and len(p) == n
        and (p >= 0).all()
        and abs(p.sum() - 1) < 1e-9
    ):
        raise ValueError("argumen barbell tidak valid")
    mu = p @ X
    #  variabel: bobot w, ambang z, kelebihan u
    c = np.r_[-(mu - aman), 0.0, np.zeros(n)]
    A = np.zeros((n + 2, k + 1 + n))
    b = np.zeros(n + 2)
    A[:n, :k] = -(X - aman)
    A[:n, k] = -1
    A[:n, k + 1 :] = -np.eye(n)
    b[:n] = aman  # u >= rugi - z
    A[n, k] = 1
    A[n, k + 1 :] = p / alpha
    b[n] = rugi_maks
    A[n + 1, :k] = 1
    b[n + 1] = 1
    r = linprog(
        c, A_ub=A, b_ub=b, bounds=[(0, None)] * k + [(None, None)] + [(0, None)] * n, method="highs"
    )
    if not r.success:
        return {"layak": False, "alasan": "tidak ada alokasi yang memenuhi batas rugi"}
    w = r.x[:k]
    rugi = -(aman + (X - aman) @ w)
    return {
        "layak": True,
        "aman": float(modal * (1 - w.sum())),
        "berisiko": [float(modal * x) for x in w],
        "imbal_harapan": float(modal * (aman + (mu - aman) @ w)),
        "cvar": float(modal * (r.x[k] + p @ r.x[k + 1 :] / alpha)),
    }


#  24. LOMPATAN HARGA: kalibrasi Merton & uji Lee-Mykland
def _nll_merton(th, r, dt, kmax=10):
    from scipy.special import logsumexp, gammaln

    mu, sig, lam, jm, js = th
    k = np.arange(kmax + 1)
    logw = k * math.log(lam * dt) - lam * dt - gammaln(k + 1)
    m = (mu - sig * sig / 2) * dt + k * jm
    v = sig * sig * dt + k * js * js
    return -float(
        logsumexp(
            logw - 0.5 * np.log(2 * math.pi * v) - (r[:, None] - m) ** 2 / (2 * v), axis=1
        ).sum()
    )


def kalibrasi_merton(harga, dt=1 / 252, mulai=8, seed=1):
    """Maximum likelihood model lompatan-difusi Merton (1976) dari deret harga. Keluaran cocok untuk skenario_kurs.
    Lebar lompatan dibatasi >= 1.5 x sig*akar(dt) agar likelihood campuran tidak meledak ke pencilan tunggal."""
    from scipy.optimize import minimize

    h = np.asarray(harga, float)
    if h.ndim != 1 or len(h) < 100 or not (h > 0).all() or dt <= 0:
        raise ValueError("perlu >=100 harga positif")
    r = np.diff(np.log(h))
    s = r.std()
    if s == 0:
        raise ValueError("harga tidak bergerak")
    sa = s / math.sqrt(dt)

    def f(x):
        mu, ls, ll, jm, lj = x
        sig = math.exp(ls)
        js = math.hypot(math.exp(lj), 1.5 * sig * math.sqrt(dt))
        return _nll_merton((mu, sig, math.exp(ll), jm, js), r, dt)

    g = np.random.default_rng(seed)
    batas = [
        (-5, 5),
        (math.log(sa * 0.05), math.log(sa * 2)),
        (math.log(0.05), math.log(0.3 / dt)),
        (-10 * s, 10 * s),
        (math.log(s * 0.2), math.log(s * 20)),
    ]
    hasil = []
    for _ in range(mulai):
        x0 = [
            r.mean() / dt,
            math.log(sa * g.uniform(0.4, 1)),
            math.log(g.uniform(1, 40)),
            g.normal(0, s),
            math.log(s * g.uniform(1, 5)),
        ]
        x0 = [min(max(v, a), b) for v, (a, b) in zip(x0, batas)]
        hasil.append(minimize(f, x0, method="L-BFGS-B", bounds=batas))
    b = min(hasil, key=lambda z: z.fun)
    mu, ls, ll, jm, lj = b.x
    sig = math.exp(ls)
    n = len(r)
    nll_gbm = n / 2 * (math.log(2 * math.pi * r.var()) + 1)
    return {
        "mu": float(mu),
        "sig": sig,
        "lam": math.exp(ll),
        "jm": float(jm),
        "js": math.hypot(math.exp(lj), 1.5 * sig * math.sqrt(dt)),
        "nll": float(b.fun),
        "aic": float(2 * 5 + 2 * b.fun),
        "aic_tanpa_lompatan": float(2 * 2 + 2 * nll_gbm),
        "pengamatan": n,
    }


def lompatan_lee_mykland(harga, K=16, alpha=0.01):
    """Uji lompatan per pengamatan, Lee & Mykland (Review of Financial Studies, 2008). Volatilitas lokal = bipower
    variation K-2 suku sebelum titik uji; ambang dari distribusi Gumbel. K=16 untuk data harian, 78 per jam."""
    h = np.asarray(harga, float)
    if not (h > 0).all() or K < 4 or not 0 < alpha < 1:
        raise ValueError("argumen tidak valid")
    r = np.diff(np.log(h))
    mulai = K - 1
    n = len(r) - mulai
    if n < 2:
        raise ValueError("data kurang dari jendela")
    a = np.abs(r)
    #  cum[i] = jumlah hasil kali sampai indeks i
    cum = np.r_[0.0, np.cumsum(a[1:] * a[:-1])]
    i = np.arange(mulai, len(r))
    var = (cum[i - 1] - cum[i - K + 1]) / (K - 2)
    if (var <= 0).any():
        raise ValueError("ada jendela tanpa pergerakan harga")
    L = r[i] / np.sqrt(var)
    c = math.sqrt(2 / math.pi)
    q = math.sqrt(2 * math.log(n))
    Cn = q / c - (math.log(math.pi) + math.log(math.log(n))) / (2 * c * q)
    Sn = 1 / (c * q)
    ambang = Cn + Sn * -math.log(-math.log(1 - alpha))
    kena = np.abs(L) > ambang
    return {
        "indeks_harga": [int(x) + 1 for x in i[kena]],
        "arah": [int(np.sign(v)) for v in L[kena]],
        "ambang": float(ambang),
        "diuji": n,
    }


#  47. KELLY / LIMIT KREDIT
def kelly(x, p, frac=1.0):
    """x=hasil per satuan taruhan (mis. +b atau -1), p=probabilitas. Maksimalkan E[ln(1+f x)]. frac=Kelly pecahan."""
    x = np.asarray(x, float)
    p = np.asarray(p, float)
    p = p / p.sum()

    def d(f):
        return float((p * x / (1 + f * x)).sum())

    def g(f):
        return float((p * np.log1p(f * x)).sum())

    if d(0) <= 0:
        return {"f_full": 0.0, "f": 0.0, "growth": 0.0}
    hi = (-1 / x.min()) * (1 - 1e-12) if x.min() < 0 else 1e9
    if d(hi) >= 0:
        f = hi
    else:
        lo = 0.0
        for _ in range(300):
            mdp = (lo + hi) / 2
            if d(mdp) > 0:
                lo = mdp
            else:
                hi = mdp
        f = (lo + hi) / 2
    return {"f_full": f, "f": f * frac, "growth": g(f * frac)}


def limit_kredit(equity, pd, margin, lgd, frac=0.25, cap_frac=0.10):
    """Batas eksposur kredit: Kelly atas (bayar:+margin, gagal:-lgd), dikalikan pecahan dan dibatasi cap_frac ekuitas.
    Disertai kerugian diharapkan (PD*LGD*limit) dan modal tak terduga acuan Basel IRB (lihat modal_irb)."""
    if not (
        equity >= 0 and 0 <= pd <= 1 and margin > 0 and 0 < lgd <= 1 and frac >= 0 and cap_frac >= 0
    ):
        raise ValueError("argumen limit kredit tidak valid")
    k = kelly([margin, -lgd], [1 - pd, pd], frac)
    batas = float(equity * min(k["f"], cap_frac))
    hasil = {
        "kelly_full": k["f_full"],
        "limit": batas,
        "growth": k["growth"],
        "kerugian_diharapkan": pd * lgd * batas,
    }
    if 0 < pd < 1:
        hasil["modal_basel"] = modal_irb(pd, lgd, batas)["modal"]
    return hasil


def pd_dari_riwayat(lunas, gagal):
    """Rata-rata posterior peluang gagal bayar, prior seragam Beta(1,1): (1+gagal)/(2+lunas+gagal)."""
    if lunas < 0 or gagal < 0:
        raise ValueError("jumlah tidak boleh negatif")
    return (1 + gagal) / (2 + lunas + gagal)


def limit_dari_riwayat(lunas, gagal, untung, modal, c=0.25, maks=0.05):
    """Batas tempo dari riwayat bayar pembeli. Kurang dari 3 kali lunas = 0 (belum dipercaya)."""
    if untung <= 0 or modal < 0:
        raise ValueError("untung > 0 dan modal >= 0")
    if lunas < 3:
        return 0.0
    k = limit_kredit(modal, pd_dari_riwayat(lunas, gagal), untung, 1.0, c, maks)
    return round(k["limit"], 2)


def modal_irb(pd, lgd, ead, jatuh_tempo=2.5, omzet_juta_eur=None):
    """Modal kerugian tak terduga, rumus IRB korporasi Basel (CRE31; catatan penjelas BIS 2005):
    K = [LGD*N((G(PD)+akar(R)*G(0.999))/akar(1-R)) - PD*LGD] * (1+(M-2.5)b)/(1-1.5b). RWA = 12.5*K*EAD.
    omzet 5..50 juta EUR mengurangi korelasi (UKM). Ini aturan modal BANK, dipakai di sini sebagai acuan."""
    if not (0 < pd < 1 and 0 <= lgd <= 1 and ead >= 0 and 1 <= jatuh_tempo <= 5):
        raise ValueError("argumen IRB tidak valid")
    w = (1 - math.exp(-50 * pd)) / (1 - math.exp(-50))
    R = 0.12 * w + 0.24 * (1 - w)
    if omzet_juta_eur is not None and omzet_juta_eur < 50:
        R -= 0.04 * (1 - (max(omzet_juta_eur, 5) - 5) / 45)
    b = (0.11852 - 0.05478 * math.log(pd)) ** 2
    K = (
        lgd * _norm.cdf((_norm.ppf(pd) + math.sqrt(R) * _norm.ppf(0.999)) / math.sqrt(1 - R))
        - pd * lgd
    )
    K = float(K * (1 + (jatuh_tempo - 2.5) * b) / (1 - 1.5 * b))
    return {
        "K": K,
        "modal": K * ead,
        "rwa": 12.5 * K * ead,
        "korelasi": R,
        "kerugian_diharapkan": pd * lgd * ead,
    }


#  48. GARMAN-KOHLHAGEN (opsi FX)
def garman_kohlhagen(S, K, T, rd, rf, sigma, kind="call"):
    """rd=suku bunga domestik (kuotasi), rf=asing (dasar). Harga + Greeks analitik."""
    if kind not in ("call", "put"):
        raise ValueError("kind call|put")
    ed, ef = math.exp(-rd * T), math.exp(-rf * T)
    if T <= 0 or sigma <= 0:
        fwd = S * ef - K * ed
        iv = max(fwd, 0) if kind == "call" else max(-fwd, 0)
        return {
            "price": iv,
            "delta": None,
            "gamma": None,
            "vega": None,
            "theta": None,
            "rho_d": None,
            "rho_f": None,
        }
    st = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (rd - rf + 0.5 * sigma**2) * T) / st
    d2 = d1 - st
    c = 1 if kind == "call" else -1
    price = c * (S * ef * _norm.cdf(c * d1) - K * ed * _norm.cdf(c * d2))
    theta = (
        -S * ef * _norm.pdf(d1) * sigma / (2 * math.sqrt(T))
        - c * rd * K * ed * _norm.cdf(c * d2)
        + c * rf * S * ef * _norm.cdf(c * d1)
    )
    return {
        "price": price,
        "delta": c * ef * _norm.cdf(c * d1),
        "gamma": ef * _norm.pdf(d1) / (S * st),
        "vega": S * ef * _norm.pdf(d1) * math.sqrt(T),
        "theta": theta,
        "rho_d": c * K * T * ed * _norm.cdf(c * d2),
        "rho_f": -c * S * T * ef * _norm.cdf(c * d1),
    }


def gk_implied_vol(price, S, K, T, rd, rf, kind="call", lo=1e-6, hi=5.0):
    def f(s):
        return garman_kohlhagen(S, K, T, rd, rf, s, kind)["price"] - price

    if f(lo) > 0 or f(hi) < 0:
        raise ValueError("harga di luar batas tanpa-arbitrase")
    for _ in range(200):
        mdp = (lo + hi) / 2
        if f(mdp) < 0:
            lo = mdp
        else:
            hi = mdp
    return (lo + hi) / 2


#  49. RISK PARITY / MARKOWITZ
def markowitz2(cov, mu=None, kind="erc", budget=None, rf=0.0, tol=1e-13, maxit=100000):
    """kind: 'erc' (paritas risiko / risk budgeting, koordinat Spinu), 'minvar' (long-only), 'maxsharpe' (long-only)."""
    S = np.asarray(cov, float)
    n = len(S)
    if (
        S.shape != (n, n)
        or not np.allclose(S, S.T, atol=1e-10)
        or np.linalg.eigvalsh(S).min() < -1e-10
    ):
        raise ValueError("cov harus simetris semidefinit positif")
    if kind == "erc":
        b = np.full(n, 1 / n) if budget is None else np.asarray(budget, float) / np.sum(budget)
        w = 1 / np.sqrt(np.diag(S))
        w /= w.sum()
        for _ in range(maxit):
            w0 = w.copy()
            for i in range(n):
                c = S[i] @ w - S[i, i] * w[i]
                w[i] = (-c + math.sqrt(c * c + 4 * S[i, i] * b[i])) / (2 * S[i, i])
            if np.abs(w - w0).max() < tol:
                break
        w = w / w.sum()
    else:
        from scipy.optimize import minimize

        if kind == "minvar":

            def obj(x):
                return x @ S @ x
        elif kind == "maxsharpe":
            if mu is None:
                raise ValueError("maxsharpe butuh mu")
            m = np.asarray(mu, float) - rf

            def obj(x):
                return -(m @ x) / math.sqrt(x @ S @ x)
        else:
            raise ValueError("kind: erc|minvar|maxsharpe")
        r = minimize(
            obj,
            np.full(n, 1 / n),
            method="SLSQP",
            bounds=[(0, 1)] * n,
            constraints=[{"type": "eq", "fun": lambda x: x.sum() - 1}],
            options={"ftol": 1e-14, "maxiter": 1000},
        )
        w = np.clip(r.x, 0, None)
        w /= w.sum()
    sp = math.sqrt(w @ S @ w)
    rc = w * (S @ w) / sp
    return {"w": w, "vol": sp, "risk_contrib": rc, "risk_share": rc / sp}


#  44. COX PH (Breslow) & WEIBULL PH
def cox_ph(time, event, X, maxit=50, tol=1e-10):
    """Cox proportional hazards: Newton-Raphson pada log partial-likelihood Breslow. SE dari Hessian."""
    t = np.asarray(time, float)
    d = np.asarray(event, int)
    X = np.asarray(X, float)
    if X.ndim == 1:
        X = X[:, None]
    o = np.argsort(t, kind="stable")
    t, d, X = t[o], d[o], X[o]
    n, p = X.shape
    first = np.searchsorted(t, t, "left")
    beta = np.zeros(p)
    ll_old = -np.inf

    def stats(b):
        w = np.exp(np.clip(X @ b, -50, 50))
        R0 = w[::-1].cumsum()[::-1]
        R1 = (w[:, None] * X)[::-1].cumsum(0)[::-1]
        R2 = (w[:, None, None] * X[:, :, None] * X[:, None, :])[::-1].cumsum(0)[::-1]
        return w, R0, R1, R2

    def ll(b):
        w, R0, _, _ = stats(b)
        return float(((X @ b - np.log(R0[first]))[d == 1]).sum())

    for _ in range(maxit):
        w, R0, R1, R2 = stats(beta)
        ev = np.nonzero(d == 1)[0]
        f = first[ev]
        m1 = R1[f] / R0[f][:, None]
        grad = (X[ev] - m1).sum(0)
        hess = -((R2[f] / R0[f][:, None, None]) - m1[:, :, None] * m1[:, None, :]).sum(0)
        step = np.linalg.solve(-hess, grad)
        a = 1.0
        cur = ll(beta)
        while ll(beta + a * step) < cur - 1e-12 and a > 1e-10:
            a /= 2
        beta = beta + a * step
        if np.abs(a * step).max() < tol:
            break
    w, R0, R1, R2 = stats(beta)
    ev = np.nonzero(d == 1)[0]
    f = first[ev]
    m1 = R1[f] / R0[f][:, None]
    grad = (X[ev] - m1).sum(0)
    hess = -((R2[f] / R0[f][:, None, None]) - m1[:, :, None] * m1[:, None, :]).sum(0)
    cov = np.linalg.inv(-hess)
    se = np.sqrt(np.diag(cov))
    z = beta / se
    H0 = np.cumsum(np.where(d[ev] == 1, 1.0, 0) / R0[f])
    return {
        "beta": beta,
        "se": se,
        "z": z,
        "p": 2 * _norm.sf(np.abs(z)),
        "hr": np.exp(beta),
        "loglik": ll(beta),
        "grad_norm": float(np.abs(grad).max()),
        "cum_baseline_hazard": (t[ev], H0),
    }


def weibull_ph(time, event, X=None):
    """Weibull PH: h(t)=k t^(k-1) exp(a+x.b). MLE (BFGS, gradien analitik), SE dari Hessian numerik atas gradien."""
    from scipy.optimize import minimize

    t = np.asarray(time, float)
    d = np.asarray(event, float)
    n = len(t)
    X = np.zeros((n, 0)) if X is None else np.asarray(X, float).reshape(n, -1)
    p = X.shape[1]
    lt = np.log(t)

    def parts(th):
        k = math.exp(th[0])
        eta = th[1] + X @ th[2:]
        return k, np.exp(np.clip(k * lt + eta, -700, 700))

    def nll(th):
        k, H = parts(th)
        eta = th[1] + X @ th[2:]
        return -float((d * (th[0] + (k - 1) * lt + eta) - H).sum())

    def grad(th):
        k, H = parts(th)
        r = d - H
        return -np.concatenate([[(d * (1 + k * lt) - H * k * lt).sum(), r.sum()], X.T @ r])

    th0 = np.zeros(2 + p)
    th0[1] = math.log(max(d.sum(), 1) / t.sum())
    r = minimize(nll, th0, jac=grad, method="BFGS", options={"gtol": 1e-9, "maxiter": 500})
    th = r.x
    q = len(th)
    Hs = np.zeros((q, q))
    for i in range(q):
        e = np.zeros(q)
        e[i] = 1e-5
        Hs[:, i] = (grad(th + e) - grad(th - e)) / 2e-5
    cov = np.linalg.inv((Hs + Hs.T) / 2)
    se = np.sqrt(np.diag(cov))
    return {
        "shape": math.exp(th[0]),
        "intercept": th[1],
        "beta": th[2:],
        "se": se[2:],
        "se_intercept": se[1],
        "se_logshape": se[0],
        "loglik": -r.fun,
        "grad_norm": float(np.abs(grad(th)).max()),
    }


#  36. CONFORMAL (split + CQR)
def conformal(cal_lo, cal_hi, cal_y, alpha=0.1):
    """CQR: skor E=max(lo-y, y-hi); q = kuantil ceil((n+1)(1-alpha))/n. Interval akhir = [lo-q, hi+q]. Jaminan cakupan >= 1-alpha (sampel hingga)."""
    lo, hi, y = (np.asarray(a, float) for a in (cal_lo, cal_hi, cal_y))
    n = len(y)
    E = np.maximum(lo - y, y - hi)
    k = math.ceil((n + 1) * (1 - alpha))
    return {"q": float(np.sort(E)[k - 1]) if k <= n else float("inf"), "n": n, "alpha": alpha}


def conformal_split(cal_pred, cal_y, alpha=0.1):
    """Split conformal klasik: q = kuantil residu absolut. Interval = pred +- q."""
    r = np.abs(np.asarray(cal_y, float) - np.asarray(cal_pred, float))
    n = len(r)
    k = math.ceil((n + 1) * (1 - alpha))
    return {"q": float(np.sort(r)[k - 1]) if k <= n else float("inf"), "n": n, "alpha": alpha}


#  38. HEDGE (bobot eksponensial)
def hedge(losses, eta=None):
    """losses T x N di [0,1]. eta=sqrt(8 ln N/T) memberi regret <= sqrt(T ln N / 2)."""
    L = np.asarray(losses, float)
    T, N = L.shape
    if L.min() < 0 or L.max() > 1:
        raise ValueError("loss harus di [0,1]")
    eta = math.sqrt(8 * math.log(N) / T) if eta is None and N > 1 else (eta or 0.0)
    cum = np.zeros(N)
    learner = 0.0
    W = np.zeros((T, N))
    for t in range(T):
        z = -eta * cum
        z -= z.max()
        w = np.exp(z)
        w /= w.sum()
        W[t] = w
        learner += float(w @ L[t])
        cum += L[t]
    best = float(cum.min())
    return {
        "weights": W,
        "learner_loss": learner,
        "best_expert_loss": best,
        "regret": learner - best,
        "bound": math.sqrt(T * math.log(N) / 2) if N > 1 else 0.0,
        "eta": eta,
    }


#  28. MARCHENKO-PASTUR
def mp_edges(q, s2=1.0):
    return s2 * (1 - math.sqrt(q)) ** 2, s2 * (1 + math.sqrt(q)) ** 2


def mp_pdf(x, q, s2=1.0):
    x = np.asarray(x, float)
    lo, hi = mp_edges(q, s2)
    out = np.zeros_like(x)
    m = (x > lo) & (x < hi)
    out[m] = np.sqrt((hi - x[m]) * (x[m] - lo)) / (2 * math.pi * s2 * q * x[m])
    return out


def mp_cdf(x, q, s2=1.0, grid=200001):
    lo, hi = mp_edges(q, s2)
    g = np.linspace(lo, hi, grid)
    f = mp_pdf(g, q, s2)
    c = np.concatenate([[0], np.cumsum((f[1:] + f[:-1]) / 2 * np.diff(g))])
    base = max(0.0, 1 - 1 / q)
    return base + (1 - base) * np.interp(np.asarray(x, float), g, c / c[-1], left=0, right=1)


def marchenko_pastur(returns):
    """returns T x p. Korelasi sampel -> eigen di atas tepi MP (sinyal) vs derau; korelasi bersih (derau diratakan, diag=1)."""
    R = np.asarray(returns, float)
    T, p = R.shape
    q = p / T
    C = np.corrcoef(R, rowvar=False)
    ev, V = np.linalg.eigh(C)
    lo, hi = mp_edges(q)
    sig = ev > hi
    e2 = ev.copy()
    if (~sig).any():
        e2[~sig] = ev[~sig].mean()
    Cn = (V * e2) @ V.T
    d = np.sqrt(np.diag(Cn))
    Cn = Cn / np.outer(d, d)
    return {
        "q": q,
        "lambda_minus": lo,
        "lambda_plus": hi,
        "eigenvalues": ev,
        "n_signal": int(sig.sum()),
        "clean_corr": Cn,
    }


#  29. LANGEVIN / ORNSTEIN-UHLENBECK
def ou_path(x0, theta, mu, sigma, dt, n, seed=0):
    """Diskretisasi eksak OU: x' = x e^{-th dt} + mu(1-e^{-th dt}) + sigma sqrt((1-e^{-2 th dt})/(2 th)) Z."""
    r = np.random.default_rng(seed)
    a = math.exp(-theta * dt)
    sd = sigma * math.sqrt((1 - a * a) / (2 * theta))
    x = np.empty(n + 1)
    x[0] = x0
    z = r.standard_normal(n)
    for i in range(n):
        x[i + 1] = x[i] * a + mu * (1 - a) + sd * z[i]
    return x


def fit_ou(x, dt):
    """MLE eksak lewat regresi AR(1): x_{t+1}=c+a x_t+e. Mengembalikan theta, mu, sigma."""
    x = np.asarray(x, float)
    X, Y = x[:-1], x[1:]
    a, c = np.polyfit(X, Y, 1)
    res = Y - (a * X + c)
    if not 0 < a < 1:
        raise ValueError("deret tidak mean-reverting (a di luar (0,1))")
    theta = -math.log(a) / dt
    mu = c / (1 - a)
    sig = math.sqrt(res.var(ddof=2) * 2 * theta / (1 - a * a))
    return {"theta": theta, "mu": mu, "sigma": sig, "stationary_var": sig**2 / (2 * theta)}


def langevin(grad_U, x0, dt, n, beta=1.0, seed=0):
    """Langevin teredam berlebih (Euler-Maruyama): dx=-grad U dt + sqrt(2/beta) dW. Stasioner ~ exp(-beta U)."""
    r = np.random.default_rng(seed)
    x = np.empty(n + 1)
    x[0] = x0
    s = math.sqrt(2 * dt / beta)
    z = r.standard_normal(n)
    for i in range(n):
        x[i + 1] = x[i] - grad_U(x[i]) * dt + s * z[i]
    return x


#  23. ISING
def ising_exact(L, beta, J=1.0, h=0.0):
    """Enumerasi eksak kisi L x L periodik (L<=4). Mengembalikan Z, <E>/N, <|m|>."""
    if L > 4:
        raise ValueError("eksak hanya L<=4")
    N = L * L
    M = 1 << N
    s = ((np.arange(M)[:, None] >> np.arange(N)) & 1) * 2 - 1
    g = s.reshape(M, L, L)
    E = (
        -J * (g * np.roll(g, 1, 1)).sum((1, 2))
        - J * (g * np.roll(g, 1, 2)).sum((1, 2))
        - h * s.sum(1)
    )
    w = np.exp(-beta * (E - E.min()))
    Z = w.sum()
    return {
        "logZ": math.log(Z) - beta * E.min(),
        "e": float((w * E).sum() / Z / N),
        "m_abs": float((w * np.abs(s.sum(1))).sum() / Z / N),
    }


def ising_1d_exact(N, K):
    """Cincin 1D periodik, K=beta*J: Z=(2cosh K)^N+(2sinh K)^N; <E>/N = -J d ln Z/dK /N (dalam satuan J)."""
    a, b = 2 * math.cosh(K), 2 * math.sinh(K)
    Z = a**N + b**N
    dZ = N * a ** (N - 1) * 2 * math.sinh(K) + N * b ** (N - 1) * 2 * math.cosh(K)
    return {"Z": Z, "e_per_spin": -dZ / Z / N}


def ising_metropolis(L, beta, J=1.0, h=0.0, sweeps=20000, burn=2000, seed=0):
    r = np.random.default_rng(seed)
    s = r.choice([-1, 1], (L, L))
    N = L * L
    Es = []
    Ms = []
    for sw in range(sweeps + burn):
        for _ in range(N):
            i, j = r.integers(L), r.integers(L)
            nb = s[(i + 1) % L, j] + s[(i - 1) % L, j] + s[i, (j + 1) % L] + s[i, (j - 1) % L]
            dE = 2 * s[i, j] * (J * nb + h)
            if dE <= 0 or r.random() < math.exp(-beta * dE):
                s[i, j] = -s[i, j]
        if sw >= burn:
            Es.append(
                (-J * (s * np.roll(s, 1, 0)).sum() - J * (s * np.roll(s, 1, 1)).sum() - h * s.sum())
                / N
            )
            Ms.append(abs(s.sum()) / N)
    return {"e": float(np.mean(Es)), "m_abs": float(np.mean(Ms))}


ising = ising_metropolis  # nama registri
ENGINE = {
    "snell": snell,
    "rubinstein": rubinstein,
    "myerson": myerson,
    "stackelberg": stackelberg,
    "cfr": cfr,
    "vcg": vcg,
    "shapley": shapley,
    "wasserstein": wasserstein,
    "ot": ot,
    "npv": npv,
    "irr": irr,
    "mirr": mirr,
    "ccc": ccc,
    "merton_dd": merton_dd,
    "es": es,
    "kelly": kelly,
    "limit_kredit": limit_kredit,
    "modal_irb": modal_irb,
    "garman_kohlhagen": garman_kohlhagen,
    "gk_implied_vol": gk_implied_vol,
    "markowitz2": markowitz2,
    "cox_ph": cox_ph,
    "weibull_ph": weibull_ph,
    "conformal": conformal,
    "conformal_split": conformal_split,
    "hedge": hedge,
    "marchenko_pastur": marchenko_pastur,
    "mp_pdf": mp_pdf,
    "mp_cdf": mp_cdf,
    "mp_edges": mp_edges,
    "langevin": langevin,
    "ou_path": ou_path,
    "fit_ou": fit_ou,
    "ising": ising_metropolis,
    "ising_exact": ising_exact,
    "ising_1d_exact": ising_1d_exact,
}

#  UJI KEBENARAN-DASAR
_trap = getattr(np, "trapezoid", None) or np.trapz


def _selftest():
    res = []

    def chk(name, cond, info="") -> None:
        res.append(bool(cond))
        print(("LULUS " if cond else "GAGAL ") + name + (f"  [{info}]" if info else ""))

    def ap(a, b, t=1e-06):
        return abs(a - b) <= t

    #  Snell: dadu N+1 lemparan -> 3.5, 4.25, 14/3
    P = np.full((6, 6), 1 / 6)
    g = np.arange(1, 7)
    chk("snell dadu 3 lemparan = 14/3", ap(snell(P, g, 2)["value"].mean(), 14 / 3, 1e-12))
    chk("snell dadu 2 lemparan = 4.25", ap(snell(P, g, 1)["value"].mean(), 4.25, 1e-12))
    s = snell(P, g, None, beta=0.9)
    V = s["value"]
    chk("snell tak hingga memenuhi Bellman", np.abs(V - np.maximum(g, 0.9 * P @ V)).max() < 1e-10)
    #  Rubinstein
    chk("rubinstein d=.9 -> 1/1.9", ap(rubinstein(0.9, 0.9)["p1"], 1 / 1.9, 1e-12))
    chk("rubinstein n=1 -> 1", rubinstein(0.9, 0.8, 1)["p1"] == 1.0)
    chk("rubinstein n=2 -> 1-d2", ap(rubinstein(0.9, 0.8, 2)["p1"], 0.2, 1e-12))
    chk(
        "rubinstein n besar -> tak hingga",
        ap(rubinstein(0.9, 0.8, 400)["p1"], rubinstein(0.9, 0.8)["p1"], 1e-9),
    )
    #  Myerson: seragam [0,1]
    N = 2000
    vv = np.arange(1, N + 1) / N
    pp = np.full(N, 1 / N)
    m2 = myerson(vv, pp, 2)
    m1 = myerson(vv, pp, 1)
    chk(
        "myerson U[0,1] n=2: cadangan .5, pendapatan 5/12",
        ap(m2["reserve"], 0.5, 2e-3) and ap(m2["revenue"], 5 / 12, 2e-3),
        f"r={m2['reserve']:.3f} rev={m2['revenue']:.4f}",
    )
    chk("myerson n=2 tanpa cadangan = 1/3", ap(m2["revenue_no_reserve"], 1 / 3, 2e-3))
    chk(
        "myerson n=1: harga monopoli .5, pendapatan .25",
        ap(m1["reserve"], 0.5, 2e-3) and ap(m1["revenue"], 0.25, 2e-3),
    )
    #  Stackelberg vs grid brute-force
    A = [[2, 4], [1, 3]]
    B = [[1, 0], [0, 2]]
    st = stackelberg(A, B)
    best = -9
    for x in np.linspace(0, 1, 30001):
        fp = [x * 1, 2 * (1 - x)]
        mx = max(fp)
        la = [x * 2 + (1 - x) * 1, x * 4 + (1 - x) * 3]
        best = max(best, max(la[j] for j in (0, 1) if fp[j] >= mx - 1e-9))
    chk(
        "stackelberg = brute-force & 11/3",
        ap(st["leader"], best, 1e-3) and ap(st["leader"], 11 / 3, 1e-9),
        f"{st['leader']:.5f}",
    )
    #  CFR Kuhn
    k = cfr(4000)
    sg = k["strategy"]
    chk("CFR Kuhn nilai P1 ~ -1/18", ap(k["value_p1"], -1 / 18, 6e-3), f"{k['value_p1']:.4f}")
    chk("CFR Kuhn eksploitabilitas kecil", k["exploitability"] < 0.02, f"{k['exploitability']:.4f}")
    aj, ak, aq = sg["1"][1], sg["3"][1], sg["2"][1]
    chk(
        "CFR: Q tak menaikkan taruhan awal, K = 3 x J",
        aq < 0.02 and ap(ak, 3 * aj, 0.06) and aj <= 1 / 3 + 0.03,
        f"J={aj:.3f} K={ak:.3f}",
    )
    #  VCG
    r = vcg([[10], [7], [3]])
    chk(
        "vcg 1 barang = harga kedua",
        r["alloc"][0] == 0 and ap(r["pay"][0], 7) and ap(r["pay"][1], 0) and ap(r["pay"][2], 0),
    )
    r = vcg([[8, 2], [5, 4]])
    chk("vcg 2 barang: bayar 1 dan 0", ap(r["pay"][0], 1) and ap(r["pay"][1], 0))
    rng = np.random.default_rng(1)
    ok = True
    for _ in range(30):
        Vt = rng.integers(0, 20, (3, 3)).astype(float)
        base = vcg(Vt)
        i = 0
        ut = (Vt[i, base["alloc"][i]] if base["alloc"][i] is not None else 0) - base["pay"][i]
        for _ in range(25):
            Vm = Vt.copy()
            Vm[i] = rng.integers(0, 30, 3)
            rr = vcg(Vm)
            u = (Vt[i, rr["alloc"][i]] if rr["alloc"][i] is not None else 0) - rr["pay"][i]
            if u > ut + 1e-9:
                ok = False
    chk("vcg jujur dominan (750 salah-lapor acak)", ok)

    #  Shapley
    def glove(S_):
        return min(len(S_ & {0}), len(S_ & {1, 2})) if True else 0

    ph = shapley(glove, 3)
    chk(
        "shapley sarung tangan = [2/3,1/6,1/6]",
        all(ap(a, b, 1e-12) for a, b in zip(ph, [2 / 3, 1 / 6, 1 / 6])),
    )
    w = [3, 1, 4, 1, 5]
    ph = shapley(lambda S_: sum(w[i] for i in S_) ** 2, 5)
    chk("shapley efisien (jumlah = v(N))", ap(sum(ph), sum(w) ** 2, 1e-9))
    w = list(range(1, 19))
    ph = shapley(lambda S_: sum(w[i] for i in S_), 18, samples=300)
    chk("shapley Monte Carlo n=18 aditif = bobot", all(ap(a, b, 1e-9) for a, b in zip(ph, w)))
    #  Wasserstein / OT
    chk("W1 dua titik massa = jarak", ap(wasserstein1d([0], [3]), 3, 1e-12))
    q = _norm.ppf((np.arange(4000) + 0.5) / 4000)
    chk("W2 geser 2 = 2", ap(wasserstein1d(q, q + 2, 2), 2, 1e-9))
    chk(
        "W2 N(0,1) vs N(0,2^2) = 1 (galat diskretisasi sampel)",
        ap(wasserstein1d(q, 2 * q, 2), math.sqrt((q**2).mean()), 1e-12)
        and ap(wasserstein1d(q, 2 * q, 2), 1, 1e-3),
    )
    x = np.array([0.0, 1, 3])
    y = np.array([0.5, 2, 2.5])
    C = np.abs(x[:, None] - y[None, :])
    chk(
        "OT LP = W1 kuantil (tak seragam bobot)",
        ap(
            ot(C, [0.2, 0.5, 0.3], [0.4, 0.4, 0.2])["cost"],
            wasserstein1d(x, y, 1, [0.2, 0.5, 0.3], [0.4, 0.4, 0.2]),
            1e-9,
        ),
    )
    #  Keuangan
    chk("npv([-100,110],10%) = 0", ap(npv(0.1, [-100, 110]), 0, 1e-9))
    chk("irr [-100,0,121] = 10%", ap(irr([-100, 0, 121])["irr"], 0.1, 1e-9))
    z = irr([-1000, 300, 400, 500])
    chk(
        "irr proyek 4 periode: NPV(irr)=0",
        ap(npv(z["irr"], [-1000, 300, 400, 500]), 0, 1e-8),
        f"{z['irr']:.5f}",
    )
    z = irr([-100, 230, -132])
    chk(
        "irr banyak akar terdeteksi (10% & 20%)",
        len(z["roots"]) == 2 and ap(z["roots"][0], 0.1, 1e-8) and ap(z["roots"][1], 0.2, 1e-8),
    )
    chk(
        "ccc = DIO+DSO-DPO",
        ap(
            ccc(200, 1200, 150, 1000, 100)["ccc"],
            365 * 200 / 1200 + 365 * 0.15 - 365 * 100 / 1200,
            1e-9,
        ),
    )
    c = merton_dd(30.0, 0.0, 1, 1, 0.0) if False else None
    V0, sV0, D, T, r_ = 100.0, 0.25, 80.0, 1.0, 0.03
    d1 = (math.log(V0 / D) + (r_ + 0.5 * sV0**2) * T) / (sV0 * math.sqrt(T))
    d2 = d1 - sV0 * math.sqrt(T)
    E0 = V0 * _norm.cdf(d1) - D * math.exp(-r_ * T) * _norm.cdf(d2)
    sE0 = _norm.cdf(d1) * sV0 * V0 / E0
    mt = merton_dd(E0, sE0, D, T, r_)
    chk(
        "merton pulihkan V, sigma_V dari (E, sE)",
        ap(mt["V"], V0, 1e-5) and ap(mt["sigma_V"], sV0, 1e-7),
        f"DD={mt['dd']:.3f} PD={mt['pd']:.4f}",
    )
    e = es(alpha=0.05)
    chk(
        "ES normal 5%: 2.0627, VaR 1.6449", ap(e["es"], 2.0627, 1e-4) and ap(e["var"], 1.6449, 1e-4)
    )
    e = es(alpha=0.01)
    chk("ES normal 1%: 2.6652", ap(e["es"], 2.6652, 1e-4))
    h = es(_norm.ppf((np.arange(200000) + 0.5) / 200000), 0.05)
    chk(
        "ES historis -> analitik",
        ap(h["es"], 2.0627, 2e-3) and h["es"] >= h["var"],
        f"{h['es']:.4f}",
    )
    h = es(np.random.default_rng(3).standard_t(4, 3001) * 0.01, 0.05)
    chk("ES = Rockafellar-Uryasev", ap(h["es"], h["es_ru_check"], 1e-9))
    chk("kelly p=.6,b=1 -> .2", ap(kelly([1, -1], [0.6, 0.4])["f_full"], 0.2, 1e-10))
    chk("kelly p=.5,b=2 -> .25", ap(kelly([2, -1], [0.5, 0.5])["f_full"], 0.25, 1e-10))
    chk("kelly edge negatif -> 0", kelly([1, -1], [0.4, 0.6])["f_full"] == 0.0)
    x3, p3 = [2.0, 0.5, -1.0], [0.3, 0.3, 0.4]
    kf = kelly(x3, p3)["f_full"]
    grid = np.linspace(0, 0.999, 200001)
    gg = (np.array(p3)[None, :] * np.log1p(grid[:, None] * np.array(x3)[None, :])).sum(1)
    chk("kelly 3 hasil = argmax grid", ap(kf, grid[int(np.argmax(gg))], 2e-5), f"{kf:.5f}")
    lk = limit_kredit(1_000_000, 0.05, 0.08, 0.6, 1.0, 1.0)
    chk("limit_kredit konsisten dengan Kelly", ap(lk["limit"] / 1_000_000, lk["kelly_full"], 1e-12))
    c = garman_kohlhagen(100, 100, 1, 0.05, 0, 0.2, "call")
    p = garman_kohlhagen(100, 100, 1, 0.05, 0, 0.2, "put")
    chk(
        "GK = Black-Scholes 10.4506 / 5.5735",
        ap(c["price"], 10.4506, 1e-4) and ap(p["price"], 5.5735, 1e-4),
    )
    c = garman_kohlhagen(1.10, 1.05, 0.5, 0.04, 0.02, 0.09, "call")
    p = garman_kohlhagen(1.10, 1.05, 0.5, 0.04, 0.02, 0.09, "put")
    chk(
        "paritas put-call GK",
        ap(
            c["price"] - p["price"],
            1.10 * math.exp(-0.02 * 0.5) - 1.05 * math.exp(-0.04 * 0.5),
            1e-12,
        ),
    )
    h = 1e-5
    f = lambda S_=1.10, s=0.09, rd=0.04, rf=0.02, T=0.5: garman_kohlhagen(
        S_, 1.05, T, rd, rf, s, "call"
    )["price"]
    chk(
        "delta/gamma/vega/rho/theta = diferensi hingga",
        ap(c["delta"], (f(1.10 + h) - f(1.10 - h)) / (2 * h), 1e-6)
        and ap(c["vega"], (f(s=0.09 + h) - f(s=0.09 - h)) / (2 * h), 1e-5)
        and ap(c["gamma"], (f(1.10 + h) - 2 * f() + f(1.10 - h)) / h**2, 1e-3)
        and ap(c["rho_d"], (f(rd=0.04 + h) - f(rd=0.04 - h)) / (2 * h), 1e-5)
        and ap(c["rho_f"], (f(rf=0.02 + h) - f(rf=0.02 - h)) / (2 * h), 1e-5)
        and ap(c["theta"], -(f(T=0.5 + h) - f(T=0.5 - h)) / (2 * h), 1e-5),
    )
    chk(
        "vol implisit pulang-pergi",
        ap(gk_implied_vol(c["price"], 1.10, 1.05, 0.5, 0.04, 0.02, "call"), 0.09, 1e-9),
    )
    #  lote 2
    S = np.array([[0.04, 0.006, 0.002], [0.006, 0.09, 0.01], [0.002, 0.01, 0.16]])
    rp = markowitz2(S)
    chk(
        "ERC: kontribusi risiko sama",
        np.ptp(rp["risk_contrib"]) < 1e-10,
        f"w={np.round(rp['w'], 4)}",
    )
    D = np.diag([0.04, 0.09, 0.16])
    chk(
        "ERC tak berkorelasi: w ~ 1/sigma",
        np.allclose(
            markowitz2(D)["w"],
            (1 / np.sqrt(np.diag(D))) / (1 / np.sqrt(np.diag(D))).sum(),
            atol=1e-10,
        ),
    )
    rb = markowitz2(S, budget=[0.5, 0.25, 0.25])
    chk(
        "risk budgeting 50/25/25 terpenuhi",
        np.allclose(rb["risk_share"], [0.5, 0.25, 0.25], atol=1e-8),
    )
    mv = markowitz2(S, kind="minvar")
    cf = np.linalg.solve(S, np.ones(3))
    cf /= cf.sum()
    chk("minvar = bentuk tertutup (w>0)", np.allclose(mv["w"], cf, atol=1e-5) and (cf > 0).all())
    rs = np.random.default_rng(11)
    n = 5000
    Xc = rs.normal(size=(n, 2))
    bt = np.array([0.7, -0.5])
    Tt = rs.exponential(1 / (0.1 * np.exp(Xc @ bt)))
    Ct = rs.exponential(12, n)
    tt = np.minimum(Tt, Ct)
    ee = (Tt <= Ct).astype(int)
    cx = cox_ph(tt, ee, Xc)
    from scipy.optimize import minimize as _mn

    chk(
        "Cox: beta pulih dalam 3 SE",
        np.all(np.abs(cx["beta"] - bt) < 3 * cx["se"]) and cx["se"].max() < 0.05,
        f"b={np.round(cx['beta'], 3)} se={np.round(cx['se'], 3)}",
    )
    chk("Cox: gradien ~0 di optimum", cx["grad_norm"] < 1e-7, f"{cx['grad_norm']:.1e}")
    o_ = np.argsort(tt)
    ts, es_, xs = tt[o_], ee[o_], Xc[o_]
    fr = np.searchsorted(ts, ts, "left")

    def nll_(b):
        return -((xs @ b - np.log(np.exp(xs @ b)[::-1].cumsum()[::-1][fr]))[es_ == 1]).sum()

    chk(
        "Cox: loglik = optimasi numerik independen",
        ap(cx["loglik"], -_mn(nll_, np.zeros(2), method="BFGS").fun, 1e-5),
    )
    tie_t = np.array([2.0, 2, 3, 4, 5, 5])
    tie_e = np.array([1, 1, 1, 0, 1, 1])
    tie_x = np.array([1.0, 0, 1, 0, 1, 0])
    ct = cox_ph(tie_t, tie_e, tie_x)
    nll2 = lambda b: (
        -sum(
            (
                tie_x[i] * b[0]
                - math.log(sum(math.exp(tie_x[j] * b[0]) for j in range(6) if tie_t[j] >= tie_t[i]))
            )
            for i in range(6)
            if tie_e[i]
        )
    )
    chk(
        "Cox dengan ikatan (Breslow) = brute-force",
        ap(ct["beta"][0], _mn(nll2, [0.0], method="BFGS").x[0], 1e-4),
    )
    kk = 1.5
    U = rs.uniform(size=n)
    xw = rs.normal(size=n)
    Hh = -np.log(U) / np.exp(-1 + 0.8 * xw)
    Tw = Hh ** (1 / kk)
    Cw = rs.exponential(3, n)
    wb = weibull_ph(np.minimum(Tw, Cw), (Tw <= Cw).astype(int), xw)
    chk(
        "Weibull PH: k, a, beta pulih (3 SE)",
        abs(math.log(wb["shape"]) - math.log(kk)) < 3 * wb["se_logshape"]
        and abs(wb["beta"][0] - 0.8) < 3 * wb["se"][0]
        and abs(wb["intercept"] + 1) < 3 * wb["se_intercept"],
        f"k={wb['shape']:.3f} b={wb['beta'][0]:.3f}",
    )
    chk("Weibull: gradien ~0", wb["grad_norm"] < 1e-5)
    cov_ = []
    rr = np.random.default_rng(5)
    for _ in range(300):
        xc = rr.uniform(0, 1, 200)
        sg = 0.2 + xc
        yc = xc + sg * rr.normal(size=200)
        xt = rr.uniform(0, 1, 2000)
        st = 0.2 + xt
        yt = xt + st * rr.normal(size=2000)
        #  kuantil SALAH (50%): harus dikoreksi
        cq = conformal(xc + (0.2 + xc) * -0.6745, xc + (0.2 + xc) * 0.6745, yc, 0.1)["q"]
        cov_.append(np.mean((yt >= xt + st * -0.6745 - cq) & (yt <= xt + st * 0.6745 + cq)))
    chk(
        "CQR: cakupan rata-rata ~90% walau kuantil dasar salah",
        0.90 <= np.mean(cov_) <= 0.90 + 1 / 201 + 0.01,
        f"{np.mean(cov_):.4f}",
    )
    cv = []
    r3 = np.random.default_rng(8)
    for _ in range(400):
        xa, xb = r3.uniform(size=150), r3.uniform(size=1500)
        ya, yb = 2 * xa + r3.normal(size=150), 2 * xb + r3.normal(size=1500)
        cv.append(np.mean(np.abs(yb - 2 * xb) <= conformal_split(2 * xa, ya, 0.1)["q"]))
    chk(
        "split conformal: cakupan rata-rata ~90%",
        0.90 <= np.mean(cv) <= 0.90 + 1 / 151 + 0.008,
        f"{np.mean(cv):.4f}",
    )
    rr = np.random.default_rng(2)
    T_, N_ = 3000, 8
    Lr = rr.uniform(size=(T_, N_))
    Lr[:, 3] *= 0.6
    h = hedge(Lr)
    chk(
        "hedge: regret <= sqrt(T ln N/2)",
        h["regret"] <= h["bound"],
        f"regret={h['regret']:.1f} bound={h['bound']:.1f}",
    )
    Ladv = np.zeros((2000, 2))
    Ladv[::2, 0] = 1
    Ladv[1::2, 1] = 1
    h2 = hedge(Ladv)
    chk("hedge adversarial: regret dalam batas", h2["regret"] <= h2["bound"])
    chk(
        "hedge: bobot jumlah 1 & konsentrasi ke ahli terbaik",
        np.allclose(h["weights"].sum(1), 1) and int(np.argmax(h["weights"][-1])) == 3,
    )
    q = 0.25
    lo, hi = mp_edges(q)
    chk("MP tepi (1+-sqrt q)^2", ap(lo, 0.25) and ap(hi, 2.25))
    gx = np.linspace(lo, hi, 400001)
    chk("MP kerapatan terintegral 1", ap(_trap(mp_pdf(gx, q), gx), 1, 1e-4))
    rm = np.random.default_rng(9)
    Z = rm.standard_normal((2000, 500))
    ev = np.sort(np.linalg.eigvalsh(np.corrcoef(Z, rowvar=False)))
    ks = np.abs(np.arange(1, 501) / 500 - mp_cdf(ev, 0.25)).max()
    chk("MP: KS eigen Wishart vs CDF teoretis < .03", ks < 0.03, f"KS={ks:.4f}")
    F_ = rm.standard_normal((2000, 1))
    Zs = 0.6 * F_ + 0.8 * rm.standard_normal((2000, 40))
    mp = marchenko_pastur(Zs)
    chk(
        "MP deteksi 1 faktor sinyal; korelasi bersih diag=1 & PSD",
        mp["n_signal"] == 1
        and np.allclose(np.diag(mp["clean_corr"]), 1)
        and np.linalg.eigvalsh(mp["clean_corr"]).min() > -1e-10,
    )
    xo = ou_path(0.0, 2.0, 1.0, 0.5, 0.01, 400000, 3)
    fo = fit_ou(xo, 0.01)
    chk(
        "OU: theta, mu, sigma pulih (<6%)",
        ap(fo["theta"], 2, 0.12) and ap(fo["mu"], 1, 0.02) and ap(fo["sigma"], 0.5, 0.015),
        f"{fo['theta']:.3f} {fo['mu']:.3f} {fo['sigma']:.3f}",
    )
    chk("OU: variansi stasioner = sigma^2/(2 theta)", ap(xo[10000:].var(), 0.25 / 4, 3e-3))
    xl = langevin(lambda x: x, 0.0, 0.01, 600000, 1.0, 4)[20000:]
    chk("Langevin harmonik beta=1: var ~ 1", ap(xl.var(), 1.0, 0.04), f"{xl.var():.3f}")
    xl = langevin(lambda x: x, 0.0, 0.01, 600000, 4.0, 4)[20000:]
    chk("Langevin harmonik beta=4: var ~ 1/4", ap(xl.var(), 0.25, 0.015))
    ex = ising_exact(4, 0.3)
    mc = ising_metropolis(4, 0.3, sweeps=40000, burn=2000, seed=1)
    chk(
        "Ising 4x4: Metropolis = enumerasi eksak (E, |m|)",
        ap(mc["e"], ex["e"], 0.015) and ap(mc["m_abs"], ex["m_abs"], 0.015),
        f"E exact={ex['e']:.4f} mc={mc['e']:.4f}",
    )
    ex2 = ising_exact(4, 0.6)
    chk(
        "Ising beta tinggi -> terurut (|m|>.9, E<-1.9)",
        ex2["m_abs"] > 0.9 and ex2["e"] < -1.9,
        f"m={ex2['m_abs']:.3f}",
    )
    N1 = 10
    K = 0.7
    sp = np.array([[1 if (a >> i) & 1 else -1 for i in range(N1)] for a in range(1 << N1)])
    En = -(sp * np.roll(sp, 1, 1)).sum(1)
    wt = np.exp(-K * En)
    chk(
        "Ising 1D cincin: rumus tertutup = enumerasi",
        ap(ising_1d_exact(N1, K)["Z"], wt.sum(), 1e-6 * wt.sum())
        and ap(ising_1d_exact(N1, K)["e_per_spin"], (wt * En).sum() / wt.sum() / N1, 1e-9),
    )
    print(f"\n{sum(res)}/{len(res)} lulus")
    return all(res)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(0 if _selftest() else 1)
    print(__doc__)

