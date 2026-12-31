"""VEXRA v31 blueprint: 27 komponen versi penuh, stdlib saja. Pengganti vexra_v31_blueprint.py (nama kunci B sama, keluaran kini dict lengkap).
Tes: python vexra_v31_blueprint.py --selftest"""

import math
import random
import itertools
import hashlib
import sys
from functools import lru_cache
from math import exp, log, sqrt, erf, pi


def Phi(x):
    return 0.5 * (1 + erf(x / sqrt(2)))


def phi(x):
    return exp(-x * x / 2) / sqrt(2 * pi)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def sig(x):
    return 1 / (1 + exp(-max(-50, min(50, x))))


def norm(x):
    s = sum(x)
    return [a / s for a in x] if s else [1 / len(x)] * len(x)


def softmax(x, t=1.0):
    m = max(x)
    return norm([exp((a - m) / t) for a in x])


def solve(A, b, ridge=0.0):
    n = len(A)
    M = [r[:] + [b[i]] for i, r in enumerate(A)]
    for i in range(n):
        M[i][i] += ridge
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-14:
            raise ValueError("matriks singular")
        M[c], M[p] = M[p], M[c]
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                M[r] = [a - f * q for a, q in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] for i in range(n)]


def jacobi(A, it=60):
    n = len(A)
    A = [r[:] for r in A]
    V = [[float(i == j) for j in range(n)] for i in range(n)]
    for _ in range(it * n * n):
        p, q = max(
            ((i, j) for i in range(n) for j in range(i + 1, n)), key=lambda t: abs(A[t[0]][t[1]])
        )
        if abs(A[p][q]) < 1e-12:
            break
        th = 0.5 * math.atan2(2 * A[p][q], A[q][q] - A[p][p])
        c, s = math.cos(th), math.sin(th)
        for k in range(n):
            A[k][p], A[k][q] = c * A[k][p] - s * A[k][q], s * A[k][p] + c * A[k][q]
        for k in range(n):
            A[p][k], A[q][k] = c * A[p][k] - s * A[q][k], s * A[p][k] + c * A[q][k]
        for k in range(n):
            V[k][p], V[k][q] = c * V[k][p] - s * V[k][q], s * V[k][p] + c * V[k][q]
    return [A[i][i] for i in range(n)], V


def active_inference(A, B, b, C, gamma=4.0):
    """A[o][s] likelihood, B[a][s'][s] transisi, b keyakinan, C preferensi observasi. G = risiko KL + ambiguitas."""
    no, ns = len(A), len(b)
    G = []
    for Ba in B:
        qs = [sum(Ba[t][s] * b[s] for s in range(ns)) for t in range(ns)]
        qo = [sum(A[o][s] * qs[s] for s in range(ns)) for o in range(no)]
        risk = sum(q * log(q / max(c, 1e-12)) for q, c in zip(qo, C) if q > 0)
        amb = sum(
            qs[s] * -sum(A[o][s] * log(A[o][s]) for o in range(no) if A[o][s] > 0)
            for s in range(ns)
        )
        G.append(risk + amb)
    return {"G": G, "policy": softmax([-gamma * g for g in G]), "aksi": G.index(min(G))}


def persuasi(mu, tau):
    """Persuasi Bayes biner (Kamenica-Gentzkow): sinyal yang menaikkan peluang disetujui sampai posterior tepat di ambang tau."""
    if mu >= tau:
        return {"p_setuju": 1.0, "p_rekomendasi_saat_buruk": 1.0}
    return {"p_setuju": mu / tau, "p_rekomendasi_saat_buruk": mu * (1 - tau) / ((1 - mu) * tau)}


def maut(w, U, arah=None):
    k = len(w)
    arah = arah or [1] * k
    w = norm(w)
    lo = [min(r[j] for r in U) for j in range(k)]
    hi = [max(r[j] for r in U) for j in range(k)]
    sk = []
    for r in U:
        s = 0
        for j in range(k):
            x = 0.5 if hi[j] == lo[j] else (r[j] - lo[j]) / (hi[j] - lo[j])
            s += w[j] * (x if arah[j] > 0 else 1 - x)
        sk.append(s)
    return {"skor": sk, "urutan": sorted(range(len(U)), key=lambda i: -sk[i])}


def kl_control(p0, cost, lam=1.0):
    m = min(cost)
    z = [p * exp(-(c - m) / lam) for p, c in zip(p0, cost)]
    Z = sum(z)
    pi_ = [a / Z for a in z]
    return {
        "pi": pi_,
        "nilai": m - lam * log(Z),
        "kl": sum(p * log(p / q) for p, q in zip(pi_, p0) if p > 0),
    }


def myerson(v, c=0.0):
    """Harga cadangan optimal dari sampel nilai pembeli: maks (r-c)*P(v>=r)."""
    v = sorted(v)
    n = len(v)

    def laba(r):
        return (r - c) * sum(1 for x in v if x >= r) / n

    r = max(v, key=laba)
    return {"reserve": r, "laba_per_pembeli": laba(r)}


def screening(tL=None, tH=None, pH=None, tipe=None, peluang=None, biaya=1.0):
    """Menu kualitas-harga untuk n tipe pembeli (Mussa & Rosen 1978, J. Econ. Theory 18:301).
    Utilitas t*q - harga, biaya produksi biaya*q^2/2. Nilai virtual diratakan (ironing) dengan PAVA berbobot peluang,
    sehingga kualitas naik monoton; IR mengikat di tipe terendah dan IC lokal ke bawah mengikat.
    Bentuk lama screening(tL, tH, pH) tetap berlaku."""
    if tipe is None:
        if None in (tL, tH, pH) or not 0 <= pH < 1 or not 0 <= tL < tH:
            raise ValueError("perlu 0<=tL<tH dan 0<=pH<1")
        tipe, peluang = [tL, tH], [1 - pH, pH]
    n = len(tipe)
    if n == 0 or peluang is None or len(peluang) != n or biaya <= 0:
        raise ValueError("tipe/peluang/biaya tidak valid")
    if tipe[0] < 0 or any(a >= b for a, b in zip(tipe, tipe[1:])):
        raise ValueError("tipe harus >=0 dan naik tegas")
    if any(p < 0 for p in peluang) or abs(sum(peluang) - 1) > 1e-9:
        raise ValueError("peluang harus >=0 dan berjumlah 1")
    hidup = [(t, p) for t, p in zip(tipe, peluang) if p > 0]
    t, p = [a for a, _ in hidup], [b for _, b in hidup]
    atas = [sum(p[i + 1 :]) for i in range(len(t))]
    virtual = [
        t[i] - ((t[i + 1] - t[i]) * atas[i] / p[i] if i + 1 < len(t) else 0.0)
        for i in range(len(t))
    ]
    blok = []  # [rata-rata, bobot, jumlah anggota]
    for v, w in zip(virtual, p):
        blok.append([v, w, 1])
        while len(blok) > 1 and blok[-2][0] >= blok[-1][0]:
            b, a = blok.pop(), blok.pop()
            blok.append([(a[0] * a[1] + b[0] * b[1]) / (a[1] + b[1]), a[1] + b[1], a[2] + b[2]])
    q = [max(0.0, v) / biaya for v, _, k in blok for _ in range(k)]
    harga, lalu_q, lalu_h = [], 0.0, 0.0
    for ti, qi in zip(t, q):
        lalu_h += ti * (qi - lalu_q)
        lalu_q = qi
        harga.append(lalu_h)
    laba = sum(w * (h - biaya * x * x / 2) for w, h, x in zip(p, harga, q))
    return {
        "menu": list(zip(q, harga)),
        "laba": laba,
        "tipe": t,
        "nilai_virtual": virtual,
        "digabung": any(b[2] > 1 for b in blok),
        "surplus_pembeli": [ti * x - h for ti, x, h in zip(t, q, harga)],
    }


def stackelberg(A, B, uL, uF):
    best = None
    for a in A:
        b = max(B, key=lambda y: uF(a, y))
        u = uL(a, b)
        if best is None or u > best[2]:
            best = (a, b, u)
    return {"pemimpin": best[0], "pengikut": best[1], "laba": best[2]}


def cfr(M, n=5000):
    """Regret matching swa-main untuk game nol-jumlah: strategi rata-rata konvergen ke Nash."""
    r, c = len(M), len(M[0])
    Rr, Rc, Sr, Sc = [0.0] * r, [0.0] * c, [0.0] * r, [0.0] * c

    def rm(R):
        return norm([max(0, x) for x in R]) if any(x > 0 for x in R) else [1 / len(R)] * len(R)

    for _ in range(n):
        p, q = rm(Rr), rm(Rc)
        for i in range(r):
            Sr[i] += p[i]
        for j in range(c):
            Sc[j] += q[j]
        ui = [dot(M[i], q) for i in range(r)]
        u = dot(p, ui)
        uj = [sum(p[i] * M[i][j] for i in range(r)) for j in range(c)]
        for i in range(r):
            Rr[i] += ui[i] - u
        for j in range(c):
            Rc[j] += u - uj[j]
    p, q = norm(Sr), norm(Sc)
    return {
        "baris": p,
        "kolom": q,
        "nilai": sum(p[i] * M[i][j] * q[j] for i in range(r) for j in range(c)),
    }


def vcg(bid, ctr):
    """VCG lelang slot: bayar total slot k = jumlah (a_j - a_j+1) * bid_j+1; keluaran per klik."""
    o = sorted(range(len(bid)), key=lambda i: -bid[i])
    K = min(len(ctr), len(bid))
    a = list(ctr[:K]) + [0.0]
    out = {}
    for k in range(K):
        pay = sum((a[j] - a[j + 1]) * (bid[o[j + 1]] if j + 1 < len(o) else 0) for j in range(k, K))
        out[o[k]] = {"slot": k, "bayar_per_klik": pay / a[k] if a[k] else 0.0}
    return out


def wasserstein(x, y, p=1):
    """Wasserstein-p 1D eksak, ukuran sampel boleh beda (integrasi fungsi kuantil)."""
    x, y = sorted(x), sorted(y)
    n, m = len(x), len(y)
    pts = sorted({i / n for i in range(n + 1)} | {j / m for j in range(m + 1)})
    t = 0.0
    for a, b in zip(pts, pts[1:]):
        mid = (a + b) / 2
        t += (b - a) * abs(x[min(n - 1, int(mid * n))] - y[min(m - 1, int(mid * m))]) ** p
    return t ** (1 / p)


def sinkhorn(a, b, C, eps=0.05, n=300):
    nA, nB = len(a), len(b)
    K = [[exp(-c / eps) for c in row] for row in C]
    u, v = [1.0] * nA, [1.0] * nB
    for _ in range(n):
        u = [a[i] / max(1e-300, sum(K[i][j] * v[j] for j in range(nB))) for i in range(nA)]
        v = [b[j] / max(1e-300, sum(K[i][j] * u[i] for i in range(nA))) for j in range(nB)]
    return sum(u[i] * K[i][j] * v[j] * C[i][j] for i in range(nA) for j in range(nB))


def qubo(h, J, n=4000, T=2.0, seed=1, mulai=5):
    """E = h.z + sum w z_i z_j, z in {-1,1}. Eksak bila N<=16, selain itu annealing dengan delta inkremental dan restart."""
    N = len(h)
    adj = [[] for _ in range(N)]
    for i, j, w in J:
        adj[i].append((j, w))
        adj[j].append((i, w))

    def E(z):
        return dot(h, z) + sum(w * z[i] * z[j] for i, j, w in J)

    if N <= 16:
        z = min(itertools.product((-1, 1), repeat=N), key=E)
        return {"z": list(z), "energi": E(z), "metode": "eksak"}
    g = random.Random(seed)
    best = None
    for _ in range(mulai):
        z = [g.choice((-1, 1)) for _ in range(N)]
        for k in range(n):
            i = g.randrange(N)
            d = -2 * z[i] * (h[i] + sum(w * z[j] for j, w in adj[i]))
            if d < 0 or g.random() < exp(-d / (T * (1 - k / n) + 1e-3)):
                z[i] = -z[i]
        if best is None or E(z) < E(best):
            best = z[:]
    return {"z": best, "energi": E(best), "metode": "annealing"}


def mfg(harga, biaya, beta=2.0, n=500):
    """Keseimbangan populasi logit dengan kongesti (1-share), iterasi teredam; residual = ukuran konvergensi."""
    m = [1 / len(harga)] * len(harga)
    res = 1.0
    for _ in range(n):
        br = softmax([beta * (p - biaya) * (1 - s) for p, s in zip(harga, m)])
        new = [0.9 * a + 0.1 * b for a, b in zip(m, br)]
        res = max(abs(a - b) for a, b in zip(m, new))
        m = new
    return {"populasi": m, "residual": res}


def ising(J, h, T=1.0, sweep=300, seed=1):
    g = random.Random(seed)
    N = len(h)
    s = [g.choice((-1, 1)) for _ in range(N)]
    mag = 0.0
    cnt = 0
    for t in range(sweep):
        for i in range(N):
            s[i] = 1 if g.random() < sig(2 * (dot(J[i], s) - J[i][i] * s[i] + h[i]) / T) else -1
        if t >= sweep // 2:
            mag += sum(s) / N
            cnt += 1
    return {
        "s": s,
        "magnetisasi": mag / cnt,
        "energi": -0.5 * sum(s[i] * J[i][j] * s[j] for i in range(N) for j in range(N) if i != j)
        - dot(h, s),
    }


def entropi_produksi(P, it=3000):
    """Laju produksi entropi Schnakenberg dari rantai Markov (0 = reversibel/setimbang)."""
    n = len(P)
    pi_ = [1 / n] * n
    for _ in range(it):
        pi_ = [sum(pi_[i] * P[i][j] for i in range(n)) for j in range(n)]
    f = [[pi_[i] * P[i][j] for j in range(n)] for i in range(n)]
    return 0.5 * sum(
        (f[i][j] - f[j][i]) * log(f[i][j] / f[j][i])
        for i in range(n)
        for j in range(n)
        if i != j and f[i][j] > 0 and f[j][i] > 0
    )


def perkolasi(edges, ps=None, sim=30, seed=1):
    """Ambang kritis pc=<k>/(<k^2>-<k>) dan simulasi komponen raksasa (union-find) per peluang sisi."""
    nodes = sorted({x for e in edges for x in e})
    N = len(nodes)
    deg = {}
    for a, b in edges:
        deg[a] = deg.get(a, 0) + 1
        deg[b] = deg.get(b, 0) + 1
    k1 = sum(deg.values()) / N
    k2 = sum(d * d for d in deg.values()) / N
    g = random.Random(seed)

    def raksasa(p):
        par = {x: x for x in nodes}

        def f(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x

        for a, b in edges:
            if g.random() < p:
                par[f(a)] = f(b)
        sz = {}
        for x in nodes:
            r = f(x)
            sz[r] = sz.get(r, 0) + 1
        return max(sz.values()) / N

    return {
        "pc": k1 / (k2 - k1) if k2 > k1 else 1.0,
        "raksasa": {
            p: sum(raksasa(p) for _ in range(sim)) / sim
            for p in (ps or [i / 10 for i in range(11)])
        },
    }


def koopman(x, derajat=3, langkah=5, ridge=1e-8):
    """EDMD: kamus polinom, operator Koopman lewat kuadrat terkecil, prediksi multi-langkah."""

    def psi(v):
        return [v**d for d in range(derajat + 1)]

    X = [psi(v) for v in x[:-1]]
    Y = [psi(v) for v in x[1:]]
    m = derajat + 1
    G = [[sum(r[i] * r[j] for r in X) for j in range(m)] for i in range(m)]
    w = solve(G, [sum(X[t][i] * Y[t][1] for t in range(len(X))) for i in range(m)], ridge)
    v = x[-1]
    out = []
    for _ in range(langkah):
        v = dot(w, psi(v))
        out.append(v)
    return {"prediksi": out, "bobot": w}


def marchenko_pastur(X, s2=1.0):
    """X: N deret panjang T. Eigen korelasi vs batas MP: eigen di atas batas atas = sinyal, sisanya derau."""
    N, T = len(X), len(X[0])
    Z = []
    for r in X:
        m = sum(r) / T
        sd = sqrt(sum((a - m) ** 2 for a in r) / T) or 1.0
        Z.append([(a - m) / sd for a in r])
    ev, V = jacobi([[dot(Z[i], Z[j]) / T for j in range(N)] for i in range(N)])
    q = N / T
    hi = s2 * (1 + sqrt(q)) ** 2
    return {
        "batas": [s2 * (1 - sqrt(q)) ** 2, hi],
        "eigen": sorted(ev, reverse=True),
        "sinyal": sum(1 for e in ev if e > hi),
    }


def wavelet(x, level=3, denoise=True):
    """Haar multi-level; denoise = ambang universal Donoho (sigma dari median detail terhalus)."""
    n = len(x)
    a = list(x)
    det = []
    for _ in range(level):
        if len(a) % 2:
            break
        det.append([(p - q) / sqrt(2) for p, q in zip(a[::2], a[1::2])])
        a = [(p + q) / sqrt(2) for p, q in zip(a[::2], a[1::2])]
    th = 0.0
    if denoise and det:
        d1 = sorted(abs(v) for v in det[0])
        th = d1[len(d1) // 2] / 0.6745 * sqrt(2 * log(n))
        det = [[v if abs(v) > th else 0.0 for v in d] for d in det]
    for d in reversed(det):
        b = []
        for p, q in zip(a, d):
            b += [(p + q) / sqrt(2), (p - q) / sqrt(2)]
        a = b
    return {"hasil": a, "ambang": th}


def wavelet_detail(x, level=1):
    """Koefisien detail Haar per level (halus ke kasar); lonjakan tunggal tampak sebagai detail besar di level 1."""
    a = list(x)
    det = []
    for _ in range(level):
        if len(a) < 2:
            break
        det.append([(p - q) / sqrt(2) for p, q in zip(a[::2], a[1::2])])
        a = [(p + q) / sqrt(2) for p, q in zip(a[::2], a[1::2])]
    return det


def hji(batas, xs, u, d, dt=0.1, n=300):
    """Keterjangkauan Hamilton-Jacobi-Isaacs 1D, x'=u+d (u memaksimalkan, d lawan meminimalkan). V>=0 = himpunan aman."""
    h = xs[1] - xs[0]
    l = [x - batas for x in xs]
    V = l[:]

    def at(V, x):
        t = (min(max(x, xs[0]), xs[-1]) - xs[0]) / h
        k = min(int(t), len(xs) - 2)
        w = t - k
        return V[k] * (1 - w) + V[k + 1] * w

    for _ in range(n):
        V2 = [
            min(l[i], max(min(at(V, xs[i] + (a + b) * dt) for b in d) for a in u))
            for i in range(len(xs))
        ]
        ok = max(abs(p - q) for p, q in zip(V, V2)) < 1e-9
        V = V2
        if ok:
            break
    return {"V": V, "aman": [x for x, v in zip(xs, V) if v >= 0]}


def mpc(x0, aksi, f, h=5, beam=60):
    """Horizon bergulir dengan beam search; f(x,a)->(x_baru, reward). Terapkan aksi pertama lalu ulangi."""
    B = [(0.0, x0, [])]
    for _ in range(h):
        C = []
        for r, x, s in B:
            for a in aksi:
                x2, rw = f(x, a)
                C.append((r + rw, x2, s + [a]))
        B = sorted(C, key=lambda t: -t[0])[:beam]
    return {"aksi": B[0][2][0], "rencana": B[0][2], "nilai": B[0][0]}


def sheaf(x, edges, tetap=(), n=500, lr=0.05):
    """Berkas sel skalar: sisi (i,j,a,b) konsisten bila a*x_i = b*x_j. Difusi Laplacian berkas meminimalkan inkonsistensi."""
    x = list(x)
    for _ in range(n):
        g = [0.0] * len(x)
        for i, j, a, b in edges:
            d = a * x[i] - b * x[j]
            g[i] += a * d
            g[j] -= b * d
        for i in range(len(x)):
            if i not in tetap:
                x[i] -= lr * g[i]
    return {"x": x, "inkonsistensi": sum((a * x[i] - b * x[j]) ** 2 for i, j, a, b in edges)}


def byzantine(x, f, metode="trim"):
    n = len(x)
    if n < 3 * f + 1:
        return None
    s = sorted(x)
    if metode == "trim":
        return sum(s[f : n - f]) / (n - 2 * f)
    if metode == "median":
        return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    sk = [
        sum(sorted((a - b) ** 2 for j, b in enumerate(x) if j != i)[: max(1, n - f - 2)])
        for i, a in enumerate(x)
    ]
    return x[sk.index(min(sk))]


@lru_cache(maxsize=4096)
def _hv(w, D):
    g = random.Random(hashlib.sha256(w.encode()).digest())
    return tuple(g.choice((-1, 1)) for _ in range(D))


def hdc_encode(teks, D=2048, n=3):
    t = teks.lower()
    v = [0] * D
    for i in range(max(1, len(t) - n + 1)):
        acc = [1] * D
        for k, ch in enumerate(t[i : i + n]):
            h = _hv(ch, D)
            acc = [a * b for a, b in zip(acc, h[-k:] + h[:-k] if k else h)]
        v = [a + b for a, b in zip(v, acc)]
    return v


def hdc(a, b, D=2048):
    u, w = hdc_encode(a, D), hdc_encode(b, D)
    return dot(u, w) / (sqrt(dot(u, u) * dot(w, w)) or 1)


def hdc_klasifikasi(contoh, teks, D=2048):
    P = {k: [sum(c) for c in zip(*[hdc_encode(t, D) for t in v])] for k, v in contoh.items()}
    q = hdc_encode(teks, D)

    def cos(u):
        return dot(u, q) / (sqrt(dot(u, u) * dot(q, q)) or 1)

    return max(P, key=lambda k: cos(P[k]))


def ngrc(x, k=3, langkah=5, ridge=1e-6):
    """Next-Generation Reservoir Computing: fitur tunda + kuadratik, regresi ridge, prediksi rekursif."""

    def feat(w):
        return [1.0] + list(w) + [a * b for i, a in enumerate(w) for b in w[i:]]

    X = [feat(x[t - k : t]) for t in range(k, len(x))]
    y = x[k:]
    m = len(X[0])
    G = [[sum(r[i] * r[j] for r in X) for j in range(m)] for i in range(m)]
    w = solve(G, [sum(r[i] * yy for r, yy in zip(X, y)) for i in range(m)], ridge)
    h = list(x[-k:])
    out = []
    for _ in range(langkah):
        p = dot(w, feat(h))
        out.append(p)
        h = h[1:] + [p]
    return {"prediksi": out}


def map_elites(fit, desc, mutasi, awal, n=2000, seed=1):
    g = random.Random(seed)
    A = {}

    def taruh(s) -> None:
        k = desc(s)
        f = fit(s)
        if k not in A or f > A[k][0]:
            A[k] = (f, s)

    for s in awal:
        taruh(s)
    for _ in range(n):
        taruh(mutasi(g.choice(list(A.values()))[1], g))
    return {
        "arsip": {k: v[0] for k, v in A.items()},
        "solusi": {k: v[1] for k, v in A.items()},
        "terbaik": max(A.values(), key=lambda v: v[0]),
    }


def sddp(M, biaya, jual, sisa, skenario, tahap=3):
    """DP mundur eksak multi-tahap untuk stok integer 0..M (state kecil). skenario=[(permintaan, peluang)]. Mengembalikan kebijakan per tahap."""
    V = [sisa * s for s in range(M + 1)]
    kb = []
    for _ in range(tahap):
        val = lambda s, q: sum(
            p * (jual * min(s + q, d) - biaya * q + V[s + q - min(s + q, d)]) for d, p in skenario
        )
        pol = [max(range(M - s + 1), key=lambda q: val(s, q)) for s in range(M + 1)]
        V = [val(s, pol[s]) for s in range(M + 1)]
        kb.insert(0, pol)
    return {"kebijakan": kb, "nilai": V}


def barbell(modal, rugi_maks, rugi_terburuk=1.0, aman=0.02, skenario=()):
    """Porsi berisiko dibatasi agar kerugian terburuk <= rugi_maks*modal; EV dari skenario [(return, peluang)]."""
    w = min(1.0, rugi_maks / rugi_terburuk)
    ev = sum(p * (w * r + (1 - w) * aman) for r, p in skenario) if skenario else None
    return {
        "aman": modal * (1 - w),
        "berisiko": modal * w,
        "kerugian_maks": modal * (w * rugi_terburuk - (1 - w) * aman),
        "ev": None if ev is None else modal * ev,
    }


def garman_kohlhagen(S, K, T, rd, rf, s, tipe="call"):
    from vexra_v31_mesin import garman_kohlhagen as _gk  # satu implementasi (harga + Greeks)

    r = _gk(S, K, T, rd, rf, s, tipe)
    return {"harga": r["price"], "delta": r["delta"], "gamma": r["gamma"], "vega": r["vega"]}


def vol_implisit(harga, S, K, T, rd, rf, tipe="call"):
    #  satu implementasi (bisection pada harga GK)
    from vexra_v31_mesin import gk_implied_vol

    return gk_implied_vol(harga, S, K, T, rd, rf, tipe)


B = {
    "active_inference": active_inference,
    "persuasi": persuasi,
    "maut": maut,
    "kl_control": kl_control,
    "myerson": myerson,
    "screening": screening,
    "stackelberg": stackelberg,
    "cfr": cfr,
    "vcg": vcg,
    "wasserstein": wasserstein,
    "sinkhorn": sinkhorn,
    "qubo": qubo,
    "mean_field": mfg,
    "ising": ising,
    "entropi_produksi": entropi_produksi,
    "perkolasi": perkolasi,
    "koopman": koopman,
    "marchenko_pastur": marchenko_pastur,
    "wavelet": wavelet,
    "wavelet_detail": wavelet_detail,
    "hji": hji,
    "mpc": mpc,
    "sheaf": sheaf,
    "byzantine": byzantine,
    "hdc": hdc,
    "hdc_klasifikasi": hdc_klasifikasi,
    "ngrc": ngrc,
    "map_elites": map_elites,
    "sddp": sddp,
    "barbell": barbell,
    "garman_kohlhagen": garman_kohlhagen,
    "vol_implisit": vol_implisit,
}


def pasang() -> None:
    import vexra_v31_riset as r

    r.daftarkan_rumus(B)


def selftest():
    def ap(a, b, t=1e-06):
        return abs(a - b) < t

    gg = random.Random(7)
    n = 0

    def T(ok, nama) -> None:
        nonlocal n
        assert ok, "GAGAL: " + nama
        n += 1

    T(
        active_inference(
            [[1, 0], [0, 1]], [[[1, 0], [0, 1]], [[0, 1], [1, 0]]], [1, 0], [0.1, 0.9]
        )["aksi"]
        == 1,
        "active_inference",
    )
    T(ap(persuasi(0.3, 0.5)["p_setuju"], 0.6), "persuasi")
    T(maut([1, 1], [[1, 10], [2, 5]], [1, -1])["urutan"] == [1, 0], "maut")
    T(kl_control([0.5, 0.5], [0, 1])["pi"][0] > 0.6, "kl_control")
    T(ap(myerson([1, 2, 3, 4])["laba_per_pembeli"], 1.5), "myerson")
    T(screening(1, 2, 0.3)["menu"][1][0] == 2, "screening")
    T(
        stackelberg(
            [0, 1, 2, 3], [0, 1, 2, 3], lambda a, b: b - a * a / 4, lambda a, b: -((b - a) ** 2)
        )["pemimpin"]
        == 2,
        "stackelberg",
    )
    c = cfr([[1, -1], [-1, 1]])
    T(ap(c["baris"][0], 0.5, 0.05) and ap(c["nilai"], 0, 0.05), "cfr")
    T(ap(vcg([10, 6, 3], [1, 0.5])[0]["bayar_per_klik"], 4.5), "vcg")
    T(ap(wasserstein([0, 1], [1, 2]), 1.0), "wasserstein")
    T(sinkhorn([0.5, 0.5], [0.5, 0.5], [[0, 1], [1, 0]]) < 0.05, "sinkhorn")
    T(qubo([1, -1, 1], [])["z"] == [-1, 1, -1], "qubo")
    T(ap(sum(mfg([5, 4, 3], 1)["populasi"]), 1.0), "mean_field")
    T(
        abs(
            ising([[0 if i == j else 1 for j in range(6)] for i in range(6)], [0] * 6, T=1.0)[
                "magnetisasi"
            ]
        )
        > 0.5,
        "ising",
    )
    T(
        ap(entropi_produksi([[0.9, 0.1], [0.2, 0.8]]), 0, 1e-9)
        and entropi_produksi([[0, 0.9, 0.1], [0.1, 0, 0.9], [0.9, 0.1, 0]]) > 0.1,
        "entropi_produksi",
    )
    K5 = [(i, j) for i in range(5) for j in range(i + 1, 5)]
    pk = perkolasi(K5, [1.0], 5)
    T(ap(pk["pc"], 1 / 3) and ap(pk["raksasa"][1.0], 1.0), "perkolasi")
    x = [0.9**t for t in range(30)]
    T(ap(koopman(x, 2, 1)["prediksi"][0], 0.9 * x[-1], 1e-3), "koopman")
    ev, _ = jacobi([[2, 1], [1, 2]])
    T(ap(sorted(ev)[0], 1) and ap(sorted(ev)[1], 3), "jacobi")
    f = [gg.gauss(0, 1) for _ in range(200)]
    T(
        marchenko_pastur([[2 * f[t] + gg.gauss(0, 1) for t in range(200)] for _ in range(6)])[
            "sinyal"
        ]
        == 1,
        "marchenko_pastur",
    )
    T(
        all(ap(a, b) for a, b in zip(wavelet(list(range(8)), 3, False)["hasil"], range(8))),
        "wavelet",
    )
    xs = [i / 10 - 1 for i in range(21)]
    hj = hji(0, xs, [-0.5, 0, 0.5], [-0.5, 0.5])["aman"]
    T(0.5 in hj and -0.5 not in hj, "hji")
    T(mpc(0, [-1, 0, 1], lambda x, a: (x + a, -((x + a - 3) ** 2)), 3)["aksi"] == 1, "mpc")
    T(ap(sheaf([0, 9, 10], [(0, 1, 1, 1), (1, 2, 1, 1)], (0, 2))["x"][1], 5, 0.01), "sheaf")
    T(
        byzantine([1, 1.1, 0.9, 100], 1) < 2 and byzantine([1, 1.1, 0.9, 100], 1, "krum") < 2,
        "byzantine",
    )
    a = "kirim barang ke Jakarta"
    T(hdc(a, a) > 0.99 and hdc(a, a) > hdc(a, "zzz qqq") + 0.2, "hdc")
    T(
        hdc_klasifikasi(
            {"bayar": ["bayar invois", "transfer bank"], "kirim": ["kirim barang", "ongkir paket"]},
            "bayar invois bank",
        )
        == "bayar",
        "hdc_klasifikasi",
    )
    s = [math.sin(0.3 * t) for t in range(100)]
    T(ap(ngrc(s, 3, 1)["prediksi"][0], math.sin(30), 0.05), "ngrc")
    T(
        len(
            map_elites(
                lambda s: -((s - 3) ** 2),
                lambda s: int(s) // 2,
                lambda s, g: s + g.uniform(-1, 1),
                [0.0],
                500,
            )["arsip"]
        )
        >= 3,
        "map_elites",
    )
    T(sddp(5, 1, 3, 0, [(2, 0.5), (4, 0.5)], 1)["kebijakan"][0][0] == 4, "sddp")
    T(ap(barbell(100, 0.1)["berisiko"], 10), "barbell")
    g1 = garman_kohlhagen(1, 1, 1, 0, 0, 0.2)
    T(
        ap(g1["harga"], 2 * Phi(0.1) - 1, 1e-9)
        and ap(vol_implisit(g1["harga"], 1, 1, 1, 0, 0), 0.2, 1e-4),
        "garman_kohlhagen",
    )
    return n


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        print("OK", selftest(), "tes lulus")
    else:
        print(len(B), "komponen:", ", ".join(B))

