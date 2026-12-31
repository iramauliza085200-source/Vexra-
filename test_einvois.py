"""Regresi e-invois: satu pembangun UBL, angka Decimal, bidang wajib MyInvois dan Peppol,
tanda tangan fail-closed. Tanpa database. Jalankan: python test_einvois.py"""

import glob
import xml.etree.ElementTree as ET
from decimal import Decimal

import vexra_v31_einvois as E

CAC, CBC = "{%s}" % E.NS_CAC, "{%s}" % E.NS_CBC
URUTAN_AKAR = [  # urutan anak UBL 2.1 Invoice-2 (xsd): salah urut = ditolak validator skema
    "CustomizationID", "ProfileID", "ID", "IssueDate", "IssueTime", "DueDate", "InvoiceTypeCode",
    "DocumentCurrencyCode", "TaxCurrencyCode", "BuyerReference", "OrderReference",
    "AccountingSupplierParty", "AccountingCustomerParty", "PaymentMeans", "TaxExchangeRate",
    "TaxTotal", "LegalMonetaryTotal", "InvoiceLine",
]


def alamat(**k):
    return {"baris": "Lot 66", "kota": "Kuala Lumpur", "kodepos": "50480", "negeri": "14",
            "negara": "MYS", **k}


def dok_my(**k):
    d = {
        "no": "INV-1", "tanggal": "2026-12-20", "waktu": "08:30:00Z", "mata_uang": "MYR",
        "penjual": {"nama": "Vexra & Sdn Bhd", "tin": "C00000000001", "id_jenis": "BRN",
                    "id_nilai": "202001000001", "msic": "46900", "msic_uraian": "Perdagangan",
                    "telp": "+60312345678", "alamat": alamat()},
        "pembeli": {"nama": "Pembeli <A>", "tin": "C00000000002", "id_jenis": "BRN",
                    "id_nilai": "201901000002", "alamat": alamat()},
        "baris": [{"uraian": "Kopi", "qty": "3", "harga": "0.10", "klasifikasi": "022",
                   "pajak": {"kategori": "01", "tarif": "6"}}],
    }
    d.update(k)
    return d


def dok_pp(**k):
    ep = lambda v: ("0088", v)  # noqa: E731
    d = {
        "no": "INV-9", "tanggal": "2026-12-20", "mata_uang": "EUR", "acuan_pembeli": "PO-7",
        "penjual": {"nama": "Vexra GmbH", "endpoint": ep("4000000000001"),
                    "npwp_ppn": "DE123456789",
                    "alamat": {"negara": "DE", "kota": "Berlin"}},
        "pembeli": {"nama": "Kunde AG", "endpoint": ep("4000000000002"),
                    "alamat": {"negara": "DE", "kota": "Hamburg"}},
        "cara_bayar": {"kode": "30", "iban": "DE89370400440532013000"},
        "baris": [{"uraian": f"x{i}", "qty": "1", "harga": "0.10",
                   "pajak": {"kategori": "S", "tarif": "5"}} for i in range(3)],
    }
    d.update(k)
    return d


def ditolak(dok, profil, kata):
    try:
        E.bangun(dok, profil)
    except E.KesalahanInvois as e:
        assert any(kata in m for m in e.masalah), (kata, e.masalah)
        return
    raise AssertionError(f"seharusnya ditolak: {kata}")


def amount(root, *jalur):
    e = root
    for t in jalur:
        e = e.find(t)
    return e.text


#  --- MyInvois: lolos, angka tepat, karakter khusus aman ---------------------------------------
h = E.bangun(dok_my(), "myinvois")
r = ET.fromstring(h.xml.split("\n", 1)[1])
assert r.tag == "{%s}Invoice" % E.NS_INV
assert amount(r, CAC + "LegalMonetaryTotal", CBC + "LineExtensionAmount") == "0.30"
assert amount(r, CAC + "TaxTotal", CBC + "TaxAmount") == "0.02"  # 0.30 x 6% = 0.018 -> 0.02
assert amount(r, CAC + "LegalMonetaryTotal", CBC + "PayableAmount") == "0.32"
assert r.find(CBC + "InvoiceTypeCode").get("listVersionID") == "1.1"
assert r.find(CBC + "InvoiceTypeCode").text == "01"
ids = {(e.get("schemeID"), e.text) for e in r.iter(CBC + "ID") if e.get("schemeID")}
assert ("TIN", "C00000000001") in ids and ("BRN", "201901000002") in ids
assert "Vexra &amp; Sdn Bhd" in h.xml and "Pembeli &lt;A&gt;" in h.xml
assert h.siap_kirim is False and h.catatan  # tanpa tanda tangan: tidak pernah "siap kirim"

#  --- Tanda tangan: disuntik pemanggil, hasilnya diperiksa ---------------------------------------
ttd = lambda x: x.replace("</Invoice>", "<Signature/></Invoice>")  # noqa: E731
ok = E.bangun(dok_my(), "myinvois", tanda_tangan=ttd)
assert ok.siap_kirim and "Signature" in ok.xml
try:
    E.bangun(dok_my(), "myinvois", tanda_tangan=lambda x: x)
    raise AssertionError("penandatangan palsu lolos")
except E.KesalahanInvois:
    pass

#  --- Urutan elemen akar mengikuti xsd UBL --------------------------------------------------------
for h2, p in ((h, "myinvois"), (E.bangun(dok_pp(), "peppol"), "peppol")):
    akar = ET.fromstring(h2.xml.split("\n", 1)[1])
    nama = [c.tag.split("}")[1] for c in akar]
    idx = [URUTAN_AKAR.index(n) for n in nama]
    assert idx == sorted(idx), (p, nama)

#  --- Pembulatan: MyInvois menjumlah pajak baris, Peppol (BR-CO-17) membulatkan per kategori ------
my3 = dok_my(baris=[{"uraian": f"x{i}", "qty": "1", "harga": "0.10", "klasifikasi": "022",
                     "pajak": {"kategori": "01", "tarif": "5"}} for i in range(3)])
assert amount(ET.fromstring(E.bangun(my3, "myinvois").xml.split("\n", 1)[1]),
              CAC + "TaxTotal", CBC + "TaxAmount") == "0.03"  # 3 x round(0.005)=0.01
pp = ET.fromstring(E.bangun(dok_pp(), "peppol").xml.split("\n", 1)[1])
assert amount(pp, CAC + "TaxTotal", CBC + "TaxAmount") == "0.02"  # round(0.30 x 5%) = 0.015 -> 0.02
assert pp.find(CBC + "CustomizationID").text == E.PEPPOL_CUSTOM
assert pp.find(CBC + "InvoiceTypeCode").text == "380"
assert pp.find(CAC + "InvoiceLine").find(CAC + "TaxTotal") is None  # Peppol: tanpa pajak baris

#  --- Penolakan: tidak menebak bidang wajib -------------------------------------------------------
tanpa_tin = dok_my()
tanpa_tin["pembeli"] = {**tanpa_tin["pembeli"], "tin": ""}
ditolak(tanpa_tin, "myinvois", "pembeli.tin wajib")
ditolak(dok_my(mata_uang="USD"), "myinvois", "kurs_ke_myr")
ditolak(dok_my(baris=[{"uraian": "x", "qty": "1", "harga": 1.5, "klasifikasi": "022",
                       "pajak": {"kategori": "01", "tarif": "6"}}]), "myinvois", "float")
ditolak(dok_my(baris=[{"uraian": "x", "qty": "1", "harga": "1", "klasifikasi": "022"}]),
        "myinvois", "tanpa default")
ditolak(dok_pp(acuan_pembeli="", nomor_po=""), "peppol", "BuyerReference")
bebas = [{"uraian": "x", "qty": "1", "harga": "1", "pajak": {"kategori": "E", "tarif": "0"}}]
ditolak(dok_pp(baris=bebas),
        "peppol", "alasan pembebasan")
ditolak(dok_pp(), "ubl", "profil")

#  mata uang asing dengan kurs: elemen TaxExchangeRate terbit
xml_usd = E.bangun(dok_my(mata_uang="USD", kurs_ke_myr="4.4500"), "myinvois").xml
usd = ET.fromstring(xml_usd.split("\n", 1)[1])
assert amount(usd, CAC + "TaxExchangeRate", CBC + "CalculationRate") == "4.4500"
assert usd.find(CBC + "TaxCurrencyCode").text == "MYR"

#  Pintu JSON (kanal/Titan) memakai mesin yang sama
j = E.einvois(dok_my())
assert j["siap_kirim"] is False and j["xml"] == h.xml

#  --- Satu sumber kebenaran: tidak ada pembangun UBL kedua di repo -------------------------------
for f in glob.glob("*.py"):
    if f in ("vexra_v31_einvois.py", "test_einvois.py"):
        continue
    teks = open(f, encoding="utf-8").read()
    assert "Invoice-2" not in teks and "def ubl" not in teks, f"UBL ganda di {f}"
#  --- putaran 2026-12-20: validasi terhadap SDK resmi LHDN (kode pajak, format tanggal/jam, panjang nomor) ---
for salah, kata in (
    ({"tanggal": "N/A"}, "tanggal harus"), ({"tanggal": "2026-02-30"}, "tanggal harus"), ({"tanggal": "20-12-2026"}, "tanggal harus"),
    ({"jatuh_tempo": "besok"}, "jatuh_tempo harus"), ({"waktu": "08:30:00"}, "waktu harus"), ({"waktu": "24:00:00Z"}, "waktu harus"),
    ({"no": "N" * 51}, "paling banyak 50"),
):
    ditolak(dok_my(**salah), "myinvois", kata)
b = dok_my()["baris"][0]
ditolak(dok_my(baris=[{**b, "pajak": {"kategori": "SST", "tarif": "6"}}]), "myinvois", "pajak.kategori MyInvois")
ditolak(dok_my(baris=[{**b, "pajak": {"kategori": "E", "tarif": "0"}}]), "myinvois", "wajib pajak.alasan")
ditolak(dok_my(baris=[{**b, "pajak": {"kategori": "E", "tarif": "0", "alasan": "x" * 301}}]), "myinvois", "paling banyak 300")
for kode in ("01", "02", "03", "04", "05", "06"):
    assert not E.periksa(dok_my(baris=[{**b, "pajak": {"kategori": kode, "tarif": "0"}}]), "myinvois"), kode
assert not E.periksa(dok_my(baris=[{**b, "pajak": {"kategori": "E", "tarif": "0", "alasan": "Sijil pengecualian 123-A"}}]), "myinvois")
assert not E.periksa(dok_my(no="N" * 50), "myinvois")
ditolak(dok_pp(tanggal="N/A"), "peppol", "tanggal harus")
print("LULUS validasi SDK LHDN: 6 kode pajak, E + alasan, tanggal kalender, jam UTC, nomor 50 karakter")

print("LULUS e-invois:", Decimal("0.32"), "myinvois +", "peppol")

