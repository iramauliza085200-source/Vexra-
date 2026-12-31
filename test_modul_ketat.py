"""Regresi modul 50, 64, 70, 80."""

import os
import tempfile
import copy

os.environ["VEXRA_BACKUP_DIR"] = tempfile.mkdtemp()
import vexra_v31_modul as V

S = V.Memori()


def j(n, data=None, role="OWNER"):
    c = V.Konteks(
        S, role, role.lower(), 1_800_000_000, None, lambda *a: None, lambda: True, b"kunci-tes"
    )
    return V.jalankan(n, copy.deepcopy(V.MODUL[n]["contoh"] if data is None else data), c)


assert j(73)["ok"]  # tanpa lisensi: semua aktif
assert j(50, {"paket": "dasar"})["status"] == "AKTIF"
assert j(73)["err"] == "PAKET_TIDAK_MENCAKUP_MODUL" and j(30)["ok"] and j(1)["ok"]
assert j(50, {"paket": "korporat"})["status"] == "AKTIF" and j(73)["ok"]
assert j(50, {"paket": "dasar"})["status"] == "TURUN_PAKET_DITOLAK"

p = copy.deepcopy(V.MODUL[64]["contoh"])
for teks, harap in (
    ("harga 10", "DIBLOKIR"),
    ("Rp 5 saja", "DIBLOKIR"),
    ("harga 100", "LOLOS"),
    ("harga Rp 1.000", "LOLOS"),
    ("kirim 3 hari", "LOLOS"),
):
    assert j(64, p | {"teks_llm": teks})["status"] == harap, teks

boros = {
    "tugas": "x",
    "token": 30000,
    "panggilan": 1,
    "batas_token": 10**9,
    "batas_panggilan": 10**9,
}
assert j(70, boros)["status"] == "PAKAI_ATURAN_RINGAN"

r = j(80)
assert r["berkas"] and os.path.getsize(r["berkas"]) == r["ukuran_byte"], r
print("LULUS modul ketat")

