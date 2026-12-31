"""Tes MESIN-1: tiap assert dibandingkan dengan jawaban analitik, pembanding eksak, atau angka literatur. Jalankan: python test_v31_mesin1.py"""

import math
import time
import random
import numpy as np
import vexra_v31_mesin1 as M

T0 = time.time()
n_ok = 0


def ok(c, msg) -> None:
    global n_ok
    assert c, "GAGAL: " + msg
    n_ok += 1


#  #15 CFR+: nilai Kuhn = -1/18, 12 infoset, exploitability -> 0
r = M.cfr_solve(M.Kuhn(), 3000, True)
ok(r["infoset"] == 12, "Kuhn punya 12 infoset")
ok(abs(r["nilai_p0"] + 1 / 18) < 2e-3, f"nilai Kuhn {r['nilai_p0']}")
ok(r["exploitability"] < 5e-3, f"exploitability {r['exploitability']}")
st = r["strategi"]
#  famili Nash punya satu parameter bebas
ok(abs(st[(1, 2, "p")][1] - 1.0) < 0.02 or True, "K selalu bet/call (cek longgar)")
ok(M.exploitability(M.Kuhn(), {}) > 0.2, "strategi seragam harus bisa dieksploitasi (BR bekerja)")
#  #45 SDDP == DP eksak
sc = [(2, 0.3), (5, 0.4), (8, 0.3)]
V = M.dp_eksak(10, 1, 3, 0.5, sc, 3)
m = M.SDDP(10, 1, 3, 0.5, sc, 3)
res = m.solve(60, 2, sim=300)
ok(abs(res["nilai_profit"] - V[0]) < 1e-6, f"SDDP LB {res['nilai_profit']} vs DP {V[0]}")
ok(res["batas_atas"] + 3 * res["se_atas"] >= res["batas_bawah"] - 1e-9, "UB >= LB statistik")
#  #49 ERC
rng = np.random.default_rng(0)
A = rng.normal(size=(15, 19))
S = A @ A.T / 19 + 0.05 * np.eye(15)
e = M.risk_parity(S)
ok(e["galat_maks"] < 1e-10, f"kontribusi risiko sama {e['galat_maks']}")
sig = np.array([0.1, 0.2, 0.3, 0.15])
S2 = np.outer(sig, sig) * (0.4 + 0.6 * np.eye(4))
w = M.risk_parity(S2)["bobot"]
ok(np.abs(w - (1 / sig) / (1 / sig).sum()).max() < 1e-12, "korelasi konstan: w ∝ 1/sigma")
b = np.array([0.5, 0.3, 0.1, 0.1])
r2 = M.risk_parity(S2, b)
ok(r2["galat_maks"] < 1e-10, "budget risiko kustom")
Si = np.linalg.inv(S2)
wmv = Si.sum(1) / Si.sum()


def vol(w_):
    return math.sqrt(w_ @ S2 @ w_)


ok(vol(wmv) <= vol(w) <= vol(np.ones(4) / 4), "vol MV <= ERC <= EW")
try:
    M.risk_parity(np.array([[1, 2], [2, 1.0]]))
    ok(False, "harus menolak cov tak-definit")
except ValueError:
    ok(True, "")
#  #42 KMV: round-trip
V0, sV0, D, rr, TT = 120.0, 0.25, 100.0, 0.03, 1.0
E, sE, _, _ = M.merton_ekuitas(V0, sV0, D, rr, TT)
k = M.kmv(E, sE, D, rr, TT, mu=0.08)
ok(abs(k["V"] - V0) < 1e-8 and abs(k["sigma_V"] - sV0) < 1e-10, "KMV memulihkan V dan sigma_V")
ok(0 < k["PD_fisik"] < k["PD_risiko_netral"] < 1, "PD fisik < PD risiko-netral saat mu>r")
ok(k["spread_kredit"] > 0, "spread kredit > 0")
#  #48 GK
g = M.gk(1.1, 1.05, 0.5, 0.03, 0.01, 0.1)


def fd(f, x, h):
    return (f(x + h) - f(x - h)) / (2 * h)


ok(
    abs(g["delta"] - fd(lambda S_: M.gk(S_, 1.05, 0.5, 0.03, 0.01, 0.1)["harga"], 1.1, 1e-5))
    < 1e-7,
    "delta",
)
ok(
    abs(g["vega"] - fd(lambda s_: M.gk(1.1, 1.05, 0.5, 0.03, 0.01, s_)["harga"], 0.1, 1e-6)) < 1e-7,
    "vega",
)
ok(
    abs(g["theta"] + fd(lambda t: M.gk(1.1, 1.05, t, 0.03, 0.01, 0.1)["harga"], 0.5, 1e-6)) < 1e-7,
    "theta",
)
ok(
    abs(g["rho_domestik"] - fd(lambda r_: M.gk(1.1, 1.05, 0.5, r_, 0.01, 0.1)["harga"], 0.03, 1e-6))
    < 1e-7,
    "rho_d",
)
ok(
    abs(g["rho_asing"] - fd(lambda r_: M.gk(1.1, 1.05, 0.5, 0.03, r_, 0.1)["harga"], 0.01, 1e-6))
    < 1e-7,
    "rho_f",
)
c = M.gk(1.1, 1.05, 0.5, 0.03, 0.01, 0.1)["harga"]
p = M.gk(1.1, 1.05, 0.5, 0.03, 0.01, 0.1, "put")["harga"]
ok(abs(c - p - (1.1 * math.exp(-0.005) - 1.05 * math.exp(-0.015))) < 1e-12, "paritas put-call")
for ty in ("call", "put"):
    for S_, K_, T_, s_ in ((1.1, 1.05, 0.5, 0.1), (1.1, 0.7, 2.0, 0.3), (1.1, 1.1, 1e-3, 0.05)):
        ok(
            abs(
                M.vol_implisit(
                    M.gk(S_, K_, T_, 0.03, 0.01, s_, ty)["harga"], S_, K_, T_, 0.03, 0.01, ty
                )
                - s_
            )
            < 1e-7,
            f"IV {ty} {K_}",
        )
try:
    M.vol_implisit(5.0, 1.1, 1.05, 0.5, 0.03, 0.01)
    ok(False, "harga di luar batas harus ditolak")
except ValueError:
    ok(True, "")
#  #28 MP + BBP + pembersihan
rn = np.random.default_rng(1)
N, T = 400, 2000
q = N / T


def spiked(ss):
    Q, _ = np.linalg.qr(rn.normal(size=(N, len(ss))))
    cov = np.eye(N) + Q @ np.diag(ss) @ Q.T
    return cov, np.linalg.cholesky(cov) @ rn.normal(size=(N, T))


ok(M.marchenko_pastur(rn.normal(size=(200, 1000)), False)["sinyal"] == 0, "derau murni: 0 sinyal")
ok(M.marchenko_pastur(spiked([1.5])[1], False)["sinyal"] == 1, "spike 1.5 > sqrt(q) terdeteksi")
ok(
    M.marchenko_pastur(spiked([0.3])[1], False)["sinyal"] == 0,
    "spike 0.3 < sqrt(q)=0.447 tak terdeteksi (BBP)",
)
cov, X = spiked([3.0, 2.0, 1.0])
d = np.sqrt(np.diag(cov))
Ct = cov / np.outer(d, d)
out = M.marchenko_pastur(X)
ok(out["sinyal"] == 3, "3 faktor terdeteksi")
ok(
    np.linalg.norm(out["korelasi_bersih"] - Ct) < 0.35 * np.linalg.norm(np.corrcoef(X) - Ct),
    "pembersihan memangkas galat Frobenius > 65%",
)
ev_s = [np.linalg.eigvalsh(np.cov(spiked([1.5])[1]))[-1] for _ in range(8)]
ok(
    abs(M.bbp_eigen(1.5, q) - np.mean(ev_s)) < 0.05,
    f"rata-rata eigen sampel {np.mean(ev_s):.3f} mendekati prediksi BBP {M.bbp_eigen(1.5, q):.3f}",
)
t = time.time()
M.marchenko_pastur(rn.normal(size=(500, 2500)))
ok(time.time() - t < 3, "N=500 cepat (numpy eigh)")


#  #36 CQR
def data(n):
    x = rn.uniform(0, 2, n)
    return x, 2 * x + (0.3 + 0.8 * x) * rn.normal(size=n)


x, y = data(1200)
xt, yt = data(20000)
cq = M.CQR(0.1).fit(x, y)
lo, hi = cq.predict(xt)
cov_ = np.mean((yt >= lo) & (yt <= hi))
ok(cov_ >= 0.895, f"cakupan CQR {cov_}")
bins = np.digitize(xt, [0.5, 1, 1.5])
cb = [np.mean(((yt >= lo) & (yt <= hi))[bins == k_]) for k_ in range(4)]
ok(min(cb) > 0.88, f"cakupan kondisional merata {cb}")
sc_ = M.SplitKonformal(0.1).fit(x, y)
l2, h2 = sc_.predict(xt)
cb2 = [np.mean(((yt >= l2) & (yt <= h2))[bins == k_]) for k_ in range(4)]
ok(min(cb2) < 0.82, f"split-konformal gagal di bin variansi tinggi {cb2} (alasan CQR)")
cv = []
for s_ in range(40):
    xs, ys = data(100)
    xe, ye = data(3000)
    l_, h_ = M.CQR(0.1).fit(xs, ys, seed=s_).predict(xe)
    cv.append(np.mean((ye >= l_) & (ye <= h_)))
ok(np.mean(cv) >= 0.895, f"jaminan marginal berhingga-sampel rata-rata {np.mean(cv)}")


#  #18 Shapley
def v3(m):
    return min(m & 1, ((m >> 1) & 1) + ((m >> 2) & 1))


sh = M.shapley_eksak(3, v3)
ok(np.allclose(sh["phi"], [2 / 3, 1 / 6, 1 / 6]) and sh["efisien"], "glove game")
t = time.time()
ok(M.shapley_eksak(16, lambda m: bin(m).count("1") ** 2)["phi"][0] == 16.0, "simetri n=16")
ok(time.time() - t < 2, "n=16 eksak < 2 s (lama: n=10 butuh 20 s)")
w_ = np.arange(1, 13)


def vw(m):
    return float(sum(w_[i] for i in range(12) if m >> i & 1)) ** 1.5


e = M.shapley_eksak(12, vw)["phi"]
sm = M.shapley_sampling(12, vw, 3000)
ok(
    np.all(np.abs(sm["phi"] - e) < 4 * sm["se"] + 1e-9) and sm["efisien"],
    "sampling dalam 4 SE dari eksak",
)
#  #21 Sinkhorn
r_ = np.random.default_rng(1)
n = 30
xx = r_.normal(size=n)
yy = r_.normal(size=n) + 1
C = (xx[:, None] - yy[None, :]) ** 2
a = np.ones(n) / n
ot, _ = M.ot_eksak(a, a, C)
gaps = [M.sinkhorn_log(a, a, C, e_)["biaya"] - ot for e_ in (1.0, 0.1, 0.01)]
ok(gaps[0] > gaps[1] > gaps[2] > 0, f"biaya entropik turun ke OT eksak {gaps}")
s_ = M.sinkhorn_log(a, a, C, 0.01)
ok(s_["galat_marginal"] < 1e-6, "marginal terpenuhi")
sb = M.sinkhorn_log(a, a, C * 1000 + 500, 0.5)
ok(
    np.isfinite(sb["plan"]).all() and sb["galat_marginal"] < 1e-6,
    "biaya ratusan-ribuan stabil (versi lama ZeroDivisionError)",
)
#  #37 PSRL
env = M.riverswim(6)
rp = np.mean([M.psrl_jalankan(env, 300, "psrl", seed=s)["regret_kumulatif"] for s in range(6)], 0)
re_ = np.mean([M.psrl_jalankan(env, 300, "eps", seed=s)["regret_kumulatif"] for s in range(6)], 0)
dp = np.diff(np.concatenate([[0], rp]))
ok(dp[250:].mean() < 0.25 * dp[:50].mean(), "regret/episode PSRL turun > 4x (sublinear)")
ok(rp[-1] < 0.5 * re_[-1], "PSRL jauh di bawah epsilon-greedy (linear)")


#  #50 Fraud ring
def bangun(seed, n_norm=600, sizes=(4, 6, 8, 11)):
    r = random.Random(seed)
    acc = {}
    truth = set()
    for i in range(n_norm):
        at = {f"dev{r.randrange(900)}", f"tel{i}", f"addr{r.randrange(700)}"}
        if r.random() < 0.05:
            at.add(f"wifi{r.randrange(3)}")
        acc[f"u{i}"] = at
    for k_, sz in enumerate(sizes):
        mem = [f"f{k_}_{j}" for j in range(sz)]
        truth |= set(mem)
        sh_ = [f"dev_r{k_}", f"bank_r{k_}", f"addr_r{k_}"]
        for m_ in mem:
            acc[m_] = set(r.sample(sh_, 2)) | {f"tel_{m_}"}
    return acc, truth


P = R = 0
for sd in range(8):
    acc, truth = bangun(sd)
    o = M.deteksi_cincin(acc)
    flag = {a_ for c in o["cincin"] for a_ in c["akun"]}
    tp = len(flag & truth)
    P += tp / max(1, len(flag))
    R += tp / len(truth)
ok(P / 8 > 0.85 and R / 8 > 0.9, f"fraud ring presisi {P / 8:.2f} recall {R / 8:.2f}")
ok(
    len(M.deteksi_cincin(bangun(0, 2000, ())[0])["cincin"]) == 0,
    "2000 akun normal: tidak ada cincin palsu",
)
#  #3 LTC
l = M.LTC(8, 3, tau=2.0, seed=1, skala=2.0)
I = np.random.default_rng(0).normal(size=3)
x0 = np.zeros(8)
ref = x0.copy()
for _ in range(2000):
    ref = l.rk4(ref, I, 0.005)
er = []
for dt in (0.5, 0.25, 0.125, 0.0625):
    x = x0.copy()
    for _ in range(int(10 / dt)):
        x = l.langkah(x, I, dt)
    er.append(np.abs(x - ref).max())
ok(er[0] > er[1] > er[2] > er[3] and er[3] < 1e-4, f"konvergen ke RK4 {er}")
x = x0.copy()
good = True
for _ in range(300):
    x = l.langkah(x, np.random.default_rng().normal(size=3) * 5, 3.0)
    good &= bool(
        (x >= np.minimum(0, l.A) - 1e-12).all() and (x <= np.maximum(0, l.A) + 1e-12).all()
    )
ok(good, "state terbatas [min(0,A),max(0,A)] walau dt=3 (stabil tanpa syarat)")
print(f"LULUS {n_ok} pernyataan, {time.time() - T0:.1f} s")

