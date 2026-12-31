"""Retur ke pemasok dan nota debit.

DIAJUKAN -> DISETUJUI atau DITOLAK; pengaju tidak boleh memutuskan sendiri. Saat disetujui, stok keluar pada harga PO,
nota debit diberi nomor tanpa celah, dan jurnal dibukukan dalam satu transaksi:
  PO belum dibayar : Dr 2000 / Cr 1200            (po_pay membayar nilai bersih)
  PO sudah dibayar : Dr 1400 / Cr 1200, Cr 1500   (PPN masukan dibalik sebanding)
Retur dari karantina recall (isi ``karantina``): stok sudah keluar saat recall, jadi tidak dipotong lagi; yang dikredit
akun 1210 sebesar nilai buku, nomor seri dicatat per unit, dan selisihnya terhadap harga PO masuk 5900 (SAP membukukannya sebagai selisih harga).
Tes: python test_retur_beli.py
"""

import vexra_v31_base as v
import vexra_v31_dokumen as dok
import vexra_v31_erp as erp
import vexra_v31_migrasi as migrasi
import vexra_v31_seri as seri


def _po(pid: int):
    p = v.sql("SELECT * FROM pos WHERE id=%s FOR UPDATE", (pid,)).fetchone()
    if not p or p["status"] not in ("RECEIVED", "PAID"):
        raise erp.Bad("retur hanya untuk PO yang barangnya sudah diterima")
    return p


def _sisa(p) -> int:
    """Unit PO yang belum diklaim (KURANG/RUSAK) dan belum diretur."""
    klaim = v.sql("SELECT COALESCE(SUM(qty),0) FROM klaim_pemasok WHERE po_id=%s AND jenis IN ('KURANG','RUSAK') AND status<>'DITOLAK'",
                  (p["id"],)).fetchone()[0]
    retur = v.sql("SELECT COALESCE(SUM(qty),0) FROM retur_beli WHERE po_id=%s AND status<>'DITOLAK'", (p["id"],)).fetchone()[0]
    return int(p["qty"] - klaim - retur)


def _cek_nilai(p, nilai: int) -> None:
    klaim = v.sql("SELECT COALESCE(SUM(nilai),0) FROM klaim_pemasok WHERE po_id=%s AND status<>'DITOLAK'", (p["id"],)).fetchone()[0]
    retur = v.sql("SELECT COALESCE(SUM(nilai),0) FROM retur_beli WHERE po_id=%s AND status<>'DITOLAK'", (p["id"],)).fetchone()[0]
    if klaim + retur + nilai > p["qty"] * p["unit_cost"]:
        raise erp.Bad("total klaim dan retur melebihi nilai PO")


def _seri_dipesan(grade: str) -> set:
    return {s for r in v.sql("SELECT r.serial FROM retur_beli r JOIN pos p ON p.id=r.po_id "
                             "WHERE r.tenant_id=%s AND p.grade=%s AND r.status='DIAJUKAN' AND r.serial<>''",
                             (erp.TENANT, grade)).fetchall() for s in r[0].split(",")}


def a_ajukan(d, u):
    pid, qty = erp.whole(d.get("po"), 1, 2_000_000_000), erp.whole(d.get("qty"))
    alasan = erp.text(d.get("alasan"), 200)
    kid = erp.whole(d.get("karantina"), 1, 2_000_000_000) if str(d.get("karantina") or "").strip() else 0
    with v.tx():
        p = _po(pid)
        if kid:
            k = seri.sisa_karantina(kid)
            if k["grade"] != p["grade"]:
                raise erp.Bad("barang pada PO berbeda dengan barang karantina")
            if qty > k["qty"] - k["diajukan"]:
                raise erp.Bad(f"unit karantina yang bisa diretur tinggal {k['qty'] - k['diajukan']}")
        sisa = _sisa(p)
        if qty > sisa:
            raise erp.Bad(f"unit yang bisa diretur tinggal {sisa}")
        _cek_nilai(p, qty * p["unit_cost"])
        unit = seri.pilih_karantina(k, qty, d.get("serial"), _seri_dipesan(p["grade"])) if kid else []
        rid = v.sql("INSERT INTO retur_beli(tenant_id,po_id,qty,nilai,alasan,oleh,dibuat,karantina,serial) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                    (erp.TENANT, pid, qty, qty * p["unit_cost"], alasan, u["name"], erp.today(), kid, ",".join(unit))).fetchone()[0]
    return {"id": rid, "status": "DIAJUKAN"}


def _ppn_balik(pid: int, nilai: int) -> int:
    """PPN masukan yang sudah dikreditkan atas tagihan PO ini, sebanding dengan nilai retur."""
    t = v.sql("SELECT qty,harga,ppn FROM tagihan_pemasok WHERE po_id=%s AND status<>'DIBATALKAN'", (pid,)).fetchone()
    if not t or not t["ppn"]:
        return 0
    dasar = t["qty"] * t["harga"]
    return int(t["ppn"] * min(nilai, dasar) // dasar)


def a_putus(d, u):
    keputusan = str(d.get("keputusan", "")).upper()
    if keputusan not in ("DISETUJUI", "DITOLAK"):
        raise erp.Bad("keputusan: DISETUJUI atau DITOLAK")
    with v.tx():
        r = v.sql("SELECT * FROM retur_beli WHERE id=%s AND tenant_id=%s FOR UPDATE",
                  (erp.whole(d.get("id"), 1, 2_000_000_000), erp.TENANT)).fetchone()
        if not r or r["status"] != "DIAJUKAN":
            raise erp.Bad("retur tidak ada atau sudah diputuskan")
        if r["oleh"] == u["name"]:
            raise erp.Bad("pengaju tidak boleh memutuskan retur sendiri")
        if keputusan == "DITOLAK":
            v.sql("UPDATE retur_beli SET status='DITOLAK', disetujui=%s WHERE id=%s", (u["name"], r["id"]))
            return {"id": r["id"], "status": "DITOLAK"}
        p = _po(r["po_id"])
        lunas = p["status"] == "PAID"
        nota = dok.nomor("ND")
        ppn = _ppn_balik(p["id"], r["nilai"]) if lunas else 0
        baris = [("1400" if lunas else "2000", r["nilai"] + ppn, 0), ("1500", 0, ppn)]
        judul, buku = f"Nota debit {nota} PO#{p['id']} {p['supplier']}", r["nilai"]
        unit = []
        if r["karantina"]:
            k = seri.sisa_karantina(r["karantina"])
            unit = seri.pilih_karantina(k, r["qty"], r["serial"])
            seri.catat_keluar(k, unit, "shipping", "returned", nota, u["name"])
            buku, asal = seri.lepas_karantina(r["karantina"], r["qty"])
            if buku > r["nilai"]:
                baris.append(("5900", buku - r["nilai"], 0))
            elif buku < r["nilai"]:
                baris.append(("5900", 0, r["nilai"] - buku))
            if asal == p["cabang"]:
                baris.append(("1210", 0, buku))
            elif buku:  # karantina di area lain: lewat kliring 1280 agar 1210 nol di cabang asalnya
                baris.append(("1280", 0, buku))
                erp.post(erp.today(), f"{judul} (karantina)", [("1280", buku, 0), ("1210", 0, buku)],
                         f"retur-krn:{r['id']}", u["name"], cabang=asal)
        else:
            erp.koreksi_hpp(p["grade"], r["qty"], r["nilai"], p["cabang"])
            erp.move(p["grade"], -r["qty"], f"Retur {nota} PO#{p['id']}", u["name"], p["cabang"])
            baris.append(("1200", 0, buku))
        erp.post(erp.today(), judul, baris, f"retur:{r['id']}", u["name"], cabang=p["cabang"])
        v.sql("UPDATE retur_beli SET status='DISETUJUI', nota=%s, ppn=%s, piutang=%s, nilai_buku=%s, disetujui=%s, serial=%s WHERE id=%s",
              (nota, ppn, int(lunas), buku, u["name"], ",".join(unit), r["id"]))
        if r["karantina"]:
            seri.tutup_karantina(r["karantina"])
        dok.catat(nota, f"retur {r['qty']} {p['grade']} dari PO#{p['id']}: {r['alasan']}", u["name"])
    return {"id": r["id"], "status": "DISETUJUI", "nota_debit": nota}


def a_terima_dana(d, u):
    """Pemasok sudah mengembalikan uang atas nota debit PO yang telah dibayar."""
    with v.tx():
        r = v.sql("SELECT * FROM retur_beli WHERE id=%s AND tenant_id=%s FOR UPDATE",
                  (erp.whole(d.get("id"), 1, 2_000_000_000), erp.TENANT)).fetchone()
        if not r or r["status"] != "DISETUJUI" or not r["piutang"] or r["diterima"]:
            raise erp.Bad("tidak ada pengembalian dana yang menunggu untuk retur ini")
        total = r["nilai"] + r["ppn"]
        erp.post(erp.today(), f"Pengembalian dana {r['nota']}", [("1000", total, 0), ("1400", 0, total)], f"retur-dana:{r['id']}", u["name"],
                 cabang=erp.cabang_po(r["po_id"]))
        v.sql("UPDATE retur_beli SET diterima=%s WHERE id=%s", (erp.today(), r["id"]))
    return "dana dicatat"


def a_daftar(d, u):
    baris = erp.all_("SELECT r.id,r.po_id po,p.supplier pemasok,r.qty,r.nilai,r.status,r.nota,r.piutang,r.diterima,r.alasan,r.oleh,r.karantina,r.serial "
                     "FROM retur_beli r JOIN pos p ON p.id=r.po_id WHERE r.tenant_id=%s ORDER BY r.id DESC LIMIT 200", (erp.TENANT,))
    return [dict(id=x["id"], po=x["po"], pemasok=x["pemasok"], qty=x["qty"], nilai=erp.rm(x["nilai"]), status=x["status"],
                 nota=x["nota"] or "", dana="menunggu" if x["piutang"] and not x["diterima"] else (x["diterima"] or ""),
                 alasan=x["alasan"], oleh=x["oleh"], karantina=x["karantina"] or "", serial=x["serial"]) for x in baris]


def pasang() -> None:
    migrasi.naik(v._db, "030_retur_karantina")
    migrasi.naik(v._db, "031_retur_seri")
    erp.daftarkan_aksi({"retur_beli_ajukan": ("inv", a_ajukan), "retur_beli_putus": ("gl", a_putus),
                        "retur_beli_dana": ("gl", a_terima_dana), "retur_beli_daftar": ("inv", a_daftar)},
                       baca={"retur_beli_daftar"})

