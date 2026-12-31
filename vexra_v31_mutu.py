"""VEXRA v31: inspeksi mutu (QC) per batch.

KARANTINA mengeluarkan unit dari stok jual lewat erp.move (jalur stok yang sama dengan pelarasan), sehingga
bot, pesanan, dan promo otomatis tidak bisa menjualnya. LULUS mengembalikannya; DITOLAK membukukan susut.
Unit yang sedang ditahan invois tidak bisa dikarantina (erp.move menolaknya).
Pendaftaran lewat erp.daftarkan_aksi. Tes: python test_cabang_mutu.py
"""

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_fondasi as fondasi
import vexra_v31_migrasi as migrasi
import vexra_v31_seri as seri

v._db.executescript("""
CREATE TABLE IF NOT EXISTS qm_inspections(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, kode TEXT NOT NULL, qty BIGINT NOT NULL CHECK(qty>0), batch TEXT NOT NULL, mutu TEXT NOT NULL CHECK(mutu IN ('A','B','C','REJECT')), status TEXT NOT NULL CHECK(status IN ('KARANTINA','LULUS','DITOLAK')), catatan TEXT NOT NULL, diperiksa_oleh TEXT NOT NULL, diputus_oleh TEXT, dibuat TEXT NOT NULL);
""")


def _sku_retur(r) -> str:
    """SKU klaim RMA asal inspeksi ini; kosong untuk inspeksi lain."""
    b = str(r["batch"] or "")
    if not (b.startswith("RMA-") and b[4:].isdigit()):
        return ""
    k = v.sql("SELECT sku FROM srv_rma_claims WHERE tenant_id=%s AND id=%s AND kode=%s", (erp.TENANT, int(b[4:]), r["kode"])).fetchone()
    return k[0] if k else ""


def a_daftar(d, u):
    return erp.all_(
        "SELECT id,kode,qty,batch,mutu,status,catatan,diperiksa_oleh,diputus_oleh,cabang FROM qm_inspections "
        "WHERE tenant_id=%s ORDER BY id DESC LIMIT 100",
        (erp.TENANT,),
    )


def a_catat(d, u):
    iid, status = catat(d, u)
    return f"inspeksi #{iid}: {status}"


def catat(d, u) -> tuple:
    """Simpan inspeksi; kembalikan (id, status). Dipakai aksi mutu_catat dan penerimaan retur."""
    kode, qty = erp.grade_of(d.get("kode")), erp.whole(d.get("qty"))
    batch = erp.text(d.get("batch"), 60)
    mutu, status = str(d.get("mutu", "")).upper(), str(d.get("status", "")).upper()
    if mutu not in ("A", "B", "C", "REJECT") or status not in ("KARANTINA", "LULUS"):
        raise erp.Bad("mutu A/B/C/REJECT, status KARANTINA atau LULUS")
    if mutu == "REJECT" and status == "LULUS":
        raise erp.Bad("barang REJECT tidak bisa langsung LULUS; karantina dulu")
    with v.tx():
        cabang = fondasi.cabang_dokumen(d.get("cabang"), u["name"])
        iid = v.sql(
            "INSERT INTO qm_inspections(tenant_id,kode,qty,batch,mutu,status,catatan,diperiksa_oleh,dibuat,cabang) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (erp.TENANT, kode, qty, batch, mutu, status, str(d.get("catatan") or "").strip()[:300], u["name"], str(v.now()), cabang),
        ).fetchone()[0]
        if status == "KARANTINA":
            v.sql("SELECT set_config('vexra.ref', %s, true)", (f"qc:{iid}",))
            erp.move(kode, -qty, f"QC karantina #{iid} batch {batch}", u["name"], cabang)
    return iid, status


def a_putus(d, u):
    iid = erp.whole(d.get("id"), 1, 2_000_000_000)
    hasil = str(d.get("keputusan", "")).upper()
    if hasil not in ("LULUS", "DITOLAK"):
        raise erp.Bad("keputusan LULUS atau DITOLAK")
    with v.tx():
        r = v.sql(
            "SELECT kode,qty,mutu,diperiksa_oleh,cabang,batch FROM qm_inspections WHERE id=%s AND tenant_id=%s AND status='KARANTINA' FOR UPDATE",
            (iid, erp.TENANT),
        ).fetchone()
        if not r:
            raise erp.Bad("inspeksi tidak dalam karantina")
        if r["diperiksa_oleh"] == u["name"] and u["role"] != "owner":
            raise erp.Bad("pemeriksa tidak boleh memutuskan karantinanya sendiri")
        if hasil == "LULUS" and r["mutu"] == "REJECT":
            raise erp.Bad("barang REJECT hanya bisa DITOLAK")
        seri.qc_putus(iid, hasil == "LULUS", u["name"])
        if hasil == "LULUS":
            v.sql("SELECT set_config('vexra.ref', %s, true)", (f"qc:{iid}",))
            erp.move(r["kode"], r["qty"], f"QC lulus #{iid}", u["name"], r["cabang"],
                     str(d.get("lokasi") or "").strip().upper(), sku=_sku_retur(r))
        else:
            nilai = round(r["qty"] * erp.hpp(r["kode"], r["cabang"]))
            erp.post(erp.today(), f"Barang ditolak QC #{iid}", [("5900", nilai, 0), ("1200", 0, nilai)], f"qc:{erp.TENANT}:{iid}", u["name"], cabang=r["cabang"])
        v.sql("UPDATE qm_inspections SET status=%s, diputus_oleh=%s WHERE id=%s", (hasil, u["name"], iid))
    return f"inspeksi #{iid}: {hasil}"


def pasang() -> None:
    migrasi.naik(v._db, "023_mutu_cabang")
    erp.daftarkan_aksi(
        {"mutu_daftar": ("inv", a_daftar), "mutu_catat": ("inv", a_catat), "mutu_putus": ("inv", a_putus)},
        baca={"mutu_daftar"},
    )

