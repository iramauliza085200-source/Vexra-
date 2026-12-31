"""Basis pengetahuan layanan, dan pembagian lead bot (tabel leads) ke staf marketing dengan beban paling ringan."""

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS kb_artikel(tenant_id TEXT NOT NULL, judul TEXT NOT NULL, isi TEXT NOT NULL, oleh TEXT NOT NULL,
 diubah TEXT NOT NULL, PRIMARY KEY(tenant_id, judul));
CREATE TABLE IF NOT EXISTS lead_petugas(tenant_id TEXT NOT NULL, buyer_id TEXT NOT NULL, petugas TEXT NOT NULL,
 PRIMARY KEY(tenant_id, buyer_id));
"""


def a_simpan(d, u):
    v.sql("INSERT INTO kb_artikel VALUES(%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,judul) DO UPDATE SET isi=excluded.isi, "
          "oleh=excluded.oleh, diubah=excluded.diubah",
          (erp.TENANT, erp.text(d.get("judul"), 120), erp.text(d.get("isi"), 8000), u["name"], str(v.now())))
    return "artikel disimpan"


def a_cari(d, u):
    q = str(d.get("q") or "").strip()[:80].lower()
    return erp.all_("SELECT judul,isi,oleh,diubah FROM kb_artikel WHERE tenant_id=%s AND strpos(lower(judul || ' ' || isi), %s) > 0 "
                    "ORDER BY judul LIMIT 50", (erp.TENANT, q)) if q else erp.all_(
        "SELECT judul,isi,oleh,diubah FROM kb_artikel WHERE tenant_id=%s ORDER BY diubah DESC LIMIT 50", (erp.TENANT,))


def a_bagi(d, u):
    with v.tx():
        beban = {r["name"]: 0 for r in erp.all_("SELECT name FROM erp_users WHERE role='marketing' ORDER BY name")}
        if not beban:
            raise erp.Bad("belum ada pengguna berperan marketing")
        for r in erp.all_("SELECT p.petugas, COUNT(*) AS n FROM lead_petugas p JOIN leads l USING(tenant_id,buyer_id) "
                          "WHERE p.tenant_id=%s AND l.stage<>'PAID' GROUP BY p.petugas", (erp.TENANT,)):
            if r["petugas"] in beban:
                beban[r["petugas"]] = r["n"]
        baru = erp.all_("SELECT l.buyer_id FROM leads l LEFT JOIN lead_petugas p USING(tenant_id,buyer_id) "
                        "WHERE l.tenant_id=%s AND l.stage<>'PAID' AND p.buyer_id IS NULL ORDER BY l.lead DESC, l.buyer_id", (erp.TENANT,))
        for r in baru:
            siapa = min(beban, key=lambda n: (beban[n], n))
            v.sql("INSERT INTO lead_petugas VALUES(%s,%s,%s)", (erp.TENANT, r["buyer_id"], siapa))
            beban[siapa] += 1
    return {"dibagi": len(baru)}


def a_lead(d, u):
    return erp.all_("SELECT l.buyer_id,l.lead AS skor,l.stage,p.petugas FROM leads l JOIN lead_petugas p USING(tenant_id,buyer_id) "
                    "WHERE l.tenant_id=%s ORDER BY l.lead DESC LIMIT 200", (erp.TENANT,))


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"kb_simpan": ("mkt", a_simpan), "kb_cari": ("self", a_cari), "lead_bagi": ("mkt", a_bagi),
                        "lead_daftar": ("mkt", a_lead)}, baca={"kb_cari", "lead_daftar"})

