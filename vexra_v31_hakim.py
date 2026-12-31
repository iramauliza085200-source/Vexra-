"""HAKIM MARGIN: pemeriksaan akhir sebelum balasan terkirim. Murni (tanpa DB/jaringan).
Dipakai vexra_v31_akal sebagai pemeriksa kedua balasan AI. Daftar pelanggaran kosong = boleh kirim; data rusak = ditolak."""

import re
from decimal import Decimal, InvalidOperation
from typing import List, Optional
from vexra_v31_ide import g14_rekening_liar


def num(n: str) -> Optional[float]:
    n = n.rstrip(".,")
    if "," in n and "." in n:
        dec = "," if n.rfind(",") > n.rfind(".") else "."
        n = n.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif re.fullmatch(r"\d{1,3}([.,]\d{3})+", n):
        n = re.sub(r"[.,]", "", n)
    else:
        n = n.replace(",", ".")
    try:
        return float(n)
    except ValueError:
        return None


#  \b agar "form 12" tidak terbaca RM12
AMT_RE = re.compile(r"(?:\brm|\bmyr|\brp|\bidr)\s*(\d[\d.,]*)", re.I)


def amounts(t: str) -> List[float]:
    return [x for x in (num(m) for m in AMT_RE.findall(t)) if x is not None]


def hakim(balasan, sah, floor, ditawarkan=None, rekening_resmi=()) -> List[str]:
    """balasan: daftar teks; sah: nominal yang dihitung sistem; floor/ditawarkan: total order."""
    salah = []
    try:
        boleh = [Decimal(str(x)) for x in sah]
        batas = Decimal(str(floor))
        tawar = None if ditawarkan is None else Decimal(str(ditawarkan))
        if not all(x.is_finite() for x in boleh + [batas] + ([] if tawar is None else [tawar])):
            raise InvalidOperation
    except (InvalidOperation, TypeError, ValueError):
        return ["data harga rusak"]
    if tawar is not None and tawar < batas:
        salah.append(f"tawaran {tawar} di bawah floor {batas}")
    resmi = {re.sub(r"\D", "", r) for r in rekening_resmi}
    for teks in balasan:
        for a in amounts(teks):
            if not any(abs(Decimal(str(a)) - x) < Decimal("0.005") for x in boleh):
                salah.append(f"nominal {a:g} tidak dihitung sistem")
        for r in g14_rekening_liar(teks, resmi):
            salah.append(f"rekening asing berakhiran {r[-4:]}")
    return salah

