import os
import tempfile
import random

os.environ["BELAJAR_FILE"] = tempfile.mktemp()
import vexra_v31_otak as O
import vexra_v31_modul as V

d, r = {}, random.Random(1)
for _ in range(300):
    y = r.random() < 0.5
    ag = [{"agen": "jago", "mentah": 0.8 if y else 0.2}, {"agen": "acak", "mentah": r.random()}]
    O.latih(d, ag, float(y))
assert O.skor(d, [{"agen": "jago", "mentah": 0.8}, {"agen": "acak", "mentah": 0.1}], 0.45) > 0.8
c = V.Konteks(V.Memori(), "OWNER", "t", 1.8e9)
x = V.jalankan(
    6,
    {"kg": 25, "moda": "laut", "ect_kn_m": 5, "tebal_mm": 4, "dim_cm": [50, 40, 30], "tumpuk": 10},
    c,
)
assert x["status"] == "KARTON_KURANG_KUAT", x
print("TES OTAK + PRO OK")

