"""VEXRA v31: satu-satunya pintu baca/tulis angka payroll dan profil pajak, disandikan bila FIELD_KEY diisi.

Nilai digabung jadi satu teks AES-256-GCM di kolom `rahasia`; kolom aslinya NULL. Teks itu memuat identitas
barisnya, jadi tidak bisa dipindah ke baris lain tanpa ketahuan. Penjumlahan dilakukan di Python.
Tanpa FIELD_KEY perilaku lama tetap (kolom polos). Balik ke polos: python vexra_v31_gaji_sandi.py --buka
Batas: nama karyawan tetap polos (dipakai pencarian); belum ada rotasi kunci.
Acuan: OWASP Cryptographic Storage Cheat Sheet; NIST SP 800-38D. Tes: python test_gaji_sandi.py
"""

import json
import os

import vexra_v31_base as v
from vexra_v31_rahasia import buka, sandi

#  tabel -> (kolom identitas, kolom rahasia)
TABEL = {
    "employees": (("id",), ("salary", "ded_employee", "cost_employer")),
    "payslips": (("period", "emp"), ("gross", "unpaid", "ded", "net", "employer")),
    "hr_gaji_tambahan": (("id",), ("sen", "ket")),
    "hr_profil_pajak": (("tenant_id", "emp"), ("lahir", "warga", "residen", "kategori", "anak", "difabel",
                                               "pasangan_difabel", "skbbk", "zakat")),
    "hr_statutori": (("tenant_id", "period", "emp"), ("upah", "bonus", "epf_pekerja", "epf_majikan", "socso_pekerja",
                                                      "socso_majikan", "eis_pekerja", "eis_majikan", "skbbk", "pcb", "zakat")),
    "hr_id_pajak": (("tenant_id", "emp"), ("no_cukai", "kode_istri", "ic_lama", "ic_baru", "paspor", "negara", "no_pekerja")),
}


def aktif() -> bool:
    return bool(os.getenv("FIELD_KEY"))


def _ident(t: str, r: dict) -> str:
    return ":".join([t] + [str(r[k]) for k in TABEL[t][0]])


def _segel(t: str, r: dict) -> dict:
    kolom = TABEL[t][1]
    teks = sandi(json.dumps({"_id": _ident(t, r), **{k: r[k] for k in kolom}}))
    return {**r, **dict.fromkeys(kolom), "rahasia": teks}


def _urai(t: str, r) -> dict:
    d = dict(r)
    teks = d.pop("rahasia", None)
    if teks:
        isi = json.loads(buka(teks))
        if isi.pop("_id") != _ident(t, d):
            raise ValueError(f"data {t} dipindah dari baris lain")
        d.update(isi)
    return d


def baca(t: str, syarat: str = "", a: tuple = ()) -> list:
    return [_urai(t, r) for r in v.sql(f"SELECT * FROM {t} {syarat}", a).fetchall()]  # nosec B608 - t dari TABEL


def tulis(t: str, baris: dict):
    """Sisipkan satu baris; mengembalikan id untuk tabel berserial."""
    TABEL[t]  # hanya tabel terdaftar
    serial = TABEL[t][0] == ("id",)
    if aktif():
        if serial:  # id diambil dulu supaya teks polos tidak pernah masuk tabel
            baris = {"id": v.sql("SELECT nextval(pg_get_serial_sequence(%s,'id'))", (t,)).fetchone()[0], **baris}
        baris = _segel(t, baris)
    q = f"INSERT INTO {t}({','.join(baris)}) VALUES({','.join(['%s'] * len(baris))})"  # nosec B608
    if serial:
        return v.sql(q + " RETURNING id", tuple(baris.values())).fetchone()[0]
    v.sql(q, tuple(baris.values()))


def _ubah(t: str, r: dict) -> None:
    ident, kolom = TABEL[t]
    set_ = ",".join(f"{k}=%s" for k in (*kolom, "rahasia"))
    di = " AND ".join(f"{k}=%s" for k in ident)
    v.sql(f"UPDATE {t} SET {set_} WHERE {di}", tuple(r[k] for k in (*kolom, "rahasia", *ident)))  # nosec B608


def segel_lama() -> int:
    """Sandikan baris polos yang sudah ada. Aman diulang dan dijalankan banyak worker sekaligus."""
    if not aktif():
        return 0
    n = 0
    with v.tx():
        for t in TABEL:
            for r in v.sql(f"SELECT * FROM {t} WHERE rahasia IS NULL FOR UPDATE").fetchall():  # nosec B608
                _ubah(t, _segel(t, dict(r)))
                n += 1
    return n


def buka_semua() -> int:
    """Kembalikan ke kolom polos (rollback). Butuh FIELD_KEY yang sama."""
    n = 0
    with v.tx():
        for t in TABEL:
            for r in baca(t, "WHERE rahasia IS NOT NULL FOR UPDATE"):
                _ubah(t, {**r, "rahasia": None})
                n += 1
    return n


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--buka"]:
        import vexra_v31_erp  # noqa: F401 - memastikan skema ada

        print("dibuka:", buka_semua(), "baris. Kosongkan FIELD_KEY hanya bila modul lain tidak memakainya.")

