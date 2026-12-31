"""Kalender fiskal dan quotation per cabang, berkas (foto bukti/galeri), DLQ terpadu,
pengiriman e-invois, dan RLS seluruh tabel ber-tenant_id. Tes: python test_lanjutan.py"""

import base64
import datetime as dt
import json
import os
import secrets
from zoneinfo import ZoneInfo

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_fondasi as f
import vexra_v31_outbox as outbox
import vexra_v31_simpan as simpan
import vexra_v31_ttd as ttd

TABEL = """
CREATE TABLE IF NOT EXISTS ent_fiskal(tenant_id TEXT NOT NULL, cabang TEXT NOT NULL, bulan_mulai INT NOT NULL CHECK(bulan_mulai BETWEEN 1 AND 12), PRIMARY KEY(tenant_id, cabang));
CREATE TABLE IF NOT EXISTS ent_quotes(tenant_id TEXT NOT NULL, nomor TEXT NOT NULL, cabang TEXT NOT NULL, pelanggan TEXT NOT NULL, mata_uang TEXT NOT NULL, total BIGINT NOT NULL, baris TEXT NOT NULL, oleh TEXT NOT NULL, dibuat TEXT NOT NULL, PRIMARY KEY(tenant_id, nomor));
CREATE TABLE IF NOT EXISTS ent_berkas(tenant_id TEXT NOT NULL, kunci TEXT NOT NULL, jenis TEXT NOT NULL, rujukan TEXT NOT NULL, ukuran INT NOT NULL, oleh TEXT NOT NULL, dibuat TEXT NOT NULL, PRIMARY KEY(tenant_id, kunci));
"""


def rls_penuh() -> None:
    """Aktifkan RLS pada setiap tabel ber-kolom tenant_id di schema aplikasi yang belum memilikinya."""
    for r in v.sql(
        "SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='tenant_id' "
        "WHERE c.relkind='r' AND c.relnamespace=current_schema()::regnamespace AND NOT c.relrowsecurity"
    ).fetchall():
        _per_perusahaan('"' + r[0].replace('"', '""') + '"')


def _per_perusahaan(t: str) -> None:
    v._db.executescript(
        f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; ALTER TABLE {t} FORCE ROW LEVEL SECURITY; "
        f"DROP POLICY IF EXISTS per_company ON {t}; "
        f"CREATE POLICY per_company ON {t} USING (tenant_id = current_setting('vexra.company', true)) "
        "WITH CHECK (tenant_id = current_setting('vexra.company', true));"
    )


#  tabel anak tidak punya kolom cabang: mengikuti induknya (induk sendiri sudah disaring)
INDUK_CABANG = {
    "so_baris": ("so_order", "i.id = so_baris.so_id"),
    "ar_bayar": ("ar_faktur", "i.id = ar_bayar.faktur"),
    "opn_baris": ("opn_sesi", "i.id = opn_baris.sesi"),
    "gl_lines": ("gl_entries", "i.id = gl_lines.entry_id"),
    "wms_bins": ("wms_locations", "i.tenant_id = wms_bins.tenant_id AND i.lokasi = wms_bins.lokasi"),
}


def rls_cabang() -> None:
    """Saringan cabang di basis data (kebijakan RESTRICTIVE: selalu di-AND-kan dengan isolasi perusahaan).
    Dipanggil pasang() setelah semua tabel dan migrasi ada. Idempoten."""
    ikat = "NULLIF(current_setting('vexra.cabang', true), '')"
    for t in erp.TABEL_CABANG:
        berpenyewa = v.sql("SELECT 1 FROM pg_attribute WHERE attrelid=%s::regclass AND attname='tenant_id'", (t,)).fetchone()
        if berpenyewa:
            _per_perusahaan(t)
        else:  # buku besar satu per schema: perlu satu kebijakan permisif agar baris tetap terlihat
            v._db.executescript(
                f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; ALTER TABLE {t} FORCE ROW LEVEL SECURITY; "
                f"DROP POLICY IF EXISTS semua ON {t}; CREATE POLICY semua ON {t} USING (true) WITH CHECK (true);"
            )
        if t in INDUK_CABANG:
            induk, sambung = INDUK_CABANG[t]
            syarat = f"{ikat} IS NULL OR EXISTS (SELECT 1 FROM {induk} i WHERE {sambung})"
        else:
            syarat = f"{ikat} IS NULL OR cabang = {ikat}"
        v._db.executescript(
            f"DROP POLICY IF EXISTS per_cabang ON {t}; "
            f"CREATE POLICY per_cabang ON {t} AS RESTRICTIVE USING ({syarat}) WITH CHECK ({syarat});"
        )


def rls_inti() -> None:
    """RLS tabel inti (kolom company): hanya perusahaan proses ini, cabangnya ("HQ/KL"), dan _API.
    Aktif bila RLS_INTI=1; RLS_INTI=0 mematikannya kembali."""
    mode = os.getenv("RLS_INTI", "")
    if mode not in ("0", "1"):
        return
    import vexra_v31_core as core

    for t in ("ent", "led", "q", "audit"):
        if mode == "0":
            core.DB.executescript(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY; ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY;")
            continue
        core.DB.executescript(
            f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; ALTER TABLE {t} FORCE ROW LEVEL SECURITY; "
            f"DROP POLICY IF EXISTS per_induk ON {t}; "
            f"CREATE POLICY per_induk ON {t} USING (split_part(company,'/',1) IN (current_setting('vexra.inti', true), '_API')) "
            "WITH CHECK (split_part(company,'/',1) IN (current_setting('vexra.inti', true), '_API'));"
        )


def periode_fiskal(tanggal: dt.date, bulan_mulai: int) -> tuple:
    """(tahun fiskal, periode 1-12). Tahun fiskal dinamai menurut tahun kalender saat ia BERAKHIR."""
    periode = (tanggal.month - bulan_mulai) % 12 + 1
    tahun = tanggal.year + (1 if bulan_mulai > 1 and tanggal.month >= bulan_mulai else 0)
    return tahun, periode


def _mulai(kode) -> int:
    r = v.sql("SELECT bulan_mulai FROM ent_fiskal WHERE tenant_id=%s AND cabang=%s", (erp.TENANT, kode)).fetchone()
    return r[0] if r else 1


def a_fiskal_set(d, u):
    kode = str(d.get("cabang") or "").strip().upper()[:8]
    if not f._cabang(kode):
        raise erp.Bad("cabang belum terdaftar")
    v.sql(
        "INSERT INTO ent_fiskal VALUES(%s,%s,%s) ON CONFLICT(tenant_id,cabang) DO UPDATE SET bulan_mulai=excluded.bulan_mulai",
        (erp.TENANT, kode, erp.whole(d.get("bulan_mulai"), 1, 12)),
    )
    return "disimpan"


def a_quotation(d, u):
    """baris: "KODE:qty:harga;KODE:qty:harga" (harga dalam mata uang cabang)."""
    c = f.cabang_pengguna(u["name"])
    if not c:
        raise erp.Bad("pilih cabang aktif dulu")
    baris, total = [], 0
    for x in str(d.get("baris") or "").split(";")[:50]:
        if not x.strip():
            continue
        bagian = x.split(":")
        if len(bagian) != 3:
            raise erp.Bad("baris berbentuk KODE:qty:harga")
        kode, qty, harga = erp.grade_of(bagian[0].strip()), erp.whole(bagian[1]), erp.sen(bagian[2])
        if harga <= 0:
            raise erp.Bad("harga harus lebih dari nol")
        baris.append([kode, qty, harga])
        total += qty * harga
    if not baris:
        raise erp.Bad("baris kosong")
    pelanggan = erp.text(d.get("pelanggan"))
    tahun, _ = periode_fiskal(dt.datetime.now(ZoneInfo(c["zona"])).date(), _mulai(c["kode"]))
    awalan = f"{c['kode']}/Q/{tahun}/"
    with v.tx():
        n = v.sql("SELECT COUNT(*) FROM ent_quotes WHERE tenant_id=%s AND nomor LIKE %s", (erp.TENANT, awalan + "%")).fetchone()[0]
        nomor = f"{awalan}{n + 1:05d}"
        v.sql(
            "INSERT INTO ent_quotes VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (erp.TENANT, nomor, c["kode"], pelanggan, c["mata_uang"], total, json.dumps(baris), u["name"], str(v.now())),
        )
    teks = [c["nama"], c["alamat"], f"QUOTATION {nomor}", f"Kepada: {pelanggan}"]
    teks += [f"{k} x {q} @ {c['mata_uang']} {h / 100:.2f} = {q * h / 100:.2f}" for k, q, h in baris]
    teks.append(f"Total {c['mata_uang']} {total / 100:.2f}")
    return {"nomor": nomor, "teks": "\n".join(x for x in teks if x)}


MAKS_BERKAS = 1_000_000
AJAIB = {b"\xff\xd8\xff": ("jpg", "image/jpeg"), b"\x89PNG\r\n\x1a\n": ("png", "image/png"), b"%PDF-": ("pdf", "application/pdf")}


def a_unggah(d, u):
    """Foto bukti QC, galeri produk, dll. Jenis ditentukan dari isi berkas, bukan dari nama."""
    try:
        isi = base64.b64decode(str(d.get("data") or ""), validate=True)
    except ValueError as e:
        raise erp.Bad("data harus base64") from e
    if not 0 < len(isi) <= MAKS_BERKAS:
        raise erp.Bad("ukuran berkas maksimal 1 MB")
    jenis = next((x for m, x in AJAIB.items() if isi.startswith(m)), None)
    if not jenis:
        raise erp.Bad("hanya JPG, PNG, atau PDF")
    rujukan = erp.text(d.get("rujukan"), 60)
    kunci = f"{secrets.token_hex(16)}.{jenis[0]}"
    try:
        simpan.taruh(f"{erp.TENANT}/{kunci}", isi, jenis[1])
    except Exception as e:  # konfigurasi atau jaringan
        raise erp.Bad("penyimpanan gagal: " + type(e).__name__) from e
    v.sql("INSERT INTO ent_berkas VALUES(%s,%s,%s,%s,%s,%s,%s)",
          (erp.TENANT, kunci, jenis[1], rujukan, len(isi), u["name"], str(v.now())))
    return {"kunci": kunci}


def a_berkas(d, u):
    return erp.all_("SELECT kunci,jenis,rujukan,ukuran,oleh FROM ent_berkas WHERE tenant_id=%s ORDER BY dibuat DESC LIMIT 100", (erp.TENANT,))


def _toko():
    import vexra_v31_core as core

    return [(co, core.Toko(co)) for co in core.lingkup("HQ")]


def a_dlq(d, u):
    """SATU daftar pesan gagal dari tiga antrean keluar, tanpa isi pesan."""
    import vexra_v31_eksekutor as ek

    hasil = [{"antrean": "bot", "id": r["k"], "status": "DEAD"} for r in erp.all_(
        "SELECT k FROM outbox WHERE status='DEAD' ORDER BY created_at DESC LIMIT 100")]
    for co, toko in _toko():
        hasil += [{"antrean": "modul40:" + co, "id": str(k), "status": outbox.status(x)}
                  for k, x in toko.items("outbox") if outbox.status(x) in ("MATI", "TAK_PASTI")]
    hasil += [{"antrean": "draf", "id": str(r[0]), "status": "GAGAL"} for r in ek.q(
        "SELECT id FROM outbox_v30 WHERE status='disetujui' AND terkirim=0 ORDER BY id DESC LIMIT 100").fetchall()]
    import vexra_v31_omni as omni

    return hasil + omni.mati()


def a_dlq_ulang(d, u):
    """Hanya gagal pasti (DEAD/MATI). TAK_PASTI dan draf diputuskan manusia: bisa jadi sudah sampai."""
    import vexra_v31_core as core

    antrean, idx = str(d.get("antrean") or ""), str(d.get("id") or "")
    if antrean == "bot" and v.sql(
            "UPDATE outbox SET status='Q', tries=0, due=0 WHERE k=%s AND status='DEAD'", (idx,)).rowcount:
        return "diantrekan ulang"
    for co, toko in _toko():
        if antrean != "modul40:" + co:
            continue
        x = dict(toko.items("outbox")).get(idx)
        if x and outbox.status(x) == "MATI" and "OPT_OUT" not in (x.get("galat"), x.get("hasil")):
            core.call(40, {"aksi": "ulang", "id": idx, "tujuan": x["tujuan"]}, "OWNER", u["name"], co)
            return "diantrekan ulang"
    import vexra_v31_omni as omni

    if antrean == "kanal" and omni.ulang(idx):
        return "diantrekan ulang"
    raise erp.Bad("pesan ini tidak boleh diulang otomatis")


def a_myinvois(d, u):
    """Buat, tanda tangani, dan kirim e-invois cabang aktif. kirim=1 untuk benar-benar mengirim."""
    xml = f.a_einvois(d, u)["xml"]
    try:
        xml = ttd.dari_env(xml)
        if str(d.get("kirim")) == "1":
            return {"jawaban": ttd.kirim(xml, erp.text((d.get("dok") or {}).get("no"), 50))}
    except KeyError as e:
        raise erp.Bad(f"belum dikonfigurasi: {e.args[0]}") from e
    except Exception as e:
        raise erp.Bad("MyInvois gagal: " + type(e).__name__) from e
    return {"xml": xml}


def pasang() -> None:
    v._db.executescript(TABEL)
    erp.daftarkan_aksi(
        {
            "fiskal_set": ("owner", a_fiskal_set),
            "quotation_buat": ("mkt", a_quotation),
            "berkas_unggah": ("self", a_unggah),
            "berkas_daftar": ("report", a_berkas),
            "dlq_daftar": ("owner", a_dlq),
            "dlq_ulang": ("owner", a_dlq_ulang),
            "einvois_myinvois": ("owner", a_myinvois),
        },
        baca={"berkas_daftar", "dlq_daftar"},
    )
    rls_penuh()
    rls_cabang()
    rls_inti()

