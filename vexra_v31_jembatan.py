"""Jembatan API untuk fungsi analitik yang belum punya jalur pemanggilan.

GET  /v31/fungsi          daftar fungsi
POST /v31/fungsi/{nama}   {"kwargs": {...}}
POST /v31/deal/evaluasi   {"co","sku","buyer","price","qty"}; kebijakan hanya dari VEXRA_POLICY_FILE

Seluruh rute memakai x-api-key admin dan tidak menulis data."""

import json
import os
from pathlib import Path

import numpy as np

import vexra_v31_dinamika as din
import vexra_v31_ideas as ide
import vexra_v31_mesin1 as m1
import vexra_v31_mesin1_api as m1api
import vexra_v31_pomdp as pomdp
import vexra_v31_putusan as put
from vexra_global import eksposur, migrasi_sql
from vexra_v31_mesin1_api import _batas

MAKS_ANGKA = 4000


def _ukur(x):
    if isinstance(x, dict):
        return sum(map(_ukur, x.values())) + len(x)
    if isinstance(x, (list, tuple)):
        return sum(map(_ukur, x))
    return 1 + len(x) // 16 if isinstance(x, str) else 1


def evaluasi_kebijakan(P, q, pol, T, lam=1.0, q_akhir=None):
    _batas(int(T), 200, "T")
    return put.evaluasi_kebijakan(P, q, [np.asarray(p, float) for p in pol], int(T), lam, q_akhir)


def hawkes_ramal(par, t, T, horizon, n_jalur=400, seed=1):
    _batas(int(n_jalur), 2000, "n_jalur")
    return din.hawkes_ramal(par, t, T, horizon, int(n_jalur), seed)


def mi_uji(x, y, k=5, n_perm=100, seed=0):
    _batas(len(x), 1000, "ukuran x")
    _batas(int(n_perm), 500, "n_perm")
    return din.mi_uji(x, y, k, int(n_perm), seed)


def dp_eksak(K, c, p, h, sc, T):
    _batas(int(K), 500, "K")
    _batas(len(sc), 20, "skenario")
    _batas(int(T), 24, "T")
    return m1.dp_eksak(int(K), c, p, h, [tuple(s) for s in sc], int(T))


def split_konformal(x, y, x_baru, alpha=0.1):
    model = m1.SplitKonformal(alpha).fit(np.asarray(x, float), np.asarray(y, float))
    bawah, atas = model.predict(np.asarray(x_baru, float))
    return {"bawah": bawah, "atas": atas}


def shapley_sampling(n, nilai_koalisi, sampel=2000, seed=0):
    _batas(int(n), 12, "n")
    _batas(int(sampel), 5000, "sampel")
    if len(nilai_koalisi) != 1 << int(n):
        raise ValueError("nilai_koalisi harus sepanjang 2^n")
    return m1.shapley_sampling(int(n), lambda m: nilai_koalisi[m], int(sampel), seed)


def ot_eksak(a, b, C):
    C = np.asarray(C, float)
    _batas(C.size, 2500, "C")
    return m1.ot_eksak(np.asarray(a, float), np.asarray(b, float), C)


def eksposur_kurs(rows, basis, day, kurs):
    _batas(len(rows), 500, "rows")
    return eksposur(rows, basis, day, lambda mata_uang, _: kurs[mata_uang])


def pratinjau_migrasi(basis):
    """Hanya menghasilkan teks SQL; penerapan tetap manual di staging."""
    if not (isinstance(basis, str) and len(basis) == 3 and basis.isascii() and basis.isupper()):
        raise ValueError("basis harus kode mata uang tiga huruf")
    return migrasi_sql(basis)


FUNGSI = {
    "eksposur_kurs": eksposur_kurs,
    "pratinjau_migrasi": pratinjau_migrasi,
    "mi_diskret": din.mi_diskret,
    "mi_uji": mi_uji,
    "hawkes_ramal": hawkes_ramal,
    "bobot_roc": put.bobot_roc,
    "bobot_rs": put.bobot_rs,
    "maut_skor": put.maut_skor,
    "terdominasi": put.terdominasi,
    "evaluasi_kebijakan": evaluasi_kebijakan,
    "lmdp_rata2": put.lmdp_rata2,
    "dp_eksak": dp_eksak,
    "bbp_eigen": m1.bbp_eigen,
    "split_konformal": split_konformal,
    "shapley_sampling": shapley_sampling,
    "ot_eksak": ot_eksak,
    "region_data": ide.i12_region,
    "flag_fitur": ide.i13_flag,
    "bobot_agen": ide.i23_weights,
    "uji_bayangan": ide.i24_shadow,
    "dedupe_judul": ide.i26_dedupe,
    "skor_pemasok": ide.i27_supplier,
    "saran_hs": ide.i29_hs,
    "biaya_landed": ide.i30_landed,
    "gerak_kurs": ide.i31_fx,
    "lacak_kiriman": ide.i32_track,
    "rekonsiliasi": ide.i34_reconcile,
    "boleh_kontak": ide.i38_may_contact,
    "rantai_pesan": ide.i40_chain,
}


def pomdp_plan(T, O, R, gamma=0.95, b0=None, aksi=None, iters=200):
    _batas(len(R), 20, "keadaan")
    _batas(len(T), 10, "aksi")
    _batas(int(iters), 800, "iters")
    return pomdp.pomdp_plan(T, O, R, gamma, b0, aksi, int(iters))


#  Hanya fungsi MESIN-1 yang belum punya jalur; dp_eksak, shapley, OT, dan BBP sudah ada di atas.
FUNGSI.update({n: getattr(m1api, "m1_" + n) for n in (
    "cfr_kuhn", "sddp", "risk_parity", "kmv", "vol_implisit", "sinkhorn", "psrl", "ltc", "cincin")})
FUNGSI["pomdp_plan"] = pomdp_plan


def jalankan(nama, kwargs):
    if nama not in FUNGSI:
        return 404, "fungsi tidak dikenal"
    if not isinstance(kwargs, dict) or _ukur(kwargs) > MAKS_ANGKA:
        return 422, "kwargs harus objek dan tidak melebihi batas ukuran"
    import vexra_v31

    try:
        return 200, vexra_v31.aman_json(FUNGSI[nama](**kwargs))
    except (TypeError, ValueError, KeyError, IndexError, ArithmeticError, np.linalg.LinAlgError) as e:
        return 422, str(e)[:200]


def evaluasi_deal(body, panel):
    """Data kebijakan berasal dari berkas server; klien hanya menentukan harga dan jumlah."""
    from vexra_v31_deal import evaluate

    berkas = os.environ.get("VEXRA_POLICY_FILE", "")
    if not berkas:
        return 503, "VEXRA_POLICY_FILE belum diatur"
    try:
        kebijakan = json.loads(Path(berkas).read_text(encoding="utf-8"))
        policy = kebijakan[body["co"]][body["sku"]][body["buyer"]]
        d = {k: body[k] for k in ("buyer", "price", "qty")}
        return 200, evaluate(d, policy, panel)
    except KeyError:
        return 422, "data atau kebijakan tidak ditemukan"
    except (OSError, TypeError, ValueError, ArithmeticError) as e:
        return 422, type(e).__name__


def pasang(app) -> None:
    from fastapi import Header, HTTPException

    import vexra_v31
    import vexra_v31_agents as AG

    def wajib_kunci(k) -> None:
        if not vexra_v31.key_ok(k):
            raise HTTPException(401, "kunci tidak sesuai")

    def balas(hasil):
        status, isi = hasil
        if status != 200:
            raise HTTPException(status, isi)
        return isi

    @app.get("/v31/fungsi")
    def daftar(x_api_key: str = Header("")):
        wajib_kunci(x_api_key)
        return sorted(FUNGSI)

    @app.post("/v31/fungsi/{nama}")
    def panggil(nama: str, body: dict, x_api_key: str = Header("")):
        wajib_kunci(x_api_key)
        return balas(jalankan(nama, body.get("kwargs", {})))

    @app.post("/v31/deal/evaluasi")
    def deal(body: dict, x_api_key: str = Header("")):
        wajib_kunci(x_api_key)
        return balas(evaluasi_deal(body, AG.panel))

