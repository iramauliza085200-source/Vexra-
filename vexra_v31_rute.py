"""Routing pabrik: pusat kerja, urutan operasi per BOM, pelaporan operasi, dan beban kapasitas.

Menit standar = setup + jalan per unit x jumlah. Biaya = menit nyata x tarif per jam, dalam sen.
Batas: beban adalah total menit WO terbuka dibagi kapasitas harian, bukan penjadwalan per jam.
"""

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS rute_pusat(tenant_id TEXT NOT NULL, kode TEXT NOT NULL, menit_hari BIGINT NOT NULL CHECK(menit_hari>0),
 tarif_jam BIGINT NOT NULL CHECK(tarif_jam>=0), PRIMARY KEY(tenant_id, kode));
CREATE TABLE IF NOT EXISTS rute_operasi(tenant_id TEXT NOT NULL, bom BIGINT NOT NULL, urut BIGINT NOT NULL, pusat TEXT NOT NULL,
 setup BIGINT NOT NULL CHECK(setup>=0), per_unit BIGINT NOT NULL CHECK(per_unit>0), PRIMARY KEY(tenant_id, bom, urut));
CREATE TABLE IF NOT EXISTS rute_lapor(tenant_id TEXT NOT NULL, wo BIGINT NOT NULL, urut BIGINT NOT NULL, menit BIGINT NOT NULL CHECK(menit>0),
 biaya BIGINT NOT NULL, oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, wo, urut));
"""


def a_pusat(d, u):
    kode, tarif = erp.text(d.get("kode"), 20).upper(), erp.sen(d.get("tarif_jam"))
    if tarif < 0:
        raise erp.Bad("tarif tidak boleh negatif")
    v.sql("INSERT INTO rute_pusat VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id,kode) DO UPDATE SET menit_hari=excluded.menit_hari, "
          "tarif_jam=excluded.tarif_jam", (erp.TENANT, kode, erp.whole(d.get("menit_hari"), 1, 100000), tarif))
    return {"kode": kode}


def a_operasi(d, u):
    bom, pusat = erp.whole(d.get("bom"), 1, 2_000_000_000), erp.text(d.get("pusat"), 20).upper()
    with v.tx():
        if not v.sql("SELECT 1 FROM mfg_bom_headers WHERE id=%s AND tenant_id=%s", (bom, erp.TENANT)).fetchone():
            raise erp.Bad("BOM tidak ditemukan")
        if not v.sql("SELECT 1 FROM rute_pusat WHERE tenant_id=%s AND kode=%s", (erp.TENANT, pusat)).fetchone():
            raise erp.Bad("pusat kerja tidak ditemukan")
        if v.sql("SELECT 1 FROM mfg_work_orders WHERE tenant_id=%s AND bom=%s AND status='DIRENCANAKAN'", (erp.TENANT, bom)).fetchone():
            raise erp.Bad("rute tidak bisa diubah selagi ada WO terbuka")
        v.sql("INSERT INTO rute_operasi VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,bom,urut) DO UPDATE SET pusat=excluded.pusat, "
              "setup=excluded.setup, per_unit=excluded.per_unit",
              (erp.TENANT, bom, erp.whole(d.get("urut"), 1, 999), pusat, erp.whole(d.get("setup", 0), 0, 100000),
               erp.whole(d.get("per_unit"), 1, 100000)))
    return "operasi disimpan"


def a_lapor(d, u):
    wo, urut, menit = erp.whole(d.get("wo"), 1, 2_000_000_000), erp.whole(d.get("urut"), 1, 999), erp.whole(d.get("menit"), 1, 1_000_000)
    with v.tx():
        w = v.sql("SELECT bom FROM mfg_work_orders WHERE id=%s AND tenant_id=%s AND status='DIRENCANAKAN' FOR UPDATE",
                  (wo, erp.TENANT)).fetchone()
        if not w:
            raise erp.Bad("WO terbuka tidak ditemukan")
        o = v.sql("SELECT p.tarif_jam FROM rute_operasi o JOIN rute_pusat p ON p.tenant_id=o.tenant_id AND p.kode=o.pusat "
                  "WHERE o.tenant_id=%s AND o.bom=%s AND o.urut=%s", (erp.TENANT, w["bom"], urut)).fetchone()
        if not o:
            raise erp.Bad("operasi tidak ada pada rute")
        if v.sql("SELECT 1 FROM rute_operasi o WHERE o.tenant_id=%s AND o.bom=%s AND o.urut<%s AND NOT EXISTS "
                 "(SELECT 1 FROM rute_lapor l WHERE l.tenant_id=o.tenant_id AND l.wo=%s AND l.urut=o.urut)",
                 (erp.TENANT, w["bom"], urut, wo)).fetchone():
            raise erp.Bad("operasi sebelumnya belum dilaporkan")
        biaya = (menit * o["tarif_jam"] + 30) // 60
        if not v.sql("INSERT INTO rute_lapor VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING wo",
                     (erp.TENANT, wo, urut, menit, biaya, u["name"])).fetchone():
            raise erp.Bad("operasi sudah dilaporkan")
    return {"biaya": erp.rm(biaya)}


def tenaga_wo(wo: int, bom: int):
    """Biaya tenaga nyata (sen) untuk WO ber-rute; None bila BOM tanpa rute. Menolak bila ada operasi belum dilaporkan."""
    n, lapor, biaya = v.sql(
        "SELECT COUNT(*), COUNT(l.urut), COALESCE(SUM(l.biaya),0) FROM rute_operasi o LEFT JOIN rute_lapor l "
        "ON l.tenant_id=o.tenant_id AND l.wo=%s AND l.urut=o.urut WHERE o.tenant_id=%s AND o.bom=%s", (wo, erp.TENANT, bom)).fetchone()
    if not n:
        return None
    if lapor < n:
        raise erp.Bad("masih ada operasi yang belum dilaporkan")
    return int(biaya)


def a_beban(d, u):
    return erp.all_(
        "SELECT p.kode AS pusat, p.menit_hari, COALESCE(SUM(o.setup + o.per_unit * w.qty),0)::bigint AS menit_antre, "
        "ROUND(COALESCE(SUM(o.setup + o.per_unit * w.qty),0)::numeric / p.menit_hari, 2)::float AS hari "
        "FROM rute_pusat p LEFT JOIN (rute_operasi o JOIN mfg_work_orders w ON w.tenant_id=o.tenant_id AND w.bom=o.bom "
        "AND w.status='DIRENCANAKAN' AND NOT EXISTS (SELECT 1 FROM rute_lapor l WHERE l.tenant_id=o.tenant_id AND l.wo=w.id AND l.urut=o.urut)) "
        "ON o.tenant_id=p.tenant_id AND o.pusat=p.kode WHERE p.tenant_id=%s GROUP BY p.kode, p.menit_hari ORDER BY hari DESC", (erp.TENANT,))


def a_daftar_rute(d, u):
    return erp.all_("SELECT bom,urut,pusat,setup,per_unit FROM rute_operasi WHERE tenant_id=%s ORDER BY bom,urut LIMIT 500", (erp.TENANT,))


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"pusat_simpan": ("inv", a_pusat), "rute_simpan": ("inv", a_operasi), "operasi_lapor": ("inv", a_lapor),
                        "beban_kapasitas": ("inv", a_beban), "rute_daftar": ("inv", a_daftar_rute)}, baca={"beban_kapasitas", "rute_daftar"})

