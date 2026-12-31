"""Biaya tiba nyata (ongkir, asuransi, bea) dikapitalisasi ke persediaan PO yang sudah diterima.

IAS 2 par. 10-11: biaya sampai barang berada di tempat masuk nilai persediaan; pajak yang bisa dikreditkan tidak.
Rumus biaya tetap rata-rata tertimbang (IAS 2 par. 25). Bagian untuk unit yang sudah keluar langsung ke HPP
(pendekatan: stok sekarang dianggap berasal dari PO ini sampai sebanyak qty PO). Tes: python test_stok_faktur.py
"""

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS biaya_tiba(tenant_id TEXT NOT NULL, ref TEXT NOT NULL, po_id BIGINT NOT NULL,
 nilai BIGINT NOT NULL CHECK(nilai>0), persediaan BIGINT NOT NULL CHECK(persediaan>=0 AND persediaan<=nilai),
 oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, ref));
"""


def catat(po_id: int, ref: str, nilai: int, by: str) -> int:
    """Kembalikan bagian yang masuk persediaan (sen). Ref yang sama aman diulang."""
    if nilai <= 0:
        raise erp.Bad("nilai biaya harus positif")
    with v.tx():
        p = v.sql("SELECT grade,qty,status,cabang FROM pos WHERE id=%s FOR UPDATE", (po_id,)).fetchone()
        if not p or p["status"] not in ("RECEIVED", "PAID"):
            raise erp.Bad("PO tidak ditemukan atau barang belum diterima")
        lama = v.sql(
            "SELECT po_id,nilai,persediaan FROM biaya_tiba WHERE tenant_id=%s AND ref=%s", (erp.TENANT, ref)
        ).fetchone()
        if lama:
            if (lama[0], lama[1]) != (po_id, nilai):
                raise erp.Bad("ref biaya sudah dipakai")
            return lama[2]
        v.sql("SELECT 1 FROM stock WHERE tenant_id=%s AND grade=%s FOR UPDATE", (erp.TENANT, p["grade"]))
        ada = erp.stok_area(p["grade"], erp.area(p["cabang"]))
        masuk = nilai * max(0, min(ada, p["qty"])) // p["qty"]
        v.sql("INSERT INTO biaya_tiba VALUES(%s,%s,%s,%s,%s,%s)", (erp.TENANT, ref, po_id, nilai, masuk, by))
        if masuk:
            erp.koreksi_hpp(p["grade"], 0, -masuk, p["cabang"])  # qty tetap, nilai bertambah
        erp.post(
            erp.today(),
            f"Biaya tiba PO#{po_id} {ref}",
            [("1200", masuk, 0), ("5000", nilai - masuk, 0), ("1000", 0, nilai)],
            f"lc:{erp.TENANT}:{ref}",
            by,
            cabang=erp.cabang_po(po_id),
        )
    return masuk


def a_catat(d, u):
    masuk = catat(erp.whole(d.get("po_id")), erp.text(d.get("ref"), 80), erp.sen(d.get("nilai")), u["name"])
    return dict(masuk_persediaan=erp.rm(masuk))


AKSI = {"biaya_tiba": ("gl", a_catat)}


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(AKSI)

