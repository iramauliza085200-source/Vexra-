"""Regresi modul 61 (tanpa jaringan)."""

import vexra_v31_modul as V
import vexra_v31_outbox as O

S, NOW = V.Memori(), 1_800_000_000 - 1_800_000_000 % 86400 + 2 * 3600


def j(d, n=61, now=NOW):
    return V.jalankan(n, d, V.Konteks(S, "OWNER", "uji", now, None, None, None, b"k"))


dasar = {
    "kapasitas": 100,
    "porsi_repeat": 0.7,
    "repeat": [f"R{i}" for i in range(40)],
    "baru": [f"N{i}" for i in range(40)],
    "template_repeat": "ulang",
    "template_baru": "kenalan",
    "kampanye": "K1",
    "maks_harian": 500,
    "kontrol_persen": 50,
}
assert j(dasar)["dilewati"] == {"TANPA_IZIN": 80}
assert j({"aksi": "optin", "tujuan": "R0", "sumber": " "})["status"] == "SUMBER_IZIN_WAJIB"
for t in dasar["repeat"] + dasar["baru"]:
    j({"aksi": "optin", "tujuan": t, "sumber": "formulir web"})
j({"optout": True, "tujuan": "R1", "id": "x", "jam_lokal": 10, "maks_harian": 5, "teks": ""}, n=40)
r = j(dasar)
assert (
    r["status"] == "DIJADWALKAN"
    and r["antre"] + r["kontrol"] == 79
    and r["dilewati"] == {"OPT_OUT": 1}
)
assert j(dasar)["antre"] == 0  # tidak dobel
assert j(dasar | {"kampanye": "K2"})["dilewati"]["BARU_DIHUBUNGI"] == r["antre"]
kirim = [
    v["tujuan"] for _, v in S.items("mkt_anggota") if v["grup"] == "kirim" and v["kampanye"] == "K1"
]
assert j({"aksi": "konversi", "tujuan": kirim[0], "nilai": 100})["status"] == "DICATAT"
assert j({"aksi": "konversi", "tujuan": "asing"})["status"] == "TIDAK_ADA_KAMPANYE_AKTIF"
lap = j({"aksi": "laporan", "kampanye": "K1"})
assert lap["grup"]["kirim"]["konversi"] == 1 and (lap["status"] == "OK") == (
    min(x["n"] for x in lap["grup"].values()) >= 30
)
dapat = []
O.putaran(lambda n, d: j(d, n), lambda p: (dapat.append(p) or "OK", ""))
assert dapat and all(p["template"]["nama"] in ("ulang", "kenalan") for p in dapat)
print("LULUS marketing", r["antre"], r["kontrol"])

