"""Brankas data pribadi (crypto-shredding) dan arsip dokumen ber-retensi (WORM di database).

Data pribadi tiap subjek dienkripsi dengan kunci acak milik subjek; kunci itu sendiri dibungkus FIELD_KEY.
Menghapus kunci membuat data tidak terbaca tanpa menyentuh jurnal keuangan. Wajib FIELD_KEY.
Catatan arsip tidak bisa diubah, dan tidak bisa dihapus sebelum retensi habis: ditegakkan trigger.
Batas: kunci yang sudah dihapus masih ada di cadangan lama sampai cadangan itu kedaluwarsa.
"""

import base64
import hashlib
import json
import os
from datetime import date

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_rahasia as rahasia
import vexra_v31_simpan as simpan_objek

SKEMA = """
CREATE TABLE IF NOT EXISTS pii_kunci(tenant_id TEXT NOT NULL, subjek TEXT NOT NULL, kunci TEXT NOT NULL, PRIMARY KEY(tenant_id, subjek));
CREATE TABLE IF NOT EXISTS pii_data(tenant_id TEXT NOT NULL, subjek TEXT NOT NULL, isi TEXT NOT NULL, diubah TEXT NOT NULL, PRIMARY KEY(tenant_id, subjek));
CREATE TABLE IF NOT EXISTS arsip_dokumen(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, kunci_objek TEXT NOT NULL, versi BIGINT NOT NULL,
 sha256 TEXT NOT NULL, retensi_sampai TEXT NOT NULL, oleh TEXT NOT NULL, UNIQUE(tenant_id, kunci_objek, versi));
CREATE TABLE IF NOT EXISTS tahan_hukum(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, subjek TEXT NOT NULL, alasan TEXT NOT NULL,
 oleh TEXT NOT NULL, dibuat TEXT NOT NULL, dilepas_oleh TEXT);
CREATE OR REPLACE FUNCTION arsip_worm() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN RAISE EXCEPTION 'arsip tidak bisa diubah'; END IF;
  IF OLD.retensi_sampai >= to_char(now(), 'YYYY-MM-DD') THEN RAISE EXCEPTION 'arsip masih dalam masa retensi'; END IF;
  IF EXISTS (SELECT 1 FROM tahan_hukum t WHERE t.tenant_id = OLD.tenant_id AND t.dilepas_oleh IS NULL
             AND (OLD.kunci_objek = t.subjek OR starts_with(OLD.kunci_objek, t.subjek || '/'))) THEN
    RAISE EXCEPTION 'arsip terkena legal hold'; END IF;
  RETURN OLD;
END $$;
DROP TRIGGER IF EXISTS arsip_worm ON arsip_dokumen;
CREATE TRIGGER arsip_worm BEFORE UPDATE OR DELETE ON arsip_dokumen FOR EACH ROW EXECUTE FUNCTION arsip_worm();
"""


def _wajib_kunci() -> None:
    if not os.getenv("FIELD_KEY"):
        raise erp.Bad("FIELD_KEY belum diisi; brankas data pribadi tidak menyimpan teks polos")


def simpan(subjek: str, data: dict) -> None:
    _wajib_kunci()
    with v.tx():
        v.sql("INSERT INTO pii_kunci VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
              (erp.TENANT, subjek, rahasia.sandi(base64.b64encode(os.urandom(32)).decode())))
        k = base64.b64decode(rahasia.buka(v.sql("SELECT kunci FROM pii_kunci WHERE tenant_id=%s AND subjek=%s FOR UPDATE", (erp.TENANT, subjek)).fetchone()[0]))
        n = os.urandom(12)
        isi = base64.b64encode(n + AESGCM(k).encrypt(n, json.dumps(data).encode(), subjek.encode())).decode()
        v.sql("INSERT INTO pii_data VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id,subjek) DO UPDATE SET isi=excluded.isi, diubah=excluded.diubah",
              (erp.TENANT, subjek, isi, v.now()))


def baca(subjek: str) -> dict:
    _wajib_kunci()
    r = v.sql("SELECT d.isi,k.kunci FROM pii_data d JOIN pii_kunci k USING(tenant_id,subjek) WHERE d.tenant_id=%s AND d.subjek=%s",
              (erp.TENANT, subjek)).fetchone()
    if not r:
        raise erp.Bad("data tidak ada atau sudah dimusnahkan")
    b = base64.b64decode(r[0])
    return json.loads(AESGCM(base64.b64decode(rahasia.buka(r[1]))).decrypt(b[:12], b[12:], subjek.encode()))


def a_simpan(d, u):
    isi = {k: erp.text(d[k], 300) for k in ("nama", "identitas", "alamat", "telepon", "email", "rekening") if d.get(k)}
    if not isi:
        raise erp.Bad("isi minimal satu data")
    simpan(erp.text(d.get("subjek"), 80), isi)
    return "tersimpan terenkripsi"


def a_baca(d, u):
    return baca(erp.text(d.get("subjek"), 80))


def tahan(subjek: str, alasan: str, oleh: str) -> int:
    """Legal hold: selama aktif, data pribadi dan arsip subjek tidak bisa dimusnahkan."""
    return v.sql("INSERT INTO tahan_hukum(tenant_id,subjek,alasan,oleh,dibuat) VALUES(%s,%s,%s,%s,%s) RETURNING id",
                 (erp.TENANT, subjek, alasan[:500], oleh, v.now())).fetchone()[0]


def a_tahan(d, u):
    return {"id": tahan(erp.text(d.get("subjek"), 80), erp.text(d.get("alasan"), 500), u["name"])}


def a_lepas(d, u):
    r = v.sql("UPDATE tahan_hukum SET dilepas_oleh=%s WHERE id=%s AND tenant_id=%s AND dilepas_oleh IS NULL AND oleh<>%s RETURNING id",
              (u["name"], erp.whole(d.get("id"), 1, 2_000_000_000), erp.TENANT, u["name"])).fetchone()
    if not r:
        raise erp.Bad("hold aktif tidak ditemukan, atau pemasang mencoba melepas sendiri")
    return "hold dilepas"


def a_musnahkan(d, u):
    s = erp.text(d.get("subjek"), 80)
    if str(d.get("konfirmasi", "")) != s:
        raise erp.Bad("ketik ulang subjek pada 'konfirmasi'; tindakan ini tidak bisa dibatalkan")
    if v.sql("SELECT 1 FROM tahan_hukum WHERE tenant_id=%s AND subjek=%s AND dilepas_oleh IS NULL LIMIT 1", (erp.TENANT, s)).fetchone():
        raise erp.Bad("subjek terkena legal hold")
    if not v.sql("DELETE FROM pii_kunci WHERE tenant_id=%s AND subjek=%s RETURNING subjek", (erp.TENANT, s)).fetchone():
        raise erp.Bad("subjek tidak ditemukan")
    v.sql("DELETE FROM pii_data WHERE tenant_id=%s AND subjek=%s", (erp.TENANT, s))
    return "kunci dimusnahkan"


def a_arsip(d, u):
    kunci = erp.text(d.get("kunci_objek"), 300)
    sidik = str(d.get("sha256", "")).lower()
    berkas = None
    if d.get("data"):
        try:
            berkas = base64.b64decode(str(d["data"]), validate=True)
        except ValueError as e:
            raise erp.Bad("data harus base64") from e
        if not 0 < len(berkas) <= 1_000_000 or not os.getenv("S3_ENDPOINT"):
            raise erp.Bad("berkas maksimal 1 MB dan S3 harus dikonfigurasi")
        sidik = hashlib.sha256(berkas).hexdigest()
    elif not sidik and d.get("isi"):
        sidik = hashlib.sha256(str(d["isi"]).encode()).hexdigest()
    if len(sidik) != 64 or set(sidik) - set("0123456789abcdef"):
        raise erp.Bad("sha256 64 digit heksa wajib (atau kirim 'isi')")
    tahun = erp.whole(d.get("tahun", 7), 1, 30)
    kini = date.fromisoformat(erp.today())
    sampai = date(kini.year + tahun, kini.month, min(kini.day, 28) if kini.month == 2 else kini.day).isoformat()
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"arsip:{erp.TENANT}:{kunci}",))
        versi = v.sql("SELECT COALESCE(MAX(versi),0)+1 FROM arsip_dokumen WHERE tenant_id=%s AND kunci_objek=%s", (erp.TENANT, kunci)).fetchone()[0]
        if berkas is not None:
            try:  # unggah terkunci lebih dulu; bila gagal, catatan tidak dibuat
                simpan_objek.taruh(f"{erp.TENANT}/arsip/{kunci}/{versi}", berkas, "application/octet-stream", kunci_sampai=sampai)
            except Exception as e:
                raise erp.Bad("penyimpanan terkunci gagal: " + type(e).__name__) from e
        v.sql("INSERT INTO arsip_dokumen(tenant_id,kunci_objek,versi,sha256,retensi_sampai,oleh) VALUES(%s,%s,%s,%s,%s,%s)",
              (erp.TENANT, kunci, versi, sidik, sampai, u["name"]))
    return {"versi": int(versi), "retensi_sampai": sampai}


def a_arsip_daftar(d, u):
    return erp.all_("SELECT id,kunci_objek,versi,sha256,retensi_sampai,oleh FROM arsip_dokumen WHERE tenant_id=%s ORDER BY id DESC LIMIT 200", (erp.TENANT,))


def a_hukum_daftar(d, u):
    return erp.all_("SELECT id,subjek,alasan,oleh,dibuat,dilepas_oleh FROM tahan_hukum WHERE tenant_id=%s ORDER BY id DESC LIMIT 200", (erp.TENANT,))


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {"pii_simpan": ("hr", a_simpan), "pii_baca": ("hr", a_baca), "pii_musnahkan": ("owner", a_musnahkan),
         "arsip_catat": ("gl", a_arsip), "arsip_daftar": ("report", a_arsip_daftar),
         "hukum_tahan": ("owner", a_tahan), "hukum_lepas": ("owner", a_lepas),
         "hukum_daftar": ("owner", a_hukum_daftar)},
        baca={"arsip_daftar", "hukum_daftar"},
    )

