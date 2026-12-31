"""Regresi outbox modul 40 (tanpa jaringan)."""

import vexra_v31_modul as V
import vexra_v31_outbox as O

S, T = V.Memori(), [1_800_000_000 - 1_800_000_000 % 86400 + 2 * 3600]  # 10:00 di UTC+8


def panggil(n, d, role="OWNER"):
    return V.jalankan(n, d, V.Konteks(S, role, "uji", T[0], None, None, None, b"k"))


def antre(i):
    return panggil(
        40, {"id": i, "tujuan": "+6" + i, "teks": "halo", "jam_lokal": 10, "maks_harian": 50}
    )["status"]


def st(i):
    return S.get("outbox", i)["status"] if "status" in S.get("outbox", i) else "ANTRE"


def jalan(hasil):
    return O.putaran(panggil, lambda p: (hasil, ""))


assert antre("1") == "ANTRE" and antre("1") == "SUDAH_ANTRE"
assert len(jalan("OK")) == 1 and st("1") == "TERKIRIM" and jalan("OK") == []
antre("2")
for k in range(O.MAKS_COBA):
    assert len(jalan("ULANG")) == 1
    T[0] += O.PLAFON + 1
assert st("2") == "MATI"
assert panggil(40, {"aksi": "ulang", "id": "2"}, "ADMIN")["status"] == "HANYA_MANAGER"
assert panggil(40, {"aksi": "ulang", "id": "2"})["status"] == "ANTRE" and len(jalan("OK")) == 1
antre("3")
assert panggil(40, {"aksi": "klaim"})["pesan"]
T[0] += O.SEWA + 1  # pekerja mati
assert jalan("OK") == [] and st("3") == "TAK_PASTI"
antre("4")
S.put("optout", "+64", True)
assert jalan("OK") == [] and st("4") == "MATI"
antre("5")
T[0] += 12 * 3600
assert jalan("OK") == [] and st("5") == "ANTRE"  # jam tenang
T[0] += 12 * 3600
antre("6")
assert panggil(40, {"aksi": "klaim", "maks": 1})["pesan"]
S.put("sistem", "safe", True)
assert (
    panggil(40, {"aksi": "klaim"})["err"] == "SAFE_MODE"
    and panggil(40, {"aksi": "hasil", "id": "5", "hasil": "OK"})["status"] == "TERKIRIM"
)
assert all(0 <= O.jeda(n) <= O.PLAFON for n in range(20))
print("LULUS outbox")

