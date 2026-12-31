"""VEXRA v31: profil cabang dan rekening bank penerima per cabang.

Aturan:
  - Cabang disimpan owner/admin pusat; kode unik per perusahaan.
  - Rekening DIUSULKAN dulu (MENUNGGU) dan baru AKTIF setelah disetujui pengguna LAIN (pemisahan tugas),
    supaya nomor rekening tidak bisa diganti diam-diam oleh satu orang.
  - Satu rekening AKTIF per cabang: yang baru disetujui menggantikan yang lama (lama menjadi DIGANTI).
Pendaftaran lewat erp.daftarkan_aksi. Tes: python test_cabang_mutu.py
"""

import re
import zoneinfo

import vexra_v31_base as v
import vexra_v31_erp as erp
from vexra_v31_rahasia import buka, sandi

v._db.executescript("""
CREATE TABLE IF NOT EXISTS ent_branches(tenant_id TEXT NOT NULL, kode TEXT NOT NULL, nama TEXT NOT NULL, mata_uang TEXT NOT NULL, zona TEXT NOT NULL, alamat TEXT NOT NULL, telepon TEXT NOT NULL, email TEXT NOT NULL, tax_id TEXT NOT NULL, diubah_oleh TEXT NOT NULL, diubah TEXT NOT NULL, PRIMARY KEY(tenant_id, kode));
CREATE TABLE IF NOT EXISTS ent_bank_accounts(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, cabang TEXT NOT NULL, bank TEXT NOT NULL, pemilik TEXT NOT NULL, nomor TEXT NOT NULL, swift TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('MENUNGGU','AKTIF','DITOLAK','DIGANTI')), diusulkan_oleh TEXT NOT NULL, diputus_oleh TEXT, dibuat TEXT NOT NULL);
""")

KODE = re.compile(r"[A-Z]{2}-\d{2,3}")


def _opsi(d, kunci, n=200) -> str:
    return str(d.get(kunci) or "").strip()[:n]


def instruksi(r) -> str:
    """Teks transfer yang disalin staf untuk pelanggan; hanya dari rekening berstatus AKTIF."""
    baris = [f"Bank: {r['bank']}", f"Nama: {r['pemilik']}", f"Rekening: {r['nomor']}"]
    if r["swift"]:
        baris.append(f"SWIFT: {r['swift']}")
    return "\n".join(baris)


def a_daftar(d, u):
    cabang = erp.all_(
        "SELECT kode,nama,mata_uang,zona,alamat,telepon,email,tax_id FROM ent_branches WHERE tenant_id=%s ORDER BY kode",
        (erp.TENANT,),
    )
    rekening = erp.all_(
        "SELECT id,cabang,bank,pemilik,nomor,swift,status,diusulkan_oleh FROM ent_bank_accounts WHERE tenant_id=%s ORDER BY id DESC LIMIT 100",
        (erp.TENANT,),
    )
    for r in rekening:
        r["nomor"] = buka(r["nomor"])
        if r["status"] == "AKTIF":
            r["instruksi"] = instruksi(r)
    return {"cabang": cabang, "rekening": rekening}


def a_simpan(d, u):
    kode = _opsi(d, "kode", 8).upper()
    if not KODE.fullmatch(kode):
        raise erp.Bad("kode cabang berbentuk MY-01")
    ccy = _opsi(d, "mata_uang", 3).upper()
    if not re.fullmatch(r"[A-Z]{3}", ccy):
        raise erp.Bad("mata uang 3 huruf, contoh MYR")
    zona = _opsi(d, "zona", 60)
    if zona not in zoneinfo.available_timezones():
        raise erp.Bad("zona waktu tidak dikenal, contoh Asia/Kuala_Lumpur")
    import vexra_v31_lokal as lk

    k = lk.baca(kode, erp.TENANT)
    if not k:
        raise erp.Bad("kunci negara dan bahasa cabang ini dulu di menu Settings pada /app")
    if (ccy, zona) != (k["mata_uang"], k["zona"]):
        raise erp.Bad(f"cabang terkunci: {k['mata_uang']}, {k['zona']}")
    v.sql(
        "INSERT INTO ent_branches VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(tenant_id,kode) DO UPDATE SET "
        "nama=excluded.nama, mata_uang=excluded.mata_uang, zona=excluded.zona, alamat=excluded.alamat, telepon=excluded.telepon, "
        "email=excluded.email, tax_id=excluded.tax_id, diubah_oleh=excluded.diubah_oleh, diubah=excluded.diubah",
        (erp.TENANT, kode, erp.text(d.get("nama")), ccy, zona, _opsi(d, "alamat"), _opsi(d, "telepon", 30),
         _opsi(d, "email", 120), _opsi(d, "tax_id", 40), u["name"], str(v.now())),
    )
    return f"cabang {kode} disimpan"


def a_usul(d, u):
    kode = _opsi(d, "cabang", 8).upper()
    if not v.sql("SELECT 1 FROM ent_branches WHERE tenant_id=%s AND kode=%s", (erp.TENANT, kode)).fetchone():
        raise erp.Bad("cabang belum terdaftar")
    nomor = re.sub(r"[ -]", "", _opsi(d, "nomor", 50)).upper()
    if not re.fullmatch(r"[A-Z0-9]{5,34}", nomor):
        raise erp.Bad("nomor rekening/IBAN 5-34 huruf atau angka")
    swift = _opsi(d, "swift", 11).upper()
    if swift and not re.fullmatch(r"[A-Z0-9]{8}([A-Z0-9]{3})?|\d{6,9}", swift):
        raise erp.Bad("SWIFT 8 atau 11 karakter, atau routing 6-9 angka")
    rid = v.sql(
        "INSERT INTO ent_bank_accounts(tenant_id,cabang,bank,pemilik,nomor,swift,status,diusulkan_oleh,dibuat) "
        "VALUES(%s,%s,%s,%s,%s,%s,'MENUNGGU',%s,%s) RETURNING id",
        (erp.TENANT, kode, erp.text(d.get("bank"), 60), erp.text(d.get("pemilik")), sandi(nomor), swift, u["name"], str(v.now())),
    ).fetchone()[0]
    return f"rekening #{rid} menunggu persetujuan pengguna lain"


def a_putus(d, u):
    rid = erp.whole(d.get("id"), 1, 2_000_000_000)
    setuju = str(d.get("setuju", "")).lower() in ("1", "ya", "true")
    with v.tx():
        r = v.sql(
            "SELECT cabang,diusulkan_oleh FROM ent_bank_accounts WHERE id=%s AND tenant_id=%s AND status='MENUNGGU' FOR UPDATE",
            (rid, erp.TENANT),
        ).fetchone()
        if not r:
            raise erp.Bad("usulan tidak ditemukan atau sudah diputuskan")
        if setuju and r["diusulkan_oleh"] == u["name"]:
            raise erp.Bad("pengusul tidak boleh menyetujui rekeningnya sendiri")
        if setuju:
            v.sql(
                "UPDATE ent_bank_accounts SET status='DIGANTI' WHERE tenant_id=%s AND cabang=%s AND status='AKTIF'",
                (erp.TENANT, r["cabang"]),
            )
        v.sql(
            "UPDATE ent_bank_accounts SET status=%s, diputus_oleh=%s WHERE id=%s",
            ("AKTIF" if setuju else "DITOLAK", u["name"], rid),
        )
    return "rekening aktif" if setuju else "usulan ditolak"


def pasang() -> None:
    erp.daftarkan_aksi(
        {"cabang_daftar": ("report", a_daftar), "cabang_simpan": ("owner", a_simpan),
         "rekening_usul": ("gl", a_usul), "rekening_putus": ("gl", a_putus)},
        baca={"cabang_daftar"},
    )

