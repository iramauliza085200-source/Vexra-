"""Fondasi: cabang aktif per pengguna, identitas cabang di e-invois, pencarian global, pesan gagal (DLQ),
/metrics, dan RLS tabel cabang. Tes: python test_fondasi.py
"""

import hashlib
import json
import os
import re

import db as pg
import vexra_v31_base as v
import vexra_v31_einvois as ei
import vexra_v31_erp as erp


def _skema() -> None:
    v._db.executescript("""
CREATE TABLE IF NOT EXISTS ent_cabang_aktif(tenant_id TEXT NOT NULL, nama TEXT NOT NULL, cabang TEXT NOT NULL, PRIMARY KEY(tenant_id, nama));
""")
    #  tabel cabang hanya terlihat oleh koneksi perusahaan yang sama (db.Connection menyetel vexra.company)
    for t in ("ent_branches", "ent_bank_accounts", "ent_cabang_aktif"):
        v._db.executescript(f"""
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS per_company ON {t};
CREATE POLICY per_company ON {t} USING (tenant_id = current_setting('vexra.company', true)) WITH CHECK (tenant_id = current_setting('vexra.company', true));
""")


def _cabang(kode):
    r = v.sql("SELECT * FROM ent_branches WHERE tenant_id=%s AND kode=%s", (erp.TENANT, kode)).fetchone()
    return dict(r) if r else None


def cabang_pengguna(nama):
    r = v.sql("SELECT cabang FROM ent_cabang_aktif WHERE tenant_id=%s AND nama=%s", (erp.TENANT, nama)).fetchone()
    return _cabang(r[0]) if r else None


def cabang_dokumen(isian, nama) -> str:
    """Cabang untuk dokumen baru: isian eksplisit, kalau kosong cabang aktif pengguna. "" = tingkat perusahaan."""
    kode = str(isian or "").strip().upper()[:8]
    ikat = pg.CABANG.get()
    if ikat:
        if kode not in ("", ikat):
            raise erp.Bad(f"akun ini terikat cabang {ikat}")
        return ikat
    if kode == "-":  # tingkat perusahaan, sudah diputuskan saat diajukan
        return ""
    if not kode:
        aktif = cabang_pengguna(nama)
        return aktif["kode"] if aktif else ""
    if not _cabang(kode):
        raise erp.Bad("cabang belum terdaftar")
    return kode


def lengkapi_cabang(nama, d, u):
    """PO baru memakai cabang isian, cabang akun, atau cabang aktif pembuatnya."""
    return {**d, "cabang": cabang_dokumen(d.get("cabang"), u["name"])}


def a_aktif(d, u):
    return {"aktif": cabang_pengguna(u["name"])}


def a_pilih(d, u):
    kode = str(d.get("kode") or "").strip().upper()[:8]
    if not _cabang(kode):
        raise erp.Bad("cabang belum terdaftar")
    v.sql(
        "INSERT INTO ent_cabang_aktif VALUES(%s,%s,%s) ON CONFLICT(tenant_id,nama) DO UPDATE SET cabang=excluded.cabang",
        (erp.TENANT, u["name"], kode),
    )
    return f"cabang aktif: {kode}"


def a_einvois(d, u):
    """XML e-invois dengan nama, TIN, telepon, dan alamat penjual dari cabang aktif pengguna.
    Isian lain (id_jenis, msic, kota, dst.) tetap dari dokumen. Belum ditandatangani."""
    c = cabang_pengguna(u["name"])
    if not c:
        raise erp.Bad("pilih cabang aktif dulu")
    dok = d.get("dok")
    if not isinstance(dok, dict):
        raise erp.Bad("dok wajib berupa objek")
    penjual = dict(dok.get("penjual") or {})
    penjual["nama"] = c["nama"]
    for asal, tuju in (("tax_id", "tin"), ("telepon", "telp")):
        if c[asal]:
            penjual[tuju] = c[asal]
    try:
        return ei.einvois(dict(dok, penjual=penjual), str(d.get("profil") or "myinvois"))
    except ei.KesalahanInvois as e:
        raise erp.Bad("e-invois ditolak: " + str(e)) from e


#  (label, area peran, SQL). SQL tetap; hanya kata kunci yang menjadi parameter.
SUMBER = (
    ("kontak", "mkt", "SELECT phone, name FROM contacts WHERE name ILIKE %s OR phone ILIKE %s LIMIT 8"),
    ("po", "inv", "SELECT id, supplier FROM pos WHERE supplier ILIKE %s OR CAST(id AS TEXT) LIKE %s LIMIT 8"),
    ("karyawan", "hr", "SELECT id, name FROM employees WHERE name ILIKE %s OR role ILIKE %s LIMIT 8"),
    ("cabang", "report", "SELECT kode, nama FROM ent_branches WHERE kode ILIKE %s OR nama ILIKE %s LIMIT 8"),
)


def a_cari(d, u):
    q = str(d.get("q") or "").strip()[:60]
    if len(q) < 2:
        return []
    pola = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    hasil = []
    for jenis, area, query in SUMBER:
        if u["role"] != "owner" and area not in (erp.ROLES.get(u["role"]) or set()):
            continue
        hasil += [{"jenis": jenis, "id": str(r[0]), "teks": str(r[1])} for r in v.sql(query, (pola, pola)).fetchall()]
    return hasil


def _modul40() -> dict:
    """Jumlah per status antrean modul 40 di semua cabang."""
    import vexra_v31_core as core
    import vexra_v31_outbox as outbox

    total: dict = {}
    for co in core.lingkup("HQ"):
        for _, x in core.Toko(co).items("outbox"):
            s = outbox.status(x)
            if str(s).replace("_", "").isalnum():
                total[s] = total.get(s, 0) + 1
    return total


def metrik() -> str:
    antre = {r[0]: r[1] for r in v.sql("SELECT status, COUNT(*) FROM outbox GROUP BY status").fetchall()}
    baris = ["# TYPE vexra_outbox_pesan gauge"]
    baris += [f'vexra_outbox_pesan{{status="{s}"}} {n}' for s, n in sorted(antre.items()) if str(s).isalnum()]
    baris += ["# TYPE vexra_antrean_modul40 gauge"]
    baris += [f'vexra_antrean_modul40{{status="{s}"}} {n}' for s, n in sorted(_modul40().items())]
    return "\n".join(baris) + "\n"


def pesan_mati() -> set:
    """Identitas pesan yang gagal tetap atau tak pasti di kedua antrean."""
    import vexra_v31_core as core
    import vexra_v31_outbox as outbox

    mati = {f"bot:{r[0]}" for r in v.sql("SELECT k FROM outbox WHERE status='DEAD'").fetchall()}
    for co in core.lingkup("HQ"):
        mati |= {f"{co}:{k}" for k, x in core.Toko(co).items("outbox") if outbox.status(x) in ("MATI", "TAK_PASTI")}
    return mati


@v.daftar("alarm_antrean")
async def t_alarm(kirim=None) -> None:
    """WhatsApp admin saat ada pesan gagal BARU. Gagal kirim dicoba lagi putaran berikutnya, tanpa masuk antrean."""
    kini = {hashlib.sha256(x.encode()).hexdigest()[:16] for x in pesan_mati()}
    r = v.sql("SELECT v FROM kv WHERE k='alarm_antrean'").fetchone()
    baru = kini - set(json.loads(r[0]) if r else [])
    if baru:
        tujuan = [x for x in re.split(r"[,\s]+", os.getenv("ALARM_WA", "")) if x.isdigit()] or [
            a for a in v.ADMINS if not v.TG.untuk_tg(a)]
        teks = f"{len(baru)} pesan baru gagal terkirim (total {len(kini)}). Buka daftar pesan gagal di web."
        templat = os.getenv("ALARM_WA_TEMPLATE", "")
        hasil = []
        for no in tujuan:  # templat tembus di luar jendela 24 jam Meta; teks biasa tidak
            isi = ({"type": "template", "template": {"name": templat, "language": {"code": os.getenv("ALARM_WA_BAHASA", "id")},
                    "components": [{"type": "body", "parameters": [{"type": "text", "text": str(len(baru))}]}]}}
                   if templat else {"type": "text", "text": {"body": teks}})
            hasil.append(await (kirim or v.wa_post)({"to": no, **isi}, _ob=True))
        if not any(hasil):
            return  # belum sampai ke siapa pun: jangan ditandai sudah dilaporkan
    v.sql("INSERT INTO kv VALUES('alarm_antrean',%s) ON CONFLICT (k) DO UPDATE SET v=excluded.v", (json.dumps(sorted(kini)),))


def pasang() -> None:
    from fastapi import Request
    from fastapi.responses import Response

    _skema()
    erp.daftarkan_aksi(
        {
            "cabang_aktif": ("self", a_aktif),
            "cabang_pilih": ("self", a_pilih),
            "cari": ("self", a_cari),
            "einvois_cabang": ("gl", a_einvois),
        },
        baca={"cabang_aktif", "cari"},
    )
    erp.kait_aksi("lengkapi", "cabang", ("po_new",), lengkapi_cabang)

    @erp.app.get("/metrics")
    def metrics(request: Request):
        token = os.getenv("METRICS_TOKEN", "")
        if not token or not v.eq(request.headers.get("authorization", ""), "Bearer " + token):
            return Response("tidak diizinkan", status_code=401, media_type="text/plain")
        return Response(metrik(), media_type="text/plain")

