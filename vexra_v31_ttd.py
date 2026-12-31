"""Tanda tangan XAdES dan pengiriman MyInvois, mengikuti https://sdk.myinvois.hasil.gov.my/signature-creation

BELUM diuji terhadap server LHDN: uji dulu di preprod dengan sertifikat asli.
ENV: MYINVOIS_CERT, MYINVOIS_KEY (path PEM), MYINVOIS_KEY_PASS, MYINVOIS_CLIENT_ID, MYINVOIS_CLIENT_SECRET,
     MYINVOIS_URL (bawaan preprod)."""

import base64
import hashlib
import os
from datetime import UTC, datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

NS = {
    "ds": "http://www.w3.org/2000/09/xmldsig#",
    "xades": "http://uri.etsi.org/01903/v1.3.2#",
    "ext": "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2",
    "sig": "urn:oasis:names:specification:ubl:schema:xsd:CommonSignatureComponents-2",
    "sac": "urn:oasis:names:specification:ubl:schema:xsd:SignatureAggregateComponents-2",
    "sbc": "urn:oasis:names:specification:ubl:schema:xsd:SignatureBasicComponents-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
SHA = "http://www.w3.org/2001/04/xmlenc#sha256"
ID_TTD = "urn:oasis:names:specification:ubl:signature:Invoice"


def _parser():
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _b64_sha(b: bytes) -> str:
    return base64.b64encode(hashlib.sha256(b).digest()).decode()


def _e(induk, nama, teks=None, **attr):
    p, n = nama.split(":")
    x = etree.SubElement(induk, f"{{{NS[p]}}}{n}", {k: v for k, v in attr.items()})
    if teks is not None:
        x.text = teks
    return x


def isi_bertanda(xml: bytes) -> bytes:
    """Bentuk kanonik dokumen tanpa UBLExtensions dan cac:Signature."""
    r = etree.fromstring(xml, _parser())
    for q in ("ext:UBLExtensions", "cac:Signature"):
        for x in r.findall(q, NS):
            r.remove(x)
    return etree.tostring(r, method="c14n")


def tandatangani(xml: str, sertifikat: bytes, kunci: bytes, sandi: bytes | None = None, waktu=None) -> str:
    cert = x509.load_pem_x509_certificate(sertifikat)
    key = serialization.load_pem_private_key(kunci, sandi)
    badan = isi_bertanda(xml.encode())
    sig = base64.b64encode(key.sign(badan, padding.PKCS1v15(), hashes.SHA256())).decode()
    der = cert.public_bytes(serialization.Encoding.DER)

    r = etree.fromstring(xml.encode(), _parser())
    exts = etree.Element(f"{{{NS['ext']}}}UBLExtensions")
    ext = _e(exts, "ext:UBLExtension")
    _e(ext, "ext:ExtensionURI", "urn:oasis:names:specification:ubl:dsig:enveloped:xades")
    doc = _e(_e(ext, "ext:ExtensionContent"), "sig:UBLDocumentSignatures")
    info = _e(doc, "sac:SignatureInformation")
    _e(info, "cbc:ID", "urn:oasis:names:specification:ubl:signature:1")
    _e(info, "sbc:ReferencedSignatureID", ID_TTD)
    ds = _e(info, "ds:Signature", Id="signature")
    si = _e(ds, "ds:SignedInfo")
    _e(si, "ds:CanonicalizationMethod", Algorithm="https://www.w3.org/TR/xml-c14n11/#")
    _e(si, "ds:SignatureMethod", Algorithm="http://www.w3.org/2001/04/xmldsig-more#rsa-sha256")
    r1 = _e(si, "ds:Reference", Id="id-doc-signed-data", URI="")
    _e(r1, "ds:DigestMethod", Algorithm=SHA)
    _e(r1, "ds:DigestValue", _b64_sha(badan))
    r2 = _e(si, "ds:Reference", URI="#id-xades-signed-props")
    _e(r2, "ds:DigestMethod", Algorithm=SHA)
    d2 = _e(r2, "ds:DigestValue")
    _e(ds, "ds:SignatureValue", sig)
    _e(_e(_e(ds, "ds:KeyInfo"), "ds:X509Data"), "ds:X509Certificate", base64.b64encode(der).decode())
    qp = _e(_e(ds, "ds:Object"), "xades:QualifyingProperties", Target="signature")
    sp = _e(qp, "xades:SignedProperties", Id="id-xades-signed-props")
    ssp = _e(sp, "xades:SignedSignatureProperties")
    _e(ssp, "xades:SigningTime", (waktu or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    c = _e(_e(ssp, "xades:SigningCertificate"), "xades:Cert")
    cd = _e(c, "xades:CertDigest")
    _e(cd, "ds:DigestMethod", Algorithm=SHA)
    _e(cd, "ds:DigestValue", _b64_sha(der))
    iss = _e(c, "xades:IssuerSerial")
    _e(iss, "ds:X509IssuerName", cert.issuer.rfc4514_string())
    _e(iss, "ds:X509SerialNumber", str(cert.serial_number))

    tanda = etree.Element(f"{{{NS['cac']}}}Signature")
    _e(tanda, "cbc:ID", ID_TTD)
    _e(tanda, "cbc:SignatureMethod", "urn:oasis:names:specification:ubl:dsig:enveloped:xades")
    pemasok = r.find("cac:AccountingSupplierParty", NS)
    if pemasok is None:
        raise ValueError("dokumen tanpa AccountingSupplierParty")
    pemasok.addprevious(tanda)
    r.insert(0, exts)
    d2.text = _b64_sha(etree.tostring(sp, method="c14n"))  # setelah terpasang, supaya namespace warisan ikut
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + etree.tostring(r, encoding="unicode")


def dari_env(xml: str) -> str:
    with open(os.environ["MYINVOIS_CERT"], "rb") as c, open(os.environ["MYINVOIS_KEY"], "rb") as k:
        sandi = os.getenv("MYINVOIS_KEY_PASS")
        return tandatangani(xml, c.read(), k.read(), sandi.encode() if sandi else None)


def kirim(xml: str, nomor: str, klien=None) -> dict:
    """Kirim satu dokumen bertanda tangan. Tidak diulang otomatis: kiriman ganda harus diputuskan manusia."""
    import httpx

    dasar = os.getenv("MYINVOIS_URL", "https://preprod-api.myinvois.hasil.gov.my")
    with klien or httpx.Client(timeout=30) as h:
        t = h.post(
            dasar + "/connect/token",
            data={
                "client_id": os.environ["MYINVOIS_CLIENT_ID"],
                "client_secret": os.environ["MYINVOIS_CLIENT_SECRET"],
                "grant_type": "client_credentials",
                "scope": "InvoicingAPI",
            },
        )
        t.raise_for_status()
        b = xml.encode()
        r = h.post(
            dasar + "/api/v1.0/documentsubmissions/",
            headers={"Authorization": "Bearer " + t.json()["access_token"]},
            json={"documents": [{"format": "XML", "documentHash": hashlib.sha256(b).hexdigest(),
                                 "codeNumber": nomor, "document": base64.b64encode(b).decode()}]},
        )
        r.raise_for_status()
        return r.json()

