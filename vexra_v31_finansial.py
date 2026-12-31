"""Mesin keputusan deal lintas negara memakai data resmi (Frankfurter, World Bank).
Cek data asli: python vexra_v31_finansial.py MY ID VN
Pengali risiko negara, recovery dan biaya LC adalah ASUMSI: ganti dengan angka bank/asuransi Anda."""

from vexra_v31_waktu import hari_ini
import math
import sys
import time
import statistics as st
from datetime import date, timedelta
import vexra_v31_api_pool as P
import vexra_v31_ef  # mendaftarkan kompas_profit

P.daftarkan_sumber(
    "fx_seri",
    [
        (
            "frankfurter",
            lambda dari, base, ke: (
                f"https://api.frankfurter.dev/v1/{dari}..?base={base}&symbols={ke}"
            ),
            lambda j: {
                "seri": [j["rates"][d] for d in sorted(j["rates"])],
                "tanggal": max(j["rates"]),
            },
            0,
        )
    ],
)
P.daftarkan_sumber(
    "wb",
    [
        (
            "worldbank",
            lambda iso, ind: (
                f"https://api.worldbank.org/v2/country/{iso}/indicator/{ind}?format=json&mrnev=1"
            ),
            lambda j: {"nilai": float(j[1][0]["value"]), "tahun": j[1][0]["date"]},
            0,
        )
    ],
)
IND = {"impor": "NE.IMP.GNFS.CD", "inflasi": "FP.CPI.TOTL.ZG", "tumbuh": "NY.GDP.MKTP.KD.ZG"}
#  hari, DP, biaya
TERMIN = {
    "TT_DIMUKA": (0, 1.0, 0),
    "LC": (45, 0, 0.015),
    "DP30_TOP30": (30, 0.3, 0),
    "TOP60": (60, 0, 0),
}


def negara(iso, http=None):
    return {k: P.ambil("wb", http=http, ttl=86400, iso=iso, ind=v) for k, v in IND.items()}


def risiko_kurs(jual, biaya, hari, http=None, kini=None):
    """Kurs dan volatilitas harian 90 hari. Data basi lebih dari 10 hari ditolak."""
    if jual == biaya:
        return 1.0, 0.0, None
    kini = kini or hari_ini()
    d = P.ambil("fx_seri", http=http, dari=str(kini - timedelta(days=90)), base=jual, ke=biaya)
    s = [x[biaya] for x in d["seri"]]
    if len(s) < 20 or (kini - date.fromisoformat(d["tanggal"])).days > 10:
        raise RuntimeError("data kurs kurang atau basi")
    sigma = st.stdev(math.log(b / a) for a, b in zip(s, s[1:]))
    return s[-1], 1 - math.exp(-1.645 * sigma * math.sqrt(hari * 5 / 7)), d["tanggal"]


def _angka(p, kunci, bawaan=None, minimum=None, maksimum=None):
    """Angka hingga dalam rentang. NaN dan inf lolos perbandingan biasa (nan <= 0 salah), jadi dicek terang."""
    v = p[kunci] if bawaan is None else p.get(kunci, bawaan)
    if isinstance(v, bool):
        raise ValueError(f"{kunci} bukan angka")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{kunci} bukan angka") from None
    if not math.isfinite(x):
        raise ValueError(f"{kunci} harus angka hingga")
    if (minimum is not None and x < minimum) or (maksimum is not None and x > maksimum):
        raise ValueError(f"{kunci} di luar rentang {minimum}..{maksimum}")
    return x


def analisa(p, http=None, kini=None):
    harga, qty, biaya = (_angka(p, k, minimum=1e-9) for k in ("harga", "qty", "biaya_unit"))
    bunga = _angka(p, "bunga_persen", 10, 0, 100) / 100
    target = _angka(p, "margin_persen", 15, 0, 90) / 100  # 100% atau lebih membuat harga minimum tak terbatas
    recovery = _angka(p, "recovery", 0.2, 0, 1)
    telat, lunas = _angka(p, "telat", 0, 0), _angka(p, "lunas", 0, 0)
    n = negara(p["negara"], http)
    pengali = min(
        2.5, 1 + max(0, n["inflasi"]["nilai"] - 4) / 20 + max(0, 2 - n["tumbuh"]["nilai"]) / 10
    )
    pd = min(0.95, (telat + 1) / (telat + lunas + 4) * pengali)
    opsi = []
    for nama, (hari, dp, fee) in TERMIN.items():
        kurs, var, tgl = risiko_kurs(p["mata_jual"], p["mata_biaya"], hari, http, kini)
        pendapatan, hpp = harga * qty * kurs, biaya * qty
        modal = hpp * (1 - dp) * bunga * hari / 365
        rugi_kredit = pd * (1 - recovery) * (1 - dp) * (0.1 if nama == "LC" else 1)
        sisa = 1 - rugi_kredit - var - fee - target
        laba = pendapatan * (1 - rugi_kredit - fee) - hpp - modal
        opsi.append(
            {
                "termin": nama,
                "laba_disesuaikan": round(laba, 2),
                "laba_skenario_buruk": round(laba - pendapatan * var, 2),
                "harga_minimum": math.ceil((hpp + modal) / sisa / kurs / qty * 100) / 100
                if sisa > 0
                else None,
                "kurs_tanggal": tgl,
            }
        )
    layak = [o for o in opsi if o["harga_minimum"] and harga >= o["harga_minimum"]]
    pilih = max(layak or opsi, key=lambda o: o["laba_skenario_buruk"])
    status = (
        "LANJUT"
        if layak
        else "NEGOSIASI_HARGA"
        if any(o["laba_skenario_buruk"] > 0 for o in opsi)
        else "TOLAK"
    )
    return {
        "status": status,
        "rekomendasi": pilih["termin"],
        "peluang_gagal_bayar": round(pd, 3),
        "opsi": opsi,
        "negara": {k: [v["nilai"], v["tahun"]] for k, v in n.items()},
    }


def peringkat_pasar(daftar, http=None):
    hasil, gagal = [], []
    for iso in daftar:
        try:
            n = {k: v["nilai"] for k, v in negara(iso, http).items()}
            hasil.append(
                (
                    iso,
                    round(
                        10 * math.log10(n["impor"]) + 2 * n["tumbuh"] - max(0, n["inflasi"] - 3), 1
                    ),
                )
            )
        except Exception as e:
            gagal.append(f"{iso}: {e}"[:80])
    return sorted(hasil, key=lambda x: -x[1]), gagal


#  tersambung ke modul kompas_profit dipanggil langsung oleh modul itu: kirim {"deal": {...}} lewat API yang sama
def kompas_deal(lanjut, c, p):
    if "deal" not in p:
        return lanjut(c, p)
    try:
        return analisa(p["deal"], kini=c.tanggal)
    except (RuntimeError, KeyError) as e:
        return {"status": "DATA_TIDAK_ADA", "alasan": str(e)[:200]}


if __name__ == "__main__":
    for iso in sys.argv[1:]:
        print(iso, peringkat_pasar([iso]))
        time.sleep(1)
    print("nomor modul:", 60)

