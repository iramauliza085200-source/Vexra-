"""Pusat Komando: kontrak/PJB dengan tanda tangan ganda, hold 24 jam, dan hash HMAC bukti-ubah.
Memakai erp.API/READS seperti lapisan enterprise dan growth; logika lama tidak diubah. Dipasang di vexra_app.susun().
`tren`: omzet, laba, dan kas konsolidasi per bulan untuk kartu KPI. consolidate() memberi saldo KUMULATIF s/d akhir periode, jadi angka bulanan
adalah selisih dua periode berurutan; bila kurs salah satunya tidak ada hasilnya None (tidak menebak)."""

import hashlib
import hmac
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from vexra_v31_url import buka as buka_url

HOLD_DETIK = 24 * 3600
JUMLAH_BULAN = 6  # baris bulanan pada `tren` (butuh JUMLAH_BULAN + 1 saldo kumulatif)
SKEMA = """CREATE TABLE IF NOT EXISTS kontrak_ttd(tender TEXT, nama TEXT, at TEXT, PRIMARY KEY(tender, nama));
CREATE TABLE IF NOT EXISTS kontrak_hold(tender TEXT PRIMARY KEY, sampai DOUBLE PRECISION, oleh TEXT, alasan TEXT);"""


def status_dual(penanda, hold_sampai, sekarang) -> str:
    """Hold aktif mengalahkan semuanya; dua orang BERBEDA (huruf besar/kecil diabaikan) = Dual-Signed."""
    if hold_sampai and hold_sampai > sekarang:
        return "HOLD_24H"
    n = len({str(x).strip().lower() for x in penanda})
    return "DUAL-SIGNED" if n >= 2 else "PENDING %d/2" % n


def stempel(kunci: bytes, baris: dict) -> str:
    if not kunci:
        return "KUNCI_BELUM_DIISI"
    return hmac.new(
        kunci, json.dumps(baris, sort_keys=True, default=str).encode(), hashlib.sha256
    ).hexdigest()


def periode_mundur(akhir: str, n: int) -> list:
    """n periode YYYY-MM berurutan naik, berakhir di `akhir`."""
    y, m, hasil = int(akhir[:4]), int(akhir[5:7]), []
    for _ in range(n):
        hasil.append("%04d-%02d" % (y, m))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return hasil[::-1]


def ringkas(saldo, jenis) -> dict:
    """Baris konsolidasi [kode, nama, nilai] (debit positif, kumulatif) -> omzet, laba, kas kumulatif. jenis: kode akun -> R/X/A/L/E."""
    omzet = -sum(n for k, _, n in saldo if jenis.get(k) == "R")
    beban = sum(n for k, _, n in saldo if jenis.get(k) == "X")
    return {
        "omzet": round(omzet, 2),
        "laba": round(omzet - beban, 2),
        "kas": round(sum(n for k, _, n in saldo if k == "1000"), 2),
    }


def bulanan(titik) -> list:
    """titik: [(periode, kumulatif atau None)] naik. Tiap baris = selisih dua titik berurutan; kas = saldo akhir periode."""
    hasil = []
    for (_, a), (p, b) in zip(titik, titik[1:]):
        ada = a is not None and b is not None
        hasil.append(
            {
                "periode": p,
                "omzet": round(b["omzet"] - a["omzet"], 2) if ada else None,
                "laba": round(b["laba"] - a["laba"], 2) if ada else None,
                "kas": b["kas"] if b else None,
            }
        )
    return hasil


def perubahan(kini, lalu):
    """Persen perubahan; None bila ada yang kosong atau pembanding nol."""
    return (
        None
        if kini is None or lalu is None or lalu == 0
        else round((kini - lalu) / abs(lalu) * 100, 1)
    )


def marjin(b):
    return (
        None
        if not b or not b.get("omzet") or b.get("laba") is None
        else b["laba"] / b["omzet"] * 100
    )


def banding(seri) -> dict:
    """Bulan LENGKAP terakhir lawan sebelumnya. Bulan berjalan belum penuh, jadi tidak ikut dibandingkan."""
    kosong = {"bulan": None, "pembanding": None, "omzet": None, "marjin_pt": None, "kas": None}
    if len(seri) < 3:
        return kosong
    a, b = seri[-3], seri[-2]
    m1, m0 = marjin(b), marjin(a)
    return {
        "bulan": b["periode"],
        "pembanding": a["periode"],
        "omzet": perubahan(b["omzet"], a["omzet"]),
        "marjin_pt": None if m1 is None or m0 is None else round(m1 - m0, 1),
        "kas": None if b["kas"] is None or a["kas"] is None else round(b["kas"] - a["kas"], 2),
    }


SELAT_URL = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Chokepoints_Data/FeatureServer/0/query"
#  dicocokkan (LIKE) dengan kolom portname IMF PortWatch
SELAT_NAMA = {"HRM": "Hormuz", "BAM": "Mandeb", "SUZ": "Suez", "MLC": "Malacca"}
#  normal = rata-rata harian 2025, sebelum perang 28 Feb 2026
SELAT_TTL, SELAT_JENDELA, TAHUN_NORMAL = 6 * 3600, 7, "2025"
_SELAT = {"at": 0.0, "isi": None, "jalan": False}


def harian_selat(baris):
    """Atribut PortWatch -> (nama, {hari: n_total}) untuk pelabuhan dengan baris terbanyak. Satu-satunya pembaca baris PortWatch."""
    nama = max({r["portname"] for r in baris}, key=lambda n: sum(r["portname"] == n for r in baris))
    return nama, {
        time.strftime("%Y-%m-%d", time.gmtime(r["date"] / 1000)): float(r["n_total"])
        for r in baris
        if r["portname"] == nama and r.get("n_total") is not None and r.get("date") is not None
    }


def normal_selat(h, tahun=TAHUN_NORMAL):
    """Rata-rata harian `tahun` (minimal 300 hari); kurang = None. Satu-satunya definisi 'normal'."""
    n = [x for d, x in h.items() if d.startswith(tahun)]
    return sum(n) / len(n) if len(n) >= 300 else None


def hitung_selat(baris, jendela=SELAT_JENDELA, tahun=TAHUN_NORMAL):
    """baris: atribut PortWatch {portname, date (ms UTC), n_total}. normal = rata-rata harian `tahun` (minimal 300 hari); kini = rata-rata
    `jendela` hari terakhir. Data kurang: None (tidak menebak)."""
    if not baris:
        return None
    nama, h = harian_selat(baris)
    hari, b = sorted(h), normal_selat(h, tahun)
    if b is None or len(hari) < jendela:
        return None
    kini = sum(h[x] for x in hari[-jendela:]) / jendela
    return {
        "nama": nama,
        "n": round(kini, 1),
        "b": round(b, 1),
        "p": round(kini / b, 4) if b else None,
        "sampai": hari[-1],
    }


def _unduh(url):
    with buka_url(urllib.request.Request(url, headers={"User-Agent": "vexra-komando"}), 8) as r:
        return json.loads(r.read().decode("utf-8"))


def ambil_selat(kode, buka=None):
    """Satu selat dari IMF PortWatch (Daily_Chokepoints_Data; maks 1000 baris per panggilan, urut terbaru dulu). `buka(url)` untuk uji."""
    galat = None
    for batas in ("timestamp '%s-01-01 00:00:00'", "DATE '%s-01-01'"):
        q = urllib.parse.urlencode(
            {
                "where": "portname LIKE '%%%s%%' AND date >= %s"
                % (SELAT_NAMA[kode], batas % TAHUN_NORMAL),
                "outFields": "portname,date,n_total",
                "orderByFields": "date DESC",
                "resultRecordCount": 1000,
                "f": "json",
            }
        )
        try:
            buka_url = buka or _unduh
            j = buka_url(SELAT_URL + "?" + q)
            if j.get("error"):
                raise ValueError("PortWatch: " + str(j["error"].get("message", ""))[:100])
            if j.get("features"):
                hasil = [f["attributes"] for f in j["features"]]
                #  halaman penuh: masih ada baris lebih lama
                while len(j["features"]) >= 1000 and len(hasil) < 20000:
                    j = buka_url(SELAT_URL + "?" + q + "&resultOffset=%d" % len(hasil))
                    hasil += [f["attributes"] for f in j.get("features") or ()]
                return hasil
        except Exception as e:
            galat = e
    raise galat or ValueError("PortWatch: tidak ada data untuk " + SELAT_NAMA[kode])


def selat_segarkan(buka=None) -> dict:
    from concurrent.futures import ThreadPoolExecutor

    def satu(k):
        try:
            return k, hitung_selat(ambil_selat(k, buka)) or {"galat": "data PortWatch tidak cukup"}
        except Exception as e:
            return k, {"galat": str(e)[:160]}

    with ThreadPoolExecutor(len(SELAT_NAMA)) as ex:
        hasil = dict(ex.map(satu, SELAT_NAMA))
    return {
        "sumber": "IMF PortWatch (UN Global Platform, AIS)",
        "diambil": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "normal": "rata-rata harian " + TAHUN_NORMAL,
        "jendela_hari": SELAT_JENDELA,
        "selat": hasil,
    }


def _selat_isi(h) -> None:
    _SELAT["isi"] = h
    #  gagal total: coba lagi 5 menit
    _SELAT["at"] = (
        time.time()
        if any("galat" not in x for x in h["selat"].values())
        else time.time() - SELAT_TTL + 300
    )


def _selat_latar() -> None:
    if _SELAT["jalan"]:
        return
    _SELAT["jalan"] = True
    try:
        _selat_isi(selat_segarkan())
    except Exception:
        pass
    finally:
        _SELAT["jalan"] = False


_HARIAN = {"at": 0.0, "isi": None}


def selat_harian(buka=None):
    """Baris harian PortWatch mentah semua selat ({kode: baris}, {kode: galat}), cache SELAT_TTL. Dipakai Wargame; sumber data sama dengan `selat`."""
    from concurrent.futures import ThreadPoolExecutor

    if _HARIAN["isi"] is not None and time.time() - _HARIAN["at"] < SELAT_TTL and not buka:
        return _HARIAN["isi"]

    def satu(k):
        try:
            return k, ambil_selat(k, buka), None
        except Exception as e:
            return k, None, str(e)[:160]

    with ThreadPoolExecutor(len(SELAT_NAMA)) as ex:
        h = list(ex.map(satu, SELAT_NAMA))
    isi = ({k: b for k, b, g in h if b}, {k: g for k, b, g in h if g})
    if isi[0] and not buka:
        _HARIAN.update(at=time.time(), isi=isi)
    return isi


def rasio_dari_baris(per_selat):
    """{kode: baris PortWatch} -> ({kode: {hari: rasio 7-hari/normal}}, {kode: alasan dilewati}). Selat tanpa normal 2025 yang cukup dilewati, tidak ditebak."""
    import vexra_v31_wargame as W

    rasio, lewat = {}, {}
    for k, baris in per_selat.items():
        h = harian_selat(baris)[1]
        b = normal_selat(h)
        if b is None:
            lewat[k] = "normal %s kurang dari 300 hari" % TAHUN_NORMAL
            continue
        r = W.rasio_7hari(h, b)
        if r:
            rasio[k] = r
    return rasio, lewat


def _angka(x, nama, lo, hi, tipe=float):
    try:
        v = tipe(x)
    except (TypeError, ValueError) as err:
        raise ValueError(nama + " harus angka") from err
    if not lo <= v <= hi:
        raise ValueError("%s harus di antara %s dan %s" % (nama, lo, hi))
    return v


def parameter_wargame(d, hari_bayar_asal):
    """Validasi masukan aksi wargame. ValueError = masukan salah (diubah jadi erp.Bad oleh pemanggil)."""
    horizon = _angka(d.get("horizon", 120), "horizon", 30, 365, int)
    jalur = {}
    for i, per in (d.get("jalur") or {}).items():
        jalur[str(i)[:64]] = {
            str(k).upper()[:4]: (None if a is None else _angka(a, "hari jalur pengganti", 0, 120))
            for k, a in (per or {}).items()
        }
    kj = d.get("kejutan") or {}
    return {
        "n": _angka(d.get("n", 10000), "n", 1000, 50000, int),
        "horizon": horizon,
        "seed": _angka(d.get("seed", 1), "seed", 0, 2**31, int),
        "ambang_tutup": _angka(d.get("ambang_tutup", 0.5), "ambang_tutup", 0.05, 0.95),
        "hari_lewat": _angka(d.get("hari_lewat", 14), "hari_lewat", 0, horizon, int),
        "hari_bayar": _angka(d.get("hari_bayar", hari_bayar_asal), "hari_bayar", 0, 365, int),
        "hari_biaya": _angka(d.get("hari_biaya", 0), "hari_biaya", 0, horizon, int),
        "alpha": _angka(d.get("alpha", 0.05), "alpha", 0.01, 0.25),
        "jalur": jalur,
        "kejutan": {
            "batal": {str(i)[:64]: str(a)[:40] for i, a in (kj.get("batal") or {}).items()},
            "kurs": {
                str(m).upper()[:3]: _angka(x, "guncangan kurs", -2, 2)
                for m, x in (kj.get("kurs") or {}).items()
            },
            "selat_tutup": {
                str(k).upper()[:4]: _angka(x, "hari tutup", 0, horizon, int)
                for k, x in (kj.get("selat_tutup") or {}).items()
            },
        },
        "biaya_lindung": None
        if d.get("biaya_lindung") is None
        else {
            str(m).upper()[:3]: _angka(x, "biaya lindung", 0, 100)
            for m, x in d["biaya_lindung"].items()
        },
    }


def attach() -> None:
    import vexra_v31_enterprise as ent
    import vexra_v31_erp as erp

    if "tenders" not in erp.API:
        raise SystemExit("komando: lapisan enterprise belum terpasang")
    v = ent.v
    v._db.executescript(SKEMA)
    kunci = (os.getenv("AUDIT_HMAC_KEY") or os.getenv("ADMIN_API_KEY") or "").encode()
    asal = os.getenv("VEXRA_ASAL", "ID").upper()

    def cari(d, u):
        tid = erp.text(d.get("id"), 64)
        t = next((x for x in ent.a_tenders({}, u) if x["id"] == tid), None)
        if not t:
            raise erp.Bad("kontrak tidak ditemukan")
        return tid, t

    def kontrak(d, u):
        ttd, hold = (
            {},
            {r["tender"]: r["sampai"] for r in erp.all_("SELECT tender,sampai FROM kontrak_hold")},
        )
        for r in erp.all_("SELECT tender,nama FROM kontrak_ttd ORDER BY at, nama"):
            ttd.setdefault(r["tender"], []).append(r["nama"])
        now, hasil = time.time(), []
        for t in ent.a_tenders({}, u):
            #  laba dalam mata uang dasar: pembagi juga harus mata uang dasar
            nilai, laba, nama = float(t.get("nilai_basis") or 0), t["laba"], ttd.get(t["id"], [])
            baris = dict(
                t,
                asal=asal,
                ttd=nama,
                hold_sampai=hold.get(t["id"]) or 0,
                dual=status_dual(nama, hold.get(t["id"]), now),
                margin_persen=round(float(laba) / nilai * 100, 2)
                if laba is not None and nilai
                else None,
            )
            hasil.append(dict(baris, hash_hmac=stempel(kunci, baris)))
        return hasil

    def tanda_tangan(d, u):
        tid, t = cari(d, u)
        if t["status"] == "GUGUR":
            raise erp.Bad("kontrak gugur tidak boleh ditandatangani: " + str(t["sebab"]))
        h = v.sql("SELECT sampai FROM kontrak_hold WHERE tender=%s", (tid,)).fetchone()
        if h and h["sampai"] > time.time():
            raise erp.Bad("kontrak sedang hold 24 jam")
        n = v.sql(
            "INSERT INTO kontrak_ttd VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
            (tid, u["name"], time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())),
        ).rowcount
        return "tanda tangan dicatat" if n else "anda sudah menandatangani kontrak ini"

    def tahan(d, u):
        tid, _ = cari(d, u)
        v.sql(
            "INSERT INTO kontrak_hold VALUES(%s,%s,%s,%s) ON CONFLICT (tender) DO UPDATE SET sampai=excluded.sampai, oleh=excluded.oleh, alasan=excluded.alasan",
            (tid, time.time() + HOLD_DETIK, u["name"], erp.text(d.get("alasan"), 200)),
        )
        return "kontrak ditahan 24 jam"

    def lepas(d, u):
        tid, _ = cari(d, u)
        v.sql("DELETE FROM kontrak_hold WHERE tender=%s", (tid,))
        return "hold dilepas"

    jenis = {a: k for a, (_, k) in erp.ACCOUNTS.items()}

    def tren(d, u):
        sekarang, titik = v.period(), []
        for p in periode_mundur(v.period(), JUMLAH_BULAN + 1):
            try:
                titik.append((p, ringkas(ent.consolidate(p)["saldo"], jenis)))
            #  kurs periode itu tidak ada: dikosongkan, tidak ditebak
            except erp.Bad:
                titik.append((p, None))
        seri = bulanan(titik)
        return {
            "mata_uang": ent.BASE,
            "periode": sekarang,
            "sampai": ent.month_end(sekarang),
            "seri": seri,
            "banding": banding(seri),
        }

    def wargame(d, u):
        """#47 Wargame: kalibrasi dari kurs perusahaan (ent_fx) + arus selat nyata (PortWatch), lalu Monte Carlo kas. Ditolak bila data kurang; tidak menebak."""
        import inspect
        import vexra_v31_wargame as W
        from vexra_global import saring

        try:
            q = parameter_wargame(d, inspect.signature(saring).parameters["hari_bayar"].default)
        except ValueError as e:
            raise erp.Bad(str(e)) from e
        tender = ent.a_tenders({}, u)
        aktif = [t for t in tender if t["status"] != "GUGUR" and t.get("nilai_basis") is not None]
        asing = sorted({t["mata_uang"] for t in aktif if t["mata_uang"] != ent.BASE})
        awal = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 3 * 365 * 86400))
        riwayat = {
            m: [
                (r["day"], r["rate"])
                for r in erp.all_(
                    "SELECT day,rate FROM ent_fx WHERE currency=%s AND day>=%s ORDER BY day",
                    (m, awal),
                )
            ]
            for m in asing
        }
        baris, gagal = selat_harian()
        rasio, lewat = rasio_dari_baris(baris)
        try:
            kal, sampai = W.kalibrasi(riwayat, rasio)
            kas0 = ringkas(ent.consolidate(v.period())["saldo"], jenis)["kas"]
            model = W.bangun_model(
                tender, kas0, erp.today(), q["jalur"], ent.BASE, q["hari_bayar"], q["hari_biaya"]
            )
            model["catatan"] += [
                "selat %s di pemetaan kontrak tidak punya seri PortWatch: dilewati" % k
                for k in sorted(
                    {k for j in q["jalur"].values() for k in j} - set(kal["selat"]["kode"])
                )
            ]
            lap = W.jalankan(
                model,
                kal,
                q["n"],
                q["horizon"],
                q["seed"],
                q["ambang_tutup"],
                q["hari_lewat"],
                q["kejutan"],
                q["alpha"],
                q["biaya_lindung"],
                erp.today(),
                sampai,
            )
        except W.DataKurang as e:
            raise erp.Bad("data tidak cukup untuk wargame: %s" % e) from e
        lap["sumber"] = {
            "kurs": "tabel ent_fx perusahaan (kolom src menyebut asalnya), 3 tahun terakhir",
            "selat": "IMF PortWatch (UN Global Platform, AIS), rasio 7-hari terhadap rata-rata harian "
            + TAHUN_NORMAL,
            "kas_awal": "saldo kas konsolidasi akun 1000, %s" % ent.BASE,
            "selat_gagal": dict(gagal, **lewat),
            "mata_uang_dasar": ent.BASE,
        }
        return lap

    def selat(d, u):
        if _SELAT["isi"] is None:
            #  panggilan pertama: tunggu (pemanasan latar belum selesai)
            _selat_isi(selat_segarkan())
        elif time.time() - _SELAT["at"] > SELAT_TTL and not _SELAT["jalan"]:
            #  basi: kirim yang ada, segarkan di latar
            threading.Thread(target=_selat_latar, daemon=True).start()
        return _SELAT["isi"]

    if os.getenv("VEXRA_SELAT", "1") != "0":
        #  hangatkan cache sebelum dasbor pertama dibuka
        threading.Thread(target=_selat_latar, daemon=True).start()

    erp.daftarkan_aksi(
        {
            "selat": ("report", selat),
            "tren": ("report", tren),
            "kontrak": ("mkt", kontrak),
            "kontrak_ttd": ("gl", tanda_tangan),
            "kontrak_hold": ("mkt", tahan),
            "kontrak_lepas": ("owner", lepas),
            "wargame": ("report", wargame),
        },
        baca={"kontrak", "tren", "selat", "wargame"},
    )
    import vexra_v31_privat

    vexra_v31_privat.daftar(erp, v)
    import vexra_v31_saksi

    vexra_v31_saksi.daftar(erp, v)
    import vexra_v31_suplai

    vexra_v31_suplai.daftar(erp, v)

