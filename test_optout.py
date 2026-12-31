"""'berhenti' dari chat harus menghentikan outbox (40) dan kampanye (61). Butuh DATABASE_URL."""

import os

os.environ.update(VEXRA_DEV="1", VEXRA_V26_DB=":memory:")
import vexra_v31_core as core
import vexra_v31_outbox as O

assert (
    O.nomor("+60 12-345 6789") == O.nomor("60123456789") == "+60123456789" and O.nomor("N1") == "N1"
)
core.optout_bot = lambda: ["60123456789"]  # bot menyimpan tanpa tanda +
r = core.call(
    40,
    {"id": "a", "tujuan": "+60 12-345 6789", "teks": "x", "jam_lokal": 10, "maks_harian": 9},
    "OWNER",
)
assert r["status"] == "OPT_OUT", r
r = core.call(
    61, {"kapasitas": 5, "porsi_repeat": 1, "repeat": ["+60123456789"], "baru": []}, "OWNER"
)
assert r["dilewati"] == {"OPT_OUT": 1}, r
print("LULUS optout")

