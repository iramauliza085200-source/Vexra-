"""Migrasi skema berversi: SATU pintu untuk mengubah tabel yang sudah ada, dengan riwayat dan rollback.

CREATE TABLE IF NOT EXISTS di tiap modul adalah bentuk awal tabel. Perubahan sesudahnya hanya ditulis di DAFTAR;
periksa.py menolak ALTER kolom di berkas lain. Modul memanggil naik(db, id) tepat setelah tabelnya dibuat.

  python vexra_v31_migrasi.py status
  python vexra_v31_migrasi.py turun ID [--hapus-data]   # batalkan ID dan semua yang diterapkan sesudahnya

Turunkan dengan kode yang MASIH mengenal migrasinya, baru pasang kode lama; kalau kode ini dijalankan lagi,
migrasi diterapkan ulang. Acuan: tabel riwayat ber-checksum dan skrip undo (Flyway); DDL transaksional
dan lock_timeout (PostgreSQL: ALTER TABLE umumnya mengunci ACCESS EXCLUSIVE).
"""

import hashlib
import re
import sys

import db as pg

TUNGGU_KUNCI = "10s"  # lebih baik start gagal jelas daripada mengantre kunci dan menahan semua kueri


def K(tabel: str, kolom: str, ddl: str) -> tuple:
    """Kolom baru. Turun = DROP COLUMN."""
    return ("kolom", tabel, kolom, ddl)


def N(tabel: str, *kolom: str) -> list:
    """Kolom boleh kosong. Turun = SET NOT NULL (ditolak PostgreSQL bila sudah ada baris kosong)."""
    return [("null", tabel, k, "") for k in kolom]


def P(tabel: str, lama: str, baru: str) -> tuple:
    """Kunci utama diperluas dengan kolom `baru`. Turun = buang baris ber-`baru` (butuh --hapus-data), lalu pulihkan."""
    return ("kunci", tabel, baru, lama)


_TEKS_KOSONG = "TEXT NOT NULL DEFAULT ''"

#  Urutan tetap. Migrasi yang sudah dirilis TIDAK boleh diubah (checksum); tambah entri baru.
DAFTAR = {
    "001_ledger_qty_diskon": [K("ledger", "qty", "BIGINT DEFAULT 0"), K("ledger", "discount", "DOUBLE PRECISION DEFAULT 0")],
    "002_bill_dan_audit": [K("bill_checks", "amount", "DOUBLE PRECISION DEFAULT 0"), K("bill_checks", "ref", "TEXT DEFAULT ''"),
                           K("bill_checks", "tpl", "TEXT DEFAULT ''"), K("audit_logs", "prev", "TEXT DEFAULT ''"),
                           K("audit_logs", "hash", "TEXT DEFAULT ''")],
    "003_dokumen_urut_rujukan": [K("docs", "urut", "BIGSERIAL"), K("invoices", "pay_ref", "TEXT")],
    "004_jurnal_dimensi": [K("gl_entries", "lingkup", _TEKS_KOSONG), K("gl_entries", "deal", "TEXT"), K("gl_entries", "rute", "TEXT"),
                           K("gl_entries", "ts", "DOUBLE PRECISION"), K("gl_lines", "akun_ops", "TEXT"),
                           K("gl_entries", "tanda", _TEKS_KOSONG), K("gl_lines", "cost_center", _TEKS_KOSONG),
                           K("gl_lines", "profit_center", _TEKS_KOSONG), K("gl_lines", "segment", _TEKS_KOSONG)],
    "005_antrean_pesan": [K("pesan_tunggu", "id", "BIGSERIAL"), K("pesan_tunggu", "coba", "BIGINT DEFAULT 0")],
    "006_mutasi_catatan": [K("bank_mutations", "note", "TEXT DEFAULT ''")],
    "007_sekali_jawaban": [K("web_sekali", "jawab", "TEXT")],
    "008_tagihan_ppn": [K("tagihan_pemasok", "ppn", "BIGINT NOT NULL DEFAULT 0")],
    "009_piutang_pajak": [K("ar_faktur", "pajak", "BIGINT NOT NULL DEFAULT 0")],
    "010_pendapatan_proyek": [K("rev_kewajiban", "metode", "TEXT NOT NULL DEFAULT 'WAKTU'"),
                              K("rev_kewajiban", "diakui_per", _TEKS_KOSONG),
                              K("rev_kewajiban", "provisi", "BIGINT NOT NULL DEFAULT 0 CHECK(provisi>=0)")],
    "011_aset_metode": [K("fa_assets", "metode", "TEXT NOT NULL DEFAULT 'GL'")],
    "012_klaim_kategori": [K("hr_expense_claims", "kategori", "TEXT NOT NULL DEFAULT 'UMUM'"),
                           K("hr_expense_claims", "disetujui_sen", "BIGINT")],
    "013_statutori_sandi": [K("hr_profil_pajak", "rahasia", "TEXT"), K("hr_statutori", "rahasia", "TEXT"),
                            *N("hr_profil_pajak", "lahir", "warga", "residen", "kategori", "anak", "difabel",
                               "pasangan_difabel", "skbbk", "zakat"),
                            *N("hr_statutori", "upah", "bonus", "epf_pekerja", "epf_majikan", "socso_pekerja",
                               "socso_majikan", "eis_pekerja", "eis_majikan", "skbbk", "pcb", "zakat")],
    "014_erp_cabang_sandi": [K("erp_users", "cabang", _TEKS_KOSONG), K("hr_gaji_tambahan", "rahasia", "TEXT"),
                             *N("hr_gaji_tambahan", "sen", "ket"), K("employees", "rahasia", "TEXT"),
                             K("payslips", "rahasia", "TEXT")],
    "015_wms_gudang": [K("wms_locations", "gudang", _TEKS_KOSONG)],
    "016_rma_seri": [K("seri_unit", "qc", "BIGINT"), K("srv_rma_claims", "serial", _TEKS_KOSONG)],
    "017_jurnal_cabang": [K("gl_entries", "cabang", _TEKS_KOSONG)],
    "018_piutang_cabang": [K("ar_faktur", "cabang", _TEKS_KOSONG), K("ar_serah", "cabang", _TEKS_KOSONG)],
    "019_so_cabang": [K("so_order", "cabang", _TEKS_KOSONG)],
    "020_segel_versi": [K("gl_segel", "versi", "INT NOT NULL DEFAULT 1")],
    "021_po_cabang": [K("pos", "cabang", _TEKS_KOSONG)],
    "022_opname_cabang": [K("opn_sesi", "cabang", _TEKS_KOSONG)],
    "023_mutu_cabang": [K("qm_inspections", "cabang", _TEKS_KOSONG)],
    "024_produksi_rma_cabang": [K(t, "cabang", _TEKS_KOSONG) for t in ("mfg_work_orders", "srv_rma_claims")],
    "025_hpp_cabang": [K("erp_hpp", "cabang", _TEKS_KOSONG), P("erp_hpp", "grade", "cabang")],
    "026_nota_cabang": [K("pos_nota", "cabang", _TEKS_KOSONG)],
    "027_langganan_cabang": [K("sub_pelanggan", "cabang", _TEKS_KOSONG)],
    "028_gaji_cabang": [K("employees", "cabang", _TEKS_KOSONG)],
    "029_peluang_cabang": [K("peluang", "cabang", _TEKS_KOSONG)],
    "030_retur_karantina": [K("retur_beli", c, "BIGINT NOT NULL DEFAULT 0") for c in ("karantina", "nilai_buku")],
    "031_retur_seri": [K("retur_beli", "serial", _TEKS_KOSONG)],
    "032_rma_varian": [K("srv_rma_claims", "sku", _TEKS_KOSONG)],
    "033_invois_sku": [K("invoices", "sku", _TEKS_KOSONG)],
    "034_kurir_gabung_tms": [K("kurir_kiriman", "ekspedisi", _TEKS_KOSONG),
                             K("kurir_kiriman", "ongkir_sen", "BIGINT NOT NULL DEFAULT 0"),
                             K("kurir_kiriman", "ongkir_ref", _TEKS_KOSONG)],
    "035_kas_cabang": [K(t, "cabang", _TEKS_KOSONG) for t in ("kas_gerak", "kas_tutup")],
}


def _naik_sql(op: tuple) -> str:
    jenis, tabel, kolom, ddl = op
    if jenis == "kolom":
        return f"ALTER TABLE {pg.ident(tabel)} ADD COLUMN IF NOT EXISTS {pg.ident(kolom)} {ddl}"
    if jenis == "kunci":
        return (f"ALTER TABLE {pg.ident(tabel)} DROP CONSTRAINT IF EXISTS {pg.ident(tabel + '_pkey')}, "
                f"ADD PRIMARY KEY ({pg.ident(ddl)}, {pg.ident(kolom)})")
    return f"ALTER TABLE {pg.ident(tabel)} ALTER COLUMN {pg.ident(kolom)} DROP NOT NULL"


def _sidik(ident: str) -> str:
    return hashlib.sha256(repr(DAFTAR[ident]).encode()).hexdigest()


def _riwayat(db) -> dict:
    db.execute("CREATE TABLE IF NOT EXISTS skema_migrasi(urut BIGSERIAL, id TEXT PRIMARY KEY, sidik TEXT NOT NULL,"
               " diterapkan TIMESTAMPTZ NOT NULL DEFAULT now())")
    return {r[0]: r[1] for r in db.execute("SELECT id, sidik FROM skema_migrasi ORDER BY urut").fetchall()}


def naik(db, ident: str) -> bool:
    """Terapkan satu migrasi tepat sekali per schema. True bila baru diterapkan."""
    ops = DAFTAR[ident]
    with db.tx():  # kunci advisory per schema: beberapa worker bergantian
        lama = _riwayat(db).get(ident)
        if lama:
            if lama != _sidik(ident):
                raise RuntimeError(f"migrasi {ident} diubah sesudah diterapkan; buat entri baru")
            return False
        db.execute(f"SET LOCAL lock_timeout = '{TUNGGU_KUNCI}'")
        for op in ops:
            db.execute(_naik_sql(op))
        db.execute("INSERT INTO skema_migrasi(id, sidik) VALUES(%s,%s)", (ident, _sidik(ident)))
    return True


def _berisi(db, tabel: str, kolom: str, ddl: str) -> bool:
    """True bila DROP COLUMN akan membuang nilai yang bukan bawaan."""
    if not db.execute("SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() "
                      "AND table_name=%s AND column_name=%s", (tabel, kolom)).fetchone():
        return False
    if db.execute("SELECT row_security_active(%s::regclass)", (tabel,)).fetchone()[0]:
        return True  # RLS menyembunyikan baris: tidak bisa memastikan kosong
    bawaan = re.search(r"DEFAULT ('[^']*'|-?\d+)", ddl)
    syarat = "TRUE" if "SERIAL" in ddl else (
        f"{pg.ident(kolom)} IS DISTINCT FROM {bawaan[1]}" if bawaan else f"{pg.ident(kolom)} IS NOT NULL")
    return bool(db.execute(f"SELECT 1 FROM {pg.ident(tabel)} WHERE {syarat} LIMIT 1").fetchone())  # nosec B608


def turun(db, ident: str, hapus_data: bool = False) -> list:
    """Batalkan ident dan semua yang diterapkan sesudahnya, urutan terbalik, seluruhnya satu transaksi."""
    with db.tx():
        terpasang = list(_riwayat(db))
        if ident not in terpasang:
            raise ValueError(f"{ident} belum diterapkan")
        batal = terpasang[terpasang.index(ident):][::-1]
        asing = [x for x in batal if x not in DAFTAR]
        if asing:
            raise ValueError(f"kode ini tidak mengenal {asing}; turunkan memakai versi yang lebih baru")
        db.execute(f"SET LOCAL lock_timeout = '{TUNGGU_KUNCI}'")
        for x in batal:
            for jenis, tabel, kolom, ddl in reversed(DAFTAR[x]):
                if jenis == "null":
                    db.execute(f"ALTER TABLE {pg.ident(tabel)} ALTER COLUMN {pg.ident(kolom)} SET NOT NULL")
                    continue
                if jenis == "kunci":
                    if db.execute(f"SELECT 1 FROM {pg.ident(tabel)} WHERE {pg.ident(kolom)}<>'' LIMIT 1").fetchone():  # nosec B608
                        if not hapus_data:
                            raise ValueError(f"{x}: {tabel} punya baris per {kolom}; cadangkan dulu, lalu pakai --hapus-data")
                        db.execute(f"DELETE FROM {pg.ident(tabel)} WHERE {pg.ident(kolom)}<>''")  # nosec B608
                    db.execute(f"ALTER TABLE {pg.ident(tabel)} DROP CONSTRAINT {pg.ident(tabel + '_pkey')}, "
                               f"ADD PRIMARY KEY ({pg.ident(ddl)})")
                    continue
                if not hapus_data and _berisi(db, tabel, kolom, ddl):
                    raise ValueError(f"{x}: {tabel}.{kolom} berisi data; cadangkan dulu, lalu pakai --hapus-data")
                if kolom == "cabang":  # saringan per cabang bergantung pada kolomnya; dipasang lagi saat aplikasi mulai
                    db.execute(f"DROP POLICY IF EXISTS per_cabang ON {pg.ident(tabel)}")
                db.execute(f"ALTER TABLE IF EXISTS {pg.ident(tabel)} DROP COLUMN IF EXISTS {pg.ident(kolom)}")
            db.execute("DELETE FROM skema_migrasi WHERE id=%s", (x,))
    return batal


def main(argv: list) -> int:
    import os

    db = pg.connect(os.getenv("VEXRA_DB") or "vexra_v31_base.db", check_same_thread=False, isolation_level=None)
    try:
        if argv == ["status"]:
            with db.tx():
                ada = _riwayat(db)
            for x in DAFTAR:
                print("diterapkan" if x in ada else "belum     ", x)
            return 0
        if len(argv) >= 2 and argv[0] == "turun" and argv[2:] in ([], ["--hapus-data"]):
            print("dibatalkan:", ", ".join(turun(db, argv[1], bool(argv[2:]))))
            return 0
        print(__doc__)
        return 2
    except (ValueError, pg.Error) as e:
        print("GAGAL:", e)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

