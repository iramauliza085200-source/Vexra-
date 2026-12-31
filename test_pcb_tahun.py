"""PCB per tahun pajak. Angka pembanding: gajicalculator.com/guides/budget-2027/ (lajang, di bawah 60, Januari)."""

import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_statutori as st

LAJANG = dict(residen=1, kategori=1, anak=0, difabel=0, pasangan_difabel=0)
for gaji, lama, baru in ((3000, 0, 0), (5000, 110, 95), (8000, 514.20, 458.35), (10000, 929.20, 838.35),
                         (15000, 2179.20, 2050), (20000, 3429.20, 3300)):
    upah = gaji * 100
    kwsp = st.epf(upah, 36, "WARGA")[0]
    hasil = tuple(st.pcb(1, upah, 0, kwsp, 0, 0, 0, 0, 0, 0, LAJANG, th) / 100 for th in (2026, 2027))
    assert hasil == (lama, baru), (gaji, hasil, (lama, baru))
    print("PASS", gaji, hasil)
#  tiap B harus sama dengan pajak kumulatif band di bawahnya (menangkap salah ketik tabel)
for tahun, (_, j) in st.PAJAK.items():
    for (m, r, b, _), (m2, _, b2, _) in zip(j[2:], j[3:]):
        assert b2 == b + (m2 - m) * r / 100, (tahun, m2)
    print("PASS jadual konsisten", tahun)
print("LULUS pcb_tahun")

