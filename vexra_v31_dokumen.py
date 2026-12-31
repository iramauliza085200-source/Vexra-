"""Penomoran dokumen tanpa celah dan riwayat (chatter) per dokumen.

Nomor diambil di dalam transaksi pemanggil: bila transaksi batal, nomor ikut batal sehingga urutan tidak bolong.
Riwayat hanya bisa ditambah; database menolak UPDATE dan DELETE. Tes: python test_alur_jual_beli.py
"""

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS dok_urut(tenant_id TEXT NOT NULL, jenis TEXT NOT NULL, periode TEXT NOT NULL, n BIGINT NOT NULL,
 PRIMARY KEY(tenant_id, jenis, periode));
CREATE TABLE IF NOT EXISTS dok_catatan(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, dokumen TEXT NOT NULL,
 oleh TEXT NOT NULL, waktu TEXT NOT NULL, isi TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_dok_catatan ON dok_catatan(tenant_id, dokumen, id);
CREATE OR REPLACE FUNCTION dok_catatan_tetap() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'riwayat dokumen tidak boleh diubah atau dihapus'; END $$;
DROP TRIGGER IF EXISTS dok_catatan_tetap ON dok_catatan;
CREATE TRIGGER dok_catatan_tetap BEFORE UPDATE OR DELETE ON dok_catatan FOR EACH ROW EXECUTE FUNCTION dok_catatan_tetap();
"""


def nomor(jenis: str) -> str:
    """Contoh: SO-202612-0001. Urutan diulang tiap bulan, per perusahaan."""
    periode = erp.today()[:7].replace("-", "")
    with v.tx():
        n = v.sql(
            "INSERT INTO dok_urut VALUES(%s,%s,%s,1) ON CONFLICT (tenant_id,jenis,periode) DO UPDATE SET n=dok_urut.n+1 RETURNING n",
            (erp.TENANT, jenis, periode),
        ).fetchone()[0]
    return f"{jenis}-{periode}-{n:04d}"


def catat(dokumen: str, isi: str, oleh: str) -> None:
    v.sql("INSERT INTO dok_catatan(tenant_id,dokumen,oleh,waktu,isi) VALUES(%s,%s,%s,%s,%s)",
          (erp.TENANT, dokumen.upper(), oleh, v.now(), isi[:2000]))


def a_catatan_tambah(d, u):
    catat(erp.text(d.get("dokumen"), 60), erp.text(d.get("isi"), 2000), u["name"])
    return "catatan disimpan"


def a_catatan_daftar(d, u):
    return erp.all_("SELECT waktu,oleh,isi FROM dok_catatan WHERE tenant_id=%s AND dokumen=%s ORDER BY id",
                    (erp.TENANT, erp.text(d.get("dokumen"), 60).upper()))


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"catatan_tambah": ("self", a_catatan_tambah), "catatan_daftar": ("self", a_catatan_daftar)},
                       baca={"catatan_daftar"})

