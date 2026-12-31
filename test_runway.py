"""Cash runway: hari bertahan = kas / rata-rata bakar harian 30 hari. Butuh DATABASE_URL."""
import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


hari = erp.today()
erp.post(hari, "modal", [("1000", 90000, 0), ("3000", 0, 90000)], "manual:modal", "uji")
cek(erp.runway()["hari_bertahan"] is None, "tanpa pengeluaran: tidak ada batas")
erp.post(hari, "sewa", [("5200", 30000, 0), ("1000", 0, 30000)], "uji:sewa", "uji")
r = erp.runway()
cek(r["tunai"] == 600.0 and r["aliran_30h"] == -300.0 and r["hari_bertahan"] == 60, f"runway 60 hari {r}")
print("LULUS runway")

