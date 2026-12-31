"""Cabang aktif, enkripsi rekening, e-invois cabang, pencarian, DLQ, /metrics, RLS. Butuh DATABASE_URL."""

import base64
import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  FIELD_KEY=base64.b64encode(os.urandom(32)).decode(), METRICS_TOKEN="rahasia-uji",
                  VEXRA_CABANG_UTAMA="MY-01")

import vexra_app
import vexra_v31_base as v
import vexra_v31_erp as erp
from fastapi.testclient import TestClient


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
erp.user_set("uang", "sandi-uji-panjang-123", "finance")
erp.user_set("gudang", "sandi-uji-panjang-123", "gudang")
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang", "gudang")}


def api(siapa, aksi, **data):
    return erp.dispatch(aksi, data, tok[siapa])


api("bos", "lokal_kunci", cabang="MY-01", negara="MY", bahasa="ms", konfirmasi="MYR")
api("bos", "cabang_simpan", kode="MY-01", nama="Cabang KL", mata_uang="MYR", zona="Asia/Kuala_Lumpur",
    alamat="Jalan Uji 1", tax_id="C123")
cek(api("gudang", "cabang_pilih", kode="MY-01")[0] == 200, "cabang dipilih")
cek(api("gudang", "cabang_aktif")[1]["result"]["aktif"]["nama"] == "Cabang KL", "cabang aktif tersimpan")
cek(api("gudang", "cabang_pilih", kode="XX-99")[0] == 400, "cabang asing ditolak")

api("uang", "rekening_usul", cabang="MY-01", bank="Bank Uji", pemilik="Toko", nomor="1234567890")
mentah = v.sql("SELECT nomor FROM ent_bank_accounts").fetchone()[0]
cek(mentah.startswith("enc1:") and "1234567890" not in mentah, "nomor rekening terenkripsi di database")
cek(api("uang", "cabang_daftar")[1]["result"]["rekening"][0]["nomor"] == "1234567890", "nomor terbaca kembali")

cek(("Branch", "Cabang KL") in v.baris_cabang(erp.TENANT), "identitas cabang untuk proforma")
cek(api("bos", "cari", q="kl")[1]["result"][0]["jenis"] == "cabang", "pencarian menemukan cabang")
cek(api("gudang", "cari", q="kl")[1]["result"] == [], "pencarian mengikuti peran")
cek(api("bos", "cari", q="%%")[1]["result"] == [], "wildcard diperlakukan sebagai huruf")

v.sql("INSERT INTO outbox VALUES('uji-1','{}',5,0,'DEAD','2026-12-23')")
cek(api("uang", "dlq_daftar")[0] == 403, "hanya owner melihat pesan gagal")
cek({"antrean": "bot", "id": "uji-1", "status": "DEAD"} in api("bos", "dlq_daftar")[1]["result"], "pesan gagal terdaftar")
c = TestClient(vexra_app.app, base_url="http://127.0.0.1")
cek(c.get("/metrics").status_code == 401, "metrics tanpa token ditolak")
r = c.get("/metrics", headers={"Authorization": "Bearer rahasia-uji"})
cek(r.status_code == 200 and 'status="DEAD"' in r.text, "metrics memuat antrean")
cek(api("bos", "dlq_ulang", antrean="bot", id="uji-1")[0] == 200, "diantrekan ulang")
cek(v.sql("SELECT status FROM outbox WHERE k='uji-1'").fetchone()[0] == "Q", "status kembali antre")
v.sql("DELETE FROM outbox WHERE k='uji-1'")
cek(c.get("/app").status_code == 200, "layar modul terbuka")

v.sql("SELECT set_config('vexra.company', 'perusahaan-lain', false)")
peran = v.sql("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone()[0]
if not peran:
    cek(not v.sql("SELECT 1 FROM ent_branches").fetchone(), "RLS menyembunyikan baris perusahaan lain")
else:
    print("LEWAT RLS: peran superuser/bypass")
v.sql("SELECT set_config('vexra.company', %s, false)", (erp.TENANT,))

