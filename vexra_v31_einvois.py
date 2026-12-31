"""VEXRA v31: e-invois UBL 2.1, SATU-SATUNYA pembangun UBL di seluruh sistem.

Dua profil, satu mesin hitung:
  myinvois  LHDN MyInvois SDK, Invoice v1.1 (kode jenis 01). Pajak per baris dan per jenis pajak,
            TIN + nomor pendaftaran kedua pihak, kode MSIC penjual, jam terbit UTC, kurs ke MYR
            bila mata uang bukan MYR. Wajib ditandatangani digital oleh penerbit.
  peppol    Peppol BIS Billing 3.0 (EN 16931, kode jenis 380). CustomizationID, ProfileID,
            EndpointID kedua pihak, kategori PPN, cara bayar, BuyerReference atau OrderReference.

Sumber rujukan (diambil 2026-12-20):
  https://sdk.myinvois.hasil.gov.my/documents/   (bidang wajib, pajak per jenis pajak)
  https://sdk.myinvois.hasil.gov.my/types/       (Invoice v1.1; tanda tangan digital)
  https://docs.peppol.eu/poacc/billing/3.0/syntax/ubl-invoice/   (urutan elemen, kardinalitas)
  EN 16931-1:2017 aturan BR-CO-17 (PPN per kategori = dasar x tarif, dibulatkan 2 desimal)

Batas yang sengaja dinyatakan terang, bukan disembunyikan:
  - Modul ini memeriksa KELENGKAPAN bidang wajib dan konsistensi angka. Ia bukan validator resmi:
    skema Schematron Peppol dan validator MyInvois tetap harus dijalankan sebelum rilis.
  - Tanda tangan digital MyInvois (XAdES, SHA-256, RSA) butuh sertifikat penerbit. Kuncinya
    TIDAK disimpan di sini: pemanggil memberi fungsi `tanda_tangan` (KMS/HSM). Tanpa fungsi itu
    dokumen myinvois dikembalikan dengan siap_kirim=False.
  - Kadar pajak, kode klasifikasi, dan kode MSIC diisi pemanggil. Modul tidak mengarang angka.
Tes: python test_einvois.py
"""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

NS_INV = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
NS_CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
NS_CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
ET.register_namespace("", NS_INV)
ET.register_namespace("cac", NS_CAC)
ET.register_namespace("cbc", NS_CBC)

PEPPOL_CUSTOM = "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0"
PEPPOL_PROFIL = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
PROFIL = ("myinvois", "peppol")
ID_JENIS_MYINVOIS = ("BRN", "NRIC", "PASSPORT", "ARMY")
KATEGORI_PPN = {"S", "Z", "E", "AE", "K", "G", "O", "L", "M"}
KATEGORI_PPN_BERTARIF = {"S", "Z", "L", "M"}  # sisanya wajib alasan pembebasan (EN 16931)
SEN = Decimal("0.01")
#  Kode jenis pajak MyInvois: https://sdk.myinvois.hasil.gov.my/codes/tax-types/ (diambil 2026-12-20)
JENIS_PAJAK_MYINVOIS = {"01", "02", "03", "04", "05", "06", "E"}
MAKS_NO_MYINVOIS = 50  # SDK 1.0 Release, pembaruan 03 Jul 2026: nomor e-Invois paling banyak 50 karakter
MAKS_ALASAN_BEBAS = 300  # panjang TaxExemptionReason
_TGL = re.compile(r"\d{4}-\d{2}-\d{2}")
_JAM_UTC = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\dZ")


def _tanggal_sah(t) -> bool:
    """YYYY-MM-DD yang benar menurut kalender; 'N/A' dan tanggal mustahil (2026-02-30) ditolak."""
    if not _TGL.fullmatch(str(t)):
        return False
    try:
        date.fromisoformat(str(t))
    except ValueError:
        return False
    return True


class KesalahanInvois(ValueError):
    def __init__(self, masalah) -> None:
        self.masalah = list(masalah)
        super().__init__("; ".join(self.masalah))


@dataclass
class Hasil:
    xml: str
    siap_kirim: bool
    catatan: list = field(default_factory=list)


def _d(x, nama, masalah) -> Decimal | None:
    if isinstance(x, float):  # float membawa galat biner; uang masuk sebagai teks atau Decimal
        masalah.append(f"{nama}: jangan kirim float, kirim teks/Decimal")
        return None
    try:
        v = Decimal(str(x))
    except InvalidOperation:
        masalah.append(f"{nama}: bukan angka")
        return None
    if not v.is_finite():
        masalah.append(f"{nama}: bukan angka hingga")
        return None
    return v


def _r2(v: Decimal) -> Decimal:
    return v.quantize(SEN, ROUND_HALF_UP)


def _hitung(dok, profil, masalah):
    """Satu-satunya tempat angka dihitung: baris yang sudah dihitung dan ringkasan pajak."""
    baris = []
    for i, b in enumerate(dok.get("baris") or [], 1):
        qty = _d(b.get("qty"), f"baris {i} qty", masalah)
        harga = _d(b.get("harga"), f"baris {i} harga", masalah)
        pj = b.get("pajak") or {}
        tarif = _d(pj.get("tarif", "0"), f"baris {i} tarif", masalah)
        if qty is None or harga is None or tarif is None:
            continue
        if qty <= 0 or harga < 0 or tarif < 0:
            masalah.append(f"baris {i}: qty harus > 0, harga dan tarif tidak boleh negatif")
            continue
        net = _r2(qty * harga)
        kat = str(pj.get("kategori", ""))
        pajak_baris = _r2(net * tarif / 100)
        baris.append(
            dict(i=i, b=b, qty=qty, harga=harga, net=net, kat=kat, tarif=tarif, pajak=pajak_baris)
        )
    grup = {}
    for r in baris:
        kunci = (r["kat"], r["tarif"])
        g = grup.setdefault(kunci, dict(dasar=Decimal(0), pajak=Decimal(0), alasan=""))
        g["dasar"] += r["net"]
        g["pajak"] += r["pajak"]  # myinvois: jumlah pajak baris
        g["alasan"] = g["alasan"] or str((r["b"].get("pajak") or {}).get("alasan", ""))
    if profil == "peppol":  # BR-CO-17: PPN per kategori = dasar x tarif, dibulatkan sekali
        for (_, tarif), g in grup.items():
            g["pajak"] = _r2(g["dasar"] * tarif / 100)
    return baris, grup


def periksa(dok, profil) -> list:
    """Daftar masalah kelengkapan. Kosong = lolos pemeriksaan internal (bukan validator resmi)."""
    m = []
    if profil not in PROFIL:
        return [f"profil harus salah satu dari {PROFIL}"]
    for k in ("no", "tanggal", "mata_uang"):
        if not dok.get(k):
            m.append(f"{k} wajib")
    mu = str(dok.get("mata_uang", ""))
    if mu and not (len(mu) == 3 and mu.isalpha() and mu.isupper()):
        m.append("mata_uang harus kode ISO 4217 alpha-3 huruf besar")
    if dok.get("tanggal") and not _tanggal_sah(dok["tanggal"]):
        m.append("tanggal harus YYYY-MM-DD dan tanggal yang ada di kalender")
    if dok.get("jatuh_tempo") and not _tanggal_sah(dok["jatuh_tempo"]):
        m.append("jatuh_tempo harus YYYY-MM-DD dan tanggal yang ada di kalender")
    if profil == "myinvois":
        if dok.get("waktu") and not _JAM_UTC.fullmatch(str(dok["waktu"])):
            m.append("waktu harus HH:MM:SSZ (UTC, 24 jam)")
        if len(str(dok.get("no", ""))) > MAKS_NO_MYINVOIS:
            m.append(f"no paling banyak {MAKS_NO_MYINVOIS} karakter (MyInvois)")
    if not dok.get("baris"):
        m.append("minimal satu baris")
    for sisi in ("penjual", "pembeli"):
        p = dok.get(sisi) or {}
        if not p.get("nama"):
            m.append(f"{sisi}.nama wajib")
        a = p.get("alamat") or {}
        if not a.get("negara"):
            m.append(f"{sisi}.alamat.negara wajib")
        if profil == "myinvois":
            for k in ("tin", "id_jenis", "id_nilai"):
                if not p.get(k):
                    m.append(f"{sisi}.{k} wajib (MyInvois)")
            if p.get("id_jenis") and p["id_jenis"] not in ID_JENIS_MYINVOIS:
                m.append(f"{sisi}.id_jenis harus salah satu dari {ID_JENIS_MYINVOIS}")
            for k in ("kota", "kodepos", "negeri", "baris"):
                if not a.get(k):
                    m.append(f"{sisi}.alamat.{k} wajib (MyInvois)")
        else:
            if len(p.get("endpoint") or ()) != 2 or not all(p["endpoint"]):
                m.append(f"{sisi}.endpoint (skema EAS, nilai) wajib (Peppol)")
    if profil == "myinvois":
        j = dok.get("penjual") or {}
        if not j.get("msic"):
            m.append("penjual.msic (kode MSIC) wajib (MyInvois)")
        if not j.get("telp"):
            m.append("penjual.telp wajib (MyInvois)")
        if not dok.get("waktu"):
            m.append("waktu terbit UTC (HH:MM:SSZ) wajib (MyInvois)")
        if mu and mu != "MYR" and not dok.get("kurs_ke_myr"):
            m.append("kurs_ke_myr wajib bila mata_uang bukan MYR (MyInvois)")
    else:
        if not (dok.get("acuan_pembeli") or dok.get("nomor_po")):
            m.append("acuan_pembeli (BuyerReference) atau nomor_po wajib (Peppol)")
        if not (dok.get("cara_bayar") or {}).get("kode"):
            m.append("cara_bayar.kode wajib (Peppol BR-49)")
    for i, b in enumerate(dok.get("baris") or [], 1):
        if not b.get("uraian"):
            m.append(f"baris {i}: uraian wajib")
        pj = b.get("pajak") or {}
        if "kategori" not in pj or "tarif" not in pj:
            m.append(f"baris {i}: pajak.kategori dan pajak.tarif wajib eksplisit (tanpa default)")
        elif profil == "peppol":
            kat = str(pj["kategori"])
            if kat not in KATEGORI_PPN:
                m.append(f"baris {i}: kategori PPN harus salah satu dari {sorted(KATEGORI_PPN)}")
            elif kat not in KATEGORI_PPN_BERTARIF and not pj.get("alasan"):
                m.append(f"baris {i}: kategori {kat} wajib pajak.alasan (alasan pembebasan)")
        elif profil == "myinvois":
            kat = str(pj["kategori"])
            if kat not in JENIS_PAJAK_MYINVOIS:
                m.append(f"baris {i}: pajak.kategori MyInvois harus salah satu dari {sorted(JENIS_PAJAK_MYINVOIS)} (bukan nama seperti 'SST')")
            elif kat == "E" and not pj.get("alasan"):
                m.append(f"baris {i}: kategori E wajib pajak.alasan (alasan pembebasan)")
            if len(str(pj.get("alasan", ""))) > MAKS_ALASAN_BEBAS:
                m.append(f"baris {i}: pajak.alasan paling banyak {MAKS_ALASAN_BEBAS} karakter")
            if not b.get("klasifikasi"):
                m.append(f"baris {i}: klasifikasi wajib (MyInvois)")
    if not m:
        _hitung(dok, profil, m)
    return m


def _el(induk, ns, tag, teks=None, **attr):
    e = ET.SubElement(induk, "{%s}%s" % (ns, tag), {k: str(v) for k, v in attr.items()})
    if teks is not None:
        e.text = str(teks)
    return e


def _cbc(p, tag, teks=None, **a):
    return _el(p, NS_CBC, tag, teks, **a)


def _cac(p, tag):
    return _el(p, NS_CAC, tag)


def _alamat(induk, a, profil):
    pa = _cac(induk, "PostalAddress")
    if a.get("kota"):
        _cbc(pa, "CityName", a["kota"])
    if a.get("kodepos"):
        _cbc(pa, "PostalZone", a["kodepos"])
    if a.get("negeri"):
        _cbc(pa, "CountrySubentityCode", a["negeri"])
    if a.get("baris"):
        _cbc(_cac(pa, "AddressLine"), "Line", a["baris"])
    c = _cbc(_cac(pa, "Country"), "IdentificationCode", a["negara"])
    if profil == "myinvois":
        c.set("listID", "ISO3166-1")
        c.set("listAgencyID", "6")


def _pihak(induk, tag, p, profil, penjual):
    party = _cac(_cac(induk, tag), "Party")
    if profil == "peppol":
        skema, nilai = p["endpoint"][0], p["endpoint"][1]
        _cbc(party, "EndpointID", nilai, schemeID=skema)
    elif penjual:
        e = _cbc(party, "IndustryClassificationCode", p["msic"])
        if p.get("msic_uraian"):
            e.set("name", p["msic_uraian"])
    if profil == "myinvois":
        _cbc(_cac(party, "PartyIdentification"), "ID", p["tin"], schemeID="TIN")
        _cbc(_cac(party, "PartyIdentification"), "ID", p["id_nilai"], schemeID=p["id_jenis"])
        if p.get("sst"):
            _cbc(_cac(party, "PartyIdentification"), "ID", p["sst"], schemeID="SST")
    _cbc(_cac(party, "PartyName"), "Name", p["nama"])
    _alamat(party, p["alamat"], profil)
    if profil == "peppol":
        if p.get("npwp_ppn"):
            pts = _cac(party, "PartyTaxScheme")
            _cbc(pts, "CompanyID", p["npwp_ppn"])
            _cbc(_cac(pts, "TaxScheme"), "ID", "VAT")
        ple = _cac(party, "PartyLegalEntity")
        _cbc(ple, "RegistrationName", p["nama"])
        if p.get("id_nilai"):
            _cbc(ple, "CompanyID", p["id_nilai"])
    if p.get("telp") or p.get("email"):
        k = _cac(party, "Contact")
        if p.get("telp"):
            _cbc(k, "Telephone", p["telp"])
        if p.get("email"):
            _cbc(k, "ElectronicMail", p["email"])


def _kategori(induk, tag, kat, tarif, alasan, profil):
    tc = _cac(induk, tag)
    _cbc(tc, "ID", kat)
    if profil == "peppol" or kat in KATEGORI_PPN_BERTARIF or tarif:
        _cbc(tc, "Percent", f"{tarif:f}")
    if alasan:
        _cbc(tc, "TaxExemptionReason", alasan)
    ts = _cac(tc, "TaxScheme")
    if profil == "peppol":
        _cbc(ts, "ID", "VAT")
    else:
        _cbc(ts, "ID", "OTH", schemeID="UN/ECE 5153", schemeAgencyID="6")


def _angka(v) -> str:
    return f"{v:.2f}"


def bangun(dok, profil="myinvois", tanda_tangan=None) -> Hasil:
    """Membangun XML UBL 2.1. Menolak dokumen tidak lengkap (KesalahanInvois), tidak menebak isinya.

    tanda_tangan: fungsi(xml_teks) -> xml_teks bertanda tangan, disediakan pemanggil (KMS/HSM).
    """
    masalah = periksa(dok, profil)
    if masalah:
        raise KesalahanInvois(masalah)
    mu = dok["mata_uang"]
    baris, grup = _hitung(dok, profil, [])
    total_net = sum((r["net"] for r in baris), Decimal(0))
    total_pajak = sum((g["pajak"] for g in grup.values()), Decimal(0))
    bruto = total_net + total_pajak

    r = ET.Element("{%s}Invoice" % NS_INV)
    if profil == "peppol":
        _cbc(r, "CustomizationID", PEPPOL_CUSTOM)
        _cbc(r, "ProfileID", PEPPOL_PROFIL)
    _cbc(r, "ID", dok["no"])
    _cbc(r, "IssueDate", dok["tanggal"])
    if dok.get("waktu"):
        _cbc(r, "IssueTime", dok["waktu"])
    if dok.get("jatuh_tempo"):
        _cbc(r, "DueDate", dok["jatuh_tempo"])
    if profil == "myinvois":
        _cbc(r, "InvoiceTypeCode", "01", listVersionID="1.1")
    else:
        _cbc(r, "InvoiceTypeCode", "380")
    _cbc(r, "DocumentCurrencyCode", mu)
    if profil == "myinvois" and mu != "MYR":
        _cbc(r, "TaxCurrencyCode", "MYR")
    if profil == "peppol" and dok.get("acuan_pembeli"):
        _cbc(r, "BuyerReference", dok["acuan_pembeli"])
    if dok.get("nomor_po"):
        _cbc(_cac(r, "OrderReference"), "ID", dok["nomor_po"])
    _pihak(r, "AccountingSupplierParty", dok["penjual"], profil, True)
    _pihak(r, "AccountingCustomerParty", dok["pembeli"], profil, False)
    if profil == "peppol":
        pm = _cac(r, "PaymentMeans")
        _cbc(pm, "PaymentMeansCode", dok["cara_bayar"]["kode"])
        if dok["cara_bayar"].get("iban"):
            _cbc(_cac(pm, "PayeeFinancialAccount"), "ID", dok["cara_bayar"]["iban"])
    if profil == "myinvois" and mu != "MYR":
        kurs = Decimal(str(dok["kurs_ke_myr"]))
        te = _cac(r, "TaxExchangeRate")
        _cbc(te, "SourceCurrencyCode", mu)
        _cbc(te, "TargetCurrencyCode", "MYR")
        _cbc(te, "CalculationRate", f"{kurs:f}")
    tt = _cac(r, "TaxTotal")
    _cbc(tt, "TaxAmount", _angka(total_pajak), currencyID=mu)
    for (kat, tarif), g in grup.items():
        st = _cac(tt, "TaxSubtotal")
        _cbc(st, "TaxableAmount", _angka(g["dasar"]), currencyID=mu)
        _cbc(st, "TaxAmount", _angka(g["pajak"]), currencyID=mu)
        _kategori(st, "TaxCategory", kat, tarif, g["alasan"], profil)
    lm = _cac(r, "LegalMonetaryTotal")
    _cbc(lm, "LineExtensionAmount", _angka(total_net), currencyID=mu)
    _cbc(lm, "TaxExclusiveAmount", _angka(total_net), currencyID=mu)
    _cbc(lm, "TaxInclusiveAmount", _angka(bruto), currencyID=mu)
    _cbc(lm, "PayableAmount", _angka(bruto), currencyID=mu)
    for x in baris:
        ln = _cac(r, "InvoiceLine")
        alasan = str(x["b"]["pajak"].get("alasan", ""))
        _cbc(ln, "ID", x["i"])
        _cbc(ln, "InvoicedQuantity", f"{x['qty']:f}", unitCode=x["b"].get("satuan", "C62"))
        _cbc(ln, "LineExtensionAmount", _angka(x["net"]), currencyID=mu)
        if profil == "myinvois":
            lt = _cac(ln, "TaxTotal")
            _cbc(lt, "TaxAmount", _angka(x["pajak"]), currencyID=mu)
            ls = _cac(lt, "TaxSubtotal")
            _cbc(ls, "TaxableAmount", _angka(x["net"]), currencyID=mu)
            _cbc(ls, "TaxAmount", _angka(x["pajak"]), currencyID=mu)
            _kategori(ls, "TaxCategory", x["kat"], x["tarif"], alasan, profil)
        it = _cac(ln, "Item")
        _cbc(it, "Name", x["b"]["uraian"])
        if profil == "myinvois":
            kk = _cac(it, "CommodityClassification")
            _cbc(kk, "ItemClassificationCode", x["b"]["klasifikasi"], listID="CLASS")
        else:
            _kategori(it, "ClassifiedTaxCategory", x["kat"], x["tarif"], alasan, profil)
        _cbc(_cac(ln, "Price"), "PriceAmount", f"{x['harga']:f}", currencyID=mu)

    xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(r, encoding="unicode")
    catatan = []
    siap = True
    if profil == "myinvois":
        if tanda_tangan is None:
            siap = False
            catatan.append("belum ditandatangani: MyInvois mewajibkan tanda tangan digital")
        else:
            xml = tanda_tangan(xml)
            if "Signature" not in xml:
                raise KesalahanInvois(["tanda_tangan tidak menghasilkan elemen Signature"])
    return Hasil(xml, siap, catatan)


def einvois(dok, profil="myinvois") -> dict:
    """Pintu JSON (kanal dan mesin Titan): dict masuk, dict keluar. Tanpa penandatanganan."""
    h = bangun(dok, profil)
    return {"xml": h.xml, "siap_kirim": h.siap_kirim, "catatan": h.catatan}

