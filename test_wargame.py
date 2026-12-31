"""Uji Wargame (#47): kebenaran estimator terhadap nilai yang DIKETAHUI, perilaku kas pada kasus yang bisa dihitung tangan, bilangan acak sama, penolakan data kurang.
Tanpa database dan tanpa jaringan."""

import numpy as np
from scipy import stats as st
import vexra_v31_wargame as W

#  GPD PWM (Hosking-Wallis): pulih parameter dari sampel GPD sungguhan
for xi0, b0 in ((0.3, 1.0), (-0.2, 2.0), (0.0, 1.5)):
    x = st.genpareto.rvs(c=xi0, scale=b0, size=40000, random_state=11)
    xi, b = W.gpd_pwm(x)
    assert abs(xi - xi0) < 0.04 and abs(b / b0 - 1) < 0.06, (xi0, xi, b)
for jelek in ([1, 2, 3], [-1] + [1] * 20):
    try:
        W.gpd_pwm(jelek)
        raise SystemExit("harus ditolak")
    except W.DataKurang:
        pass

#  marjinal: kuantil ekstrem Student-t(3) tidak diremehkan; badan = empiris; data kurang ditolak
t3 = st.t.rvs(3, size=20000, random_state=3)
M = W.Marjinal(t3)
for p in (0.999, 0.9995):
    benar = st.t.ppf(p, 3)
    assert abs(M.ppf(p) / benar - 1) < 0.15, (p, M.ppf(p), benar)
    assert abs(M.ppf(1 - p) / -benar - 1) < 0.15
assert abs(M.ppf(0.5) - np.median(t3)) < 1e-12 and np.all(
    np.diff(M.ppf(np.linspace(0.001, 0.999, 500))) >= 0
)
assert 0.1 < M.atas["xi"] < 0.55, M.atas  # t(3): xi sebenarnya 1/3
try:
    W.Marjinal(t3[:200])
    raise SystemExit("harus ditolak")
except W.DataKurang:
    pass

#  kopula-t: rho dan nu pulih dari data bersama ketergantungan ekor
rho0 = np.array([[1, 0.6, 0.2], [0.6, 1, 0.0], [0.2, 0.0, 1]])
rng = np.random.default_rng(7)
U = W.sim_kopula(rho0, 4, 4000, rng)
tau = st.kendalltau(U[:, 0], U[:, 1])[0]
assert abs(np.sin(np.pi / 2 * tau) - 0.6) < 0.04, tau
X = st.norm.ppf(U)
K = W.kopula_t(X)
assert np.abs(K["rho"] - rho0).max() < 0.06 and K["nu"] in (3, 4, 5, 6), (K["rho"], K["nu"])
assert np.linalg.eigvalsh(K["rho"]).min() > 0
assert W.kopula_t(rng.normal(size=(300, 1)))["nu"] is None
try:
    W.kopula_t(X[:100])
    raise SystemExit("harus ditolak")
except W.DataKurang:
    pass

#  data nyata -> rasio, kenaikan, bootstrap
import datetime

hari = [(datetime.date(2025, 1, 1) + datetime.timedelta(days=i)).isoformat() for i in range(400)]
r = W.rasio_7hari({d: 10.0 for d in hari}, 10.0)
assert len(r) == 394 and all(abs(v - 1) < 1e-12 for v in r.values())
bolong = {d: 10.0 for d in hari if d != hari[100]}
assert hari[103] not in W.rasio_7hari(bolong, 10.0) and hari[107] in W.rasio_7hari(bolong, 10.0), (
    "jendela bolong dilewati"
)
try:
    W.rasio_7hari({}, 0)
    raise SystemExit("harus ditolak")
except W.DataKurang:
    pass
kode, Mi, r0, akhir = W.inkremen_selat(
    {"A": {d: i * 0.001 for i, d in enumerate(hari)}, "B": {d: 0.5 for d in hari}}
)
assert (
    kode == ["A", "B"]
    and Mi.shape == (399, 2)
    and np.allclose(Mi[:, 0], 0.001)
    and np.allclose(Mi[:, 1], 0)
    and akhir == hari[-1]
    and abs(r0["A"] - 0.399) < 1e-12
)
try:
    W.inkremen_selat({"A": {d: 1.0 for d in hari[:50]}})
    raise SystemExit("harus ditolak")
except W.DataKurang:
    pass
B = W.bootstrap_stasioner(np.arange(1000.0).reshape(-1, 1), 3000, 200, np.random.default_rng(1))
lanjut = np.mean(((B[:, 1:, 0] - B[:, :-1, 0]) % 1000) == 1)
assert abs(lanjut - (1 - 1 / W.BLOK_RATA)) < 0.01, lanjut  # rata-rata blok ~30 hari
assert set(np.unique(B)) <= set(range(1000))

#  retur kurs: hari-bersama saja, log
rk = {
    "USD": [(hari[i], 4.0 * 1.01**i) for i in range(10)],
    "EUR": [(hari[i], 4.5) for i in range(2, 12)],
}
mu, X2, akh = W.retur_kurs(rk)
assert (
    mu == ["EUR", "USD"]
    and X2.shape == (7, 2)
    and np.allclose(X2[:, 0], 0)
    and np.allclose(X2[:, 1], np.log(1.01))
    and akh == hari[9]
)


#  model kas: kasus yang bisa dihitung tangan
def kal_palsu(mu=("USD",), r0=None, inc=0.0):
    g = np.random.default_rng(5)
    X = g.normal(0, 1e-6, (400, len(mu)))
    kode = ["HRM", "SUZ"]
    return {
        "fx": {
            "mu": list(mu),
            "marg": [W.Marjinal(X[:, i]) for i in range(len(mu))],
            "kop": W.kopula_t(X),
        },
        "selat": {
            "kode": kode,
            "M": np.full((200, 2), inc),
            "r0": r0 or {"HRM": 1.0, "SUZ": 1.0},
            "sampai": "2026-12-15",
        },
    }


def tender(i, mu="USD", nilai=1000, biaya=300, ongkir=50, kemasan=10, status="LOLOS"):
    return {
        "id": i,
        "mata_uang": mu,
        "nilai_basis": str(nilai),
        "biaya": str(biaya),
        "ongkir": str(ongkir),
        "kemasan": str(kemasan),
        "status": status,
    }


jalur = {"A": {"HRM": None}, "B": {"SUZ": 11.0}, "C": {}}
mdl = W.bangun_model(
    [
        tender("A"),
        tender("B"),
        tender("C"),
        tender("X", status="GUGUR"),
        dict(tender("Y"), nilai_basis=None),
    ],
    500,
    "2026-12-16",
    jalur,
    "MYR",
)
assert [c["id"] for c in mdl["kontrak"]] == ["A", "B", "C"] and {
    x["id"] for x in mdl["dikecualikan"]
} == {"X", "Y"}
assert mdl["kontrak"][0]["biaya"] == 360.0 and mdl["hari_bayar"] == 60

buka = kal_palsu()
h = W.simulasi(mdl, buka, n=500, horizon=120, seed=2)
assert abs(h["plan"] - (500 - 3 * 360 + 3 * 1000)) < 1e-9
assert np.abs(h["akhir"] - h["plan"]).max() < 0.5, (
    "selat buka + kurs tanpa gejolak = persis rencana"
)
assert np.allclose(h["minimum"], 500 - 3 * 360) and (h["minimum"] < 0).all(), (
    "biaya dibayar hari 0 lebih dulu dari penerimaan: kas minimum = kas awal - biaya"
)
tutup = kal_palsu(r0={"HRM": 0.0, "SUZ": 0.0})
h = W.simulasi(mdl, tutup, n=500, horizon=120, seed=2)
#  A lewat Hormuz tanpa jalur pengganti dan tak pernah buka = tak diterima; B tertunda 11 hari tapi masih dalam horizon; C tak lewat selat
assert (
    np.allclose(h["akhir"], 500 - 3 * 360 + 2 * 1000, atol=0.5)
    and np.allclose(h["nyata"][:, 0], 0)
    and np.allclose(h["nyata"][:, 1], 1000, atol=0.5)
)
h60 = W.simulasi(dict(mdl, hari_bayar=60), tutup, n=200, horizon=65, seed=2)
assert np.allclose(h60["nyata"][:, 1], 0), "tunda 11 hari melewati horizon 65 hari: belum diterima"
assert np.allclose(h60["nyata"][:, 2], 1000, atol=0.5)
sembuh = kal_palsu(r0={"HRM": 0.0, "SUZ": 1.0}, inc=0.0)
sembuh["selat"]["M"] = np.zeros((200, 2))
#  Hormuz pulih +0.05/hari -> terbuka (>= .5) pada hari ke-10
sembuh["selat"]["M"][:, 0] = 0.05
h = W.simulasi(mdl, sembuh, n=200, horizon=120, seed=2, hari_lewat=2)
assert np.allclose(h["nyata"][:, 0], 1000, atol=0.5), (
    "tanpa jalur pengganti: menunggu selat dibuka, lalu diterima"
)
h = W.simulasi(mdl, buka, n=200, horizon=120, seed=2, kejutan={"selat_tutup": {"HRM": 30}})
assert np.allclose(h["nyata"][:, 0], 1000, atol=0.5), (
    "ditutup 30 hari tapi hari_lewat=14 -> tunda hingga hari 31, masih diterima"
)
h = W.simulasi(mdl, buka, n=200, horizon=120, seed=2, kejutan={"selat_tutup": {"HRM": 200}})
assert np.allclose(h["nyata"][:, 0], 0), "ditutup melewati horizon"

#  peristiwa buatan: batal (sanksi/pemasok), guncangan kurs, tahan PO, lindung kurs
h = W.simulasi(mdl, buka, n=200, horizon=120, seed=2, kejutan={"batal": {"C": "sanksi"}})
assert np.allclose(h["akhir"], h["plan"] - 1000, atol=0.5)
h = W.simulasi(mdl, buka, n=200, horizon=120, seed=2, kejutan={"kurs": {"USD": -0.2}})
assert np.allclose(h["akhir"], h["plan"] - 3000 * (1 - np.exp(-0.2)), atol=0.5)
h = W.simulasi(
    mdl, buka, n=200, horizon=120, seed=2, kejutan={"kurs": {"USD": -0.2}}, lindung=("USD",)
)
assert np.allclose(h["akhir"], h["plan"], atol=0.5), "kurs terkunci: guncangan kurs tidak berlaku"
h = W.simulasi(mdl, tutup, n=200, horizon=120, seed=2, tahan_po=("A",))
assert abs(h["plan"] - (500 - 2 * 360 + 2000)) < 1e-9 and np.allclose(
    h["akhir"], h["plan"], atol=0.5
)

#  bilangan acak sama dan sidik
a1 = W.simulasi(mdl, buka, n=300, horizon=120, seed=9)
a2 = W.simulasi(mdl, buka, n=300, horizon=120, seed=9)
assert np.array_equal(a1["akhir"], a2["akhir"])

#  kalibrasi nyata-berbentuk: kurs berekor tebal, selat dengan peristiwa tutup; laporan lengkap
g = np.random.default_rng(21)
n_h = 700
tgl = [(datetime.date(2024, 11, 1) + datetime.timedelta(days=i)) for i in range(n_h)]
kerja = [d for d in tgl if d.weekday() < 5]
z = (
    st.multivariate_t(loc=[0, 0], shape=[[1, 0.5], [0.5, 1]], df=4).rvs(len(kerja), random_state=4)
    * 0.004
)
kurs = {
    m: [(d.isoformat(), 4.0 * float(np.exp(np.cumsum(z[:, i])[k]))) for k, d in enumerate(kerja)]
    for i, m in enumerate(("EUR", "USD"))
}


def seri_selat(kuat):
    v = np.clip(1 + np.cumsum(g.normal(0, 0.02, n_h)), 0.05, 1.3)
    v[400:440] = np.linspace(1, 0.05, 40).clip(0.05) if kuat else v[400:440]
    return {d.isoformat(): float(x) for d, x in zip(tgl, v)}


kal, sampai = W.kalibrasi(kurs, {"HRM": seri_selat(True), "SUZ": seri_selat(False)})
assert (
    kal["fx"]["mu"] == ["EUR", "USD"]
    and kal["fx"]["kop"]["nu"] is not None
    and sampai <= kerja[-1].isoformat()
)
mdl2 = W.bangun_model(
    [
        tender("A", "USD", 90000, 30000, 2000, 500),
        tender("B", "EUR", 50000, 20000, 1000, 300),
        tender("C", "MYR", 8000, 2000, 100, 50),
    ],
    30000,
    sampai,
    {"A": {"HRM": None}, "B": {"SUZ": 11.0}},
    "MYR",
)
lap = W.jalankan(mdl2, kal, n=3000, horizon=120, seed=3, hari_ini=sampai, kalibrasi_hari=sampai)
assert (
    lap["risiko"]["cvar"] > lap["risiko"]["var"] > 0
    and 0 <= lap["risiko"]["peluang_kas_negatif"] <= 1
    and not lap["kedaluwarsa"]
)
assert lap["kontrak_rapuh"][0]["id"] in ("A", "B") and all(
    x["id"] != "C" for x in lap["kontrak_rapuh"]
), "C tanpa selat dan tanpa kurs asing: tidak rapuh"
assert (
    len(lap["sensitivitas"]) == 9
    and [x["hari_biaya"] for x in lap["sensitivitas_hari_biaya"]] == [0, 15, 30]
    and lap["sensitivitas_hari_biaya"][0]["peluang_kas_negatif"]
    >= lap["sensitivitas_hari_biaya"][2]["peluang_kas_negatif"]
    and lap["rentang_cvar_sensitivitas"][0] <= lap["risiko"]["cvar"] * 1.5
    and lap["rentang_cvar_sensitivitas"][1] >= lap["rentang_cvar_sensitivitas"][0]
)
assert any("lindung kurs tidak dievaluasi" in x for x in lap["tidak_dievaluasi"]) and all(
    t["tindakan"] == "tahan_po" for t in lap["tindakan"]
)
assert (
    lap["tindakan"] == sorted(lap["tindakan"], key=lambda t: -t["bersih"])
    and "tanpa filter GARCH" in lap["kalibrasi"]["batas"]
)
lap2 = W.jalankan(
    mdl2,
    kal,
    n=3000,
    horizon=120,
    seed=3,
    hari_ini=sampai,
    kalibrasi_hari=sampai,
    biaya_lindung={"USD": 1.5, "EUR": 1.5},
)
assert {t["mata_uang"] for t in lap2["tindakan"] if t["tindakan"] == "lindung_kurs"} == {
    "USD",
    "EUR",
} and lap2["sidik"] == lap["sidik"]
assert lap2["risiko"] == lap["risiko"], "seed sama dan masukan sama: hasil identik"
basi = W.jalankan(
    mdl2, kal, n=1000, horizon=120, seed=3, hari_ini="2027-06-01", kalibrasi_hari="2026-12-01"
)
assert basi["kedaluwarsa"] and "KEDALUWARSA" in basi["peringatan"]
try:
    W.jalankan(W.bangun_model([], 0, sampai, {}, "MYR"), kal)
    raise SystemExit("harus ditolak")
except W.DataKurang:
    pass
try:
    W.simulasi(W.bangun_model([tender("Z", "JPY")], 0, sampai, {}, "MYR"), kal, n=100)
    raise SystemExit("harus ditolak")
except W.DataKurang:
    pass
print("TES WARGAME OK")

