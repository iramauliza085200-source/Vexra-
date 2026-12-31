"""Belajar dari hasil nyata. Panggil catat(ref, agen, berhasil) setelah deal selesai.
Aturan keras (sanksi, izin, penipuan) tidak ikut belajar."""

import os
import json
import math
import threading

MIN, LAJU, ETA = 30, 0.05, 4.0
_k = threading.Lock()


def _file():
    return os.getenv("BELAJAR_FILE", "belajar.json")


def muat():
    try:
        with open(_file()) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"ref": [], "agen": {}}


def _logit(p):
    p = min(0.999, max(0.001, p))
    return math.log(p / (1 - p))


def _sig(z):
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def terapkan(nama, dasar, s, d=None):
    x = (d or muat())["agen"].get(nama)
    if not x or x["n"] < MIN:
        return dasar, s
    faktor = min(2.0, max(0.5, math.exp(-ETA * (x["galat"] - 0.25))))
    return dasar * faktor, _sig(x["a"] * _logit(s) + x["b"])


def simpan(ref, agen) -> None:
    """Dipanggil panel(): simpan penilaian sampai hasil deal diketahui."""
    with _k:
        d = muat()
        d.setdefault("tunggu", {})[str(ref)] = [
            {"agen": a["agen"], "mentah": a["mentah"]} for a in agen
        ]
        _tulis(d)


def hasil(ref, berhasil):
    agen = muat().get("tunggu", {}).get(str(ref))
    return catat(str(ref), agen, berhasil) if agen else "TIDAK_ADA_PENILAIAN"


def _tulis(d) -> None:
    with open(_file() + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(_file() + ".tmp", _file())


def catat(ref, agen, berhasil):
    """agen = daftar "agen" dari hasil panel(); berhasil = True/False. Ref ganda diabaikan."""
    if not isinstance(berhasil, bool):
        raise ValueError("berhasil harus True/False")
    with _k:
        d, y = muat(), 1.0 if berhasil else 0.0
        if ref in d["ref"]:
            return "DUPLIKAT_DIABAIKAN"
        for a in agen:
            if "mentah" not in a:
                continue
            x = d["agen"].setdefault(a["agen"], {"n": 0, "a": 1.0, "b": 0.0, "galat": 0.25})
            z = _logit(a["mentah"])
            p = _sig(x["a"] * z + x["b"])
            x["galat"] += ((p - y) ** 2 - x["galat"]) / min(x["n"] + 1, 100)
            x["a"] = min(3.0, max(0.2, x["a"] - LAJU * (p - y) * z))
            x["b"] = min(2.0, max(-2.0, x["b"] - LAJU * (p - y)))
            x["n"] += 1
        import vexra_v31_otak as O

        O.latih(d, agen, y)
        d["ref"].append(ref)
        d.get("tunggu", {}).pop(str(ref), None)
        _tulis(d)
    return "DICATAT"

