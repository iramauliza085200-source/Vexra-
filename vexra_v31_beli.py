"""Procure-to-pay hulu: permintaan beli (PR), tawaran pemasok (RFQ), pemilihan, titik pesan ulang, rapor pemasok.

PR: DIAJUKAN -> DISETUJUI -> DIPESAN, atau DITOLAK. Pengaju tidak boleh menyetujui PR sendiri.
Pemilihan tawaran membuat PO lewat aksi po_new yang terdaftar, sehingga anggaran, pemisahan tugas, dan
persetujuan bertingkat tetap berlaku. Tawaran tunggal atau bukan termurah wajib disertai alasan.
Tes: python test_alur_jual_beli.py
"""

from datetime import date, timedelta
from statistics import median

import vexra_v31_base as v
import vexra_v31_dokumen as dok
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS pr_minta(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, nomor TEXT NOT NULL, grade TEXT NOT NULL,
 qty BIGINT NOT NULL CHECK(qty>0), alasan TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'DIAJUKAN', oleh TEXT NOT NULL,
 disetujui TEXT, po_id BIGINT, tawaran BIGINT, UNIQUE(tenant_id, nomor));
CREATE TABLE IF NOT EXISTS pr_tawaran(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, pr BIGINT NOT NULL REFERENCES pr_minta(id),
 pemasok TEXT NOT NULL, harga BIGINT NOT NULL CHECK(harga>0), lead_hari BIGINT NOT NULL CHECK(lead_hari>=0), berlaku TEXT NOT NULL,
 UNIQUE(pr, pemasok));
CREATE TABLE IF NOT EXISTS stok_aturan(tenant_id TEXT NOT NULL, grade TEXT NOT NULL, minimum BIGINT NOT NULL CHECK(minimum>=0),
 maksimum BIGINT NOT NULL CHECK(maksimum>minimum), PRIMARY KEY(tenant_id, grade));
"""


def _ambil(d, *status):
    nomor = erp.text(d.get("nomor"), 30).upper()
    p = v.sql("SELECT * FROM pr_minta WHERE tenant_id=%s AND nomor=%s FOR UPDATE", (erp.TENANT, nomor)).fetchone()
    if not p:
        raise erp.Bad("PR tidak ditemukan")
    if p["status"] not in status:
        raise erp.Bad(f"status {p['status']}: tindakan ini hanya untuk {', '.join(status)}")
    return p


def buat_pr(grade: str, qty: int, alasan: str, oleh: str) -> str:
    with v.tx():
        nomor = dok.nomor("PR")
        v.sql("INSERT INTO pr_minta(tenant_id,nomor,grade,qty,alasan,oleh) VALUES(%s,%s,%s,%s,%s,%s)",
              (erp.TENANT, nomor, grade, qty, alasan, oleh))
        dok.catat(nomor, f"minta {qty} {grade}: {alasan}", oleh)
    return nomor


def a_pr_buat(d, u):
    return {"nomor": buat_pr(erp.grade_of(d.get("grade")), erp.whole(d.get("qty")), erp.text(d.get("alasan"), 200), u["name"])}


def a_pr_putus(d, u):
    k = str(d.get("keputusan", "")).upper()
    if k not in ("DISETUJUI", "DITOLAK"):
        raise erp.Bad("keputusan: DISETUJUI atau DITOLAK")
    with v.tx():
        p = _ambil(d, "DIAJUKAN")
        if p["oleh"] == u["name"]:
            raise erp.Bad("pengaju tidak boleh memutuskan PR sendiri")
        v.sql("UPDATE pr_minta SET status=%s, disetujui=%s WHERE id=%s", (k, u["name"], p["id"]))
        dok.catat(p["nomor"], f"DIAJUKAN -> {k}", u["name"])
    return k


def a_tawaran(d, u):
    harga = erp.sen(d.get("harga"))
    berlaku = erp.day_of(d.get("berlaku") or (date.fromisoformat(erp.today()) + timedelta(30)).isoformat())
    if not harga or berlaku < erp.today():
        raise erp.Bad("harga harus lebih dari 0 dan tawaran belum kedaluwarsa")
    with v.tx():
        p = _ambil(d, "DIAJUKAN", "DISETUJUI")
        v.sql("INSERT INTO pr_tawaran(tenant_id,pr,pemasok,harga,lead_hari,berlaku) VALUES(%s,%s,%s,%s,%s,%s) "
              "ON CONFLICT (pr,pemasok) DO UPDATE SET harga=excluded.harga, lead_hari=excluded.lead_hari, berlaku=excluded.berlaku",
              (erp.TENANT, p["id"], erp.text(d.get("pemasok")), harga, erp.whole(d.get("lead_hari"), 0, 365), berlaku))
    return "tawaran dicatat"


def a_banding(d, u):
    p = _ambil(d, "DIAJUKAN", "DISETUJUI", "DIPESAN", "DITOLAK")
    return [dict(pemasok=t["pemasok"], harga=erp.rm(t["harga"]), total=erp.rm(t["harga"] * p["qty"]), lead_hari=t["lead_hari"],
                 berlaku=t["berlaku"], rapor=rapor(t["pemasok"]))
            for t in erp.all_("SELECT * FROM pr_tawaran WHERE pr=%s ORDER BY harga,lead_hari,id", (p["id"],))]


def a_pr_menang(d, u):
    pemasok = erp.text(d.get("pemasok"))
    with v.tx():
        p = _ambil(d, "DISETUJUI")
        sah = erp.all_("SELECT * FROM pr_tawaran WHERE pr=%s AND berlaku>=%s ORDER BY harga,lead_hari,id", (p["id"], erp.today()))
        pilih = next((t for t in sah if t["pemasok"] == pemasok), None)
        if not pilih:
            raise erp.Bad("tidak ada tawaran berlaku dari pemasok itu")
        alasan = str(d.get("alasan") or "").strip()[:200]
        if (len(sah) < 2 or pilih["harga"] > sah[0]["harga"]) and not alasan:
            raise erp.Bad("wajib isi alasan: hanya satu tawaran, atau bukan yang termurah")
        hasil = erp.jalankan(
            "po_new", {"grade": p["grade"], "qty": p["qty"], "unit_cost": str(erp.rm(pilih["harga"])), "supplier": pemasok}, u)
        po = hasil.get("id")  # kosong bila po_new ditahan persetujuan bertingkat
        v.sql("UPDATE pr_minta SET status='DIPESAN', po_id=%s, tawaran=%s WHERE id=%s", (po, pilih["id"], p["id"]))
        dok.catat(p["nomor"], f"dipilih {pemasok}" + (f" ({alasan})" if alasan else "") +
                  (f"; PO#{po}" if po else f"; menunggu persetujuan #{hasil.get('menunggu_persetujuan')}"), u["name"])
    return hasil


def a_pr_daftar(d, u):
    return erp.all_("SELECT nomor,grade,qty,status,alasan,oleh,po_id FROM pr_minta WHERE tenant_id=%s ORDER BY id DESC LIMIT 100", (erp.TENANT,))


def tanggal_terima(po_id: int):
    """Tanggal barang PO masuk menurut mutasi stok, atau None."""
    r = v.sql("SELECT MIN(created_at) FROM stock_moves WHERE tenant_id=%s AND reason=%s", (erp.TENANT, f"PO#{po_id}")).fetchone()[0]
    return v.tanggal_lokal(r) if r else None


def lead_nyata(pemasok: str) -> list:
    """Lama (hari) dari PO dibuat sampai diterima, hanya dari PO yang benar-benar diterima."""
    out = []
    for p in erp.all_("SELECT id,created_at FROM pos WHERE supplier=%s AND status IN ('RECEIVED','PAID')", (pemasok,)):
        t = tanggal_terima(p["id"])
        if t:
            out.append((t - v.tanggal_lokal(p["created_at"])).days)
    return out


def rapor(pemasok: str) -> dict:
    n = v.sql("SELECT COUNT(*) FROM pos WHERE supplier=%s AND status IN ('RECEIVED','PAID')", (pemasok,)).fetchone()[0]
    klaim = v.sql("SELECT COUNT(DISTINCT k.po_id) FROM klaim_pemasok k JOIN pos p ON p.id=k.po_id WHERE p.supplier=%s AND k.status<>'DITOLAK'",
                  (pemasok,)).fetchone()[0]
    janji = erp.all_("SELECT r.po_id, t.lead_hari, p.created_at FROM pr_minta r JOIN pr_tawaran t ON t.id=r.tawaran "
                     "JOIN pos p ON p.id=r.po_id WHERE r.tenant_id=%s AND t.pemasok=%s", (erp.TENANT, pemasok))
    nilai = []
    for j in janji:
        t = tanggal_terima(j["po_id"])
        if t:
            nilai.append(t <= v.tanggal_lokal(j["created_at"]) + timedelta(j["lead_hari"]))
    lead = lead_nyata(pemasok)
    return dict(po_diterima=n, po_berklaim_persen=round(klaim * 100 / n, 1) if n else None,
                tepat_waktu_persen=round(sum(nilai) * 100 / len(nilai), 1) if nilai else None,
                lead_median_hari=median(lead) if lead else None)


def a_rapor(d, u):
    return [dict(pemasok=r["supplier"], **rapor(r["supplier"])) for r in erp.all_("SELECT DISTINCT supplier FROM pos ORDER BY supplier")]


def a_aturan_stok(d, u):
    g, lo, hi = erp.grade_of(d.get("grade")), erp.whole(d.get("minimum"), 0), erp.whole(d.get("maksimum"))
    if hi <= lo:
        raise erp.Bad("maksimum harus lebih besar dari minimum")
    v.sql("INSERT INTO stok_aturan VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id,grade) DO UPDATE SET minimum=excluded.minimum, maksimum=excluded.maksimum",
          (erp.TENANT, g, lo, hi))
    return "aturan stok tersimpan"


def pesan_ulang_stok(oleh: str) -> list:
    """Buat PR untuk kode yang (stok bebas + PO berjalan + PR terbuka) di bawah minimum. Aman diulang."""
    dibuat = []
    with v.tx():
        for a in erp.all_("SELECT * FROM stok_aturan WHERE tenant_id=%s ORDER BY grade", (erp.TENANT,)):
            g = a["grade"]
            po = v.sql("SELECT COALESCE(SUM(qty),0) FROM pos WHERE grade=%s AND status='ORDERED'", (g,)).fetchone()[0]
            pr = v.sql("SELECT COALESCE(SUM(qty),0) FROM pr_minta WHERE tenant_id=%s AND grade=%s AND status IN ('DIAJUKAN','DISETUJUI')",
                       (erp.TENANT, g)).fetchone()[0]
            posisi = v.available(erp.TENANT, g) + int(po) + int(pr)
            if posisi < a["minimum"]:
                dibuat.append(buat_pr(g, a["maksimum"] - posisi, f"titik pesan ulang: posisi {posisi} < minimum {a['minimum']}", oleh))
    return dibuat


def a_pesan_ulang(d, u):
    return {"pr_dibuat": pesan_ulang_stok(u["name"])}


@v.daftar("pesan_ulang_stok")
async def t_pesan_ulang() -> None:
    if v.sql("SELECT to_regclass('stok_aturan')").fetchone()[0]:
        pesan_ulang_stok("sistem")


AKSI = {
    "pr_buat": ("inv", a_pr_buat), "pr_putus": ("gl", a_pr_putus), "pr_tawaran": ("inv", a_tawaran),
    "pr_banding": ("self", a_banding), "pr_menang": ("gl", a_pr_menang), "pr_daftar": ("self", a_pr_daftar),
    "pemasok_rapor": ("self", a_rapor), "stok_aturan": ("inv", a_aturan_stok), "stok_pesan_ulang": ("inv", a_pesan_ulang),
}


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(AKSI, baca={"pr_banding", "pr_daftar", "pemasok_rapor"})

