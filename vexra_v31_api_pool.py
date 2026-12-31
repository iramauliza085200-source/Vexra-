"""Kolam API tanpa kunci: bila satu gagal atau kena batas, pindah ke berikutnya."""

import time
import urllib.parse as U
import vexra_v31_bersama as bersama
import vexra_v31_connectors as K


def _q(**k):
    return U.urlencode(k)


UA = {"user-agent": "VexraB2B/26 (ganti-dengan-email-anda)"}


def _kurs(j):
    r = j.get("rates")
    if not r:
        raise ValueError("respons kurs kosong")
    return {"rates": r}


SUMBER = {  # jenis: [(nama, url, pengurai, jeda minimum detik)]
    "impor": [
        (
            "worldbank",
            lambda iso: (
                f"https://api.worldbank.org/v2/country/{U.quote(iso)}/indicator/NE.IMP.GNFS.CD?format=json&mrnev=1"
            ),
            lambda j: {"impor_usd": j[1][0]["value"], "tahun": j[1][0]["date"]},
            0,
        )
    ],
    "kurs": [
        (
            "frankfurter",
            lambda base: "https://api.frankfurter.dev/v1/latest?" + _q(base=base),
            _kurs,
            0,
        ),
        ("er-api", lambda base: "https://open.er-api.com/v6/latest/" + U.quote(base), _kurs, 1),
        (
            "fawazahmed0",
            lambda base: (
                f"https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/{U.quote(base.lower())}.json"
            ),
            lambda j: _kurs(
                {"rates": {k.upper(): v for k, v in j[next(x for x in j if x != "date")].items()}}
            ),
            0,
        ),
    ],
    "geo": [
        (
            "nominatim",
            lambda q: (
                "https://nominatim.openstreetmap.org/search?" + _q(q=q, format="json", limit=1)
            ),
            lambda j: {"lat": float(j[0]["lat"]), "lon": float(j[0]["lon"])},
            1,
        ),
        (
            "photon",
            lambda q: "https://photon.komoot.io/api/?" + _q(q=q, limit=1),
            lambda j: {
                "lat": j["features"][0]["geometry"]["coordinates"][1],
                "lon": j["features"][0]["geometry"]["coordinates"][0],
            },
            1,
        ),
    ],
}


def daftarkan_sumber(jenis: str, sumber: list) -> None:
    """Daftarkan rantai sumber data untuk satu jenis permintaan."""
    SUMBER[jenis] = sumber


_cache = {}


def ambil(jenis, http=None, ttl=3600, **arg):
    kunci, kini = (jenis, tuple(sorted(arg.items()))), time.time()
    lama = _cache.get(kunci)
    if lama and kini - lama[0] < ttl:
        return lama[1]
    galat = []
    for nama, url, urai, jeda in SUMBER[jenis]:
        #  istirahat dan jarak minimum antarpanggilan (mis. Nominatim 1/detik) berlaku untuk semua worker
        if bersama.sisa(f"istirahat:sumber:{nama}") or not bersama.jatah(f"jeda:sumber:{nama}", jeda):
            continue
        try:
            hasil = urai((http or K._http)("GET", url(**arg), headers=UA, tries=1)) | {
                "sumber": nama,
                **arg,
            }
            _cache[kunci] = (kini, hasil)
            return hasil
        except Exception as e:
            bersama.tunda(f"istirahat:sumber:{nama}", 300)
            galat.append(f"{nama}: {e}"[:100])
    if lama:
        return lama[1] | {"basi": True}
    raise RuntimeError("semua sumber gagal: " + "; ".join(galat))

