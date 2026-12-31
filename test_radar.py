"""Radar deal macet dan fungsi analitik yang baru disambung. Butuh DATABASE_URL."""
import time
from decimal import Decimal as D

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_jembatan as j
import vexra_v31_peluang as p
import vexra_v31_fondasi

import vexra_v31_cabang

vexra_v31_cabang.pasang()
vexra_v31_fondasi.pasang()  # peluang baru memakai cabang aktif

kini = time.time()
assert p.nilai_macet(1, kini - 30 * 86400, D(1000), D(50), kini) == (30, 15, D(1000))
assert p.nilai_macet(0, kini - 30 * 86400, D(1000), D(50), kini)[2] == 0
u = {"name": "uji"}
pid = p.a_simpan({"akun": "PT Uji", "probabilitas": "50"}, u)["id"]
v.sql("UPDATE peluang SET diubah=%s WHERE id=%s", (kini - 90 * 86400, pid))
r = p.a_radar({}, u)
assert r[0]["id"] == pid and "diam 90 hari (ambang 30)" in r[0]["masalah"]
assert "peluang_radar" in erp.API and "peluang_radar" in erp.READS
for nama, kw in (("cfr_kuhn", {"iterasi": 50}), ("pomdp_plan", {
        "T": [[[1, 0], [0, 1]]], "O": [[[1, 0], [0, 1]]], "R": [[1], [0]], "iters": 50})):
    status, isi = j.jalankan(nama, kw)
    assert status == 200, (nama, isi)
assert j.jalankan("pomdp_plan", {"T": [], "O": [], "R": [], "iters": 10})[0] == 422
print("TES OK")

