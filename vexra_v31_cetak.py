"""Cetak PDF: faktur pelanggan, sales order, purchase order, dan nota debit.

Isi diambil dari data yang tersimpan, tidak pernah dari kiriman peramban. Tes: python test_cetak.py
"""

import base64
import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp

_TINTA, _GARIS, _REDUP = colors.HexColor("#14213d"), colors.HexColor("#c9ced8"), colors.HexColor("#5f6b7a")
_ISI = ParagraphStyle("isi", fontName="Helvetica", fontSize=10, leading=14, textColor=_TINTA)
_KANAN = ParagraphStyle("kanan", parent=_ISI, alignment=2)
_REDUPKAN = ParagraphStyle("redup", parent=_ISI, textColor=_REDUP)
_JUDUL = ParagraphStyle("judul", parent=_ISI, fontName="Helvetica-Bold", fontSize=18, leading=22, alignment=2)
_PT = ParagraphStyle("pt", parent=_ISI, fontName="Helvetica-Bold", fontSize=13, leading=17)


def _p(x, gaya=_ISI):
    return Paragraph(escape(str(x)), gaya)


def _uang(sen: int) -> str:
    return f"{sen / 100:,.2f}"


def _perusahaan() -> tuple:
    import vexra_v31_portal as portal

    s = portal.setelan()
    return (s.get("nama_perusahaan") or "", s.get("alamat_kedai") or "", s.get("telepon_kedai") or "")


def susun(judul: str, nomor: str, info: list, pihak: tuple, baris: list, ringkas: list, mata_uang: str) -> dict:
    """baris: (uraian, qty, harga_sen, jumlah_sen). ringkas: (label, sen), baris terakhir adalah total."""
    nama, alamat, telepon = _perusahaan()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"{judul} {nomor}", author=nama)
    lebar = A4[0] - 36 * mm
    polos = TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)])
    kiri = [_p(nama, _PT)] + [_p(x, _REDUPKAN) for x in (alamat, telepon) if x]
    kanan = [_p(judul, _JUDUL), _p(nomor, _KANAN)] + [_p(f"{k}: {val}", _KANAN) for k, val in info]
    kepala = Table([[kiri, kanan]], colWidths=[lebar * 0.55, lebar * 0.45], style=polos)
    isi = [[_p("Description"), _p("Qty", _KANAN), _p(f"Unit price ({mata_uang})", _KANAN), _p(f"Amount ({mata_uang})", _KANAN)]]
    isi += [[_p(n), _p(q, _KANAN), _p(_uang(h), _KANAN), _p(_uang(j), _KANAN)] for n, q, h, j in baris]
    tabel = Table(isi, colWidths=[lebar * 0.46, lebar * 0.10, lebar * 0.22, lebar * 0.22], repeatRows=1, style=TableStyle([
        ("LINEABOVE", (0, 0), (-1, 0), 1, _TINTA), ("LINEBELOW", (0, 0), (-1, 0), 1, _TINTA),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, _GARIS), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (0, -1), 0), ("RIGHTPADDING", (-1, 0), (-1, -1), 0)]))
    total = Table([[_p(k, _KANAN), _p(f"{mata_uang} {_uang(s)}", _KANAN)] for k, s in ringkas], colWidths=[lebar * 0.74, lebar * 0.26],
                  style=TableStyle([("LINEABOVE", (1, -1), (1, -1), 1, _TINTA), ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (-1, 0), (-1, -1), 0)]))
    doc.build([kepala, Spacer(1, 10 * mm), _p(pihak[0], _REDUPKAN), _p(pihak[1], _PT), Spacer(1, 6 * mm), tabel, Spacer(1, 4 * mm), total])
    return {"nama": f"{nomor}.pdf", "pdf": base64.b64encode(buf.getvalue()).decode()}


def a_faktur(d, u):
    nomor = erp.text(d.get("nomor"), 60)
    f = v.sql("SELECT * FROM ar_faktur WHERE tenant_id=%s AND nomor=%s", (erp.TENANT, nomor)).fetchone()
    if not f:
        raise erp.Bad("faktur tidak ditemukan")
    pajak = int(f["pajak"]) if f["mata_uang"] == ent.BASE else 0
    total = int(f["asing"])
    #  faktur gabungan merinci tiap surat jalan
    baris = [(f"{x['surat_jalan']} ({x['tanggal']})", 1, x["dasar"], x["dasar"]) for x in erp.all_(
        "SELECT surat_jalan,tanggal,dasar FROM ar_serah WHERE tenant_id=%s AND faktur=%s ORDER BY surat_jalan", (erp.TENANT, nomor))]
    baris = baris or [("Goods and services per invoice " + f["nomor"], 1, total - pajak, total - pajak)]
    ringkas = ([("Subtotal", total - pajak), ("Tax", pajak)] if pajak else []) + [("Total", total)]
    if f["sisa_asing"] != f["asing"]:
        ringkas += [("Settled / credited", total - int(f["sisa_asing"])), ("Balance due", int(f["sisa_asing"]))]
    return susun("INVOICE", f["nomor"], [("Date", f["tanggal"]), ("Due", f["tempo"])], ("Bill to", f["pelanggan"]), baris, ringkas, f["mata_uang"])


def a_so(d, u):
    nomor = erp.text(d.get("nomor"), 30).upper()
    o = v.sql("SELECT * FROM so_order WHERE tenant_id=%s AND nomor=%s", (erp.TENANT, nomor)).fetchone()
    if not o:
        raise erp.Bad("sales order tidak ditemukan")
    baris = [(v.label(b["grade"]), b["qty"], b["harga"], b["qty"] * b["harga"])
             for b in erp.all_("SELECT grade,qty,harga FROM so_baris WHERE so_id=%s ORDER BY id", (o["id"],))]
    dasar = sum(x[3] for x in baris)
    pajak = erp.pajak_sen(dasar, o["ppn"])
    ringkas = [("Subtotal", dasar), ("Tax", pajak), ("Total", dasar + pajak)]
    return susun("SALES ORDER", o["nomor"], [("Status", o["status"]), ("Valid until", o["berlaku"])], ("Customer", o["pelanggan"]), baris, ringkas, ent.BASE)


def a_po(d, u):
    pid = erp.whole(d.get("po"), 1, 2_000_000_000)
    p = v.sql("SELECT * FROM pos WHERE id=%s", (pid,)).fetchone()
    if not p:
        raise erp.Bad("PO tidak ditemukan")
    nilai = p["qty"] * p["unit_cost"]
    return susun("PURCHASE ORDER", f"PO-{pid}", [("Date", v.tanggal_lokal(p["created_at"]).isoformat()), ("Status", p["status"])],
                 ("Supplier", p["supplier"]), [(v.label(p["grade"]), p["qty"], p["unit_cost"], nilai)], [("Total", nilai)], ent.BASE)


def a_nota_debit(d, u):
    nota = erp.text(d.get("nomor"), 30).upper()
    r = v.sql("SELECT r.*, p.supplier, p.grade, p.unit_cost FROM retur_beli r JOIN pos p ON p.id=r.po_id "
              "WHERE r.tenant_id=%s AND r.nota=%s", (erp.TENANT, nota)).fetchone()
    if not r:
        raise erp.Bad("nota debit tidak ditemukan")
    ringkas = ([("Subtotal", r["nilai"]), ("Tax", r["ppn"])] if r["ppn"] else []) + [("Total", r["nilai"] + r["ppn"])]
    return susun("DEBIT NOTE", nota, [("Date", r["dibuat"]), ("PO", f"PO-{r['po_id']}"), ("Reason", r["alasan"])], ("Supplier", r["supplier"]),
                 [(v.label(r["grade"]), r["qty"], r["unit_cost"], r["nilai"])], ringkas, ent.BASE)


def pasang() -> None:
    erp.daftarkan_aksi({"cetak_faktur": ("gl", a_faktur), "cetak_so": ("inv", a_so), "cetak_po": ("inv", a_po),
                        "cetak_nota_debit": ("inv", a_nota_debit)},
                       baca={"cetak_faktur", "cetak_so", "cetak_po", "cetak_nota_debit"})

