"""Otak: meta-learner antar agen + panen hasil otomatis.
Meta-learner hanya dipakai bila galatnya terbukti lebih kecil daripada rata-rata berbobot."""

import os
import math
import time
import threading
import logging
from vexra_v31_belajar import _logit


def _sig(z):
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def _prediksi(t, x):
    return _sig(t["b"] + sum(t["w"].get(k, 0) * v for k, v in x.items()))


def latih(d, agen, y) -> None:
    """Regresi logistik online (AdaGrad + L2). Galat diukur SEBELUM belajar."""
    x = {a["agen"]: _logit(a["mentah"]) for a in agen if "mentah" in a}
    if not x:
        return
    t = d.setdefault(
        "tumpuk", {"n": 0, "b": 0.0, "w": {}, "g": {}, "galat": 0.0, "galat_dasar": 0.0}
    )
    rata = sum(a["mentah"] for a in agen if "mentah" in a) / len(x)
    p, n = _prediksi(t, x), min(t["n"] + 1, 200)
    t["galat"] += ((p - y) ** 2 - t["galat"]) / n
    t["galat_dasar"] += ((rata - y) ** 2 - t["galat_dasar"]) / n
    for k, v in [("_b", 1.0), *x.items()]:
        lama = t["b"] if k == "_b" else t["w"].get(k, 0.0)
        g = (p - y) * v + 0.01 * lama
        t["g"][k] = t["g"].get(k, 0.0) + g * g
        baru = lama - 0.2 * g / math.sqrt(t["g"][k] + 1e-8)
        if k == "_b":
            t["b"] = baru
        else:
            t["w"][k] = baru
    t["n"] += 1


def skor(d, agen, dasar):
    t = d.get("tumpuk")
    if not t or t["n"] < 50 or t["galat"] >= t["galat_dasar"] * 0.95:
        return dasar
    return _prediksi(t, {a["agen"]: _logit(a["mentah"]) for a in agen})


def panen():
    """BELAJAR_SQL harus mengembalikan (ref, berhasil boolean) untuk deal yang SUDAH selesai."""
    import psycopg
    import vexra_v31_belajar as B

    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        c.read_only = True
        rows = c.execute(os.environ["BELAJAR_SQL"]).fetchall()
    return sum(B.hasil(r, y) == "DICATAT" for r, y in rows if isinstance(y, bool))


_jalan = []


def mulai(jeda=3600) -> None:
    if _jalan or not os.getenv("BELAJAR_SQL"):
        return

    def putar() -> None:
        while True:
            try:
                if __import__("vexra_v31_base").pemimpin():
                    panen()
            except Exception as e:
                logging.getLogger("vexra").warning("panen gagal: %s", e)
            time.sleep(jeda)

    _jalan.append(threading.Thread(target=putar, daemon=True))
    _jalan[0].start()

