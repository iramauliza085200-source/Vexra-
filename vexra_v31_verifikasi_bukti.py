"""Verifikasi paket bukti VEXRA KENDALI di luar server, tanpa database.

    python vexra_v31_verifikasi_bukti.py bukti-7.json KUNCI_PUBLIK_HEX

Kunci publik diberikan saat menyegel; simpan di luar server.
"""

import base64
import json
import pathlib
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import vexra_v31_merkle as MK
import vexra_v31_saksi as saksi


def _titik(note: str, pub: bytes) -> tuple:
    teks, asal, n, akar, baris = saksi.urai(note)
    for b in baris:
        ttd = saksi.buka_baris(b, asal, 1, pub)
        if ttd:
            Ed25519PublicKey.from_public_bytes(pub).verify(ttd, teks.encode())
            return n, akar
    raise InvalidSignature


def periksa(paket: dict, pub_hex: str) -> bool:
    try:
        pub = bytes.fromhex(pub_hex)
        n, akar = _titik(paket["note"], pub)
        if not MK.verifikasi_inklusi(paket["catatan"].encode(), paket["indeks"], n,
                                     [base64.b64decode(x) for x in paket["inklusi"]], akar):
            return False
        if "note_lama" in paket:
            n0, akar0 = _titik(paket["note_lama"], pub)
            return MK.verifikasi_konsistensi(n0, n, akar0, akar, [base64.b64decode(x) for x in paket["konsistensi"]])
        return True
    except (InvalidSignature, ValueError, KeyError, TypeError):
        return False


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sah = periksa(json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")), sys.argv[2])
    print("SAH" if sah else "TIDAK SAH")
    sys.exit(0 if sah else 1)

