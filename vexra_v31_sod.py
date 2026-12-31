"""Segregation of Duties: pasangan aksi yang tidak boleh dilakukan orang yang sama atas objek yang sama.

Contoh: po_new dan po_pay. Jejak pelaku dicatat sejak modul terpasang; data lama tidak punya jejak.
"""

import vexra_v31_base as v
import vexra_v31_erp as erp

#  aksi -> cara mengambil nomor objek dari (data, hasil)
OBJEK = {
    "po_new": lambda d, h: h["id"],
    "po_receive": lambda d, h: d.get("id"),
    "po_pay": lambda d, h: d.get("id"),
    "tagihan_catat": lambda d, h: d.get("po"),
    "biaya_tiba": lambda d, h: d.get("po_id"),
}

SKEMA = """
CREATE TABLE IF NOT EXISTS sod_aturan(tenant_id TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL, PRIMARY KEY(tenant_id, a, b));
CREATE TABLE IF NOT EXISTS sod_jejak(tenant_id TEXT NOT NULL, aksi TEXT NOT NULL, objek TEXT NOT NULL, oleh TEXT NOT NULL,
 PRIMARY KEY(tenant_id, aksi, objek, oleh));
"""


def periksa_sod(aksi, d, u):
    """Tolak bila pengguna sudah melakukan aksi lawan; jejak ditulis hanya bila aksi benar-benar berjalan."""
    lawan = [r[0] for r in v.sql(
        "SELECT b FROM sod_aturan WHERE tenant_id=%s AND a=%s UNION SELECT a FROM sod_aturan WHERE tenant_id=%s AND b=%s",
        (erp.TENANT, aksi, erp.TENANT, aksi)).fetchall()]
    if lawan and aksi != "po_new":
        obj = str(erp.whole(OBJEK[aksi](d, None), 1, 2_000_000_000))
        for x in lawan:
            if v.sql("SELECT 1 FROM sod_jejak WHERE tenant_id=%s AND aksi=%s AND objek=%s AND oleh=%s",
                     (erp.TENANT, x, obj, u["name"])).fetchone():
                raise erp.Bad(f"pemisahan tugas: Anda sudah melakukan {x} atas objek {obj}")

    def catat(hasil):
        v.sql("INSERT INTO sod_jejak VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
              (erp.TENANT, aksi, str(int(OBJEK[aksi](d, hasil))), u["name"]))

    return erp.Periksa(setelah=catat)


def a_aturan(d, u):
    a, b = str(d.get("aksi_a", "")), str(d.get("aksi_b", ""))
    if a not in OBJEK or b not in OBJEK or a == b:
        raise erp.Bad("aksi: " + ", ".join(OBJEK))
    if str(d.get("hapus", "")).lower() == "ya":
        v.sql("DELETE FROM sod_aturan WHERE tenant_id=%s AND a=%s AND b=%s", (erp.TENANT, a, b))
        return "aturan dihapus"
    v.sql("INSERT INTO sod_aturan VALUES(%s,%s,%s) ON CONFLICT DO NOTHING", (erp.TENANT, a, b))
    return "aturan tersimpan"


def a_daftar(d, u):
    return erp.all_("SELECT a,b FROM sod_aturan WHERE tenant_id=%s ORDER BY a,b", (erp.TENANT,))


def pasang() -> None:
    v._db.executescript(SKEMA)
    if "sod_aturan" in erp.API:
        return
    erp.daftarkan_aksi({"sod_aturan": ("owner", a_aturan), "sod_daftar": ("report", a_daftar)}, baca={"sod_daftar"})
    erp.kait_aksi("periksa", "sod", OBJEK, periksa_sod)

