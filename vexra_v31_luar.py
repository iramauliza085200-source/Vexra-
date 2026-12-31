"""Sambungan ke sistem luar: kirim Peppol lewat access point dan kubus analitik dari replika baca.

Peppol: XML dibuat vexra_v31_einvois (profil peppol). Pengiriman = POST XML ke URL access point Anda
(ENV PEPPOL_AP_URL https, PEPPOL_AP_TOKEN). Tiap penyedia punya API sendiri: sesuaikan bila berbeda.
Analitik: ENV ANALYTICS_DATABASE_URL menunjuk replika baca; kosong = basis data utama.
"""

import os
import urllib.request

import vexra_v31_base as v
import vexra_v31_einvois as ei
import vexra_v31_erp as erp
import vexra_v31_url as U

KUBUS = {
    "buku": "SELECT substr(e.day,1,7) AS bulan, l.account AS kunci, SUM(l.debit-l.credit)::bigint AS sen FROM gl_lines l "
            "JOIN gl_entries e ON e.id=l.entry_id WHERE e.day>=%s AND e.day<=%s AND COALESCE(e.src,'') NOT LIKE 'tutup_tahun:%%' GROUP BY 1,2 ORDER BY 1,2",
    "pelanggan": "SELECT substr(tanggal,1,7) AS bulan, pelanggan AS kunci, SUM(round(asing*kurs::numeric)-pajak)::bigint AS sen "
                 "FROM ar_faktur WHERE tenant_id=%s AND tanggal>=%s AND tanggal<=%s GROUP BY 1,2 ORDER BY 1,2",
}


def kirim_peppol(xml: str) -> int:
    url, token = os.getenv("PEPPOL_AP_URL", ""), os.getenv("PEPPOL_AP_TOKEN", "")
    if not url or not token:
        raise erp.Bad("PEPPOL_AP_URL dan PEPPOL_AP_TOKEN belum diisi")
    permintaan = urllib.request.Request(url, data=xml.encode(), method="POST",
                                        headers={"Authorization": "Bearer " + token, "Content-Type": "application/xml"})
    try:
        with U.buka(permintaan, timeout=30, hanya_https=True) as r:
            return r.status
    except Exception as e:
        raise erp.Bad("access point menolak atau tidak terjangkau: " + type(e).__name__) from e


def a_peppol(d, u):
    if not isinstance(d.get("dok"), dict):
        raise erp.Bad("dok wajib berupa objek")
    try:
        hasil = ei.einvois(d["dok"], "peppol")
    except ei.KesalahanInvois as e:
        raise erp.Bad("e-invois ditolak: " + str(e)) from e
    if str(d.get("kirim")) != "1":
        return hasil
    if not hasil["siap_kirim"]:
        raise erp.Bad("dokumen belum siap kirim: " + "; ".join(map(str, hasil["catatan"]))[:300])
    return {"status_http": kirim_peppol(hasil["xml"])}


def a_kubus(d, u):
    jenis = str(d.get("jenis", "buku"))
    if jenis not in KUBUS:
        raise erp.Bad("jenis: " + ", ".join(KUBUS))
    p = (erp.day_of(d.get("dari") or f"{erp.today()[:4]}-01-01"), erp.day_of(d.get("sampai") or erp.today()))
    if jenis == "pelanggan":
        p = (erp.TENANT, *p)
    dsn = os.getenv("ANALYTICS_DATABASE_URL", "")
    if dsn:
        import psycopg

        skema = v.sql("SELECT current_schema()").fetchone()[0]
        try:
            with psycopg.connect(dsn, connect_timeout=10, options="-c default_transaction_read_only=on") as c:
                c.execute("SELECT set_config('vexra.company', %s, false)", (erp.TENANT,))
                c.execute("SELECT set_config('search_path', %s, false)", (f'"{skema}"',))
                rows = c.execute(KUBUS[jenis], p).fetchall()
        except psycopg.Error as e:
            raise erp.Bad("replika analitik gagal: " + type(e).__name__) from e
    else:
        rows = v.sql(KUBUS[jenis], p).fetchall()
    return [{"bulan": r[0], "kunci": r[1], "nilai": erp.rm(int(r[2]))} for r in rows]


def pasang() -> None:
    erp.daftarkan_aksi({"peppol_kirim": ("gl", a_peppol), "analitik_kubus": ("report", a_kubus)}, baca={"analitik_kubus"})

