from datetime import date, timedelta
import vexra_v31_modul as V
import vexra_v31_finansial as F

T = date(2026, 12, 11)


def http(m, url, **k):
    if "frankfurter" in url:
        return {
            "rates": {
                str(T - timedelta(i)): {"MYR": 4.2 * (1.004 if i % 2 else 1)} for i in range(60)
            }
        }
    return [{}, [{"value": 5e11 if "IMP" in url else 3.0, "date": "2025"}]]


p = {
    "harga": 12,
    "qty": 1000,
    "biaya_unit": 35,
    "mata_jual": "USD",
    "mata_biaya": "MYR",
    "negara": "ID",
    "lunas": 5,
}
r = F.analisa(p, http, T)
assert r["status"] == "LANJUT", r
for o in r["opsi"]:  # harga minimum memang memenuhi target; sedikit di bawahnya tidak
    m = F.analisa(p | {"harga": o["harga_minimum"]}, http, T)
    x = next(i for i in m["opsi"] if i["termin"] == o["termin"])
    assert x["harga_minimum"] <= o["harga_minimum"]
assert F.analisa(p | {"harga": 7}, http, T)["status"] == "TOLAK"
try:
    F.analisa(p, http, T + timedelta(40))
    raise SystemExit("data basi harus ditolak")
except RuntimeError:
    pass
for salah in (
    {"harga": float("nan")}, {"harga": float("inf")}, {"qty": float("-inf")}, {"qty": 0}, {"biaya_unit": "abc"}, {"harga": True},
    {"recovery": 1.5}, {"recovery": -0.1}, {"telat": -3}, {"lunas": -10}, {"bunga_persen": 500}, {"margin_persen": 100},
):
    try:
        F.analisa(p | salah, http, T)
        raise SystemExit(f"harus ditolak: {salah}")
    except ValueError:
        pass
assert F.analisa(p | {"recovery": 1, "telat": 0, "margin_persen": 0}, http, T)["status"] == "LANJUT"  # batas rentang sah
print("TES FINANSIAL OK")

