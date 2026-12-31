"""VEXRA v31 - Komponen 6 (Bayesian Persuasion), 7 (MAUT), 8 (KL Control), versi penuh. numpy+scipy, tanpa DB/jaringan.
6: skema sinyal optimal umum (Kamenica-Gentzkow) lewat LP dengan kendala kepatuhan, n keadaan x m aksi.
7: MAUT lengkap: normalisasi, kurva risiko, bobot ROC/RS/swing, dominasi, analisis sensitivitas SMAA (peringkat Monte Carlo).
8: kontrol KL / MDP terselesaikan-linier (Todorov): horizon hingga, biaya rata-rata (eigen), evaluasi kebijakan eksak."""

from __future__ import annotations
import numpy as np
from scipy.optimize import linprog


#  6. BAYESIAN PERSUASION
def persuasi_optimal(prior, U_pengirim, U_penerima, tol=1e-9):
    """Skema sinyal optimal untuk pengirim. prior[s]; U_*[s,a]. Sinyal = aksi yang direkomendasikan (prinsip pewahyuan).
    Variabel x[s,a]=P(s, rekomendasi a). Kendala: sum_a x[s,a]=prior[s]; kepatuhan: penerima tidak ingin menyimpang."""
    p = np.asarray(prior, float)
    Us = np.asarray(U_pengirim, float)
    Ur = np.asarray(U_penerima, float)
    S, A = Us.shape
    if Ur.shape != (S, A) or p.shape != (S,):
        raise ValueError("bentuk prior/U tidak konsisten")
    if (p < 0).any() or not np.isclose(p.sum(), 1.0):
        raise ValueError("prior harus distribusi")
    c = -Us.reshape(-1)
    Aeq = np.zeros((S, S * A))
    beq = p.copy()
    for s in range(S):
        Aeq[s, s * A : (s + 1) * A] = 1
    Aub, bub = [], []
    for a in range(A):
        for b in range(A):
            if a == b:
                continue
            row = np.zeros(S * A)
            for s in range(S):
                row[s * A + a] = Ur[s, b] - Ur[s, a]
            Aub.append(row)
            bub.append(0.0)
    r = linprog(
        c,
        A_ub=np.array(Aub) if Aub else None,
        b_ub=np.array(bub) if Aub else None,
        A_eq=Aeq,
        b_eq=beq,
        bounds=(0, None),
        method="highs",
    )
    if r.status != 0:
        raise RuntimeError("LP gagal: " + r.message)
    x = r.x.reshape(S, A)
    x[x < tol] = 0
    #  P(rekomendasi a | s)
    skema = np.divide(x, p[:, None], out=np.zeros_like(x), where=p[:, None] > 0)
    pa = x.sum(0)
    #  posterior P(s | rekomendasi a)
    post = np.divide(x, pa[None, :], out=np.zeros_like(x), where=pa[None, :] > 0)
    eu = p @ Ur
    opt = np.flatnonzero(eu >= eu.max() - 1e-9)
    dasar = max(float(p @ Us[:, a]) for a in opt)  # tanpa informasi, tie-break demi pengirim
    return {
        "nilai_pengirim": float(-r.fun),
        "nilai_dasar": dasar,
        "keuntungan": float(-r.fun) - dasar,
        "skema": skema,
        "posterior": post,
        "peluang_rekomendasi": pa,
        "nilai_penerima": float((x * Ur).sum()),
        "nilai_penerima_dasar": float(eu.max()),
    }


#  7. MAUT
def bobot_roc(n):
    """Rank Order Centroid: w_i = (1/n) sum_{k=i..n} 1/k."""
    if n < 1:
        raise ValueError("n >= 1")
    return np.array([sum(1.0 / k for k in range(i, n + 1)) / n for i in range(1, n + 1)])


def bobot_rs(n):
    """Rank Sum: w_i = 2(n+1-i)/(n(n+1))."""
    return np.array([2.0 * (n + 1 - i) / (n * (n + 1)) for i in range(1, n + 1)])


def normalisasi(X, arah=None, risiko=None):
    """Nilai [0,1] per kriteria: min-max (arah +1 manfaat, -1 biaya), kurva eksponensial u=(1-exp(-r v))/(1-exp(-r)) bila risiko[j]!=0 (r>0 menghindari risiko)."""
    X = np.asarray(X, float)
    m = X.shape[1]
    arah = np.ones(m) if arah is None else np.asarray(arah, float)
    risiko = np.zeros(m) if risiko is None else np.asarray(risiko, float)
    lo, hi = X.min(0), X.max(0)
    rng = np.where(hi - lo > 0, hi - lo, 1.0)
    V = (X - lo) / rng
    V = np.where(arah[None, :] < 0, 1 - V, V)
    V[:, (hi - lo) == 0] = 0.5
    for j in range(m):
        r = risiko[j]
        if r:
            V[:, j] = (1 - np.exp(-r * V[:, j])) / (1 - np.exp(-r))
    return V


def maut_skor(X, w, arah=None, risiko=None):
    w = np.asarray(w, float)
    if (w < 0).any() or not np.isclose(w.sum(), 1.0):
        raise ValueError("bobot harus >= 0 dan berjumlah 1")
    return normalisasi(X, arah, risiko) @ w


def terdominasi(X, arah=None):
    """Indeks alternatif yang didominasi alternatif lain (>= di semua kriteria dan > di minimal satu)."""
    V = normalisasi(X, arah)
    out = []
    for i in range(len(V)):
        if any((V[j] >= V[i]).all() and (V[j] > V[i]).any() for j in range(len(V)) if j != i):
            out.append(i)
    return out


def maut_smaa(X, arah=None, risiko=None, urutan=None, n=20000, seed=0):
    """SMAA-2: bobot acak seragam di simpleks (atau dibatasi urutan kepentingan 'urutan' = indeks kriteria dari terpenting).
    Mengembalikan matriks akseptabilitas peringkat b[i,r] dan bobot pusat peringkat 1, tanpa perlu bobot pasti."""
    V = normalisasi(X, arah, risiko)
    a, m = V.shape
    rng = np.random.default_rng(seed)
    W = rng.dirichlet(np.ones(m), n)
    if urutan is not None:
        W = np.sort(W, 1)[:, ::-1]
        Wt = np.empty_like(W)
        Wt[:, list(urutan)] = W
        W = Wt
    S = W @ V.T
    rank = (-S).argsort(1).argsort(1)
    B = np.stack([(rank == r).mean(0) for r in range(a)], 1)
    pusat = np.array(
        [
            W[rank[:, i] == 0].mean(0) if (rank[:, i] == 0).any() else np.full(m, np.nan)
            for i in range(a)
        ]
    )
    return {
        "akseptabilitas": B,
        "peluang_terbaik": B[:, 0],
        "bobot_pusat": pusat,
        "peringkat_rata2": (rank + 1).mean(0),
    }


#  8. KL CONTROL / LMDP
def _cek_P(P):
    P = np.asarray(P, float)
    if P.ndim != 2 or P.shape[0] != P.shape[1] or (P < 0).any() or not np.allclose(P.sum(1), 1.0):
        raise ValueError("P harus matriks stokastik persegi")
    return P


def lmdp_horizon(P, q, T, lam=1.0, q_akhir=None):
    """Kontrol KL horizon-hingga: minimalkan E[sum q(s_t) + lam*KL(pi||P)] + q_akhir(s_T). Desirability z_t = exp(-q/lam) * (P z_{t+1}).
    Mengembalikan biaya-ke-depan V_t (t=0..T), kebijakan optimal pi_t[s,s'] untuk t=0..T-1."""
    P = _cek_P(P)
    q = np.asarray(q, float)
    n = len(q)
    qT = q if q_akhir is None else np.asarray(q_akhir, float)
    if lam <= 0 or T < 1:
        raise ValueError("lam > 0 dan T >= 1")
    V = [None] * (T + 1)
    pol = [None] * T  # kerja di ruang log (stabil numerik)
    Vt = qT.copy()
    V[T] = Vt
    for t in range(T - 1, -1, -1):
        m = -Vt / lam
        mx = m.max()
        zt1 = np.exp(m - mx)
        Pz = P @ zt1
        pol[t] = P * zt1[None, :] / Pz[:, None]
        Vt = q - lam * (np.log(Pz) + mx)
        V[t] = Vt
    return {"V": V, "kebijakan": pol}


def evaluasi_kebijakan(P, q, pol, T, lam=1.0, q_akhir=None):
    """Biaya-ke-depan eksak (termasuk penalti KL) untuk kebijakan pol[t][s,s'] apa pun."""
    P = _cek_P(P)
    q = np.asarray(q, float)
    J = q.copy() if q_akhir is None else np.asarray(q_akhir, float).copy()
    for t in range(T - 1, -1, -1):
        pi = pol[t]
        kl = np.where(pi > 0, pi * np.log(np.where(pi > 0, pi, 1) / np.where(P > 0, P, 1)), 0).sum(
            1
        )
        J = q + lam * kl + pi @ J
    return J


def lmdp_rata2(P, q, lam=1.0):
    """Biaya rata-rata optimal tak hingga: c = -lam*log(rho), rho = nilai eigen Perron dari diag(exp(-q/lam)) P; kebijakan pi ~ P*z."""
    P = _cek_P(P)
    q = np.asarray(q, float)
    G = np.exp(-q / lam)[:, None] * P
    w, vec = np.linalg.eig(G)
    k = np.argmax(w.real)
    rho = w[k].real
    z = np.abs(vec[:, k].real)
    pi = P * z[None, :]
    pi /= pi.sum(1, keepdims=True)
    return {"biaya_rata2": float(-lam * np.log(rho)), "z": z, "kebijakan": pi}


def laju_rata2(P, q, pi, lam=1.0):
    """Biaya rata-rata eksak sebuah kebijakan pi: sum_s mu(s)(q(s)+lam*KL(pi_s||P_s)), mu = distribusi stasioner."""
    w, v = np.linalg.eig(pi.T)
    mu = np.abs(v[:, np.argmax(w.real)].real)
    mu /= mu.sum()
    kl = np.where(pi > 0, pi * np.log(np.where(pi > 0, pi, 1) / np.where(P > 0, P, 1)), 0).sum(1)
    return float(mu @ (np.asarray(q, float) + lam * kl))


def kl_control(p0, cost, lam=1.0):
    """Kompatibel versi lama: satu langkah, pi ~ p0*exp(-cost/lam)."""
    p0 = np.asarray(p0, float)
    cost = np.asarray(cost, float)
    m = cost.min()
    z = p0 * np.exp(-(cost - m) / lam)
    Z = z.sum()
    pi = z / Z
    return {
        "pi": pi.tolist(),
        "nilai": float(m - lam * np.log(Z)),
        "kl": float(sum(a * np.log(a / b) for a, b in zip(pi, p0) if a > 0)),
    }

