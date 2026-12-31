"""Mesin persetujuan bertingkat (maker-checker) yang menahan aksi sungguhan.

Aturan: aksi + ambang nilai -> urutan peran. Selama tidak ada aturan yang cocok, aksi berjalan seperti biasa.
Bila cocok, aksi disimpan sebagai pengajuan; setelah setiap langkah disetujui orang BERBEDA (bukan pengaju),
aksi dijalankan lewat erp.jalankan dalam transaksi yang sama
(semua pemeriksaan lain tetap berlaku). owner boleh mengisi langkah mana pun, tetapi tetap
tidak boleh menyetujui pengajuannya sendiri.
"""

import json

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_fondasi as fondasi
import vexra_v31_jual as jual
from vexra_v31_uang import desimal

#  aksi yang boleh digerbangi -> cara membaca nilai (sen) dari datanya
NILAI = {
    "piutang_plafon": lambda d: erp.sen(d.get("batas")),
    "po_new": lambda d: int(erp.sen(d.get("unit_cost")) * desimal(d.get("qty"))),  # qty boleh satuan beli pecahan
    "journal": lambda d: erp.sen(d.get("amount")),
    "aset_tambah": lambda d: erp.sen(d.get("biaya")),
    "decide": lambda d: _nilai_usulan(d),  # usulan otomatis yang membuat PO ikut digerbangi
    "so_konfirmasi": lambda d: jual.nilai_order(erp.text(d.get("nomor"), 30).upper()),
}


def _nilai_usulan(d) -> int:
    """Nilai PO dari usulan yang DISETUJUI; -1 (tidak digerbangi) untuk penolakan atau usulan bukan PO."""
    if str(d.get("approve")).lower() not in ("1", "true", "ya"):
        return -1
    r = v.sql("SELECT kind,payload FROM proposals WHERE id=%s", (erp.whole(d.get("id"), 1, 2_000_000_000),)).fetchone()
    if not r or r[0] != "po":
        return -1
    p = json.loads(r[1])
    return erp.sen(p["unit_cost"]) * erp.whole(p["qty"])

SKEMA = """
CREATE TABLE IF NOT EXISTS alur_aturan(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, aksi TEXT NOT NULL, minimum BIGINT NOT NULL,
 peran TEXT NOT NULL, langkah BIGINT NOT NULL, UNIQUE(tenant_id, aksi, langkah));
CREATE TABLE IF NOT EXISTS alur_ajuan(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, aksi TEXT NOT NULL, data TEXT NOT NULL,
 nilai BIGINT NOT NULL, rantai TEXT NOT NULL, pengaju TEXT NOT NULL, peran_pengaju TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'MENUNGGU');
CREATE TABLE IF NOT EXISTS alur_putusan(tenant_id TEXT NOT NULL, ajuan BIGINT NOT NULL, langkah BIGINT NOT NULL, oleh TEXT NOT NULL,
 keputusan TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY(ajuan, langkah), UNIQUE(ajuan, oleh));
"""

def rantai_untuk(aksi: str, nilai: int) -> list:
    return [r[0] for r in v.sql(
        "SELECT peran FROM alur_aturan WHERE tenant_id=%s AND aksi=%s AND minimum<=%s ORDER BY langkah",
        (erp.TENANT, aksi, nilai)).fetchall()]


def ajukan(aksi: str, d: dict, u, rantai: list, nilai: int) -> dict:
    """Simpan aksi sebagai pengajuan yang menunggu persetujuan."""
    if aksi == "po_new":  # cabang milik PENGAJU, bukan cabang aktif penyetuju
        d = {**d, "cabang": fondasi.cabang_dokumen(d.get("cabang"), u["name"]) or "-"}
    aid = v.sql(
        "INSERT INTO alur_ajuan(tenant_id,aksi,data,nilai,rantai,pengaju,peran_pengaju) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (erp.TENANT, aksi, json.dumps(d), nilai, ",".join(rantai), u["name"], u["role"])).fetchone()[0]
    return {"menunggu_persetujuan": aid, "langkah": rantai}


def tahan_alur(aksi, d, u):
    """Simpan sebagai pengajuan bila ada aturan yang cocok; selain itu biarkan aksi berjalan."""
    if not v.sql("SELECT 1 FROM alur_aturan WHERE tenant_id=%s AND aksi=%s", (erp.TENANT, aksi)).fetchone():
        return erp.TANPA_TAHAN
    nilai = NILAI[aksi](d)
    rantai = rantai_untuk(aksi, nilai)
    return ajukan(aksi, d, u, rantai, nilai) if rantai else erp.TANPA_TAHAN


def a_aturan(d, u):
    aksi, peran = str(d.get("aksi", "")), str(d.get("peran", ""))
    if aksi not in NILAI:
        raise erp.Bad("aksi: " + ", ".join(NILAI))
    manusia = [r for r in erp.ROLES if r != "agen"]
    if peran not in manusia:
        raise erp.Bad("peran: " + ", ".join(manusia))
    v.sql("INSERT INTO alur_aturan(tenant_id,aksi,minimum,peran,langkah) VALUES(%s,%s,%s,%s,%s) "
          "ON CONFLICT (tenant_id,aksi,langkah) DO UPDATE SET minimum=excluded.minimum, peran=excluded.peran",
          (erp.TENANT, aksi, erp.sen(d.get("minimum", 0)), peran, erp.whole(d.get("langkah", 1), 1, 9)))
    return "aturan tersimpan"


def a_putus(d, u):
    k = str(d.get("keputusan", "")).upper()
    if k not in ("DISETUJUI", "DITOLAK"):
        raise erp.Bad("keputusan: DISETUJUI atau DITOLAK")
    aid = erp.whole(d.get("id"), 1, 2_000_000_000)
    with v.tx():
        r = v.sql("SELECT * FROM alur_ajuan WHERE id=%s AND tenant_id=%s AND status='MENUNGGU' FOR UPDATE", (aid, erp.TENANT)).fetchone()
        if not r:
            raise erp.Bad("pengajuan yang menunggu tidak ditemukan")
        if r["pengaju"] == u["name"]:
            raise erp.Bad("pengaju tidak boleh memutuskan pengajuannya sendiri")
        rantai = r["rantai"].split(",")
        sudah = v.sql("SELECT COUNT(*) FROM alur_putusan WHERE ajuan=%s", (aid,)).fetchone()[0]
        if u["role"] not in ("owner", rantai[sudah]):
            raise erp.Bad(f"langkah {sudah + 1} memerlukan peran {rantai[sudah]}")
        if v.sql("SELECT 1 FROM alur_putusan WHERE ajuan=%s AND oleh=%s", (aid, u["name"])).fetchone():
            raise erp.Bad("satu orang hanya boleh mengisi satu langkah")
        v.sql("INSERT INTO alur_putusan VALUES(%s,%s,%s,%s,%s,%s)", (erp.TENANT, aid, sudah + 1, u["name"], k, v.now()))
        if k == "DITOLAK":
            v.sql("UPDATE alur_ajuan SET status='DITOLAK' WHERE id=%s", (aid,))
            return {"status": "DITOLAK"}
        if sudah + 1 < len(rantai):
            return {"status": "MENUNGGU", "langkah_berikut": rantai[sudah + 1]}
        hasil = _eksekusi(r)
        v.sql("UPDATE alur_ajuan SET status='DIJALANKAN' WHERE id=%s", (aid,))
    return {"status": "DIJALANKAN", "hasil": hasil}


def _eksekusi(r):
    """Dipakai persetujuan sungguhan DAN simulasinya, supaya keduanya tidak pernah berbeda."""
    pengaju = {"name": r["pengaju"], "role": r["peran_pengaju"]}
    return erp.jalankan(r["aksi"], json.loads(r["data"]), pengaju, sudah=frozenset({"alur"}))


def a_simulasi(d, u):
    """Dampak sebuah pengajuan bila disetujui sekarang; tidak ada yang tersimpan."""
    aid = erp.whole(d.get("id"), 1, 2_000_000_000)
    r = v.sql("SELECT * FROM alur_ajuan WHERE id=%s AND tenant_id=%s AND status='MENUNGGU'", (aid, erp.TENANT)).fetchone()
    if not r:
        raise erp.Bad("pengajuan yang menunggu tidak ditemukan")
    return erp.simulasikan(lambda: _eksekusi(r))


def a_meja(d, u):
    """Meja keputusan: semua yang menunggu di kedua antrean beserta dampaknya, kas keluar terbesar di atas."""
    import vexra_v31_enterprise as ent  # enterprise dimuat setelah modul ini

    antre = [("alur", r["id"], r["aksi"], r["pengaju"], a_simulasi) for r in erp.all_(
        "SELECT id,aksi,pengaju FROM alur_ajuan WHERE tenant_id=%s AND status='MENUNGGU' ORDER BY id LIMIT 20", (erp.TENANT,))]
    antre += [("batas_nilai", r["id"], r["action"], r["maker"], ent.a_simulasi) for r in erp.all_(
        "SELECT id,action,maker FROM ent_approvals WHERE status='PENDING' ORDER BY id LIMIT 20")]
    hasil = []
    for antrean, aid, aksi, pengaju, simulasi in antre:
        try:
            dampak = simulasi({"id": aid}, u)
        except erp.Bad as e:
            dampak = {"bisa_dijalankan": False, "alasan": str(e)}
        kas = sum(b["kredit"] - b["debit"] for b in dampak.get("jurnal", []) if b["akun"] == "1000")
        hasil.append({"antrean": antrean, "id": aid, "aksi": aksi, "pengaju": pengaju, "kas_keluar": round(kas, 2), **dampak})
    return sorted(hasil, key=lambda x: -x["kas_keluar"])


def a_daftar(d, u):
    return [dict(r, nilai=erp.rm(r["nilai"])) for r in erp.all_(
        "SELECT id,aksi,nilai,rantai,pengaju,status FROM alur_ajuan WHERE tenant_id=%s ORDER BY id DESC LIMIT 100", (erp.TENANT,))]


def pasang() -> None:
    """Urutan terhadap modul lain ditentukan erp.TAHAP, bukan urutan pemasangan."""
    v._db.executescript(SKEMA)
    if "alur_aturan" in erp.API:
        return
    erp.daftarkan_aksi({"alur_aturan": ("owner", a_aturan), "alur_putus": ("self", a_putus), "alur_daftar": ("report", a_daftar),
                        "alur_simulasi": ("gl", a_simulasi),
                        "meja_keputusan": ("gl", a_meja)}, baca={"alur_daftar", "alur_simulasi", "meja_keputusan"})
    erp.kait_aksi("tahan", "alur", NILAI, tahan_alur)

