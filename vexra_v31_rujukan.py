"""Rujukan pembayaran unik per invois (ISO 11649 RF Creditor Reference) dan pembaca mutasi bank ISO 20022 camt.053.

Murni: tanpa basis data, tanpa jaringan. Pencocokan uang masuk memakai RUJUKAN, bukan nominal yang diubah-ubah.
Dasar: ISO 11649:2009 (format 2!a2!n21c; digit periksa ISO/IEC 7064 MOD 97-10: tambahkan RF00, huruf A=10..Z=35,
digit periksa = 98 - (sisa mod 97)); ISO 20022 camt.053 (Ntry/Amt, CdtDbtInd, NtryRef, AcctSvcrRef,
NtryDtls/TxDtls/Refs/EndToEndId, RmtInf/Ustrd, RmtInf/Strd/CdtrRefInf/Ref).
Vektor uji baku: RF18539007547034 (Wikipedia 'Creditor Reference', python-stdnum, iso_11649 crate).
"""

from __future__ import annotations

import hashlib
import re
import secrets
import xml.etree.ElementTree as ET  # hanya untuk tipe Element; penguraian lewat defusedxml
from decimal import Decimal, InvalidOperation

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as defused_fromstring

#  tanpa huruf yang mudah tertukar saat diketik pembeli (I, O) dan tanpa angka 0/1 yang mirip huruf
ALFABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
PANJANG_BADAN = 10  # RF + 2 digit periksa + 10 = 14 karakter, jauh di bawah batas 25 karakter ISO 11649


def _angka(s: str) -> str:
    return "".join(str(int(c, 36)) for c in s.upper())


def digit_periksa(badan: str) -> str:
    b = re.sub(r"[^0-9A-Za-z]", "", badan).upper()
    if not 1 <= len(b) <= 21:
        raise ValueError("badan rujukan harus 1..21 karakter alfanumerik")
    return f"{98 - int(_angka(b + 'RF00')) % 97:02d}"


def rf_buat(badan: str) -> str:
    b = re.sub(r"[^0-9A-Za-z]", "", badan).upper()
    return "RF" + digit_periksa(b) + b


def rf_sah(ref: str) -> bool:
    r = re.sub(r"[\s-]", "", str(ref)).upper()
    if not re.fullmatch(r"RF\d{2}[0-9A-Z]{1,21}", r):
        return False
    return int(_angka(r[4:] + r[:4])) % 97 == 1


def rujukan_baru(acak=secrets) -> str:
    """Rujukan acak kriptografis 14 karakter; keunikan dijamin indeks UNIQUE di basis data (ulangi bila bentrok)."""
    return rf_buat("".join(acak.choice(ALFABET) for _ in range(PANJANG_BADAN)))


def tampil(ref: str) -> str:
    """Bentuk cetak ISO 11649 Annex A: kelompok 4 karakter."""
    r = re.sub(r"\s", "", ref)
    return " ".join(r[i : i + 4] for i in range(0, len(r), 4))


def padat(teks: str) -> str:
    """Keterangan bank dipadatkan (huruf besar, tanpa spasi/tanda baca) agar rujukan yang dipotong-potong bank tetap ketemu."""
    return re.sub(r"[^0-9A-Z]", "", str(teks).upper())


def cari_rujukan(teks: str, daftar) -> list[str]:
    """Rujukan dari ``daftar`` yang muncul di keterangan transfer (sah ISO 11649 saja)."""
    p = padat(teks)
    return [r for r in dict.fromkeys(daftar) if r and rf_sah(r) and r in p]


def _strip(e: ET.Element) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _teks(e: ET.Element, nama: str) -> list[str]:
    return [x.text.strip() for x in e.iter() if _strip(x) == nama and x.text and x.text.strip()]


def _akar(xml_text: str) -> ET.Element:
    try:
        return defused_fromstring(xml_text, forbid_dtd=True)
    except DefusedXmlException as e:
        raise ValueError("DTD ditolak") from e


def _entri(root: ET.Element):
    """(elemen Ntry, sisi, Amt, nilai, tanggal, keterangan) untuk entri yang SUDAH dibukukan bank.

    Entri PDNG (tertunda) dan INFO belum menjadi uang di rekening, jadi dilewati.
    """
    for n in (e for e in root.iter() if _strip(e) == "Ntry"):
        sts = next((x for x in n if _strip(x) == "Sts"), None)
        if sts is not None and "".join(sts.itertext()).strip() not in ("", "BOOK"):
            continue
        sisi = (_teks(n, "CdtDbtInd") or [""])[0]
        amt = next((x for x in n if _strip(x) == "Amt"), None)
        if sisi not in ("CRDT", "DBIT") or amt is None:
            continue
        try:
            nilai = Decimal(amt.text.strip())
        except (InvalidOperation, AttributeError):
            continue
        if not nilai.is_finite() or nilai <= 0:
            continue
        tgl = (_teks(n, "Dt") or _teks(n, "DtTm") or [""])[0][:10]
        catatan = " ".join(
            _teks(n, "Ustrd") + _teks(n, "Ref") + _teks(n, "EndToEndId") + _teks(n, "AddtlNtryInf") + _teks(n, "AddtlTxInf")
        )
        yield n, sisi, amt, nilai, tgl, catatan


def camt053(xml_text: str) -> list[dict]:
    """Entri KREDIT (uang masuk) terbukukan. DTD/entitas ditolak (anti XXE). Tiap hasil:
    txid (stabil), amount (Decimal), ccy, tanggal, catatan (semua keterangan + rujukan, untuk pencocokan)."""
    hasil: list[dict] = []
    for n, sisi, amt, nilai, tgl, catatan in _entri(_akar(xml_text)):
        if sisi != "CRDT":
            continue
        acuan = (_teks(n, "NtryRef") or _teks(n, "AcctSvcrRef") or [""])[0]
        txid = acuan or "C053-" + hashlib.sha256(f"{tgl}|{nilai}|{catatan}".encode()).hexdigest()[:24]
        hasil.append(dict(txid=txid, amount=nilai, ccy=amt.get("Ccy") or "", tanggal=tgl, catatan=catatan))
    return hasil


def camt053_penyata(xml_text: str) -> dict:
    """Satu penyata lengkap untuk rekonsiliasi: saldo pembuka (OPBD/PRCD), penutup (CLBD), semua mutasi.
    Nilai Decimal bertanda (kredit positif)."""
    root = _akar(xml_text)
    stmt = [e for e in root.iter() if _strip(e) == "Stmt"]
    if len(stmt) != 1:
        raise ValueError("berkas harus berisi tepat satu Stmt")
    s = stmt[0]
    saldo = {}
    for b in (x for x in s if _strip(x) == "Bal"):
        kode = (_teks(b, "Cd") or [""])[0]
        amt = next((x for x in b if _strip(x) == "Amt"), None)
        sisi = (_teks(b, "CdtDbtInd") or [""])[0]
        tgl = (_teks(b, "Dt") or _teks(b, "DtTm") or [""])[-1][:10]
        if kode in ("OPBD", "PRCD", "CLBD") and amt is not None and sisi in ("CRDT", "DBIT"):
            saldo[kode] = (tgl, Decimal(amt.text.strip()) * (1 if sisi == "CRDT" else -1), amt.get("Ccy"))
    awal, akhir = saldo.get("OPBD") or saldo.get("PRCD"), saldo.get("CLBD")
    acct = next((x for x in s if _strip(x) == "Acct"), None)
    rekening = ((_teks(acct, "IBAN") or _teks(acct, "Id")) if acct is not None else []) or [""]
    nomor = next((x.text.strip() for x in s if _strip(x) == "Id" and x.text), "")
    if not (awal and akhir and rekening[0] and nomor):
        raise ValueError("Stmt wajib punya Id, rekening, saldo OPBD/PRCD dan CLBD")
    mutasi = [(t, v if sisi == "CRDT" else -v, c) for _, sisi, _, v, t, c in _entri(s)]
    return {"rekening": rekening[0], "nomor": nomor, "awal": awal, "akhir": akhir, "mutasi": mutasi}

