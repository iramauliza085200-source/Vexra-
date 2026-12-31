"""Adaptor JSON untuk MESIN-1. Hanya mengekspor nama m1_* agar tidak menimpa fungsi modul lain.
Ukuran masukan dibatasi (OWASP API4:2023, Unrestricted Resource Consumption)."""

import numpy as _np
import vexra_v31_mesin1 as _m


def _batas(nilai, maks, nama):
    if not 0 < nilai <= maks:
        raise ValueError(f"{nama} harus 1..{maks}")
    return nilai


def _arr(x, maks=4000, nama="data"):
    a = _np.asarray(x, float)
    _batas(a.size, maks, "ukuran " + nama)
    if not _np.isfinite(a).all():
        raise ValueError(nama + " mengandung NaN/inf")
    return a


def m1_cfr_kuhn(iterasi=1000):
    r = _m.cfr_solve(_m.Kuhn(), _batas(int(iterasi), 5000, "iterasi"), True)
    r["strategi"] = {f"p{p}|kartu{c}|{h or '-'}": v for (p, c, h), v in r["strategi"].items()}
    return r


def m1_sddp(kapasitas, biaya, harga, simpan, skenario, T, iterasi=30):
    _batas(int(kapasitas), 1000, "kapasitas")
    _batas(len(skenario), 20, "skenario")
    _batas(int(T), 12, "T")
    return _m.SDDP(kapasitas, biaya, harga, simpan, [tuple(s) for s in skenario], int(T)).solve(
        _batas(int(iterasi), 100, "iterasi"), sim=200
    )


def m1_risk_parity(kovarians, anggaran=None):
    return _m.risk_parity(_arr(kovarians, 40000), anggaran)


def m1_kmv(E, sigma_E, D, r, T, mu=None):
    return _m.kmv(E, sigma_E, D, r, T, mu)


def m1_gk(S, K, T, rd, rf, sigma, jenis="call"):
    return _m.gk(S, K, T, rd, rf, sigma, jenis)


def m1_vol_implisit(harga, S, K, T, rd, rf, jenis="call"):
    return _m.vol_implisit(harga, S, K, T, rd, rf, jenis)


def m1_marchenko_pastur(X, standar=True):
    """X: N variabel x T observasi (kebalikan marchenko_pastur di MESIN dasar)."""
    a = _arr(X, 100000, "X")
    _batas(a.shape[0], 300, "N")
    return _m.marchenko_pastur(a, bool(standar))


def m1_cqr(x, y, x_baru, alpha=0.1):
    lo, hi = _m.CQR(alpha).fit(_arr(x, 3000), _arr(y, 3000)).predict(_arr(x_baru, 3000))
    if not (_np.isfinite(lo).all() and _np.isfinite(hi).all()):
        raise ValueError("data kalibrasi kurang untuk alpha ini")
    return {"bawah": lo, "atas": hi}


def m1_shapley(n, nilai_koalisi):
    """nilai_koalisi: daftar 2^n angka, indeks = bitmask koalisi."""
    _batas(int(n), 12, "n")
    if len(nilai_koalisi) != 1 << n:
        raise ValueError("nilai_koalisi harus sepanjang 2^n")
    return _m.shapley_eksak(n, lambda i: nilai_koalisi[i])


def m1_sinkhorn(a, b, C, eps=0.1):
    C = _arr(C, 2500, "C")
    a, b = _arr(a, 50), _arr(b, 50)
    if eps < 0.005 or (a <= 0).any() or (b <= 0).any() or abs(a.sum() - b.sum()) > 1e-8:
        raise ValueError("eps>=0.005, a,b positif dan total sama")
    return _m.sinkhorn_log(a, b, C, eps)


def m1_psrl(n=6, episode=200, seed=0):
    return _m.psrl_jalankan(
        _m.riverswim(_batas(int(n), 20, "n")), _batas(int(episode), 1000, "episode"), "psrl", seed
    )


def m1_ltc(masukan, n=8, dt=0.1, tau=1.0, seed=0):
    I = _arr(masukan, 2000, "masukan")
    if I.ndim != 2 or not 0 < dt <= 10 or tau <= 0:
        raise ValueError("masukan harus 2D, 0<dt<=10, tau>0")
    net = _m.LTC(_batas(int(n), 64, "n"), I.shape[1], tau, seed)
    x = _np.zeros(n)
    out = []
    for i in I:
        x = net.langkah(x, i, dt)
        out.append(x.tolist())
    return {"state": out}


def m1_cincin(akun):
    _batas(len(akun), 5000, "jumlah akun")
    if any(len(v) > 20 for v in akun.values()):
        raise ValueError("maks 20 atribut per akun")
    return _m.deteksi_cincin({k: set(v) for k, v in akun.items()})

