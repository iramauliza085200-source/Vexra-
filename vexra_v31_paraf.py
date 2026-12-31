"""Tanda persetujuan internal atas sales order dan PO: sidik SHA-256 isi dokumen, penanda, waktu; tak bisa diubah.

Membuktikan siapa (akun yang login) menyetujui isi yang mana. BUKAN tanda tangan elektronik tersertifikasi.
"""

import hashlib
import json

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS paraf(tenant_id TEXT NOT NULL, jenis TEXT NOT NULL, dokumen TEXT NOT NULL, sidik TEXT NOT NULL,
 oleh TEXT NOT NULL, waktu TEXT NOT NULL, PRIMARY KEY(tenant_id, jenis, dokumen, sidik, oleh));
CREATE OR REPLACE FUNCTION paraf_tetap() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'paraf tidak bisa diubah'; END $$;
DROP TRIGGER IF EXISTS paraf_tetap ON paraf;
CREATE TRIGGER paraf_tetap BEFORE UPDATE OR DELETE ON paraf FOR EACH ROW EXECUTE FUNCTION paraf_tetap();
"""


def _isi(d):
    jenis, nomor = str(d.get("jenis", "")).lower(), erp.text(d.get("dokumen"), 30).upper()
    if jenis == "so":
        o = v.sql("SELECT id,pelanggan,ppn FROM so_order WHERE tenant_id=%s AND nomor=%s", (erp.TENANT, nomor)).fetchone()
        isi = o and [o["pelanggan"], str(o["ppn"]), [[r["grade"], r["qty"], r["harga"]] for r in
                     erp.all_("SELECT grade,qty,harga FROM so_baris WHERE so_id=%s ORDER BY grade", (o["id"],))]]
    elif jenis == "po":
        p = v.sql("SELECT grade,qty,unit_cost,supplier FROM pos WHERE id=%s", (erp.whole(nomor, 1, 2_000_000_000),)).fetchone()
        isi = p and [p["grade"], p["qty"], p["unit_cost"], p["supplier"]]
    else:
        raise erp.Bad("jenis: so atau po")
    if not isi:
        raise erp.Bad("dokumen tidak ditemukan")
    return jenis, nomor, hashlib.sha256(json.dumps(isi, ensure_ascii=False).encode()).hexdigest()


def a_tanda(d, u):
    with v.tx():
        jenis, nomor, sidik = _isi(d)
        v.sql("INSERT INTO paraf VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
              (erp.TENANT, jenis, nomor, sidik, u["name"], str(v.now())))
    return {"sidik": sidik}


def a_periksa(d, u):
    jenis, nomor, sidik = _isi(d)
    return [{"oleh": r["oleh"], "waktu": r["waktu"], "masih_sama": r["sidik"] == sidik} for r in
            erp.all_("SELECT oleh,waktu,sidik FROM paraf WHERE tenant_id=%s AND jenis=%s AND dokumen=%s ORDER BY waktu",
                     (erp.TENANT, jenis, nomor))]


def a_daftar(d, u):
    return erp.all_("SELECT jenis,dokumen,oleh,waktu FROM paraf WHERE tenant_id=%s ORDER BY waktu DESC LIMIT 200", (erp.TENANT,))


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"paraf_tanda": ("gl", a_tanda), "paraf_periksa": ("report", a_periksa), "paraf_daftar": ("report", a_daftar)},
                       baca={"paraf_periksa", "paraf_daftar"})

