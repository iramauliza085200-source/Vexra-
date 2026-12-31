"""Regresi modul 71, 72 dan circuit breaker outbox (tanpa jaringan)."""

import os
import vexra_v31_modul as V
import vexra_v31_outbox as O

S, T = V.Memori(), [1_800_000_000 - 1_800_000_000 % 86400 + 2 * 3600]


def j(n, d, role="OWNER"):
    return V.jalankan(n, d, V.Konteks(S, role, "uji", T[0], None, None, None, b"k"))


for i in range(8):
    j(
        40,
        {
            "id": str(i),
            "tujuan": f"+6012345670{i}",
            "teks": "x",
            "jam_lokal": 10,
            "maks_harian": 99,
        },
    )
#  sekring terbuka setelah 5
assert len(O.putaran(j, lambda p: ("ULANG", "500"))) == 5
r = j(72, {})
assert r["sekring"] == {"wa": "TERBUKA"} and "notifikasi" in r["ditahan"]
T[0] += O.ISTIRAHAT + 1
#  setengah terbuka: satu percobaan
assert len(O.putaran(j, lambda p: ("ULANG", "500"))) == 1
T[0] += O.ISTIRAHAT + 1
assert len(O.putaran(j, lambda p: ("OK", ""))) >= 2 and j(72, {})["sekring"] == {}
assert (
    j(72, {"aksi": "lapor", "layanan": "llm", "sukses": False}, "STAFF_OPS")["status"]
    == "HANYA_ADMIN"
)
assert "riset" in j(72, {"periksa": True})["ditahan"]
os.environ.update(
    VEXRA_MODE="staging",
    DATABASE_URL="postgresql://u@h/vexra",
    VEXRA_DB_PRODUKSI="vexra",
    VEXRA_NOMOR_UJI="+60111111111",
)
assert j(71, {"aksi": "periksa"})["status"] == "DITOLAK_BERCAMPUR"
os.environ["DATABASE_URL"] = "postgresql://u@h/vexra_staging"
assert j(71, {"aksi": "periksa"})["status"] == "AMAN"
for i, t in (("a", "+60999999999"), ("b", "+60111111111")):
    j(40, {"id": i, "tujuan": t, "teks": "x", "jam_lokal": 10, "maks_harian": 99})
T[0] += 86400
dapat = []
O.putaran(j, lambda p: (dapat.append(p["tujuan"]) or "OK", ""))
assert dapat == ["+60111111111"], dapat
print("LULUS lingkungan")

