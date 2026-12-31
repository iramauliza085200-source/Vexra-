"""VEXRA v31 - TITIK MASUK TUNGGAL.
  uvicorn vexra_app:app --host 127.0.0.1 --port 8000
  python vexra_v31.py --check      # registri 50 komponen + pagar + katalog data
Satu pintu: app dasar (growth, sudah memasang nexus+enterprise) + rute /v31/* + pagar ASGI."""

import os
import secrets
import logging
import sys
import time
import hmac
import hashlib
import json
import re
import threading
import vexra_v31_bersama as bersama
import vexra_v31_hampa as hampa
import importlib
import importlib.util
import urllib.request
from vexra_v31_url import buka as buka_url
import urllib.error

VERSION = "31.0.0"
PFX = next(
    (p for p in ("vexra_v31_", "vexra_v30_") if importlib.util.find_spec(p + "growth")),
    "vexra_v30_",
)
MODS = (
    "mesin",
    "blueprint",
    "kausal",
    "lanjut",
    "riset",
    "ef",
    "omega",
    "rumus",
    "omega_ide",
    "nego",
    "pomdp",
    "dinamika",
    "putusan",
    "mesin1_api",
)

#  50 komponen blueprint -> fungsi nyata
REG = [
    (1, "POMDP", ["bayes", "pomdp_plan"]),
    (2, "Active Inference", ["active_inference"]),
    (3, "Liquid ODE", ["minat"]),
    (4, "Hawkes", ["hawkes", "hawkes_fit"]),
    (5, "Mutual Info", ["info_gain", "mi_ksg"]),
    (6, "Bayesian Persuasion", ["persuasi", "persuasi_optimal"]),
    (7, "MAUT", ["maut", "maut_smaa"]),
    (8, "KL Control", ["kl_control", "lmdp_horizon"]),
    (9, "Snell", ["snell"]),
    (10, "Persistent Homology", ["persistent_homology"]),
    (11, "Rubinstein", ["rubinstein"]),
    (12, "Myerson", ["myerson"]),
    (13, "Screening", ["screening"]),
    (14, "Stackelberg", ["stackelberg"]),
    (15, "CFR", ["cfr"]),
    (16, "Double ML", ["double_ml"]),
    (17, "VCG", ["vcg"]),
    (18, "Shapley", ["shapley"]),
    (19, "Wasserstein", ["wasserstein"]),
    (20, "QUBO", ["qubo"]),
    (21, "Schrodinger", ["schrodinger"]),
    (22, "Mean-Field Games", ["mfg"]),
    (23, "Ising", ["ising"]),
    (24, "Levy Jump", ["skenario_kurs", "kalibrasi_merton", "lompatan_lee_mykland"]),
    (25, "Entropy Production", ["entropi_produksi"]),
    (26, "Percolation", ["perkolasi"]),
    (27, "Koopman", ["koopman"]),
    (28, "Marchenko-Pastur", ["marchenko_pastur"]),
    (29, "Langevin", ["langevin"]),
    (30, "Wavelet", ["wavelet"]),
    (31, "CBF", ["gerbang_cbf"]),
    (32, "HJI", ["hji"]),
    (33, "MPC", ["mpc"]),
    (34, "Sheaf", ["sheaf"]),
    (35, "Byzantine", ["byzantine"]),
    (36, "CQR", ["conformal"]),
    (37, "PSRL", ["pilih_gaya"]),
    (38, "Hedge", ["hedge"]),
    (39, "HDC/NG-RC", ["hdc"]),
    (40, "MAP-Elites", ["map_elites"]),
    (41, "NPV/CCC", ["npv", "ccc"]),
    (42, "Merton", ["merton_dd"]),
    (43, "Expected Shortfall", ["es", "es_likuiditas", "uji_kupiec", "zona_basel"]),
    (44, "Cox/Weibull", ["cox_ph", "weibull_ph"]),
    (45, "SDDP", ["sddp"]),
    (46, "Barbell", ["barbell", "barbell_cvar"]),
    (47, "Kelly", ["limit_kredit", "modal_irb", "limit_dari_riwayat", "pd_dari_riwayat"]),
    (48, "Garman-Kohlhagen", ["garman_kohlhagen"]),
    (49, "Risk Parity", ["markowitz2"]),
    (50, "Fraud Ring", ["graf_risiko", "audit_aliran"]),
]
#  MESIN-1: ditambahkan di AKHIR daftar fungsi, jadi fungsi_ke=0 (bawaan) tidak berubah
_M1 = {
    3: ["ltc"],
    15: ["cfr_kuhn"],
    18: ["shapley"],
    21: ["sinkhorn"],
    28: ["marchenko_pastur"],
    36: ["cqr"],
    37: ["psrl"],
    42: ["kmv"],
    45: ["sddp"],
    48: ["gk", "vol_implisit"],
    49: ["risk_parity"],
    50: ["cincin"],
}
REG = [(n, nama, fs + ["m1_" + f for f in _M1.get(n, [])]) for n, nama, fs in REG]
_FN, _ERR = {}, {}
#  Sumber tiap fungsi registri dikunci per modul, independen dari urutan impor.
SUMBER = {
    **dict.fromkeys(
        [
            "active_inference",
            "barbell",
            "byzantine",
            "entropi_produksi",
            "hdc",
            "hji",
            "kl_control",
            "koopman",
            "map_elites",
            "maut",
            "mfg",
            "mpc",
            "perkolasi",
            "persuasi",
            "qubo",
            "screening",
            "sddp",
            "sheaf",
            "wavelet",
        ],
        "blueprint",
    ),
    **dict.fromkeys(["hawkes_fit", "mi_ksg"], "dinamika"),
    **dict.fromkeys(["double_ml", "persistent_homology"], "kausal"),
    **dict.fromkeys(["audit_aliran", "graf_risiko", "skenario_kurs"], "lanjut"),
    **dict.fromkeys(
        [
            "barbell_cvar",
            "ccc",
            "cfr",
            "conformal",
            "cox_ph",
            "es",
            "es_likuiditas",
            "garman_kohlhagen",
            "gerbang_cbf",
            "hedge",
            "ising",
            "kalibrasi_merton",
            "langevin",
            "limit_dari_riwayat",
            "limit_kredit",
            "lompatan_lee_mykland",
            "marchenko_pastur",
            "markowitz2",
            "merton_dd",
            "modal_irb",
            "myerson",
            "npv",
            "pd_dari_riwayat",
            "rubinstein",
            "shapley",
            "snell",
            "stackelberg",
            "uji_kupiec",
            "vcg",
            "wasserstein",
            "weibull_ph",
            "zona_basel",
        ],
        "mesin",
    ),
    **dict.fromkeys(
        [
            "m1_cfr_kuhn",
            "m1_cincin",
            "m1_cqr",
            "m1_gk",
            "m1_kmv",
            "m1_ltc",
            "m1_marchenko_pastur",
            "m1_psrl",
            "m1_risk_parity",
            "m1_sddp",
            "m1_shapley",
            "m1_sinkhorn",
            "m1_vol_implisit",
        ],
        "mesin1_api",
    ),
    **dict.fromkeys(["pilih_gaya"], "omega_ide"),
    **dict.fromkeys(["pomdp_plan"], "pomdp"),
    **dict.fromkeys(["lmdp_horizon", "maut_smaa", "persuasi_optimal"], "putusan"),
    **dict.fromkeys(["bayes"], "riset"),
    **dict.fromkeys(["hawkes", "info_gain", "minat", "schrodinger"], "riset.R"),
}


def _load() -> None:
    if _FN or _ERR:
        return
    #  semua tetap diimpor: beberapa modul memasang kait saat impor
    for m in MODS:
        try:
            importlib.import_module(PFX + m)
        except Exception as e:
            _ERR[m] = repr(e)[:160]
    for nama, m in SUMBER.items():
        try:
            mod = importlib.import_module(PFX + m.removesuffix(".R"))
            _FN[nama] = (m, mod.R[nama] if m.endswith(".R") else getattr(mod, nama))
        except Exception as e:
            _ERR[nama] = repr(e)[:160]


def registry():
    _load()
    out = []
    for n, nama, fs in REG:
        miss = [f for f in fs if f not in _FN]
        out.append(
            {
                "n": n,
                "nama": nama,
                "fungsi": fs,
                "modul": [_FN[f][0] for f in fs if f in _FN],
                "status": "ok" if not miss else "hilang: " + ",".join(miss),
            }
        )
    return out


#  pagar
def _digest(s):
    return hashlib.sha256(s.encode()).digest()


def admin_keys():
    #  PREV = jendela rotasi kunci
    ks = [os.environ.get(k, "") for k in ("ADMIN_API_KEY", "ADMIN_API_KEY_PREV")]
    return [k for k in ks if len(k) >= 24]


def key_ok(k):
    if not k:
        return False
    d, ok = _digest(k), False
    for x in admin_keys():
        ok |= hmac.compare_digest(d, _digest(x))  # waktu-konstan, tanpa short-circuit
    return ok


class Bucket:
    """Ember token. Dengan `nama`, ember dibagi semua worker lewat Redis; memori dipakai bila Redis tak ada."""

    def __init__(s, rate=2.0, burst=60, nama="") -> None:
        s.r, s.b, s.t, s.l, s.nama = rate, burst, {}, threading.Lock(), nama

    def allow(s, k, now=None):
        if s.nama and now is None:
            boleh = bersama.ember(f"ember:{s.nama}:{k}", s.r, s.b)
            if boleh is not None:
                return boleh
        now = time.monotonic() if now is None else now
        with s.l:
            #  buang separuh tertua, jangan reset semua orang
            if len(s.t) >= 50000 and k not in s.t:
                for x in sorted(s.t, key=lambda x: s.t[x][1])[:25000]:
                    del s.t[x]
            tok, last = s.t.get(k, (s.b, now))
            tok = min(s.b, tok + (now - last) * s.r)
            if tok < 1:
                s.t[k] = (tok, now)
                return False
            s.t[k] = (tok - 1, now)
            return True


def sign(secret, body: bytes, ts=None):
    ts = int(ts or time.time())
    mac = hmac.new(secret.encode(), str(ts).encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def verify(secret, body: bytes, header, tol=300, now=None):
    try:
        p = dict(x.split("=", 1) for x in header.split(","))
        ts = int(p["t"])
    except Exception:
        return False
    if abs((now or time.time()) - ts) > tol:
        return False  # anti-replay
    return hmac.compare_digest(sign(secret, body, ts), f"t={ts},v1={p.get('v1', '')}")


def flag(tenant, name, default=False):
    try:
        f = json.loads(os.environ.get("FEATURE_FLAGS", "{}"))
    except Exception:
        return default
    return bool(f.get(tenant, {}).get(name, f.get("*", {}).get(name, default)))


_KERJA, _KUNCI_KERJA = [], threading.Lock()


def loop_kerja():
    """Loop terpisah untuk aplikasi (rute async, startup, tugas latar). Panggilan database yang sinkron hanya menahan
    loop ini; loop server tetap menerima koneksi, membaca badan, membatasi laju, dan menjawab healthz."""
    with _KUNCI_KERJA:
        if not _KERJA:
            _KERJA.append(asyncio.new_event_loop())
            threading.Thread(target=_KERJA[0].run_forever, name="vexra-kerja", daemon=True).start()
        return _KERJA[0]


async def di_loop_kerja(app, scope, receive, send) -> None:
    utama = asyncio.get_running_loop()

    async def di_utama(coro):
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, utama))

    async def rx():
        return await di_utama(receive())

    async def tx(m) -> None:
        await di_utama(send(m))

    await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(app(scope, rx, tx), loop_kerja()))


#  pagar ASGI murni, tanpa dependensi
def host_sah(host):
    izin = [x.strip().lower() for x in os.environ.get("ALLOWED_HOSTS", "").split(",") if x.strip()]
    return not izin or host.split(":")[0].lower() in izin


class Perisai:
    """Blokir IP yang berulang kali gagal autentikasi; durasi berlipat (maks 24 jam). Bersama lewat Redis."""

    def __init__(s, batas=20, jendela=600, dasar=900) -> None:
        s.batas, s.jendela, s.dasar, s.d, s.l = batas, jendela, dasar, {}, threading.Lock()

    def terkunci(s, ip, now=None):
        if now is None and bersama.sisa(f"blokir:{ip}"):
            return True
        x = s.d.get(ip)
        return bool(x) and x[2] > (time.monotonic() if now is None else now)

    def gagal(s, ip, now=None) -> None:
        if now is None and bersama.blokir_gagal(ip, s.batas, s.jendela, s.dasar):
            return
        now = time.monotonic() if now is None else now
        with s.l:
            if len(s.d) >= 50000 and ip not in s.d:
                for k in sorted(s.d, key=lambda k: s.d[k][1])[:25000]:
                    del s.d[k]
            n, awal, sampai, kali = s.d.get(ip, (0, now, 0, 0))
            if now - awal > s.jendela:
                n, awal = 0, now
            n += 1
            if n >= s.batas:
                sampai, kali, n = now + min(86400, s.dasar * 2**kali), kali + 1, 0
            s.d[ip] = (n, awal, sampai, kali)


LOG = logging.getLogger("vexra.akses")
if not LOG.handlers:  # satu baris JSON per permintaan ke stderr
    LOG.addHandler(logging.StreamHandler())
    LOG.setLevel(logging.INFO)
    LOG.propagate = False


def jejak_id(traceparent: str) -> str:
    """trace-id dari header W3C Trace Context; baru bila tidak ada atau tidak sah."""
    m = re.fullmatch(r"00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}", traceparent)
    return m[1] if m and m[1].strip("0") and m[2].strip("0") else secrets.token_hex(16)


def jalur_aman(path: str) -> str:
    """Token, nomor telepon, dan ID di jalur disamarkan; query string tidak pernah dicatat."""
    return re.sub(r"[^/]{20,}|[^/]*\d{5,}[^/]*", ":id", path)[:200]


class Guarded:
    def __init__(s, app, max_body=2_000_000, rate=2.0, burst=60) -> None:
        #  wk: batas longgar khusus webhook (Meta/hub datang dari sedikit IP)
        s.app, s.max, s.bk, s.wk = app, max_body, Bucket(rate, burst, "api"), Bucket(50.0, 500, "wa")
        s.ban = Perisai()

    async def __call__(s, scope, receive, send):
        if scope["type"] != "http":
            #  lifespan: tugas latar lahir di loop kerja
            return await di_loop_kerja(s.app, scope, receive, send)
        h = {k.decode().lower(): v.decode("latin1") for k, v in scope["headers"]}
        ip = (scope.get("client") or ("?",))[0]
        path = scope["path"]
        tid, mulai, kirim = jejak_id(h.get("traceparent", "")), time.monotonic(), send

        def catat(level, **isi) -> None:
            LOG.log(level, json.dumps({"trace_id": tid, "metode": scope.get("method"), "jalur": jalur_aman(path),
                                       "ms": round((time.monotonic() - mulai) * 1000, 1), **isi}))

        async def send(m) -> None:
            if m["type"] == "http.response.start":
                st = m.get("status", 200)
                m = {**m, "headers": [*m.get("headers", []), (b"x-request-id", tid.encode())]}
                catat(logging.ERROR if st >= 500 else logging.INFO, status=st)
                hampa.catat(ip, jalur_aman(path), st)
            await kirim(m)

        async def deny(code, msg) -> None:
            b = json.dumps({"detail": msg}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": code,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(b)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": b})

        if os.environ.get("SAFE_MODE") == "1" and path not in ("/v31/healthz", "/v31/readyz"):
            return await deny(503, "SAFE_MODE aktif")
        #  kunci pembatas = IP saja: header x-api-key dikendalikan penyerang
        #  Meta datang dari sedikit IP; tanda tangan diperiksa rutenya
        wa = path.startswith("/webhook/")
        batas = max(s.max, 12 << 20) if wa else s.max
        #  panggilan Redis sinkron: jangan menahan loop server
        async def cek(f, *a):
            return await asyncio.to_thread(f, *a) if bersama.aktif() else f(*a)

        if not await cek((s.wk if wa else s.bk).allow, ip):
            return await deny(429, "terlalu banyak permintaan")
        if not host_sah(h.get("host", "")) and path != "/v31/healthz":
            return await deny(421, "host tidak dikenal")
        if not wa and await cek(s.ban.terkunci, ip):
            return await deny(429, "diblokir sementara")
        cl = h.get("content-length", "0")
        if not (cl.isascii() and cl.isdigit()):
            return await deny(400, "content-length tidak valid")
        if int(cl) > batas:
            return await deny(413, "badan terlalu besar")
        #  hitung byte nyata (chunked tanpa content-length)
        pesan, total = [], 0
        while True:
            m = await receive()
            pesan.append(m)
            total += len(m.get("body", b""))
            if total > batas:
                return await deny(413, "badan terlalu besar")
            if m["type"] != "http.request" or not m.get("more_body"):
                break

        async def rcv():
            return pesan.pop(0) if pesan else await receive()

        async def snd(m) -> None:
            if m["type"] == "http.response.start":
                m = dict(m)
                st = m.get("status", 200)
                if not wa and (st in (401, 403) or (st == 400 and path.endswith("/login"))):
                    await cek(s.ban.gagal, ip)
                hd = [x for x in m.get("headers", []) if x[0].lower() not in (b"server",)]
                hd += [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"strict-transport-security", b"max-age=63072000; includeSubDomains"),
                    (b"permissions-policy", (b"camera=(self)" if path == "/app/pos" else b"camera=()")
                     + b", microphone=(), geolocation=(), payment=()"),
                    (b"cross-origin-opener-policy", b"same-origin"),
                    (b"cross-origin-resource-policy", b"same-origin"),
                    (b"x-vexra-version", VERSION.encode()),
                ]
                if not any(x[0].lower() == b"cache-control" for x in hd):
                    hd.append((b"cache-control", b"no-store"))
                m["headers"] = hd
            await send(m)

        if path == "/v31/healthz":
            return await s.app(scope, rcv, snd)  # tanpa database: tetap di loop server
        try:
            await di_loop_kerja(s.app, scope, rcv, snd)
        except Exception as e:
            catat(logging.ERROR, galat=type(e).__name__)  # tanpa pesan: bisa memuat data pelanggan
            raise


#  katalog data global GRATIS (kunci opsional di env)
FEEDS = {
    "worldbank_gdp": (
        "Bank Dunia: PDB semua negara",
        "https://api.worldbank.org/v2/country/all/indicator/NY.GDP.MKTP.CD?format=json&per_page=400&mrnev=1",
        86400,
    ),
    "worldbank_pop": (
        "Bank Dunia: populasi",
        "https://api.worldbank.org/v2/country/all/indicator/SP.POP.TOTL?format=json&per_page=400&mrnev=1",
        86400,
    ),
    "imf_growth": (
        "IMF DataMapper: pertumbuhan PDB riil",
        "https://www.imf.org/external/datamapper/api/v1/NGDP_RPCH",
        86400,
    ),
    "fx_ecb": ("Kurs ECB via Frankfurter", "https://api.frankfurter.app/latest?from={base}", 3600),
    "countries": (
        "REST Countries: negara, mata uang",
        "https://restcountries.com/v3.1/all?fields=cca2,name,currencies,region",
        604800,
    ),
    "comtrade_preview": (
        "UN Comtrade pratinjau publik",
        "https://comtradeapi.un.org/public/v1/preview/C/A/HS?reporterCode={code}&period={year}&cmdCode=TOTAL&flowCode=X",
        86400,
    ),
    "uk_tariff": (
        "Tarif UK per kode HS",
        "https://www.trade-tariff.service.gov.uk/api/v2/commodities/{hs10}",
        86400,
    ),
    "gleif_lei": (
        "GLEIF: pencarian LEI badan hukum",
        "https://api.gleif.org/api/v1/lei-records?filter[entity.legalName]={q}&page[size]=5",
        3600,
    ),
    "ofac_sdn": (
        "OFAC SDN (CSV besar)",
        "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN.CSV",
        43200,
    ),
    "eu_sanctions": (
        "Daftar sanksi UE (butuh token gratis EU_SANCTIONS_TOKEN)",
        "https://webgate.ec.europa.eu/fsd/fsf/public/files/csvFullSanctionsList_1_1/content?token={token}",
        43200,
    ),
    "ted_search": (
        "TED: tender UE (POST, lihat modul growth)",
        "https://api.ted.europa.eu/v3/notices/search",
        3600,
    ),
    "openmeteo": (
        "Open-Meteo: cuaca untuk logistik",
        "https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&daily=precipitation_sum",
        3600,
    ),
}
import asyncio

_PARAM = re.compile(r"^[A-Za-z0-9 ._,\-]{1,64}$")
_CACHE = {}


def fetch(fid, params=None, retries=2):
    if fid not in FEEDS:
        raise KeyError("sumber tidak dikenal")
    nama, url, ttl = FEEDS[fid]
    params = dict(params or {})
    if fid == "eu_sanctions":
        params["token"] = os.environ.get("EU_SANCTIONS_TOKEN", "")
    for k, v in params.items():
        if not _PARAM.match(str(v)):
            raise ValueError("parameter tidak valid: " + k)
    try:
        url = url.format(**{k: urllib.request.quote(str(v), safe="") for k, v in params.items()})
    except KeyError as e:
        raise ValueError("parameter kurang: %s" % e) from e
    c = _CACHE.get(url)
    if c and time.time() - c[0] < ttl:
        return {"cache": True, "data": c[1]}
    last = None
    for i in range(retries + 1):
        try:
            with buka_url(
                urllib.request.Request(url, headers={"User-Agent": "vexra/31"}), 20
            ) as r:
                raw = r.read(8_000_000)
            try:
                data = json.loads(raw)
            except Exception:
                data = {"bytes": len(raw), "head": raw[:3000].decode("utf8", "replace")}
            _CACHE[url] = (time.time(), data)
            return {"cache": False, "data": data}
        except Exception as e:
            last = e
            time.sleep(0.5 * (2**i))
    if c:
        #  jatuh ke cache lama saat sumber mati
        return {"cache": True, "stale": True, "data": c[1]}
    raise RuntimeError("sumber gagal: %r" % last)


def aman_json(x):
    """numpy/tuple -> tipe JSON asli (default=str lama mengubah array jadi teks)."""
    if hasattr(x, "tolist"):
        x = x.tolist()
    if isinstance(x, dict):
        return {str(k): aman_json(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [aman_json(v) for v in x]
    if isinstance(x, float) and (x != x or x in (float("inf"), float("-inf"))):
        return None
    return x if isinstance(x, (str, int, float, bool, type(None))) else str(x)


def jalankan(n, body):
    """Validasi + eksekusi satu komponen. Mengembalikan (status, isi)."""
    _load()
    row = next((x for x in REG if x[0] == n), None)
    if not row:
        return 404, "komponen 1..50"
    if not isinstance(body, dict):
        return 422, "badan harus objek JSON"
    i, a, k = body.get("fungsi_ke", 0), body.get("args", []), body.get("kwargs", {})
    if type(i) is not int or not 0 <= i < len(row[2]):
        return 422, "fungsi_ke 0..%d" % (len(row[2]) - 1)
    if not isinstance(a, list) or not isinstance(k, dict):
        return 422, "args harus daftar, kwargs harus objek"
    if row[2][i] not in _FN:
        return 501, "fungsi tidak ada: " + row[2][i]
    try:
        return 200, aman_json(_FN[row[2][i]][1](*a, **k))
    except (TypeError, ValueError, KeyError, IndexError, ArithmeticError) as e:
        return 422, str(e)[:200]


#  app
def build(base):
    from fastapi import APIRouter, Header, HTTPException, Request

    r = APIRouter(prefix="/v31")

    def need(k) -> None:
        if not admin_keys():
            raise HTTPException(503, "ADMIN_API_KEY belum diisi (min 24 karakter)")  # gagal-tutup
        if not key_ok(k):
            raise HTTPException(401, "kunci tidak sesuai")

    @r.get("/healthz")
    def healthz():
        return {"ok": True, "versi": VERSION}

    @r.get("/readyz")
    def readyz():
        reg = registry()
        bad = [x["n"] for x in reg if x["status"] != "ok"]
        #  detail error modul tidak dibuka tanpa kunci
        res = {
            "versi": VERSION,
            "kunci": bool(admin_keys()),
            "komponen_ok": len(reg) - len(bad),
            "komponen_hilang": bad,
        }
        if not res["kunci"] or bad:
            raise HTTPException(503, res)
        return res

    @r.get("/registry")
    def reg(x_api_key: str = Header(None)):
        need(x_api_key)
        return registry()

    @r.post("/blueprint/{n}")
    async def run(n: int, req: Request, x_api_key: str = Header(None)):
        need(x_api_key)
        try:
            body = await req.json()
        except ValueError as err:
            raise HTTPException(422, "JSON tidak valid") from err
        #  hitungan berat tidak memblokir server
        kode, isi = await asyncio.to_thread(jalankan, n, body)
        if kode != 200:
            raise HTTPException(kode, isi)
        return {"n": n, "hasil": isi}

    @r.get("/hampa")
    def laporan_hampa(x_api_key: str = Header(None), jam: float = 1.0):
        need(x_api_key)
        return hampa.laporan(min(max(jam, 0.1), 24.0))

    @r.get("/hampa/gladi")
    def gladi_hampa(x_api_key: str = Header(None)):
        need(x_api_key)
        return hampa.gladi()

    @r.post("/hampa/label")
    def label_hampa(sumber: str, serangan: bool, x_api_key: str = Header(None)):
        need(x_api_key)
        try:
            return hampa.tandai(sumber, serangan)
        except KeyError as err:
            raise HTTPException(404, "sumber tidak ada di 24 jam terakhir") from err

    @r.post("/hampa/segel")
    def segel_hampa(x_api_key: str = Header(None)):
        need(x_api_key)
        return hampa.segel()

    @r.get("/hampa/bukti/{indeks}")
    def bukti_hampa(indeks: int, n_lama: int = 0, x_api_key: str = Header(None)):
        need(x_api_key)
        try:
            return hampa.bukti(indeks, n_lama)
        except ValueError as err:
            raise HTTPException(404, str(err)) from err

    @r.get("/feeds")
    def feeds(x_api_key: str = Header(None)):
        need(x_api_key)
        return {k: {"nama": v[0], "ttl": v[2]} for k, v in FEEDS.items()}

    @r.post("/feeds/{fid}")
    async def feed(fid: str, req: Request, x_api_key: str = Header(None)):
        need(x_api_key)
        try:
            body = await req.json()
            params = body.get("params", {}) if isinstance(body, dict) else None
            if not isinstance(params, dict):
                raise ValueError("params harus objek")
            return await asyncio.to_thread(fetch, fid, params)  # tidak memblokir event loop
        except KeyError as err:
            raise HTTPException(404, "sumber tidak dikenal") from err
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except RuntimeError as e:
            raise HTTPException(502, str(e)) from e

    base.include_router(r)
    return Guarded(
        base,
        rate=float(os.environ.get("V31_RATE", "10")),
        burst=int(os.environ.get("V31_BURST", "120")),
    )


def __getattr__(nama):  # uvicorn vexra_app:app = pintu yang sama
    if nama == "app":
        import vexra_app

        return vexra_app.app
    raise AttributeError(nama)


def selftest():
    reg = registry()
    ok = sum(x["status"] == "ok" for x in reg)
    print(
        f"registri: {ok}/50 komponen terhubung",
        {x["n"]: x["status"] for x in reg if x["status"] != "ok"} or "",
    )
    b = Bucket(1, 3)
    assert [b.allow("a", 0) for _ in range(4)] == [True, True, True, False] and b.allow("a", 2)
    s = sign("rahasia", b"{}", 1000)
    assert (
        verify("rahasia", b"{}", s, now=1100)
        and not verify("rahasia", b"{}", s, now=2000)
        and not verify("x", b"{}", s, now=1100)
    )
    os.environ["ADMIN_API_KEY"] = "k" * 24
    assert key_ok("k" * 24) and not key_ok("k" * 23) and not key_ok("")
    os.environ["FEATURE_FLAGS"] = '{"*":{"b":true},"t1":{"b":false}}'
    assert flag("t2", "b") and not flag("t1", "b")
    assert all(v[1].startswith("https://") for v in FEEDS.values())
    try:
        fetch("fx_ecb", {"base": "../x"})
        assert False
    except ValueError:
        pass
    print("tes pagar: lulus")
    return ok


if __name__ == "__main__":
    if "--check" in sys.argv or "--selftest" in sys.argv:
        sys.exit(0 if selftest() == 50 else 1)
    print(__doc__)

