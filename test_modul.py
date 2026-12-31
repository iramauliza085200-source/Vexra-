"""python test_modul.py   (tanpa internet dan tanpa database)"""

import copy
import hmac
import hashlib
import vexra_v31_modul as V
from vexra_v31_ef import tanda_perintah

NOW = 1_797_000_000.0  # Des 2026
S = V.Memori()
jadwal = []


def palsu(*a):
    return ("palsu", "pilih opsi tengah")


def c(role="OWNER", now=NOW, ask=palsu):
    return V.Konteks(
        S, role, role.lower(), now, ask, lambda *a: jadwal.append(a), lambda: True, b"kunci-tes"
    )


def j(n, data=None, role="OWNER", **k):
    return V.jalankan(
        n, copy.deepcopy(V.MODUL[n]["contoh"] if data is None else data), c(role, **k)
    )


#  siapkan stok dan deal, lalu SEMUA 88 modul dijalankan dengan contohnya
assert (
    j(33)["status"] == "TERCATAT"
    and j(4)["status"] == "TEMBUS"
    and j(53)["status"] == "MINTA_KEPUTUSAN"
)
hasil = {}
for n in range(1, 89):
    r = j(n, role="ADMIN" if n in (13, 54) else "OWNER")
    assert r["ok"] and r["status"], (n, r)
    hasil[n] = r["status"]
assert len({V.MODUL[n]["fn"] for n in V.MODUL}) == 88

#  voting: peran menentukan kursi, tidak bisa memilih dua kali sebagai orang lain
assert hasil[13] == "MENUNGGU_SUARA" and j(13, role="OWNER")["status"] == "PERAN_TIDAK_BISA_MEMILIH"
assert j(13, {"id": "D1", "suara": "NO"}, "MANAGER")["status"] == "ALASAN_WAJIB"
#  tie-breaker: untung, risiko rendah
assert (
    j(13, {"id": "D1", "suara": "NO", "kode_alasan": "HARGA", "catatan": "tipis"}, "MANAGER")[
        "status"
    ]
    == "APPROVED"
)
assert j(55)["status"] == "BELUM_EXECUTE"
assert (
    j(54, role="MANAGER")["status"] == "EXECUTE"
    and j(55)["status"] == "PJB_TERSIMPAN"
    and j(21)["status"] == "DRAF_DIBUAT"
)
assert (
    j(22, {"teks": j(21)["teks"]})["status"] == "LENGKAP" and hasil[22] == "DITOLAK_KLAUSUL_HILANG"
)

#  uang dan stok
assert (
    j(25)["status"] == "DUPLIKAT_DIABAIKAN"
    and j(25, {"ref": "J1", "baris": [["Beban", "D", 1], ["Modal", "K", 1]]})["status"]
    == "REF_BENTROK"
)
assert (
    j(25, {"ref": "X", "baris": [["Beban", "D", 1], ["Modal", "K", 2]]})["status"]
    == "TIDAK_SEIMBANG"
    and j(78, role="OWNER")["neraca_seimbang"]
)
assert j(28)["total"] == "120.01"  # 3 x 33.335 = 100.01 + 5 + 15
assert j(5)["berat_tertagih"] == "12.00" and j(5)["biaya"] == "24.00"
assert j(31, {"sku": "KAIN", "qty": 9999, "ref": "besar"})["status"] == "STOK_KURANG"
assert (
    hasil[51] == "DIBUAT"
    and j(51)["status"] == "SUDAH_ADA"
    and hasil[81] == "DITERIMA"
    and j(81)["status"] == "SUDAH_DITERIMA"
)
assert (
    hasil[84] == "GANTI_BARANG"
    and j(83, {"order": "SO-1", "buyer": "orang lain"})["status"] == "TIDAK_DITEMUKAN"
)
assert j(73)["bersih"] == "3054.62" and j(12)["laba_bersih"] == "1300.00"
assert (
    j(
        77,
        {"limit": 100, "pesanan_baru": 1, "tagihan": [{"jumlah": 5, "jatuh_tempo": "2000-01-01"}]},
    )["status"]
    == "BLOKIR_MENUNGGAK"
)

#  hold 24 jam
assert hasil[14] == "HOLD_24H" and len(jadwal) == 1 and j(57)["status"] == "MASIH_HOLD"
assert j(57, now=NOW + 90000)["status"] == "MINTA_KEPUTUSAN"

#  AI wajib: tanpa LLM, mediasi tertahan
assert hasil[15] == hasil[59] == "MEDIASI" and j(15, ask=None)["status"] == "TAHAN_LLM"


#  keamanan
def mati(*a) -> None:
    raise RuntimeError("429")


assert j(59, ask=mati)["status"] == "TAHAN_LLM"
assert (
    j(29, role="VIEWER")["ok"]
    and j(25, role="VIEWER")["err"] == "RBAC_DITOLAK"
    and j(76, {"id": "A2", "nilai": 500000, "risiko": 0}, "ADMIN")["status"] == "MENUNGGU_OWNER"
)
t = tanda_perintah(b"kunci-tes", "status", NOW)
assert (
    j(43, {"perintah": "status", "ts": NOW, "tanda": t})["status"] == "OK"
    and j(43, {"perintah": "status", "ts": NOW, "tanda": t})["status"] == "SUDAH_DIPAKAI"
)
badan = "{}"
tt = hmac.new(b"kunci-tes", f"{int(NOW)}.{badan}".encode(), hashlib.sha256).hexdigest()
assert j(86, {"aksi": "masuk", "ts": NOW, "badan": badan, "tanda": tt})["status"] == "DITERIMA"
assert (
    j(86, {"aksi": "masuk", "ts": NOW, "badan": "{1}", "tanda": tt})["status"]
    == "TANDA_TANGAN_SALAH"
)
assert (
    j(42, {"aktif": True})["status"] == "SAFE_MODE_ON"
    and j(25)["err"] == "SAFE_MODE"
    and j(29)["ok"]
)
assert j(42, {"aktif": False})["status"] == "NORMAL"
for buruk in (
    {"kg": "nan", "dim_cm": [1, 1, 1], "zona": "Z1", "tarif": []},
    {"kg": -1, "dim_cm": [1, 1, 1], "zona": "Z1", "tarif": []},
    {"kg": True, "dim_cm": [1, 1, 1], "zona": "Z1", "tarif": []},
):
    try:
        j(5, buruk)
        raise SystemExit("input buruk lolos")
    except ValueError:
        pass
print("TES 88 MODUL OK")

