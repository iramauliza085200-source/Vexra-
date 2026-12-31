"""VEXRA v31 - Komponen 1: POMDP (penuh, bukan sekadar pembaruan Bayes).
Isi: model terstruktur, filter kepercayaan, solver hingga-horizon eksak (enumerasi vektor-alpha + pemangkasan),
PBVI (Point-Based Value Iteration) untuk horizon tak hingga, QMDP sebagai batas atas, simulasi kebijakan.
Tanpa DB dan tanpa jaringan; hanya numpy. Dipakai registri lewat fungsi pomdp_plan / pomdp_tiger."""

from __future__ import annotations
import numpy as np


class POMDP:
    """T[a][s,s'], O[a][s',o], R[s,a], gamma. Semua dicek valid (baris stokastik) saat dibuat."""

    def __init__(self, T, O, R, gamma=0.95, aksi=None) -> None:
        self.T = [np.asarray(t, float) for t in T]
        self.O = [np.asarray(o, float) for o in O]
        self.R = np.asarray(R, float)
        self.g = float(gamma)
        self.nA = len(self.T)
        self.nS = self.T[0].shape[0]
        self.nO = self.O[0].shape[1]
        self.aksi = aksi or [f"a{i}" for i in range(self.nA)]
        if not 0 <= self.g <= 1:
            raise ValueError("gamma harus di [0,1]")
        if self.R.shape != (self.nS, self.nA):
            raise ValueError("bentuk R harus (S,A)")
        for a in range(self.nA):
            if self.T[a].shape != (self.nS, self.nS) or self.O[a].shape != (self.nS, self.nO):
                raise ValueError("bentuk T/O salah")
            for M, n in ((self.T[a], "T"), (self.O[a], "O")):
                if (M < -1e-12).any() or not np.allclose(M.sum(1), 1.0, atol=1e-8):
                    raise ValueError(f"{n}[{a}] bukan matriks stokastik")

    def update(self, b, a, o):
        """Kepercayaan posterior setelah aksi a dan pengamatan o. Mengembalikan (b', P(o|b,a))."""
        b = np.asarray(b, float)
        pred = b @ self.T[a]
        w = pred * self.O[a][:, o]
        z = w.sum()
        if z <= 0:
            raise ValueError("pengamatan mustahil di bawah kepercayaan ini")
        return w / z, float(z)

    def _backup(self, b, G):
        """Backup titik-kepercayaan: kembalikan (alpha terbaik, aksi) untuk b dari himpunan G."""
        best = None
        for a in range(self.nA):
            alpha = self.R[:, a].copy()
            for o in range(self.nO):
                cand = [self.T[a] @ (self.O[a][:, o] * g) for g in G]
                alpha += self.g * max(cand, key=lambda x: float(x @ b))
            v = float(alpha @ b)
            if best is None or v > best[0] + 1e-12:
                best = (v, alpha, a)
        return best[1], best[2]

    def _grid(self, n=101):
        if self.nS == 2:
            return [np.array([1 - p, p]) for p in np.linspace(0, 1, n)]
        rng = np.random.default_rng(0)
        B = [np.eye(self.nS)[i] for i in range(self.nS)] + [np.ones(self.nS) / self.nS]
        B += [rng.dirichlet(np.ones(self.nS)) for _ in range(n)]
        return B

    def exact(self, horizon, grid=None):
        """Nilai hingga-horizon eksak lewat enumerasi lintas-jumlah vektor-alpha, dipangkas di atas himpunan titik.
        Untuk S=2 grid rapat 101 titik membuat pemangkasan praktis eksak. Dipakai sebagai kebenaran-dasar uji."""
        B = grid or self._grid()
        G = [np.zeros(self.nS)]
        ag = [-1]
        for _ in range(horizon):
            newG = []
            for a in range(self.nA):
                per_o = [[self.T[a] @ (self.O[a][:, o] * g) for g in G] for o in range(self.nO)]
                cross = [self.R[:, a].copy() * 0]
                for lst in per_o:
                    cross = [c + self.g * x for c in cross for x in lst]
                for c in cross:
                    newG.append((self.R[:, a] + c, a))
            keep = {}
            for b in B:
                i = max(range(len(newG)), key=lambda k: float(newG[k][0] @ b))
                keep[i] = newG[i]
            G = [v[0] for v in keep.values()]
            ag = [v[1] for v in keep.values()]
        return G, ag

    def pbvi(self, B=None, iters=800, tol=1e-7):
        """PBVI: himpunan Gamma dari backup di titik B; berhenti saat perubahan nilai di B < tol."""
        B = B or self._grid()
        G = [np.full(self.nS, self.R.min() / (1 - self.g) if self.g < 1 else self.R.min())]
        acts = [0]
        prev = None
        for it in range(iters):
            res = [self._backup(b, G) for b in B]
            G = [r[0] for r in res]
            acts = [r[1] for r in res]
            val = np.array([max(float(g @ b) for g in G) for b in B])
            if prev is not None and np.abs(val - prev).max() < tol:
                break
            prev = val
        return Policy(self, G, acts, it + 1)

    def qmdp(self, iters=2000, tol=1e-10):
        """Batas atas QMDP: asumsikan keadaan tampak penuh setelah satu langkah."""
        Q = np.zeros((self.nS, self.nA))
        for _ in range(iters):
            V = Q.max(1)
            Qn = np.stack([self.R[:, a] + self.g * self.T[a] @ V for a in range(self.nA)], 1)
            if np.abs(Qn - Q).max() < tol:
                Q = Qn
                break
            Q = Qn
        return Q


class Policy:
    def __init__(self, m, G, acts, iters) -> None:
        self.m, self.G, self.acts, self.iters = m, G, acts, iters

    def value(self, b):
        return max(float(g @ np.asarray(b, float)) for g in self.G)

    def act(self, b):
        b = np.asarray(b, float)
        i = max(range(len(self.G)), key=lambda k: float(self.G[k] @ b))
        return self.acts[i]

    def simulate(self, b0, langkah=20, seed=0, s0=None):
        """Jalankan kebijakan di lingkungan simulasi; kembalikan total reward terdiskon dan jejak."""
        m = self.m
        rng = np.random.default_rng(seed)
        b = np.asarray(b0, float)
        s = int(rng.choice(m.nS, p=b)) if s0 is None else s0
        tot = 0.0
        jejak = []
        for t in range(langkah):
            a = self.act(b)
            tot += (m.g**t) * m.R[s, a]
            s2 = int(rng.choice(m.nS, p=m.T[a][s]))
            o = int(rng.choice(m.nO, p=m.O[a][s2]))
            b, _ = m.update(b, a, o)
            jejak.append((m.aksi[a], o, float(b[1]) if m.nS == 2 else None))
            s = s2
        return tot, jejak


def tiger(akurasi=0.85, gamma=0.95):
    """Masalah Harimau klasik (Kaelbling, Littman, Cassandra 1998): s=0 harimau kiri, s=1 harimau kanan."""
    T = [np.eye(2), np.full((2, 2), 0.5), np.full((2, 2), 0.5)]
    O = [
        np.array([[akurasi, 1 - akurasi], [1 - akurasi, akurasi]]),
        np.full((2, 2), 0.5),
        np.full((2, 2), 0.5),
    ]
    R = np.array([[-1, -100, 10], [-1, 10, -100]], float)
    return POMDP(T, O, R, gamma, ["dengar", "buka-kiri", "buka-kanan"])


def pomdp_plan(T, O, R, gamma=0.95, b0=None, aksi=None, iters=800):
    """Antarmuka registri: selesaikan POMDP umum dengan PBVI. Mengembalikan nilai, aksi pertama, batas atas QMDP."""
    m = POMDP(T, O, R, gamma, aksi)
    b0 = np.full(m.nS, 1 / m.nS) if b0 is None else np.asarray(b0, float)
    if not np.isclose(b0.sum(), 1.0):
        raise ValueError("b0 harus berjumlah 1")
    p = m.pbvi(iters=iters)
    q = m.qmdp()
    return {
        "nilai": p.value(b0),
        "aksi": m.aksi[p.act(b0)],
        "batas_atas_qmdp": float((q.max(1) @ b0)),
        "iterasi": p.iters,
        "vektor_alpha": len(p.G),
    }

