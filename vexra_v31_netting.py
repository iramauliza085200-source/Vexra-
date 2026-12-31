"""VEXRA v31: CUCI UTANG SEGITIGA. Utang silang antar pihak dinetting menjadi pembayaran paling sedikit.

Contoh: A berutang 100 ke B, B berutang 100 ke C, C berutang 100 ke A. Tiga utang itu saling menghapus: 0 pembayaran.
Mengurangi jumlah transfer sambil menjaga posisi bersih tiap pihak adalah masalah "debt simplification"
(NP-hard di kasus umum, setara partisi himpunan menjadi jumlah-nol terbanyak). Di sini:
  - posisi bersih tiap pihak dihitung dalam sen bulat (tanpa float); jumlah seluruh posisi selalu 0;
  - sampai MAKS_EXACT pihak bernilai tak-nol: pembagian ke kelompok berjumlah-nol TERBANYAK dicari persis (DP bitmask),
    tiap kelompok berukuran k diselesaikan dengan k-1 transfer, sehingga jumlah transfer MINIMUM;
  - di atas itu: pencocokan serakah kreditur-terbesar dengan debitur-terbesar (paling banyak n-1 transfer, tidak dijamin
    minimum, dan dikatakan begitu di hasil).
Modul ini hanya MENGUSULKAN. Tidak ada yang dibukukan (jurnal_post tetap satu-satunya penulis uang) dan tidak ada
pembayaran yang dikirim; pihak yang bersangkutan harus menyepakati dan membayar sendiri.
Perintah admin (WA/Telegram): /cuci A>B 100; B>C 80; C>A RM50   (pemisah ';', jumlah sama dengan /kas lewat baca_sen)
Pemasangan: vexra_v31_netting.pasang() oleh vexra_app.susun. Tes: python test_netting.py
"""

import re
from collections import defaultdict

import vexra_v31_base as v
import vexra_v31_kas as K

MAKS_EXACT = 16
MAKS_BARIS = 100
NAMA = r"[A-Za-z0-9_.\-]{1,30}"
POLA = re.compile(rf"^\s*({NAMA})\s*>\s*({NAMA})\s+(.+?)\s*$")


def baca_utang(teks: str) -> list:
    """'A>B 100; B>C RM80' -> [(A, B, 10000), (B, C, 8000)]. Salah satu baris cacat menolak seluruhnya."""
    baris = [b for b in str(teks).split(";") if b.strip()]
    if not baris:
        raise ValueError("format: /cuci A>B 100; B>C 80")
    if len(baris) > MAKS_BARIS:
        raise ValueError(f"maksimal {MAKS_BARIS} utang sekali cuci")
    hasil = []
    for b in baris:
        m = POLA.match(b)
        if not m:
            raise ValueError(f"baris tidak terbaca: {b.strip()[:40]!r}")
        a, c, jumlah = m.group(1), m.group(2), K.baca_sen(m.group(3))
        if a.lower() == c.lower():
            raise ValueError(f"{a} berutang kepada dirinya sendiri")
        hasil.append((a, c, jumlah))
    return hasil


def posisi_bersih(utang) -> dict:
    """Pihak -> sen bersih. Positif = berhak menerima, negatif = harus membayar. Jumlah seluruh nilai selalu 0."""
    net = defaultdict(int)
    for debitur, kreditur, sen in utang:
        net[debitur] -= sen
        net[kreditur] += sen
    return {k: x for k, x in net.items() if x}


def _kelompok_nol(nilai: list) -> list:
    """Bagi indeks menjadi kelompok berjumlah nol sebanyak mungkin (jumlah semua nilai harus 0)."""
    n = len(nilai)
    jum = [0] * (1 << n)
    for m in range(1, 1 << n):
        jum[m] = jum[m & (m - 1)] + nilai[(m & -m).bit_length() - 1]
    dp, asal = [0] * (1 << n), [0] * (1 << n)
    for m in range(1, 1 << n):
        terbaik, bit, sisa = -1, 0, m
        while sisa:
            b = sisa & -sisa
            sisa ^= b
            if dp[m ^ b] > terbaik:
                terbaik, bit = dp[m ^ b], b
        dp[m], asal[m] = terbaik + (1 if jum[m] == 0 else 0), bit
    urut, m = [], (1 << n) - 1
    while m:
        urut.append(asal[m].bit_length() - 1)
        m ^= asal[m]
    urut.reverse()
    grup, kini, s = [], [], 0
    for i in urut:
        kini.append(i)
        s += nilai[i]
        if s == 0:
            grup.append(kini)
            kini = []
    return grup


def _serakah(net: dict) -> list:
    """Kreditur terbesar menerima dari debitur terbesar; tiap langkah melunasi sedikitnya satu pihak."""
    kre = sorted(((x, k) for k, x in net.items() if x > 0), key=lambda t: (-t[0], t[1]))
    deb = sorted(((-x, k) for k, x in net.items() if x < 0), key=lambda t: (-t[0], t[1]))
    kre, deb, hasil = [list(t) for t in kre], [list(t) for t in deb], []
    while kre and deb:
        kre.sort(key=lambda t: (-t[0], t[1]))
        deb.sort(key=lambda t: (-t[0], t[1]))
        jumlah = min(kre[0][0], deb[0][0])
        hasil.append((deb[0][1], kre[0][1], jumlah))
        kre[0][0] -= jumlah
        deb[0][0] -= jumlah
        kre = [t for t in kre if t[0]]
        deb = [t for t in deb if t[0]]
    return hasil


def rencana(utang) -> dict:
    """Rencana pembayaran: {'net', 'transfer', 'minimum' (True bila terbukti minimum), 'utang_awal'}."""
    net = posisi_bersih(utang)
    transfer, minimum = transfer_dari_posisi(net)
    return {"net": net, "transfer": transfer, "minimum": minimum, "utang_awal": len(utang)}


def transfer_dari_posisi(net: dict) -> tuple:
    """Posisi bersih (jumlahnya 0) -> (daftar transfer, True bila jumlah transfer terbukti minimum)."""
    pihak = sorted(net)
    if len(pihak) <= MAKS_EXACT:
        transfer = []
        for g in _kelompok_nol([net[p] for p in pihak]):
            transfer += _serakah({pihak[i]: net[pihak[i]] for i in g})
        minimum = True
    else:
        transfer, minimum = _serakah(net), False
    return transfer, minimum


def jawab(t: str, teks: str) -> str:
    try:
        r = rencana(baca_utang(teks))
    except ValueError as e:
        return f"Cuci utang: {e}"
    if not r["net"]:
        return f"Cuci utang: {r['utang_awal']} utang saling menghapus semuanya. 0 pembayaran diperlukan."
    baris = [
        f"Cuci utang: {r['utang_awal']} utang jadi {len(r['transfer'])} pembayaran"
        + ("." if r["minimum"] else " (perkiraan serakah, belum tentu paling sedikit).")
    ]
    baris += [
        f"- {p}: {'terima' if x > 0 else 'bayar'} RM{K.rm(abs(x))}" for p, x in sorted(r["net"].items())
    ]
    baris += [f"{a} bayar {b} RM{K.rm(s)}" for a, b, s in r["transfer"]]
    baris.append("Ini USULAN. Tidak ada yang dibukukan atau dikirim; pihak terkait harus menyepakati dan membayar sendiri.")
    return "\n".join(baris)


def f_cuci(t, p):
    return jawab(t, " ".join(p[1:]))


_terpasang: set = set()


def pasang() -> None:
    """Dipanggil perakit aplikasi (vexra_app.susun). Idempoten."""
    if id(v) in _terpasang:
        return
    v.cmd("/cuci")(f_cuci)
    _terpasang.add(id(v))

