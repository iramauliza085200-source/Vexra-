"""Pohon Merkle RFC 6962 §2.1 (disahkan ulang RFC 9162 §2.1) — SATU-SATUNYA implementasi di seluruh sistem. Hanya stdlib.

Dipakai: titik periksa audit (vexra_v31_base), pustaka titan (ide 22), dan komponen baru berikutnya
(registri invois anti-ganda, bundel bukti arbitrase, paspor produk, telemetri kontainer).

Aturan (RFC 6962 §2.1):
  daun   = SHA-256(0x00 || data)           simpul = SHA-256(0x01 || kiri || kanan)
  pohon kosong = SHA-256("")                n daun dibelah di k = pangkat dua terbesar yang < n (bukan duplikasi daun).
Awalan 0x00/0x01 mencegah serangan preimage-kedua (daun tidak bisa menyamar jadi simpul); tanpa duplikasi daun,
dua daftar berbeda tidak bisa menghasilkan akar yang sama (kelemahan Merkle gaya Bitcoin, CVE-2012-2459).
Bukti inklusi dan bukti konsistensi mengikuti §2.1.1-§2.1.2 (pembuatan) dan RFC 9162 §2.1.3.2/§2.1.4.2 (verifikasi,
mengikat indeks DAN ukuran pohon). Diuji dengan vektor jawaban-tetap Google certificate-transparency (test_merkle.py).
"""

import hashlib
import hmac
from typing import List, Sequence

KOSONG = hashlib.sha256(b"").digest()  # akar pohon tanpa daun


def hash_daun(data: bytes) -> bytes:
    return hashlib.sha256(b"\x00" + data).digest()


def hash_simpul(kiri: bytes, kanan: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + kiri + kanan).digest()


def _k(n: int) -> int:
    return 1 << ((n - 1).bit_length() - 1)  # pangkat dua terbesar yang < n (n >= 2)


def _mth(h: Sequence[bytes], a: int, b: int) -> bytes:  # MTH atas hash daun h[a:b]
    n = b - a
    if n == 1:
        return h[a]
    k = _k(n)
    return hash_simpul(_mth(h, a, a + k), _mth(h, a + k, b))


def _daun(data: Sequence[bytes]) -> List[bytes]:
    return [hash_daun(x) for x in data]


def akar(data: Sequence[bytes]) -> bytes:
    h = _daun(data)
    return _mth(h, 0, len(h)) if h else KOSONG


#  PATH(m, D[n]), urutan dari bawah ke atas
def bukti_inklusi(data: Sequence[bytes], indeks: int) -> List[bytes]:
    h = _daun(data)
    if not 0 <= indeks < len(h):
        raise ValueError("indeks di luar pohon")

    def p(m: int, a: int, b: int) -> List[bytes]:
        if b - a == 1:
            return []
        k = _k(b - a)
        return (
            p(m, a, a + k) + [_mth(h, a + k, b)]
            if m < k
            else p(m - k, a + k, b) + [_mth(h, a, a + k)]
        )

    return p(indeks, 0, len(h))


def verifikasi_inklusi(
    data: bytes, indeks: int, ukuran: int, bukti: Sequence[bytes], akar_: bytes
) -> bool:
    if not (0 <= indeks < ukuran):
        return False
    fn, sn, r = indeks, ukuran - 1, hash_daun(data)
    for p in bukti:
        if sn == 0:
            return False
        if fn & 1 or fn == sn:
            r = hash_simpul(p, r)
            while not fn & 1 and fn != 0:
                fn >>= 1
                sn >>= 1
        else:
            r = hash_simpul(r, p)
        fn >>= 1
        sn >>= 1
    return sn == 0 and hmac.compare_digest(r, akar_)


#  PROOF(m, D[n]): pohon `lama` daun adalah awalan pohon ini
def bukti_konsistensi(data: Sequence[bytes], lama: int) -> List[bytes]:
    h = _daun(data)
    n = len(h)
    if not 0 <= lama <= n:
        raise ValueError("ukuran lama di luar pohon")
    if lama in (0, n):
        return []

    def s(m: int, a: int, b: int, awal: bool) -> List[bytes]:
        if m == b - a:
            return [] if awal else [_mth(h, a, b)]
        k = _k(b - a)
        return (
            s(m, a, a + k, awal) + [_mth(h, a + k, b)]
            if m <= k
            else s(m - k, a + k, b, False) + [_mth(h, a, a + k)]
        )

    return s(lama, 0, n, True)


def verifikasi_konsistensi(
    lama: int, baru: int, akar_lama: bytes, akar_baru: bytes, bukti: Sequence[bytes]
) -> bool:
    if not 0 <= lama <= baru:
        return False
    if lama == baru:
        return not bukti and hmac.compare_digest(akar_lama, akar_baru)
    if lama == 0:
        return not bukti and hmac.compare_digest(akar_lama, KOSONG)
    bukti = list(bukti)
    if not bukti:
        return False
    if lama & (lama - 1) == 0:
        bukti.insert(0, akar_lama)  # lama pangkat dua: akar lama adalah simpul bukti pertama
    fn, sn = lama - 1, baru - 1
    while fn & 1:
        fn >>= 1
        sn >>= 1
    fr = sr = bukti[0]
    for c in bukti[1:]:
        if sn == 0:
            return False
        if fn & 1 or fn == sn:
            fr, sr = hash_simpul(c, fr), hash_simpul(c, sr)
            while not fn & 1 and fn != 0:
                fn >>= 1
                sn >>= 1
        else:
            sr = hash_simpul(sr, c)
        fn >>= 1
        sn >>= 1
    return sn == 0 and hmac.compare_digest(fr, akar_lama) and hmac.compare_digest(sr, akar_baru)

