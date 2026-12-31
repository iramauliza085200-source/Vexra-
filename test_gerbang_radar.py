"""Gerbang kirim (saklar darurat) dan radar tambahan benar-benar terpanggil. Tes: python test_gerbang_radar.py"""

import os
import tempfile

os.environ.setdefault("VEXRA_DEV", "1")
import asyncio

import agents
import titan
import vexra_app  # noqa: F401  (merakit seperti produksi)
import vexra_v31_growth as g

asal = os.getcwd()
with tempfile.TemporaryDirectory() as d:
    os.chdir(d)
    assert agents.gerbang_kirim("MY") != "kill-switch aktif"
    open("KILL", "w").close()
    assert agents.gerbang_kirim("MY") == "kill-switch aktif", "saklar darurat tidak bekerja"
    os.chdir(asal)

os.environ["VEXRA_KEYWORDS"] = "cotton"
dipanggil = []
#  sumber luar diganti tiruan: tes tidak boleh bergantung pada jaringan
titan.worldbank = lambda kata: dipanggil.append("wb") or []
titan.uk = lambda kata: dipanggil.append("uk") or []
hasil = asyncio.run(g.scout())
assert dipanggil == ["wb", "uk"] and not {"worldbank", "ukcf"} & {k for k, x in hasil["sumber"].items() if str(x).startswith("gagal")}, hasil
print("LULUS gerbang dan radar")

