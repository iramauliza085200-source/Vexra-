import numpy as np
import itertools
import vexra_v31_putusan as K

#  6. Persuasi: jaksa-hakim (Kamenica-Gentzkow 2011): prior bersalah .3, hakim menghukum bila posterior >= .5 -> hukuman optimal 60%
r = K.persuasi_optimal([0.7, 0.3], [[0, 1], [0, 1]], [[1, 0], [0, 1]])
print("jaksa", round(r["nilai_pengirim"], 4), r["skema"].round(3).tolist())
assert (
    abs(r["nilai_pengirim"] - 0.6) < 1e-7
    and abs(r["skema"][1, 1] - 1) < 1e-7
    and abs(r["skema"][0, 1] - 3 / 7) < 1e-6
    and abs(r["posterior"][1, 1] - 0.5) < 1e-6
)
assert r["nilai_dasar"] == 0 and r["nilai_penerima"] >= r["nilai_penerima_dasar"] - 1e-9


#  kebenaran-dasar independen: concavification 2 keadaan lewat grid + respon terbaik
def v_pengirim(pp, Us, Ur):
    b = np.array([1 - pp, pp])
    eu = b @ Ur
    opt = np.flatnonzero(eu >= eu.max() - 1e-12)
    return max(float(b @ Us[:, a]) for a in opt)


def konkavifikasi(prior1, Us, Ur, n=2001):
    g = np.linspace(0, 1, n)
    v = np.array([v_pengirim(x, Us, Ur) for x in g])
    best = 0
    for i in range(n):
        for j in range(i, n, 5):
            if g[i] <= prior1 <= g[j]:
                lam = (prior1 - g[i]) / (g[j] - g[i]) if g[j] > g[i] else 0
                best = max(best, (1 - lam) * v[i] + lam * v[j])
    return best


rng = np.random.default_rng(4)
for _ in range(4):
    Us, Ur = rng.uniform(0, 1, (2, 3)), rng.uniform(0, 1, (2, 3))
    pr = rng.uniform(0.1, 0.9)
    lp = K.persuasi_optimal([1 - pr, pr], Us, Ur)["nilai_pengirim"]
    assert abs(lp - konkavifikasi(pr, Us, Ur, 401)) < 5e-3, (lp, konkavifikasi(pr, Us, Ur, 401))
for bad in (
    lambda: K.persuasi_optimal([0.5, 0.6], np.zeros((2, 2)), np.zeros((2, 2))),
    lambda: K.persuasi_optimal([0.5, 0.5], np.zeros((2, 2)), np.zeros((3, 2))),
):
    try:
        bad()
        raise SystemExit("harus gagal")
    except ValueError:
        pass
#  3 keadaan: kepatuhan terpenuhi untuk skema hasil
U3s, U3r = rng.uniform(0, 1, (3, 3)), rng.uniform(0, 1, (3, 3))
pr3 = np.array([0.5, 0.3, 0.2])
r3 = K.persuasi_optimal(pr3, U3s, U3r)
for a in range(3):
    if r3["peluang_rekomendasi"][a] > 1e-9:
        pos = r3["posterior"][:, a]
        assert (pos @ U3r[:, a]) >= (pos @ U3r).max() - 1e-7
assert r3["keuntungan"] >= -1e-9
#  7. MAUT
assert (
    np.allclose(K.bobot_roc(3), [11 / 18, 5 / 18, 2 / 18])
    and np.isclose(K.bobot_roc(5).sum(), 1)
    and np.allclose(K.bobot_rs(3), [3 / 6, 2 / 6, 1 / 6])
)
#  baris 3 didominasi baris 0; baris 1 dan 3 juga
X = np.array([[100, 5, 9], [80, 3, 7], [60, 8, 8], [100, 5, 8]], float)
assert K.terdominasi(X) == [1, 3], K.terdominasi(X)
V = K.normalisasi(np.array([[1, 10], [3, 20]]), arah=[1, -1])
assert np.allclose(V, [[0, 1], [1, 0]])
s = K.maut_skor(X, [0.5, 0.2, 0.3])
assert s.argmax() == 0 and abs(s[0] - 0.88) < 1e-12 and abs(s[1] - 0.25) < 1e-12
sm = K.maut_smaa(np.array([[1, 1], [0, 0.0]]), n=4000)
assert sm["peluang_terbaik"][0] == 1.0  # alternatif dominan: 100% peringkat 1
sm2 = K.maut_smaa(np.array([[1, 0], [0, 1.0]]), n=20000)
assert abs(sm2["peluang_terbaik"][0] - 0.5) < 0.02  # simetris: 50/50
sm3 = K.maut_smaa(np.array([[1, 0], [0, 1.0]]), urutan=[0, 1], n=20000)
assert sm3["peluang_terbaik"][0] == 1.0  # kriteria 0 terpenting => alternatif 0 selalu menang
assert np.allclose(sm2["akseptabilitas"].sum(1), 1) and np.allclose(sm2["akseptabilitas"].sum(0), 1)
ur = K.normalisasi(np.array([[0.0], [0.5], [1.0]]), risiko=[3.0])
assert ur[1, 0] > 0.5 and ur[0, 0] == 0 and abs(ur[2, 0] - 1) < 1e-12  # cekung = menghindari risiko
try:
    K.maut_skor(X, [0.5, 0.5, 0.5])
    raise SystemExit("harus gagal")
except ValueError:
    pass
#  8. KL control
rng = np.random.default_rng(2)
n = 6
P = rng.dirichlet(np.ones(n), n)
q = rng.uniform(0, 3, n)
lam = 0.7
T = 8
S = K.lmdp_horizon(P, q, T, lam)
J = K.evaluasi_kebijakan(P, q, S["kebijakan"], T, lam)
assert np.allclose(J, S["V"][0], atol=1e-9), "teori LMDP: biaya kebijakan optimal harus sama V_0"
worse = 0
for _ in range(200):
    pol = []
    for t in range(T):
        pert = S["kebijakan"][t] * np.exp(rng.normal(0, 0.5, (n, n)))
        pert /= pert.sum(1, keepdims=True)
        pol.append(pert)
    assert (K.evaluasi_kebijakan(P, q, pol, T, lam) >= S["V"][0] - 1e-9).all()
    worse += 1
#  kontrol nol (P apa adanya) tidak lebih baik
assert K.evaluasi_kebijakan(P, q, [P] * T, T, lam).min() >= S["V"][0].min() - 1e-9
#  1 langkah: cocok dengan rumus tertutup
one = K.lmdp_horizon(np.tile([0.2, 0.5, 0.3], (3, 1)), [0, 0, 0], 1, 1.0, q_akhir=[1, 0, 2])
ref = K.kl_control([0.2, 0.5, 0.3], [1, 0, 2], 1.0)
assert np.allclose(one["kebijakan"][0][0], ref["pi"]) and abs(one["V"][0][0] - ref["nilai"]) < 1e-9
#  rata-rata: nilai-eigen sama dengan laju eksak kebijakan
A = K.lmdp_rata2(P, q, lam)
assert abs(A["biaya_rata2"] - K.laju_rata2(P, q, A["kebijakan"], lam)) < 1e-9
for _ in range(50):
    pert = A["kebijakan"] * np.exp(rng.normal(0, 0.4, (n, n)))
    pert /= pert.sum(1, keepdims=True)
    assert K.laju_rata2(P, q, pert, lam) >= A["biaya_rata2"] - 1e-9
try:
    K.lmdp_horizon(np.ones((2, 2)), [0, 0], 3)
    raise SystemExit("harus gagal")
except ValueError:
    pass
print(
    "PASS putusan: persuasi (jaksa analitik, concavification acak, kepatuhan 3 keadaan), MAUT (ROC/RS, dominasi, SMAA, risiko), KL (V0=biaya kebijakan, 200 perturbasi, 1-langkah, eigen)"
)

