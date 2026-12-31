"""VEXRA v31: THREE-WAY MATCHING (PO, penerimaan, tagihan pemasok). Tagihan tidak cocok menahan bayar PO.

Acuan: Microsoft Dynamics 365 Finance, Accounts payable invoice matching (harga tagihan vs PO, kuantitas tagihan
vs penerimaan, toleransi bawaan 0%, lolos dengan selisih hanya lewat persetujuan).
Penerimaan = qty PO dikurangi klaim KURANG/RUSAK. Nomor tagihan ganda dari pemasok yang sama ditolak.
Yang dibayar tetap nilai bersih PO; tagihan lebih KECIL dari itu tidak bisa dilepas (ajukan /klaim dulu).
Batas: satu tagihan aktif per PO dan tanpa tagihan parsial.
PPN masukan (eksklusif) dibukukan Dr 1500 / Cr 2000 saat tagihan dicatat, dan dibalik bila dibatalkan.

Env: TOL_HARGA_PCT (bawaan 0), WAJIB_TAGIHAN=1 (PO tidak bisa dibayar tanpa tagihan).
Perintah admin: /tagihan catat <PO#> <nomor> <qty> <harga> | cek | batal <PO#>. Lepas tahanan: web, peran owner.
Tes: python test_tagihan.py
"""

import os
import re
from decimal import Decimal

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi
import vexra_v31_erp as erp

_terpasang: set = set()


def cocokkan(po_qty, po_harga, klaim_qty, potongan, qty, harga, toleransi_pct=0):
    """Murni, satuan sen. Kembali: (daftar masalah, nilai bersih yang akan dibayar)."""
    terima, bersih, masalah = po_qty - klaim_qty, po_qty * po_harga - potongan, []
    if qty > terima:
        masalah.append(f"ditagih {qty} unit, diterima {terima}")
    if abs(harga - po_harga) * 100 > po_harga * Decimal(str(toleransi_pct)):
        masalah.append(f"harga tagihan {harga / 100:.2f} beda dari PO {po_harga / 100:.2f}")
    if qty * harga < bersih and (masalah or qty < terima):
        masalah.append(f"tagihan {qty * harga / 100:.2f} lebih kecil dari yang akan dibayar {bersih / 100:.2f}")
    return masalah, bersih


def periksa(pid: int):
    """(tagihan aktif atau None, masalah, bersih)."""
    t = v.sql("SELECT * FROM tagihan_pemasok WHERE po_id=%s AND status<>'DIBATALKAN'", (pid,)).fetchone()
    if not t:
        return None, [], 0
    p = v.sql("SELECT qty,unit_cost FROM pos WHERE id=%s", (pid,)).fetchone()
    k = v.sql(
        "SELECT COALESCE(SUM(qty) FILTER (WHERE jenis IN ('KURANG','RUSAK') AND status<>'DITOLAK'),0), "
        "COALESCE(SUM(nilai) FILTER (WHERE status='DISETUJUI' AND piutang=0),0) FROM klaim_pemasok WHERE po_id=%s",
        (pid,),
    ).fetchone()
    retur = v.sql("SELECT COALESCE(SUM(nilai),0) FROM retur_beli WHERE po_id=%s AND status='DISETUJUI' AND piutang=0", (pid,)).fetchone()[0]
    masalah, bersih = cocokkan(
        p["qty"], p["unit_cost"], int(k[0]), int(k[1]) + int(retur), t["qty"], t["harga"], os.getenv("TOL_HARGA_PCT") or 0
    )
    return t, masalah, bersih


def ppn_bayar(pid: int, bersih: int, by: str) -> int:
    """PPN yang ikut dibayar, sebanding dengan dasar yang benar-benar dibayar; kelebihannya dibalik."""
    t = periksa(pid)[0]
    if not t or not t["ppn"]:
        return 0
    dasar = t["qty"] * t["harga"]
    ikut = t["ppn"] * min(max(bersih, 0), dasar) // dasar
    if lebih := t["ppn"] - ikut:
        erp.post(erp.today(), f"Koreksi PPN masukan PO#{pid}", [("2000", lebih, 0), ("1500", 0, lebih)], f"ppnm-koreksi:{t['id']}", by, cabang=erp.cabang_po(pid))
    return ikut


def izin_bayar(pid: int) -> None:
    """Dipanggil erp.po_pay di dalam transaksinya."""
    t, masalah, bersih = periksa(pid)
    if not t:
        if os.getenv("WAJIB_TAGIHAN") == "1":
            raise erp.Bad(f"PO#{pid} belum punya tagihan pemasok")
        return
    if t["status"] == "DILEPAS" and t["qty"] * t["harga"] >= bersih:
        return
    if masalah:
        raise erp.Bad(f"PO#{pid} ditahan three-way matching: " + "; ".join(masalah))


def _audit(aksi: str, data: dict) -> None:
    v.audit(v.Sess(buyer_id="TAGIHAN", tenant_id=erp.TENANT), aksi, data)


def catat(pid: int, nomor: str, qty: int, harga: int, by: str, ppn=0) -> str:
    nomor = str(nomor).strip()[:60]
    baku = re.sub(r"[^A-Z0-9]", "", nomor.upper())
    if not baku or qty < 1 or harga < 1:
        raise erp.Bad("nomor, qty, dan harga tagihan wajib diisi")
    with v.tx():
        p = v.sql("SELECT supplier FROM pos WHERE id=%s AND status='RECEIVED' FOR UPDATE", (pid,)).fetchone()
        if not p:
            raise erp.Bad("tagihan hanya untuk PO yang sudah diterima dan belum dibayar")
        if periksa(pid)[0]:
            raise erp.Bad(f"PO#{pid} sudah punya tagihan; batalkan dulu")
        pemasok = " ".join(p["supplier"].lower().split())
        ganda = v.sql(
            "SELECT po_id FROM tagihan_pemasok WHERE pemasok=%s AND nomor_baku=%s AND status<>'DIBATALKAN'",
            (pemasok, baku),
        ).fetchone()
        if ganda:
            raise erp.Bad(f"TAGIHAN GANDA: nomor {nomor} sudah tercatat di PO#{ganda['po_id']}")
        pajak = erp.pajak_sen(qty * harga, ppn)
        tid = v.sql(
            "INSERT INTO tagihan_pemasok(po_id,pemasok,nomor,nomor_baku,qty,harga,oleh,dibuat,ppn) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (pid, pemasok, nomor, baku, qty, harga, by, v.now(), pajak),
        ).fetchone()[0]
        if pajak:
            erp.post(erp.today(), f"PPN masukan {nomor}", [("1500", pajak, 0), ("2000", 0, pajak)], f"ppnm:{tid}", by, cabang=erp.cabang_po(pid))
        _audit("TAGIHAN_CATAT", {"po": pid, "nomor": nomor, "qty": qty, "harga": harga, "oleh": by})
    masalah = periksa(pid)[1]
    return f"PO#{pid} DITAHAN: " + "; ".join(masalah) if masalah else f"PO#{pid} COCOK, boleh dibayar."


def lepas(pid: int, alasan: str, by: str) -> str:
    alasan = " ".join(str(alasan).split())[:200]
    with v.tx():
        t, masalah, bersih = periksa(pid)
        if not t or t["status"] != "AKTIF" or not masalah:
            raise erp.Bad("tidak ada tagihan tertahan untuk PO ini")
        if not alasan:
            raise erp.Bad("alasan wajib diisi")
        if t["qty"] * t["harga"] < bersih:
            raise erp.Bad("tagihan lebih kecil dari nilai bayar: ajukan /klaim dulu, jangan bayar lebih")
        v.sql(
            "UPDATE tagihan_pemasok SET status='DILEPAS', alasan=%s, dilepas_oleh=%s WHERE id=%s",
            (alasan, by, t["id"]),
        )
        _audit("TAGIHAN_LEPAS", {"po": pid, "alasan": alasan, "oleh": by, "masalah": masalah})
    return f"PO#{pid} dilepas. Yang dibayar tetap {bersih / 100:.2f}."


def batal(pid: int, by: str) -> str:
    with v.tx():
        t = periksa(pid)[0]
        n = v.sql(
            "UPDATE tagihan_pemasok SET status='DIBATALKAN' WHERE po_id=%s AND status<>'DIBATALKAN' "
            "AND EXISTS(SELECT 1 FROM pos WHERE id=%s AND status='RECEIVED')",
            (pid, pid),
        ).rowcount
        if not n:
            raise erp.Bad("tidak ada tagihan yang bisa dibatalkan")
        if t["ppn"]:
            erp.post(erp.today(), f"Balik PPN masukan {t['nomor']}", [("2000", t["ppn"], 0), ("1500", 0, t["ppn"])],
                     f"ppnm-batal:{t['id']}", by, cabang=erp.cabang_po(pid))
        _audit("TAGIHAN_BATAL", {"po": pid, "oleh": by})
    return f"Tagihan PO#{pid} dibatalkan."


def daftar() -> list:
    hasil = []
    for r in v.sql(
        "SELECT t.po_id FROM tagihan_pemasok t JOIN pos p ON p.id=t.po_id "
        "WHERE t.status<>'DIBATALKAN' AND p.status='RECEIVED' ORDER BY t.po_id"
    ).fetchall():
        t, masalah, bersih = periksa(r[0])
        status = "DILEPAS" if t["status"] == "DILEPAS" else "DITAHAN" if masalah else "COCOK"
        hasil.append(dict(po=r[0], pemasok=t["pemasok"], nomor=t["nomor"], status=status, masalah=masalah, bayar=bersih / 100))
    return hasil


def f_tagihan(t, p):
    if t != erp.TENANT:
        return "Tagihan: hanya untuk perusahaan pemilik buku ini."
    try:
        sub = p[1].lower() if len(p) > 1 else "cek"
        if sub == "catat":
            return catat(int(p[2]), p[3], int(p[4]), erp.sen(p[5]), "admin")
        if sub == "batal":
            return batal(int(p[2]), "admin")
        if sub == "cek":
            return "\n".join(
                f"PO#{x['po']} {x['nomor']} {x['status']} {'; '.join(x['masalah'])}".rstrip() for x in daftar()
            ) or "Tidak ada tagihan terbuka."
        return "Pakai: /tagihan catat <PO#> <nomor> <qty> <harga> | cek | batal <PO#>"
    except (erp.Bad, ValueError, IndexError) as e:
        return f"Tagihan: {e}"


def status_pembelian() -> list:
    """Satu baris per PO (200 terbaru): posisinya, apa yang menahan bayar, dan langkah berikutnya."""
    hasil = []
    for p in v.sql("SELECT id,supplier,grade,qty,unit_cost,status FROM pos ORDER BY id DESC LIMIT 200").fetchall():
        k = v.sql(
            "SELECT COUNT(*) FILTER (WHERE status='TERBUKA'), MIN(id) FILTER (WHERE status='DISETUJUI' AND piutang=1) "
            "FROM klaim_pemasok WHERE po_id=%s", (p["id"],)
        ).fetchone()
        tahan = ""
        if p["status"] == "ORDERED":
            lanjut = "terima barang"
        elif p["status"] == "RECEIVED":
            try:
                if k[0]:
                    raise erp.Bad("klaim pemasok masih terbuka")
                izin_bayar(p["id"])
                lanjut = "bayar"
            except erp.Bad as e:
                tahan, lanjut = str(e), "selesaikan penahan"
        else:
            lanjut = "tagih refund klaim" if k[1] else "selesai"
        hasil.append(dict(id=p["id"], pemasok=p["supplier"], sku=p["grade"], qty=p["qty"], nilai=p["qty"] * p["unit_cost"] / 100,
                          status=p["status"], penahan=tahan, langkah=lanjut, klaim_refund=k[1]))
    return hasil


def a_catat(d, u):
    return catat(erp.whole(d.get("po")), d.get("nomor"), erp.whole(d.get("qty")), erp.sen(d.get("harga")), u["name"], d.get("ppn"))


def pasang() -> None:
    """Dipanggil vexra_app.susun. Idempoten."""
    if id(v) in _terpasang:
        return
    migrasi.naik(v._db, "008_tagihan_ppn")
    v.cmd("/tagihan")(f_tagihan)
    erp.daftarkan_aksi(
        {
            "pembelian_status": ("inv", lambda d, u: status_pembelian()),
            "tagihan_daftar": ("inv", lambda d, u: daftar()),
            "tagihan_catat": ("inv", a_catat),
            "tagihan_batal": ("inv", lambda d, u: batal(erp.whole(d.get("po")), u["name"])),
            "tagihan_lepas": ("owner", lambda d, u: lepas(erp.whole(d.get("po")), d.get("alasan"), u["name"])),
        },
        baca={"tagihan_daftar", "pembelian_status"},
    )
    _terpasang.add(id(v))

