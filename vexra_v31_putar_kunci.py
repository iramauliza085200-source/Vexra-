"""VEXRA v31: pindahkan semua data tersandi ke FIELD_KEY yang baru.

Urutan tanpa henti layanan (semua instance diulang di tiap langkah):
  1. FIELD_KEY=lama, FIELD_KEY_LAMA=baru   (semua sudah bisa membaca kunci baru)
  2. FIELD_KEY=baru, FIELD_KEY_LAMA=lama   (tulisan baru memakai kunci baru)
  3. python vexra_v31_putar_kunci.py       (aman diulang)
  4. python vexra_v31_putar_kunci.py --periksa  harus 0, lalu hapus FIELD_KEY_LAMA
Simpan kunci lama selama cadangan database yang memakainya masih disimpan.
Acuan: OWASP Cryptographic Storage dan Secrets Management Cheat Sheet. Tes: python test_putar_kunci.py
"""

import os
import sys

import vexra_v31_base as v
import vexra_v31_gaji_sandi as gaji
import vexra_v31_portal as portal
from vexra_v31_rahasia import buka, kunci_aktif, sandi
from vexra_v31_setelan import RAHASIA

#  (tabel, kolom identitas, kolom tersandi). Kolom sandi baru WAJIB didaftarkan di sini.
KOLOM = [
    ("pii_kunci", ("tenant_id", "subjek"), "kunci"),
    ("ent_bank_accounts", ("id",), "nomor"),
    ("ent_mfa", ("name",), "secret"),
    ("kanal_token", ("tenant_id", "akun"), "akses"),
    ("kanal_token", ("tenant_id", "akun"), "segar"),
    *((t, ident, "rahasia") for t, (ident, _) in gaji.TABEL.items()),
]


def putar(tulis: bool = True) -> int:
    """Jumlah nilai yang belum memakai kunci aktif; bila `tulis`, sekaligus dipindahkan."""
    if not os.getenv("FIELD_KEY"):
        raise ValueError("FIELD_KEY kosong")
    n = 0
    with v.tx():
        for t, ident, kol in KOLOM:
            if not v.sql("SELECT to_regclass(%s)", (t,)).fetchone()[0]:
                continue  # modul belum pernah dipasang
            q = f"SELECT {','.join(ident)},{kol} FROM {t} WHERE {kol} IS NOT NULL AND {kol}<>''"  # nosec B608
            for r in v.sql(q + (" FOR UPDATE" if tulis else "")).fetchall():
                *kunci, nilai = tuple(r[k] for k in (*ident, kol))
                if kunci_aktif(nilai):
                    continue
                n += 1
                if tulis:  # nilai polos lama ikut tersandi
                    di = " AND ".join(f"{k}=%s" for k in ident)
                    v.sql(f"UPDATE {t} SET {kol}=%s WHERE {di}", (sandi(buka(nilai)), *kunci))  # nosec B608
        toko = portal.toko()[1]
        s = toko.get("setelan", "toko") or {}
        basi = [k for k in RAHASIA if s.get(k) and not kunci_aktif(s[k])]
        n += len(basi)
        if tulis and basi:
            toko.put("setelan", "toko", s | {k: sandi(buka(s[k])) for k in basi})
    return n


if __name__ == "__main__":
    if sys.argv[1:] == ["--periksa"]:
        sisa = putar(False)
        print("belum memakai kunci aktif:", sisa)
        sys.exit(1 if sisa else 0)
    print("dipindahkan:", putar(), "nilai")

