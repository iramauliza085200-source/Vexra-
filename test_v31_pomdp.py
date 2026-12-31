"""Uji POMDP: kebenaran-dasar analitik + konsistensi PBVI vs eksak + batas atas QMDP. Jalankan: python test_v31_pomdp.py"""

import numpy as np
import vexra_v31_pomdp as P

m = P.tiger(gamma=1.0)
#  1) horizon 1 analitik: nilai(b)=max(-1, 10*(1-p)-100*p, -100*(1-p)+10*p)
G, _ = m.exact(1)
for p in (0.0, 0.3, 0.5, 0.9, 1.0):
    b = np.array([1 - p, p])
    ana = max(-1, 10 * (1 - p) - 100 * p, -100 * (1 - p) + 10 * p)
    v = max(float(g @ b) for g in G)
    assert abs(v - ana) < 1e-9, (p, v, ana)


#  2) horizon 2 di b=.5: dengar lalu bertindak: -1 + .5*(...) dihitung tangan = 5.? -> bandingkan dgn enumerasi penuh tanpa pemangkasan
def brute(h, b):
    if h == 0:
        return 0.0
    best = -1e9
    for a in range(3):
        v = float(m.R[:, a] @ b)
        for o in range(2):
            b2, z = m.update(b, a, o) if (b @ m.T[a] * m.O[a][:, o]).sum() > 0 else (b, 0)
            v += z * brute(h - 1, b2) if z > 0 else 0
        best = max(best, v)
    return best


for h in (2, 3, 4):
    G, _ = m.exact(h)
    for p in (0.1, 0.5, 0.85):
        b = np.array([1 - p, p])
        assert abs(max(float(g @ b) for g in G) - brute(h, b)) < 1e-8, (h, p)
#  3) PBVI tak hingga: dengar di b=.5, buka pintu di kepercayaan ekstrem, nilai di antara batas bawah dan QMDP
t = P.tiger()
pol = t.pbvi()
q = t.qmdp()
assert t.aksi[pol.act([0.5, 0.5])] == "dengar"
assert (
    t.aksi[pol.act([0.02, 0.98])] == "buka-kiri" and t.aksi[pol.act([0.98, 0.02])] == "buka-kanan"
)
v = pol.value([0.5, 0.5])
assert 1.0 < v < float(q.max(1) @ np.array([0.5, 0.5])) + 1e-9, v
#  4) simulasi: kebijakan PBVI jauh di atas "selalu buka kiri"
rata = np.mean([pol.simulate([0.5, 0.5], 30, seed=i)[0] for i in range(200)])
acak = np.mean(
    [
        sum((t.g**k) * t.R[np.random.default_rng(i).integers(2), 1] for k in range(1))
        for i in range(200)
    ]
)
assert rata > 0 and rata > acak, (rata, acak)
#  5) validasi masukan
for bad in (
    lambda: P.POMDP([np.eye(2)], [np.full((2, 2), 0.6)], np.zeros((2, 1))),
    lambda: P.pomdp_plan([np.eye(2)], [np.full((2, 2), 0.5)], np.zeros((2, 1)), gamma=1.5),
):
    try:
        bad()
        raise SystemExit("seharusnya ValueError")
    except ValueError:
        pass
print(
    "PASS pomdp: analitik h=1, eksak vs brute h=2..4, PBVI kebijakan, simulasi, validasi | nilai Tiger b=.5 =",
    round(v, 3),
    "QMDP =",
    round(float(q.max(1) @ np.array([0.5, 0.5])), 3),
)

