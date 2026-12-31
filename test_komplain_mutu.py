"""Komplain mutu harus sampai ke staf lewat pipa pesan LENGKAP (omega tidak boleh menelannya). Tes: python test_komplain_mutu.py"""

import os

os.environ.setdefault("VEXRA_DEV", "1")
import vexra_app  # noqa: F401  (merakit seperti produksi)
import vexra_v31_base as v

s = v.load(v.TENANT, "60170000999")
out = v.brain(s, "isi bal tak sama, campur teruk", None, None)
assert s.human_takeover and "Komplain gred" in out["alert"], out
print("LULUS komplain mutu")

