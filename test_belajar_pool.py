import os
import tempfile

os.environ["BELAJAR_FILE"] = tempfile.mktemp()
import vexra_v31_belajar as B
import vexra_v31_api_pool as P

for i in range(60):
    B.catat(
        i,
        [
            {"agen": "tepat", "mentah": 0.9 if i % 2 else 0.1},
            {"agen": "salah", "mentah": 0.1 if i % 2 else 0.9},
        ],
        bool(i % 2),
    )
assert B.terapkan("tepat", 10, 0.8)[0] > 10 > B.terapkan("salah", 10, 0.8)[0]
assert B.catat(1, [], True) == "DUPLIKAT_DIABAIKAN"


def http(m, url, **k):
    if "frankfurter" in url:
        raise RuntimeError("429")
    return {"rates": {"IDR": 1}}


assert P.ambil("kurs", http=http, base="USD")["sumber"] == "er-api"
import vexra_v31_connectors as K

P._cache[("geo", (("q", "x"),))] = (9e12, {"lat": 1.0, "lon": 2.0})
assert K.geocode("x")[0]["lat"] == 1.0
print("TES BELAJAR + POOL OK")

