"""Impor CSV atau Excel (.xlsx) untuk cutover: kontak, karyawan, saldo awal, dan penyesuaian stok massal.

Semua baris lewat aturan yang sama dengan isian satu per satu. Satu baris salah membatalkan seluruh impor.
Tanpa jalankan=ya hanya diperiksa (tidak ada yang tersimpan). Tes: python test_impor_data.py
"""

import base64
import binascii
import csv
import functools
import io
import re
import zipfile

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring

import vexra_v31_base as v
import vexra_v31_erp as erp

KOLOM = {
    "kontak": (("phone", "country"), ("name", "lang", "utc_offset", "consent", "consent_note")),
    "karyawan": (("name", "role", "country", "salary"), ("ded_employee", "cost_employer")),
    "saldo_awal": (("akun",), ("debit", "kredit")),
    "stok": (("grade", "qty", "reason"), ("cabang", "lokasi")),
}
AKSI_BARIS = {"kontak": "contact_add", "karyawan": "emp_add", "stok": "adjust"}
#  akun yang punya buku pembantu: diisi lewat modulnya (PO, stok, faktur), bukan saldo awal manual
TERKUNCI = {"1100", "1110", "1200", "1300", "1400", "2000", "2300"}
MAKS = 2000


class _Batal(Exception):
    pass


_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _xlsx_ke_csv(b64: str) -> str:
    """Lembar pertama (ECMA-376 SpreadsheetML) menjadi teks CSV; aturan baris tetap satu, di _baca."""
    try:
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(b64, validate=True)))
        if sum(i.file_size for i in z.infolist()) > 20_000_000:
            raise erp.Bad("berkas Excel terlalu besar")
        bersama = []
        if "xl/sharedStrings.xml" in z.namelist():
            bersama = ["".join(t.text or "" for t in si.iter(_NS + "t"))
                       for si in fromstring(z.read("xl/sharedStrings.xml")).findall(_NS + "si")]
        lembar = sorted((n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[0]))
        keluar = io.StringIO()
        tulis = csv.writer(keluar, lineterminator="\n")
        for row in fromstring(z.read(lembar[0])).iter(_NS + "row"):
            sel = {}
            for c in row.findall(_NS + "c"):
                kol = 0
                for h in re.match(r"[A-Z]+", c.get("r")).group():
                    kol = kol * 26 + ord(h) - 64
                if kol > 50:
                    raise erp.Bad("maksimal 50 kolom")
                if c.find(_NS + "f") is not None:
                    raise erp.Bad(f"sel {c.get('r')} berisi rumus; simpan sebagai nilai dulu")
                t, x = c.get("t"), c.findtext(_NS + "v") or ""
                if t == "s":
                    x = bersama[int(x)]
                elif t == "inlineStr":
                    x = "".join(e.text or "" for e in c.iter(_NS + "t"))
                elif t is None and x:  # angka: 6.0123456789E10 -> 60123456789
                    angka = float(x)
                    if angka.is_integer() and abs(angka) < 1e15:
                        x = str(int(angka))
                sel[kol] = x
            tulis.writerow([sel.get(i, "") for i in range(1, max(sel, default=0) + 1)])
        return keluar.getvalue()
    except (binascii.Error, zipfile.BadZipFile, ParseError, DefusedXmlException, IndexError, AttributeError, TypeError, ValueError) as e:
        raise erp.Bad("berkas .xlsx tidak sah") from e


def baca_csv(teks: str, wajib: tuple, boleh: tuple, maks: int) -> list:
    """Pembaca CSV tunggal: (nomor baris, isi) dengan judul kolom yang diperiksa ketat."""
    teks = teks.lstrip("\ufeff")
    pemisah = ";" if teks.split("\n", 1)[0].count(";") > teks.split("\n", 1)[0].count(",") else ","
    r = csv.DictReader(io.StringIO(teks), delimiter=pemisah)
    kepala = [str(x).strip().lower() for x in (r.fieldnames or [])]
    hilang, asing = [k for k in wajib if k not in kepala], [k for k in kepala if k not in wajib + boleh]
    if hilang or asing or len(set(kepala)) != len(kepala):
        raise erp.Bad(f"baris judul tidak sah. Wajib: {', '.join(wajib)}. Opsional: {', '.join(boleh)}")
    r.fieldnames = kepala
    baris = []
    for x in r:
        if None in x:
            raise erp.Bad(f"baris {r.line_num}: kolom lebih banyak dari judul")
        isi = {k: str(val).strip() for k, val in x.items() if val and str(val).strip()}
        if isi:
            baris.append((r.line_num, isi))
        if len(baris) > maks:
            raise erp.Bad(f"maksimal {maks} baris per berkas")
    if not baris:
        raise erp.Bad("tidak ada baris data")
    return baris


def _saldo_awal(baris: list, tanggal: str, oleh: str) -> None:
    jurnal, lihat = [], set()
    for no, x in baris:
        akun = x.get("akun", "")
        if akun not in erp.ACCOUNTS or erp.ACCOUNTS[akun][1] not in "ALE":
            raise erp.Bad(f"baris {no}: akun neraca tidak dikenal")
        if akun in TERKUNCI:
            raise erp.Bad(f"baris {no}: akun {akun} diisi lewat modulnya (PO, stok, faktur), bukan saldo awal")
        if akun in lihat:
            raise erp.Bad(f"baris {no}: akun {akun} muncul dua kali")
        lihat.add(akun)
        debit, kredit = erp.sen(x.get("debit") or 0), erp.sen(x.get("kredit") or 0)
        if bool(debit) == bool(kredit):
            raise erp.Bad(f"baris {no}: isi tepat satu, debit atau kredit")
        jurnal.append((akun, debit, kredit))
    if not erp.post(tanggal, "Saldo awal (impor)", jurnal, f"saldo_awal:{erp.TENANT}", oleh):
        raise erp.Bad("saldo awal sudah pernah diimpor")


def a_impor_csv(d, u):
    """jenis: kontak, karyawan, saldo_awal (+tanggal), stok. Isi csv atau xlsx (base64). jalankan=ya untuk menyimpan."""
    jenis = str(d.get("jenis", "")).strip().lower()
    if jenis not in KOLOM:
        raise erp.Bad("jenis: " + ", ".join(KOLOM))
    xlsx = d.get("xlsx")
    teks = _xlsx_ke_csv(erp.text(xlsx, 900_000)) if xlsx else erp.text(d.get("csv"), 900_000)
    baris = baca_csv(teks, *KOLOM[jenis], MAKS)
    tanggal = erp.day_of(d.get("tanggal") or erp.today())
    jalankan = str(d.get("jalankan", "")).lower() == "ya"
    try:
        with v.tx():
            if jenis == "saldo_awal":
                _saldo_awal(baris, tanggal, u["name"])
            else:
                simpan = functools.partial(erp.jalankan, AKSI_BARIS[jenis])
                for no, x in baris:
                    try:
                        simpan(x, u)
                    except (erp.Bad, ValueError) as e:
                        raise erp.Bad(f"baris {no}: {e}") from e
            if not jalankan:
                raise _Batal
    except _Batal:
        pass
    return {"jenis": jenis, "baris_valid": len(baris), "disimpan": jalankan}


def pasang() -> None:
    erp.daftarkan_aksi({"impor_csv": ("owner", a_impor_csv)})

