import math
import random
import numpy as np
from scipy.optimize import minimize
from scipy.stats import chi2, binom
from vexra_v31_blueprint import screening
from vexra_v31_lanjut import graf_risiko, audit_aliran
from vexra_v31_mesin import es_likuiditas, uji_kupiec, zona_basel


#  #13: cocok dengan optimasi numerik yang memakai SEMUA kendala IC dan IR
def numerik(t, p, c, g):
    n = len(t)

    def f(x):
        return -sum(p[i] * (x[n + i] - c * x[i] ** 2 / 2) for i in range(n))

    cons = [{"type": "ineq", "fun": lambda x, i=i: t[i] * x[i] - x[n + i]} for i in range(n)]
    cons += [
        {
            "type": "ineq",
            "fun": lambda x, i=i, j=j: t[i] * x[i] - x[n + i] - (t[i] * x[j] - x[n + j]),
        }
        for i in range(n)
        for j in range(n)
        if i != j
    ]
    best = 0.0
    for _ in range(4):
        r = minimize(
            f,
            g.uniform(0, 3, 2 * n),
            method="SLSQP",
            constraints=cons,
            bounds=[(0, None)] * n + [(None, None)] * n,
            options={"maxiter": 500, "ftol": 1e-12},
        )
        if r.success:
            best = max(best, -r.fun)
    return best


g = np.random.default_rng(1)
digabung = 0
for _ in range(60):
    n = int(g.integers(2, 6))
    t = np.sort(g.uniform(0.5, 4, n)).tolist()
    p = g.dirichlet(np.ones(n) * 0.7).tolist()
    c = float(g.uniform(0.5, 2))
    s = screening(tipe=t, peluang=p, biaya=c)
    digabung += s["digabung"]
    assert abs(s["laba"] - numerik(t, p, c, g)) < 1e-4, (t, p, c)
    for i, ti in enumerate(t):
        sendiri = ti * s["menu"][i][0] - s["menu"][i][1]
        assert sendiri >= -1e-9 and all(sendiri >= ti * q - h - 1e-9 for q, h in s["menu"])
assert digabung > 0
assert screening(1, 2, 0.3)["menu"][1][0] == 2
for salah in (lambda: screening(2, 1, 0.5), lambda: screening(tipe=[1, 2], peluang=[0.5, 0.6])):
    try:
        salah()
        raise AssertionError("harus ditolak")
    except ValueError:
        pass

#  #43
assert es_likuiditas(3.0) == 3.0
assert abs(es_likuiditas(10, {20: 5, 40: 4}) - math.sqrt(100 + 25 * 1 + 16 * 2)) < 1e-12
#  skala akar-waktu: 120/10
assert abs(es_likuiditas(1, {20: 1, 40: 1, 60: 1, 120: 1}) - math.sqrt(12)) < 1e-12
for x in (0, 1, 3, 10, 250):
    r = uji_kupiec(x, 250, 0.01)
    ref = -2 * (binom.logpmf(x, 250, 0.01) - binom.logpmf(x, 250, x / 250))
    assert abs(r["lr"] - ref) < 1e-9 and abs(r["nilai_p"] - chi2.sf(ref, 1)) < 1e-9
assert abs(uji_kupiec(10, 250)["lr"] - 12.9555) < 1e-3
assert [zona_basel(x)["zona"] for x in (4, 5, 9, 10)] == ["hijau", "kuning", "kuning", "merah"]
assert zona_basel(7)["pengali"] == 1.83

#  #50: PageRank dibanding solusi linear eksak; putaran dibanding pencarian brute force
r = random.Random(2)
for _ in range(30):
    n = 8
    E = [(i, j) for i in range(n) for j in range(i + 1, n) if r.random() < 0.3]
    benih = {0: 1.0, 3: 2.0}
    s = graf_risiko(E, benih)
    N = sorted(s)
    ix = {k: i for i, k in enumerate(N)}
    d = np.array([benih.get(k, 0) for k in N], float)
    d /= d.sum()
    T = np.zeros((len(N), len(N)))
    for a, b in E:
        T[ix[a], ix[b]] = 1
        T[ix[b], ix[a]] = 1
    for j in range(len(N)):
        T[:, j] = T[:, j] / T[:, j].sum() if T[:, j].sum() else d
    x = np.linalg.solve(np.eye(len(N)) - 0.85 * T, 0.15 * d)
    x /= x.max()
    assert max(abs(x[ix[k]] - s[k]) for k in N) < 1e-8


def brute(tx, L, W, q):
    hasil = set()

    def jalan(j) -> None:
        a, z = tx[j[0]], tx[j[-1]]
        if z["ke"] == a["dari"]:
            v = [tx[i]["jumlah"] for i in j]
            if min(v) >= q * max(v):
                hasil.add(tuple(j))
            return
        for i, u in enumerate(tx):
            if (
                len(j) < L
                and u["dari"] == z["ke"]
                and (z["hari"], a["hari"]) <= (u["hari"], u["hari"])
                and u["hari"] <= a["hari"] + W
                and (u["hari"], i) > (a["hari"], j[0])
                and u["ke"] not in {tx[k]["ke"] for k in j}
            ):
                jalan(j + [i])

    for i, t in enumerate(tx):
        if t["dari"] != t["ke"]:
            jalan([i])
    return hasil


ada = 0
for _ in range(200):
    tx = [
        {
            "dari": r.randrange(5),
            "ke": r.randrange(5),
            "jumlah": r.choice((90, 100, 300)),
            "hari": r.randrange(20),
        }
        for _ in range(14)
    ]
    a = {tuple(c["transaksi"]) for c in audit_aliran(tx, 4, 10)["putaran"]}
    assert a == brute(tx, 4, 10, 0.8)
    ada += bool(a)
assert ada > 20
u = audit_aliran(
    [{"dari": "X", "ke": "kita", "jumlah": 5, "hari": 1, "pembeli": "Y", "invois": ""}]
)
assert u["pihak_ketiga"] == [0] and u["tanpa_invois"] == [0] and not u["putaran"]
print("LULUS gelombang 1: screening 60 kasus, Kupiec/Basel, PageRank 30 graf, putaran 200 kasus")

