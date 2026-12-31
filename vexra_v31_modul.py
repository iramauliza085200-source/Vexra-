"""Pintu masuk 88 modul: jalankan(n, data, konteks)."""

from vexra_v31_dasar import MODUL, LEVEL, Memori, Konteks
import vexra_v31_ab
import vexra_v31_cd
import vexra_v31_ef
import vexra_v31_ghi
import vexra_v31_pro
import vexra_v31_finansial

assert sorted(MODUL) == list(range(1, 89))


def _hingga(x):
    if isinstance(x, float):
        return x - x == 0
    if isinstance(x, str):
        return x.strip().lower().lstrip("+-") not in ("nan", "inf", "infinity")
    if isinstance(x, dict):
        return all(map(_hingga, x.values()))
    return all(map(_hingga, x)) if isinstance(x, list) else True


KELOMPOK = {
    "peluang": range(1, 11),
    "negosiasi": range(11, 21),
    "kontrak": range(21, 29),
    "stok": range(31, 34),
    "buyer": range(37, 41),
    "operasi": [41, 43, 48, 49, *range(51, 73), 83, 84, 86],
    "sdm": [34, 35, 73, 74],
    "akuntansi": [29, 75, 77, 78, 82, 87, 88],
    "procurement": [81],
}
INTI = {30, 36, 42, 44, 45, 46, 47, 50, 76, 79, 80, 85}  # keamanan & administrasi: selalu aktif


def berlisensi(n, c):
    lis = c.s.get("sistem", "lisensi")
    return not lis or n in INTI or any(n in KELOMPOK[k] for k in lis["modul"])


def jalankan(n, data, c):
    e = MODUL.get(n)
    if not e:
        return {"ok": False, "err": "MODUL_TIDAK_ADA"}
    if LEVEL.get(c.role, 0) < e["level"]:
        return {"ok": False, "err": "RBAC_DITOLAK"}
    if not berlisensi(n, c):
        return {"ok": False, "err": "PAKET_TIDAK_MENCAKUP_MODUL"}
    if (
        e["tulis"]
        and n != 42
        and not (n == 40 and data.get("aksi") == "hasil")
        and c.s.get("sistem", "safe", False)
    ):
        return {"ok": False, "err": "SAFE_MODE"}
    if not _hingga(data):
        raise ValueError("NaN/Infinity ditolak")
    return {"ok": True, "n": n, **e["fn"](c, data)}

