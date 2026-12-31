"""Stok opname (cycle count) dengan persetujuan orang kedua dan jurnal selisih.

Stok sistem difoto pada saat tiap kode dihitung; yang dibukukan adalah selisih (fisik - foto), sehingga
penjualan yang terjadi antara hitung dan persetujuan tidak ikut dianggap hilang. Tes: python test_alur_jual_beli.py
"""

import vexra_v31_base as v
import vexra_v31_dokumen as dok
import vexra_v31_erp as erp
import vexra_v31_fondasi as fondasi
import vexra_v31_gudang as gudang
import vexra_v31_migrasi as migrasi

SKEMA = """
CREATE TABLE IF NOT EXISTS opn_sesi(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, nomor TEXT NOT NULL, status TEXT NOT NULL,
 oleh TEXT NOT NULL, disetujui TEXT, hari TEXT NOT NULL, UNIQUE(tenant_id, nomor));
CREATE TABLE IF NOT EXISTS opn_baris(tenant_id TEXT NOT NULL, sesi BIGINT NOT NULL REFERENCES opn_sesi(id), grade TEXT NOT NULL,
 sistem BIGINT NOT NULL, fisik BIGINT NOT NULL CHECK(fisik>=0), nilai BIGINT, PRIMARY KEY(sesi, grade));
"""


def a_hitung(d, u):
    """hitung: "A:98,B:40" (jumlah fisik yang benar-benar ada)."""
    isi = {}
    for bagian in erp.text(d.get("hitung"), 300).split(","):
        k, _, q = bagian.partition(":")
        g = erp.grade_of(k.strip())
        if g in isi:
            raise erp.Bad(f"kode {g} tertulis dua kali")
        isi[g] = erp.whole(q.strip(), 0)
    with v.tx():
        nomor = dok.nomor("SO-OPN")
        cabang = fondasi.cabang_dokumen(d.get("cabang"), u["name"])
        sid = v.sql("INSERT INTO opn_sesi(tenant_id,nomor,status,oleh,hari,cabang) VALUES(%s,%s,'DIHITUNG',%s,%s,%s) RETURNING id",
                    (erp.TENANT, nomor, u["name"], erp.today(), cabang)).fetchone()[0]
        for g, fisik in isi.items():
            if gudang.dalam_perjalanan(g):
                raise erp.Bad(f"{g} masih dalam perjalanan antar gudang; terima dulu sebelum dihitung")
            v.sql("INSERT INTO opn_baris(tenant_id,sesi,grade,sistem,fisik) VALUES(%s,%s,%s,%s,%s)",
                  (erp.TENANT, sid, g, gudang.stok_milik(g, cabang), fisik))
    return {"nomor": nomor}


def a_putus(d, u):
    k = str(d.get("keputusan", "")).upper()
    if k not in ("DISETUJUI", "DITOLAK"):
        raise erp.Bad("keputusan: DISETUJUI atau DITOLAK")
    with v.tx():
        s = v.sql("SELECT * FROM opn_sesi WHERE tenant_id=%s AND nomor=%s AND status='DIHITUNG' FOR UPDATE",
                  (erp.TENANT, erp.text(d.get("nomor"), 30).upper())).fetchone()
        if not s:
            raise erp.Bad("opname yang menunggu tidak ditemukan")
        if s["oleh"] == u["name"]:
            raise erp.Bad("penghitung tidak boleh menyetujui hitungannya sendiri")
        if k == "DISETUJUI":
            for b in erp.all_("SELECT * FROM opn_baris WHERE sesi=%s ORDER BY grade", (s["id"],)):
                beda = b["fisik"] - b["sistem"]
                if not beda:
                    continue
                nilai = round(beda * erp.hpp(b["grade"], s["cabang"]))
                erp.move(b["grade"], beda, f"Opname {s['nomor']}", u["name"], s["cabang"],
                         str(d.get("lokasi") or "").strip().upper() if beda > 0 else "")
                erp.post(erp.today(), f"Selisih opname {s['nomor']} {b['grade']}",
                         [("5900", max(-nilai, 0), 0), ("1200", 0, max(-nilai, 0)), ("1200", max(nilai, 0), 0), ("5900", 0, max(nilai, 0))],
                         f"opname:{erp.TENANT}:{s['id']}:{b['grade']}", u["name"], cabang=s["cabang"])
                v.sql("UPDATE opn_baris SET nilai=%s WHERE sesi=%s AND grade=%s", (nilai, s["id"], b["grade"]))
        v.sql("UPDATE opn_sesi SET status=%s, disetujui=%s WHERE id=%s", (k, u["name"], s["id"]))
        dok.catat(s["nomor"], f"DIHITUNG -> {k}", u["name"])
    return k


def a_daftar(d, u):
    return [dict(r, nilai_selisih=erp.rm(int(r.pop("nilai") or 0))) for r in erp.all_(
        "SELECT s.nomor,s.status,s.oleh,s.hari,s.cabang, string_agg(b.grade||' '||b.fisik||'/'||b.sistem, ', ' ORDER BY b.grade) fisik_per_sistem, "
        "SUM(b.nilai) nilai FROM opn_sesi s JOIN opn_baris b ON b.sesi=s.id WHERE s.tenant_id=%s GROUP BY s.id ORDER BY s.id DESC LIMIT 100",
        (erp.TENANT,))]


def pasang() -> None:
    v._db.executescript(SKEMA)
    migrasi.naik(v._db, "022_opname_cabang")
    erp.daftarkan_aksi({"opname_hitung": ("inv", a_hitung), "opname_putus": ("gl", a_putus), "opname_daftar": ("self", a_daftar)},
                       baca={"opname_daftar"})

