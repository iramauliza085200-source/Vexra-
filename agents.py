"""Aturan rute, negara tujuan, agen per negara, proposal PDF."""

from vexra_v31_waktu import hari_ini
import sys
import os
import json
from datetime import date, timedelta
from decimal import Decimal as D
from xml.sax.saxutils import escape
import titan as t

#  BLOK = ditolak sistem. REVIEW = wajib diputuskan Owner. CEK = tidak ada di tabel, BUKAN berarti boleh.
#  Disusun 2026-12-11. Perbarui berkala dan verifikasi ke ahli kepabeanan.
EU = {"DE", "FR", "IT", "ES", "NL", "BE", "PL", "SE", "DK", "FI", "AT", "PT", "GR", "CZ"}


def check_route(asal, tujuan):
    if "KP" in (asal, tujuan):
        return "BLOK", "Sanksi DK PBB 1718 dan embargo luas"
    if "IR" in (asal, tujuan):
        return "BLOK", "Sanksi DK PBB/AS (kebijakan sistem: tolak)"
    pair = {asal, tujuan}
    if pair == {"IN", "PK"}:
        return "BLOK", "Perdagangan India-Pakistan dihentikan 2025"
    if "CU" in pair:
        return ("BLOK" if "US" in pair else "REVIEW"), "Embargo AS"
    if pair & {"RU", "BY"}:
        keras = pair & (EU | {"GB", "US"})
        return ("BLOK" if keras else "REVIEW"), "Pembatasan luas EU/UK/AS; cek barang, bank, kapal"
    if "IL" in pair and pair & {"MY", "PK", "KW", "TR"}:
        return "REVIEW", "Larangan/boikot terhadap Israel"
    if pair & {"SY", "MM", "VE"}:
        return "REVIEW", "Sanksi terarah: cek pihak dan barang"
    return "CEK", "Tetap cek larangan per barang (HS) dan daftar sanksi pihak"


#  Indonesia: larangan diatur per BARANG. Ekspor: Permendag 22/2023 jo. 6/2026. Impor: Permendag 47/2025.


def mitra(cc, hs="TOTAL", flow="X", n=10):
    """Mitra terbesar menurut NILAI dagang resmi (bukan jumlah tawaran buyer)."""
    j = t.http(
        t.qs(
            "https://comtradeapi.un.org/public/v1/preview/C/A/HS",
            reporterCode=t.C[cc]["m49"],
            period=hari_ini().year - 2,
            cmdCode=hs,
            flowCode=flow,
            partner2Code=0,
            motCode=0,
            customsCode="C00",
        )
    )
    kode = {int(v["m49"]): k for k, v in t.C.items()}
    rows = sorted(
        (x for x in j.get("data", []) if x.get("partnerCode")),
        key=lambda x: -(x.get("primaryValue") or 0),
    )
    hasil = []
    for x in rows[:n]:
        p = kode.get(x["partnerCode"], f"M49:{x['partnerCode']}")
        hasil.append(
            [p, f"{x.get('primaryValue') or 0:,.0f}", check_route(cc, p)[0] if p in t.C else "CEK"]
        )
    return hasil


def lawan(cc, hs="TOTAL", flow="X") -> None:
    for baris in mitra(cc, hs, flow) or [["Data kosong untuk tahun/HS ini"]]:
        print(cc, "->", *baris)


def llm(system, user):
    import vexra_v31_llm as G

    if not G.kunci():
        return "[Agen AI belum aktif: set NVIDIA_API_KEY]"
    if t.killed():
        raise RuntimeError("penghentian darurat sedang aktif")
    return G.tanya(system, user, 4000)


PERAN = {
    "A": "Spesialis regulasi negara {c}. Buat daftar dokumen dan izin yang HARUS DIVERIFIKASI. Tandai yang tidak pasti. Jangan menyatakan transaksi legal.",
    "B": "Spesialis komersial negara {c}. Jelaskan kanal pasar, Incoterms umum, dan risiko logistik. Jangan mengarang angka.",
}


def agen(peran, negara, lead, konteks):
    t.db.execute("CREATE TABLE IF NOT EXISTS kunci(k TEXT PRIMARY KEY)")
    k = f"{negara}:{lead}:{peran}"
    if not t.db.execute("INSERT INTO kunci VALUES(%s) ON CONFLICT DO NOTHING", (k,)).rowcount:
        raise RuntimeError("tugas sedang dikerjakan")
    try:
        out = llm(PERAN[peran].format(c=negara), konteks)
        t.log("agen-" + peran, "analisis", negara=negara, lead=lead, hash=t.sha(out))
        return out
    finally:
        t.db.execute("DELETE FROM kunci WHERE k=%s", (k,))


def proposal(d, owner_ok=False) -> None:
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table
    from reportlab.lib.styles import getSampleStyleSheet

    status, alasan = check_route(d["asal"], d["tujuan"])
    if status == "BLOK" or (status == "REVIEW" and not owner_ok):
        raise SystemExit(f"{status}: {alasan}")
    floor = t.price_floor(d["cogs"], d["freight"], d["fx_buffer"], d["ops"], d["margin_min"])
    harga, qty = D(str(d["harga"])), D(str(d["qty"]))
    if harga < floor or qty <= 0:
        raise SystemExit(f"Ditolak: harga lantai {floor}, qty harus > 0")
    info = f"Barang: {d['barang']} (HS {d['hs']}). Rute: {d['asal']} ke {d['tujuan']}."
    narasi = llm(
        f"Tulis 2 paragraf pembuka penawaran dalam bahasa {d.get('bahasa', 'English')}. Tanpa angka, tanpa janji.",
        info,
    )
    catatan = {p: agen(p, d["tujuan"], d["id"], info) for p in "AB"}
    s = getSampleStyleSheet()

    def P(x, g="BodyText"):
        return Paragraph(escape(str(x)).replace("\n", "<br/>"), s[g])

    sampai = hari_ini() + timedelta(days=int(d.get("berlaku_hari", 14)))
    isi = [
        P("DRAFT - Quotation " + d["id"], "Title"),
        P(f"To: {d['buyer']}"),
        P(narasi),
        Spacer(1, 12),
        Table(
            [
                ["Item", "Qty", "Unit price", "Total"],
                [
                    P(d["barang"]),
                    str(qty),
                    f"{d['mata_uang']} {harga:,.2f}",
                    f"{d['mata_uang']} {harga * qty:,.2f}",
                ],
            ],
            colWidths=[180, 60, 100, 110],
            style=[("GRID", (0, 0), (-1, -1), 0.5, "grey")],
        ),
        Spacer(1, 12),
        P(f"Incoterms: {d['incoterms']}. Payment: {d['pembayaran']}. Valid until {sampai}."),
    ]
    nama = "".join(c for c in d["id"] if c.isalnum() or c in "-_") or "deal"
    SimpleDocTemplate(nama + ".pdf").build(isi)
    with open(nama + "_internal.txt", "w", encoding="utf-8") as f:  # jangan dikirim ke buyer
        f.write(
            f"Rute {status}: {alasan}\nLantai {floor}\n\nAGEN A\n{catatan['A']}\n\nAGEN B\n{catatan['B']}"
        )
    t.log("system", "proposal", deal=d["id"], rute=status)
    print("Jadi:", nama + ".pdf")


CONTOH = {
    "id": "D001",
    "asal": "ID",
    "tujuan": "AU",
    "buyer": "Contoh Pty Ltd",
    "barang": "Green coffee beans",
    "hs": "0901",
    "qty": 1000,
    "harga": 6.5,
    "mata_uang": "USD",
    "cogs": 4,
    "freight": 0.5,
    "fx_buffer": 0.1,
    "ops": 0.2,
    "margin_min": 0.2,
    "incoterms": "FOB Belawan",
    "pembayaran": "L/C at sight",
    "bahasa": "English",
}

if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["lawan"] and len(a) >= 2:
        lawan(*a[1:4])
    elif a[:1] == ["rute"] and len(a) == 3:
        print(*check_route(a[1], a[2]))
    elif a[:1] == ["contoh"]:
        with open("deal.json", "w") as f:
            json.dump(CONTOH, f, indent=1)
    elif a[:1] == ["proposal"] and len(a) >= 2:
        with open(a[1], encoding="utf-8") as f:
            proposal(json.load(f), "--owner-ok" in a)
    else:
        print(
            "pakai: lawan <CC> [HS] [X|M] | rute <asal> <tujuan> | contoh | proposal deal.json [--owner-ok]"
        )


def gerbang_kirim(negara):
    """Dipakai growth.send: None = lanjut, teks = alasan ditolak."""
    if t.killed():  # berkas KILL menghentikan kirim email
        return "kill-switch aktif"
    kode = (negara or "").upper()
    iso3 = {v["iso3"]: k for k, v in t.C.items()}
    iso3.update(
        {
            "IRN": "IR",
            "PRK": "KP",
            "CUB": "CU",
            "RUS": "RU",
            "BLR": "BY",
            "SYR": "SY",
            "MMR": "MM",
            "VEN": "VE",
        }
    )
    cc = iso3.get(kode, kode)
    if len(cc) != 2:
        return "negara buyer tidak diketahui"
    status, alasan = check_route(os.getenv("VEXRA_ASAL", "ID").upper(), cc)
    ok = os.getenv("VEXRA_ROUTE_OK", "").upper().split(",")
    if status == "BLOK" or (status == "REVIEW" and cc not in ok):
        return f"rute {status}: {alasan}"
    return None

