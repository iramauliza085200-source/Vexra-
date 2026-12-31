"""Field service: kunjungan teknisi untuk tiket servis, tanpa jadwal bertabrakan.

Teknisi hanya bisa check-in/out kunjungannya sendiri. Suku cadang keluar dari stok dan dibebankan pada HPP.
Batas: belum ada rute perjalanan, GPS, atau mode offline.
"""

from datetime import datetime

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_fondasi as fondasi

SKEMA = """
CREATE TABLE IF NOT EXISTS lap_kunjungan(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, tiket BIGINT NOT NULL, teknisi TEXT NOT NULL,
 mulai TEXT NOT NULL, selesai TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('DIJADWALKAN','BERJALAN','SELESAI','BATAL')),
 masuk TEXT, keluar TEXT, catatan TEXT, penerima TEXT);
"""


def _waktu(x) -> str:
    try:
        return datetime.fromisoformat(str(x)).replace(tzinfo=None).isoformat(timespec="minutes")
    except ValueError as e:
        raise erp.Bad("waktu: YYYY-MM-DDTHH:MM") from e


def a_jadwal(d, u):
    tiket, tek = erp.whole(d.get("tiket"), 1, 2_000_000_000), erp.text(d.get("teknisi"), 60)
    mulai, selesai = _waktu(d.get("mulai")), _waktu(d.get("selesai"))
    if selesai <= mulai:
        raise erp.Bad("selesai harus sesudah mulai")
    with v.tx():
        if not v.sql("SELECT 1 FROM srv_tickets WHERE id=%s AND tenant_id=%s AND status='TERBUKA' FOR UPDATE", (tiket, erp.TENANT)).fetchone():
            raise erp.Bad("tiket terbuka tidak ditemukan")
        if not v.sql("SELECT 1 FROM erp_users WHERE name=%s", (tek,)).fetchone():
            raise erp.Bad("teknisi harus pengguna terdaftar")
        if v.sql("SELECT 1 FROM lap_kunjungan WHERE tenant_id=%s AND teknisi=%s AND status IN ('DIJADWALKAN','BERJALAN') "
                 "AND mulai<%s AND selesai>%s", (erp.TENANT, tek, selesai, mulai)).fetchone():
            raise erp.Bad("jadwal teknisi bertabrakan")
        kid = v.sql("INSERT INTO lap_kunjungan(tenant_id,tiket,teknisi,mulai,selesai,status) VALUES(%s,%s,%s,%s,%s,'DIJADWALKAN') "
                    "RETURNING id", (erp.TENANT, tiket, tek, mulai, selesai)).fetchone()[0]
    return {"id": kid}


def _milik(d, u, status):
    r = v.sql("SELECT * FROM lap_kunjungan WHERE id=%s AND tenant_id=%s AND teknisi=%s AND status=%s FOR UPDATE",
              (erp.whole(d.get("id"), 1, 2_000_000_000), erp.TENANT, u["name"], status)).fetchone()
    if not r:
        raise erp.Bad(f"kunjungan anda berstatus {status} tidak ditemukan")
    return r


def a_masuk(d, u):
    with v.tx():
        r = _milik(d, u, "DIJADWALKAN")
        v.sql("UPDATE lap_kunjungan SET status='BERJALAN', masuk=%s WHERE id=%s", (str(v.now()), r["id"]))
    return "check-in"


def a_keluar(d, u):
    """suku: "KODE:qty,KODE:qty" (boleh kosong)."""
    catatan, penerima = erp.text(d.get("catatan"), 1000), erp.text(d.get("penerima"), 80)
    suku = {}
    for bagian in str(d.get("suku") or "").split(","):
        if bagian.strip():
            k, _, q = bagian.partition(":")
            g = erp.grade_of(k.strip())
            suku[g] = suku.get(g, 0) + erp.whole(q.strip())
    with v.tx():
        r = _milik(d, u, "BERJALAN")
        cabang = fondasi.cabang_dokumen(d.get("cabang"), u["name"])  # suku cadang keluar dari stok teknisi
        for g, q in sorted(suku.items()):
            nilai = round(q * erp.hpp(g, cabang))
            erp.move(g, -q, f"Servis lapangan #{r['id']}", u["name"], cabang)
            erp.post(erp.today(), f"Suku cadang servis #{r['id']} {g}", [("5900", nilai, 0), ("1200", 0, nilai)],
                     f"lapangan:{erp.TENANT}:{r['id']}:{g}", u["name"], cabang=cabang)
        v.sql("UPDATE lap_kunjungan SET status='SELESAI', keluar=%s, catatan=%s, penerima=%s WHERE id=%s",
              (str(v.now()), catatan, penerima, r["id"]))
    return "kunjungan selesai"


def a_batal(d, u):
    if not v.sql("UPDATE lap_kunjungan SET status='BATAL' WHERE id=%s AND tenant_id=%s AND status='DIJADWALKAN' RETURNING id",
                 (erp.whole(d.get("id"), 1, 2_000_000_000), erp.TENANT)).fetchone():
        raise erp.Bad("hanya kunjungan yang belum dimulai bisa dibatalkan")
    return "dibatalkan"


def tiket_bebas(tiket: int) -> None:
    if v.sql("SELECT 1 FROM lap_kunjungan WHERE tenant_id=%s AND tiket=%s AND status IN ('DIJADWALKAN','BERJALAN') LIMIT 1",
             (erp.TENANT, tiket)).fetchone():
        raise erp.Bad("tiket masih punya kunjungan yang belum selesai")


def a_daftar(d, u):
    semua = u["role"] == "owner" or "mkt" in (erp.ROLES.get(u["role"]) or set())
    sql = "SELECT id,tiket,teknisi,mulai,selesai,status,penerima FROM lap_kunjungan WHERE tenant_id=%s"
    args = (erp.TENANT,)
    if not semua:
        sql, args = sql + " AND teknisi=%s", (erp.TENANT, u["name"])
    return erp.all_(sql + " ORDER BY mulai DESC LIMIT 200", args)


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"kunjungan_jadwal": ("mkt", a_jadwal), "kunjungan_masuk": ("self", a_masuk), "kunjungan_keluar": ("self", a_keluar),
                        "kunjungan_batal": ("mkt", a_batal), "kunjungan_daftar": ("self", a_daftar)}, baca={"kunjungan_daftar"})

