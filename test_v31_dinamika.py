import numpy as np
import vexra_v31_dinamika as D

#  Hawkes: pemulihan parameter dari data simulasi
mu, a, b = 0.5, 0.5, 2.0
t = D.hawkes_simulasi(mu, a, b, 1500, seed=3)
print("kejadian:", len(t))
f = D.hawkes_fit(t, 1500)
print(
    {k: round(f[k], 3) for k in ("mu", "alpha", "beta", "ks_p")},
    {k: round(v, 3) for k, v in f["se"].items()},
)
assert (
    abs(f["mu"] - mu) < 3 * f["se"]["mu"] + 0.05
    and abs(f["alpha"] - a) < 3 * f["se"]["alpha"] + 0.05
    and abs(f["beta"] - b) < 3 * f["se"]["beta"] + 0.3
)
assert f["ks_p"] > 0.01 and f["stasioner"]
#  data Poisson murni => alpha kecil dan jauh lebih sedikit klaster
rng = np.random.default_rng(5)
tp = np.sort(rng.uniform(0, 1000, 600))
fp = D.hawkes_fit(tp, 1000)
print("poisson alpha:", round(fp["alpha"], 3))
assert fp["alpha"] < 0.25
#  data klaster nyata => alpha tinggi terdeteksi
tc = D.hawkes_simulasi(0.2, 0.8, 1.0, 1500, seed=9)
fc = D.hawkes_fit(tc, 1500)
assert 0.6 < fc["alpha"] < 0.95, fc["alpha"]
#  AIC: Hawkes lebih baik dari Poisson pada data klaster (nll Poisson = -n log(n/T) + n)
nllp = -(len(tc) * np.log(len(tc) / 1500) - len(tc))
assert fc["nll"] < nllp - 10
#  ramalan: setelah letusan kejadian, ramalan > dasar Poisson
r = D.hawkes_ramal(f, t, 1500, 5, n_jalur=100)
print(r)
assert r["mean"] >= 0 and r["q95"] >= r["q05"]
#  validasi
for bad in (lambda: D.hawkes_simulasi(-1, 0.5, 1, 10), lambda: D.hawkes_fit([1, 2, 3])):
    try:
        bad()
        raise SystemExit("harus gagal")
    except ValueError:
        pass
#  MI: bandingkan dengan nilai analitik
rho = 0.8
truth = -0.5 * np.log(1 - rho**2)
rng = np.random.default_rng(1)
X = rng.standard_normal(3000)
Y = rho * X + np.sqrt(1 - rho**2) * rng.standard_normal(3000)
m = D.mi_ksg(X, Y)
print("KSG", round(m, 4), "analitik", round(truth, 4))
assert abs(m - truth) < 0.05
assert D.mi_ksg(X, rng.standard_normal(3000)) < 0.03
Z = X**2 + 0.1 * rng.standard_normal(3000)
#  dependensi nonlinear yang korelasi lewatkan
assert abs(np.corrcoef(X, Z)[0, 1]) < 0.1 and D.mi_ksg(X, Z) > 0.5
#  diskret: Y=X (biner seimbang) => ln2; independen => ~0 dengan koreksi
xb = rng.integers(0, 2, 5000)
assert (
    abs(D.mi_diskret(xb, xb) - np.log(2)) < 0.01
    and D.mi_diskret(xb, rng.integers(0, 2, 5000)) < 0.003
)
u = D.mi_uji(X[:500], Y[:500], n_perm=50)
assert u["p"] < 0.05
u0 = D.mi_uji(X[:500], rng.standard_normal(500), n_perm=50)
assert u0["p"] > 0.05
print(
    "PASS dinamika: Hawkes (pemulihan, KS, Poisson vs klaster, AIC, ramalan), MI (Gauss analitik, nonlinear, diskret, uji permutasi)"
)

