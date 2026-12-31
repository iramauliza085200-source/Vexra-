"""VEXRA v31 WARGAME (#47): simulasi Monte Carlo kas perusahaan di bawah guncangan kurs + selat + peristiwa buatan pengguna.
Murni (tanpa DB, tanpa jaringan): kalibrasi dan data masuk dari pemanggil (komando.py). Butuh numpy + scipy.
Model (semua keterbatasan ikut dilaporkan di keluaran, bukan disembunyikan):
  KURS   : tiap mata uang = badan empiris + ekor GPD dua sisi (POT, estimasi PWM) lalu digabung kopula-t (Kendall tau -> rho, derajat bebas dari
           likelihood). Acuan: Hosking & Wallis 1987 (Technometrics 29:339-349); McNeil & Frey 2000 (J. Empirical Finance 7:271-300);
           Demarta & McNeil 2005 (Int. Statistical Review 73:111-129); Lindskog, McNeil & Schmock 2003 (rho = sin(pi*tau/2)).
           TIDAK ada filter GARCH (McNeil-Frey penuh memakainya): volatilitas dianggap stasioner pada jendela data.
  SELAT  : rasio arus 7-hari terhadap normal (IMF PortWatch). Jalur masa depan = bootstrap stasioner (Politis & Romano 1994, JASA 89:1303-1313)
           atas kenaikan/penurunan harian rasio yang NYATA, dari rasio kini. Tidak ada pemulihan-ke-rata-rata dan tidak ada ketergantungan kurs-selat.
  KAS    : biaya (biaya+ongkir+kemasan) keluar pada hari_biaya; penerimaan = nilai_basis x kurs pada hari_bayar (+ tunda bila selat tertutup).
  RISIKO : ES/CVaR dari es() milik vexra_v31_mesin (satu definisi); kontrak rapuh = Marginal Expected Shortfall (Acharya et al. 2017, RFS 30:2).
  ASUMSI : hari_bayar, hari_biaya, hari_lewat, ambang_tutup bukan data; semuanya dicatat di `asumsi` dan diuji sensitivitasnya.
Uji: python test_wargame.py"""

import datetime
import hashlib
import json
import numpy as np
from scipy import stats as st
from vexra_v31_mesin import es as es_hist

Q_EKOR, MIN_EKOR, MIN_KOPULA = 0.10, 30, 250
KEDALUWARSA_HARI = 92
GRID_NU = (2.5, 3, 4, 5, 6, 8, 10, 15, 20, 30, 50, 100)
BLOK_RATA = 30.0


class DataKurang(ValueError):
    """Data nyata tidak cukup untuk kalibrasi: simulasi ditolak, tidak ditebak."""


#  ekor GPD (PWM)
def gpd_pwm(lebih):
    """Parameter (xi, beta) GPD dari kelebihan di atas ambang, estimator probability-weighted moments Hosking-Wallis (k = -xi)."""
    x = np.sort(np.asarray(lebih, float))
    n = len(x)
    if n < 10 or x[0] < 0:
        raise DataKurang("kelebihan GPD kurang dari 10 atau negatif")
    j = np.arange(1, n + 1)
    a0, a1 = x.mean(), np.sum((n - j) / (n - 1) * x) / n
    den = a0 - 2 * a1
    if den <= 0:
        raise DataKurang("PWM tidak terdefinisi untuk sampel ini")
    xi, beta = 2 - a0 / den, 2 * a0 * a1 / den
    if xi >= 1:
        raise DataKurang("indeks ekor xi >= 1: rata-rata tak berhingga, ES tidak bermakna")
    return float(xi), float(beta)


class Marjinal:
    """Badan empiris + ekor GPD dua sisi (semiparametrik). ppf(p) untuk p di (0,1); fit gagal = DataKurang."""

    def __init__(self, r, q=Q_EKOR, min_ekor=MIN_EKOR) -> None:
        r = np.asarray(r, float)
        r = r[np.isfinite(r)]
        if len(r) * q < min_ekor:
            raise DataKurang(
                "butuh >= %d pengamatan untuk %d kelebihan per ekor (ada %d)"
                % (int(min_ekor / q), min_ekor, len(r))
            )
        self.q, self.r = q, np.sort(r)
        self.atas, self.bawah = self._ekor(r), self._ekor(-r)

    def _ekor(self, r):
        u = float(np.quantile(r, 1 - self.q))
        lebih = r[r > u] - u
        if len(lebih) < MIN_EKOR:
            raise DataKurang("kelebihan di atas ambang kurang dari %d (data berulang?)" % MIN_EKOR)
        xi, b = gpd_pwm(lebih)
        return {"u": u, "xi": xi, "beta": b, "n": int(len(lebih))}

    @staticmethod
    def _gpd(p_ekor, q, e):
        t = p_ekor / q
        return e["u"] + (
            e["beta"] / e["xi"] * (t ** -e["xi"] - 1)
            if abs(e["xi"]) > 1e-9
            else -e["beta"] * np.log(t)
        )

    def ppf(self, p):
        p = np.clip(np.asarray(p, float), 1e-12, 1 - 1e-12)
        x = np.quantile(self.r, p)
        hi, lo = p > 1 - self.q, p < self.q
        if hi.any():
            x = np.where(hi, self._gpd(np.where(hi, 1 - p, self.q), self.q, self.atas), x)
        if lo.any():
            x = np.where(lo, -self._gpd(np.where(lo, p, self.q), self.q, self.bawah), x)
        return x


#  kopula-t
def _pd(R):
    w, V = np.linalg.eigh((R + R.T) / 2)
    R = (V * np.maximum(w, 1e-8)) @ V.T
    s = np.sqrt(np.diag(R))
    return R / np.outer(s, s)


def kopula_t(X):
    """X (n x d) retur. rho dari Kendall tau (sin(pi tau/2)), dibuat definit-positif; nu = argmax likelihood kopula pada GRID_NU."""
    X = np.asarray(X, float)
    n, d = X.shape
    if n < MIN_KOPULA:
        raise DataKurang("kopula butuh >= %d pengamatan bersama (ada %d)" % (MIN_KOPULA, n))
    if d == 1:
        return {"rho": np.ones((1, 1)), "nu": None, "ll": None}
    R = np.eye(d)
    for i in range(d):
        for j in range(i + 1, d):
            R[i, j] = R[j, i] = np.sin(np.pi / 2 * st.kendalltau(X[:, i], X[:, j])[0])
    R = _pd(R)
    U = st.rankdata(X, axis=0) / (n + 1)
    ll = {}
    for nu in GRID_NU:
        z = st.t.ppf(U, nu)
        ll[nu] = float(
            st.multivariate_t(loc=np.zeros(d), shape=R, df=nu).logpdf(z).sum()
            - st.t.logpdf(z, nu).sum()
        )
    nu = max(ll, key=ll.get)
    return {"rho": R, "nu": float(nu), "ll": ll}


def sim_kopula(rho, nu, n, rng):
    d = rho.shape[0]
    if nu is None:
        return rng.random((n, d))
    z = rng.standard_normal((n, d)) @ np.linalg.cholesky(rho).T
    return st.t.cdf(z * np.sqrt(nu / rng.chisquare(nu, (n, 1))), nu)


#  kalibrasi dari data nyata
def retur_kurs(riwayat):
    """riwayat {mata_uang: [(YYYY-MM-DD, kurs ke mata uang dasar)]}. Retur log antar hari-bersama berurutan (hari yang ada di SEMUA mata uang)."""
    hari = None
    for s in riwayat.values():
        d = {x for x, _ in s}
        hari = d if hari is None else hari & d
    hari = sorted(hari or ())
    if len(hari) < 2:
        raise DataKurang("tidak ada hari kurs bersama")
    mu = sorted(riwayat)
    kamus = {m: dict(riwayat[m]) for m in mu}
    A = np.array([[float(kamus[m][h]) for m in mu] for h in hari])
    if (A <= 0).any():
        raise DataKurang("kurs <= 0 pada riwayat")
    return mu, np.diff(np.log(A), axis=0), hari[-1]


def rasio_7hari(harian, normal, jendela=7):
    """harian {YYYY-MM-DD: arus}. rasio hari d = rata-rata `jendela` hari kalender berakhir d dibagi normal; jendela bolong dilewati."""
    if not normal or normal <= 0:
        raise DataKurang("normal arus tidak sah")
    hasil = {}
    for d in sorted(harian):
        t = datetime.date.fromisoformat(d)
        w = [(t - datetime.timedelta(days=i)).isoformat() for i in range(jendela)]
        if all(x in harian for x in w):
            hasil[d] = sum(harian[x] for x in w) / jendela / normal
    return hasil


def inkremen_selat(rasio):
    """rasio {kode: {hari: rasio}} -> (kode, matriks kenaikan harian hari-berurutan bersama, rasio terakhir, hari terakhir). Selisih aditif: aman bila rasio 0."""
    hari = None
    for s in rasio.values():
        hari = set(s) if hari is None else hari & set(s)
    hari = sorted(hari or ())
    kode = sorted(rasio)
    baris = [
        (a, b)
        for a, b in zip(hari, hari[1:])
        if (datetime.date.fromisoformat(b) - datetime.date.fromisoformat(a)).days == 1
    ]
    if len(baris) < 120:
        raise DataKurang("riwayat selat harian berurutan < 120 hari (ada %d)" % len(baris))
    M = np.array([[rasio[k][b] - rasio[k][a] for k in kode] for a, b in baris])
    return kode, M, {k: float(rasio[k][hari[-1]]) for k in kode}, hari[-1]


def bootstrap_stasioner(M, langkah, n, rng, rata_blok=BLOK_RATA):
    """Politis-Romano: blok geometrik (rata-rata rata_blok hari) atas baris M. Hasil (n, langkah, d)."""
    T = len(M)
    idx = np.empty((n, langkah), int)
    idx[:, 0] = rng.integers(0, T, n)
    for t in range(1, langkah):
        baru = rng.random(n) < 1 / rata_blok
        idx[:, t] = np.where(baru, rng.integers(0, T, n), (idx[:, t - 1] + 1) % T)
    return M[idx]


#  model kas dari kontrak
def bangun_model(tender, kas0, hari_ini, jalur, basis, hari_bayar=60, hari_biaya=0):
    """tender: keluaran a_tenders (id, mata_uang, nilai_basis, biaya, ongkir, kemasan, status). jalur {id: {kode_selat: hari_jalur_pengganti|None}}.
    Kontrak GUGUR atau tanpa nilai_basis dikecualikan DENGAN alasan; kontrak tanpa pemetaan selat dianggap tak terpengaruh selat (dicatat)."""
    kontrak, keluar, catatan = [], [], []
    for t in tender:
        if t.get("status") == "GUGUR" or t.get("nilai_basis") is None:
            keluar.append({"id": t["id"], "sebab": t.get("sebab") or "tanpa nilai_basis"})
            continue
        j = (jalur or {}).get(t["id"])
        if j is None:
            catatan.append(
                "kontrak %s tanpa pemetaan selat: dianggap tak terpengaruh selat" % t["id"]
            )
        kontrak.append(
            {
                "id": t["id"],
                "mu": t["mata_uang"],
                "nilai": float(t["nilai_basis"]),
                "biaya": float(t["biaya"]) + float(t["ongkir"]) + float(t["kemasan"]),
                "selat": {k: (None if v is None else float(v)) for k, v in (j or {}).items()},
            }
        )
    return {
        "basis": basis,
        "kas0": float(kas0),
        "hari_ini": hari_ini,
        "hari_bayar": int(hari_bayar),
        "hari_biaya": int(hari_biaya),
        "kontrak": kontrak,
        "dikecualikan": keluar,
        "catatan": catatan,
    }


#  inti simulasi
def _hari_buka(R, ambang):
    """R (n, H+1) rasio -> (n, H+1) indeks hari terdekat >= d yang terbuka (H+1 bila tidak pernah)."""
    H1 = R.shape[1]
    idx = np.where(R >= ambang, np.arange(H1), H1)
    return np.minimum.accumulate(idx[:, ::-1], axis=1)[:, ::-1]


def simulasi(
    model,
    kal,
    n=10000,
    horizon=120,
    seed=1,
    ambang_tutup=0.5,
    hari_lewat=14,
    kejutan=None,
    tahan_po=(),
    lindung=(),
    alpha=0.05,
):
    """Satu putaran. Dipanggil ulang dengan seed sama = bilangan acak sama (common random numbers) sehingga selisih antar-tindakan bersih dari derau.
    kal: {"fx": {"mu": [...], "marg": [Marjinal], "kop": {...}}, "selat": {"kode": [...], "M": ..., "r0": {...}}}.
    kejutan: {"batal": {id: alasan}, "kurs": {mu: log-guncangan hari 0}, "selat_tutup": {kode: hari}} (peristiwa buatan pengguna, bukan peluang).
    tahan_po: id kontrak yang PO-nya ditahan (tak ada biaya, tak ada penerimaan). lindung: mata uang yang dikunci (guncangan kurs acak = 0)."""
    kejutan = kejutan or {}
    rng = np.random.default_rng(seed)
    H, K = int(horizon), model["kontrak"]
    fx, sl = kal["fx"], kal["selat"]
    langkah = max(1, round(H * 5 / 7))
    d = len(fx["mu"])
    if d:
        U = sim_kopula(fx["kop"]["rho"], fx["kop"]["nu"], n * langkah, rng)
        S = np.column_stack([fx["marg"][i].ppf(U[:, i]) for i in range(d)]).reshape(n, langkah, d)
    else:
        #  semua kontrak dalam mata uang dasar: tak ada risiko kurs
        S = np.zeros((n, langkah, 0))
    #  (n, langkah+1, d)
    L = np.concatenate([np.zeros((n, 1, d)), np.cumsum(S, axis=1)], axis=1)
    kolom = {m: i for i, m in enumerate(fx["mu"])}
    inc = bootstrap_stasioner(sl["M"], H, n, rng)
    R = np.clip(
        np.concatenate([np.zeros((n, 1, len(sl["kode"]))), np.cumsum(inc, axis=1)], axis=1)
        + np.array([sl["r0"][k] for k in sl["kode"]]),
        0,
        1.5,
    )
    for k, hr in (kejutan.get("selat_tutup") or {}).items():
        if k in sl["kode"]:
            R[:, : int(hr) + 1, sl["kode"].index(k)] = 0.0
    buka = {k: _hari_buka(R[:, :, i], ambang_tutup) for i, k in enumerate(sl["kode"])}
    tutup = {k: R[:, :, i] < ambang_tutup for i, k in enumerate(sl["kode"])}
    ar = np.arange(n)
    masuk, keluar = np.zeros((n, H + 1)), np.zeros((n, H + 1))
    rencana, nyata = np.zeros(len(K)), np.zeros((n, len(K)))
    for j, c in enumerate(K):
        if c["id"] in tahan_po:
            continue
        hb = min(H, model["hari_biaya"])
        keluar[:, hb] += c["biaya"]
        bayar = np.full(n, model["hari_bayar"] + 0.0)
        ht = min(H, hari_lewat)
        for k, alt in c["selat"].items():
            if k not in buka:
                continue
            if alt is not None:
                tambah = np.full(n, np.ceil(alt))
            else:
                #  tanpa jalur pengganti: tunggu selat dibuka; tak dibuka dalam horizon = tak diterima
                tambah = np.where(buka[k][:, ht] > H, 1e6, buka[k][:, ht] - ht)
            bayar = np.maximum(bayar, model["hari_bayar"] + np.where(tutup[k][:, ht], tambah, 0.0))
        rencana[j] = c["nilai"] if model["hari_bayar"] <= H else 0.0
        ok = (c["id"] not in (kejutan.get("batal") or {})) & (bayar <= H)
        step = np.minimum(np.floor(np.minimum(bayar, H) * 5 / 7).astype(int), langkah)
        asing = c["mu"] != model["basis"]
        if asing and c["mu"] not in kolom:
            raise DataKurang("mata uang %s tidak punya kalibrasi kurs" % c["mu"])
        lf = L[ar, step, kolom[c["mu"]]] if asing and c["mu"] not in lindung else np.zeros(n)
        lf = lf + (
            (kejutan.get("kurs") or {}).get(c["mu"], 0.0)
            if asing and c["mu"] not in lindung
            else 0.0
        )
        val = np.where(ok, c["nilai"] * np.exp(lf), 0.0)
        nyata[:, j] = val
        np.add.at(masuk, (ar, np.minimum(bayar, H).astype(int)), val)
    kas = model["kas0"] + np.cumsum(masuk - keluar, axis=1)
    akhir, minimum = kas[:, -1], kas.min(axis=1)
    plan = model["kas0"] - sum(c["biaya"] for c in K if c["id"] not in tahan_po) + rencana.sum()
    sel = es_hist(returns=akhir - plan, alpha=alpha)
    return {
        "akhir": akhir,
        "minimum": minimum,
        "plan": float(plan),
        "nyata": nyata,
        "rencana": rencana,
        "es": sel,
    }


def _ringkas(h, alpha):
    a = h["akhir"]
    return {
        "kas_rencana": round(h["plan"], 2),
        "kas_akhir_rata2": round(float(a.mean()), 2),
        "var": round(h["es"]["var"], 2),
        "cvar": round(h["es"]["es"], 2),
        "peluang_kas_negatif": round(float((h["minimum"] < 0).mean()), 4),
        "kas_minimum_p05": round(float(np.quantile(h["minimum"], 0.05)), 2),
        "alpha": alpha,
        "n_lintasan": int(len(a)),
    }


def kontrak_rapuh(model, h, alpha=0.05, atas=5):
    """Marginal Expected Shortfall: rata-rata kekurangan penerimaan kontrak (rencana - nyata) pada alpha terburuk lintasan kas akhir."""
    n = len(h["akhir"])
    k = max(1, int(np.floor(alpha * n)))
    ekor = np.argsort(h["akhir"])[:k]
    kurang = h["rencana"][None, :] - h["nyata"][ekor]
    mes = kurang.mean(axis=0)
    urut = np.argsort(-mes)[:atas]
    return [
        {
            "id": model["kontrak"][j]["id"],
            "mes": round(float(mes[j]), 2),
            "rencana": round(float(h["rencana"][j]), 2),
        }
        for j in urut
        if mes[j] > 0
    ]


def jalankan(
    model,
    kal,
    n=10000,
    horizon=120,
    seed=1,
    ambang_tutup=0.5,
    hari_lewat=14,
    kejutan=None,
    alpha=0.05,
    biaya_lindung=None,
    hari_ini=None,
    kalibrasi_hari=None,
):
    """Satu laporan lengkap: risiko, kontrak rapuh, tindakan (tahan PO / lindung kurs) pada bilangan acak sama, sensitivitas asumsi, penanda kedaluwarsa."""
    if not model["kontrak"]:
        raise DataKurang("tidak ada kontrak aktif untuk disimulasikan")
    n = int(min(max(n, 1000), 50000))
    dasar = simulasi(model, kal, n, horizon, seed, ambang_tutup, hari_lewat, kejutan, alpha=alpha)
    rapuh = kontrak_rapuh(model, dasar, alpha)
    pil = {
        "n": n,
        "horizon": horizon,
        "seed": seed,
        "ambang_tutup": ambang_tutup,
        "hari_lewat": hari_lewat,
        "kejutan": kejutan,
        "alpha": alpha,
    }
    tindakan, lewat = [], []
    for r in rapuh[:3]:
        h = simulasi(
            model,
            kal,
            n,
            horizon,
            seed,
            ambang_tutup,
            hari_lewat,
            kejutan,
            tahan_po=(r["id"],),
            alpha=alpha,
        )
        tindakan.append(
            {
                "tindakan": "tahan_po",
                "kontrak": r["id"],
                "cvar": round(h["es"]["es"], 2),
                "delta_cvar": round(dasar["es"]["es"] - h["es"]["es"], 2),
                "delta_kas_rata2": round(float(h["akhir"].mean() - dasar["akhir"].mean()), 2),
            }
        )
    mu_asing = sorted({c["mu"] for c in model["kontrak"] if c["mu"] != model["basis"]})
    if biaya_lindung is None:
        lewat.append(
            "lindung kurs tidak dievaluasi: biaya_lindung (persen nilai per mata uang) tidak diisi dan tidak ditebak"
        )
    else:
        for m in mu_asing:
            if m not in biaya_lindung:
                continue
            h = simulasi(
                model,
                kal,
                n,
                horizon,
                seed,
                ambang_tutup,
                hari_lewat,
                kejutan,
                lindung=(m,),
                alpha=alpha,
            )
            biaya = (
                sum(c["nilai"] for c in model["kontrak"] if c["mu"] == m)
                * float(biaya_lindung[m])
                / 100
            )
            tindakan.append(
                {
                    "tindakan": "lindung_kurs",
                    "mata_uang": m,
                    "cvar": round(h["es"]["es"], 2),
                    "delta_cvar": round(dasar["es"]["es"] - h["es"]["es"], 2),
                    "delta_kas_rata2": round(
                        float(h["akhir"].mean() - dasar["akhir"].mean() - biaya), 2
                    ),
                    "biaya_lindung": round(biaya, 2),
                }
            )
    for t in tindakan:
        t["bersih"] = round(t["delta_cvar"] + min(0.0, t["delta_kas_rata2"]), 2)
    tindakan.sort(key=lambda t: -t["bersih"])
    sens, nk = [], min(n, 4000)
    for th in (0.3, 0.5, 0.7):
        for hl in (7, 14, 30):
            h = simulasi(model, kal, nk, horizon, seed, th, hl, kejutan, alpha=alpha)
            sens.append(
                {
                    "ambang_tutup": th,
                    "hari_lewat": hl,
                    "cvar": round(h["es"]["es"], 2),
                    "peluang_kas_negatif": round(float((h["minimum"] < 0).mean()), 4),
                }
            )
    sens_biaya = []
    for hb in (0, 15, 30):
        h = simulasi(
            dict(model, hari_biaya=hb),
            kal,
            nk,
            horizon,
            seed,
            ambang_tutup,
            hari_lewat,
            kejutan,
            alpha=alpha,
        )
        sens_biaya.append(
            {
                "hari_biaya": hb,
                "cvar": round(h["es"]["es"], 2),
                "peluang_kas_negatif": round(float((h["minimum"] < 0).mean()), 4),
            }
        )
    cv = [s["cvar"] for s in sens]
    kini = datetime.date.fromisoformat(hari_ini) if hari_ini else None
    basi = bool(
        kini
        and kalibrasi_hari
        and (kini - datetime.date.fromisoformat(kalibrasi_hari)).days > KEDALUWARSA_HARI
    )
    laporan = {
        "risiko": _ringkas(dasar, alpha),
        "kontrak_rapuh": rapuh,
        "tindakan": tindakan,
        "sensitivitas": sens,
        "sensitivitas_hari_biaya": sens_biaya,
        "rentang_cvar_sensitivitas": [min(cv), max(cv)],
        "kedaluwarsa": basi,
        "kalibrasi_sampai": kalibrasi_hari,
        "tidak_dievaluasi": lewat,
        "dikecualikan": model["dikecualikan"],
        "catatan": model["catatan"],
        "asumsi": {
            "hari_bayar": model["hari_bayar"],
            "hari_biaya": model["hari_biaya"],
            "hari_lewat": hari_lewat,
            "ambang_tutup": ambang_tutup,
            "arti": "BUKAN data: hari_bayar mengikuti vexra_global.saring; hari_biaya, hari_lewat, ambang_tutup ditetapkan model dan diuji di `sensitivitas`",
        },
        "kalibrasi": {
            "mata_uang": kal["fx"]["mu"],
            "nu_kopula": kal["fx"]["kop"]["nu"],
            "xi_ekor_atas": {
                m: round(g.atas["xi"], 3) for m, g in zip(kal["fx"]["mu"], kal["fx"]["marg"])
            },
            "xi_ekor_bawah": {
                m: round(g.bawah["xi"], 3) for m, g in zip(kal["fx"]["mu"], kal["fx"]["marg"])
            },
            "selat": kal["selat"]["kode"],
            "batas": [
                "tanpa filter GARCH",
                "tanpa pemulihan-ke-rata-rata pada rasio selat",
                "kurs dan selat dianggap independen",
                "pengamatan i.i.d. antar langkah kurs",
            ],
        },
        "sidik": hashlib.sha256(
            json.dumps(
                {
                    "model": model,
                    "pil": pil,
                    "kal": {
                        "mu": kal["fx"]["mu"],
                        "nu": kal["fx"]["kop"]["nu"],
                        "r0": kal["selat"]["r0"],
                    },
                },
                sort_keys=True,
                default=str,
            ).encode()
        ).hexdigest(),
    }
    if basi:
        laporan["peringatan"] = (
            "KEDALUWARSA: kalibrasi lebih tua dari %d hari; kalibrasi ulang sebelum dipakai untuk keputusan"
            % KEDALUWARSA_HARI
        )
    return laporan


def kalibrasi(riwayat_kurs, rasio_selat):
    """riwayat_kurs {mu: [(hari, kurs)]}, rasio_selat {kode: {hari: rasio}} -> (kal, hari_terakhir_kurs). Kekurangan data = DataKurang."""
    kode, M, r0, hari_selat = inkremen_selat(rasio_selat)
    if not riwayat_kurs:
        return {
            "fx": {"mu": [], "marg": [], "kop": {"rho": np.ones((0, 0)), "nu": None}},
            "selat": {"kode": kode, "M": M, "r0": r0, "sampai": hari_selat},
        }, hari_selat
    mu, X, hari = retur_kurs(riwayat_kurs)
    return {
        "fx": {"mu": mu, "marg": [Marjinal(X[:, i]) for i in range(len(mu))], "kop": kopula_t(X)},
        "selat": {"kode": kode, "M": M, "r0": r0, "sampai": hari_selat},
    }, min(hari, hari_selat)

