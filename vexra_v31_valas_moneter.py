"""Kas dan hutang valas (IAS 21): selisih terealisasi saat pelunasan, belum terealisasi saat revaluasi.

Piutang valas ada di vexra_v31_tutup_valas; di sini pos moneter lain. Nilai buku disimpan dalam mata uang
dasar; revaluasi dibalik sehari sesudahnya sehingga selisih tidak terhitung dua kali. Uang dalam sen.
"""

from datetime import date, timedelta
from decimal import Decimal

import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
from vexra_v31_piutang import _sen

AKUN = {"KAS": "1010", "HUTANG": "2050"}
LAWAN_HUTANG = ("1600", "5200", "5400")

SKEMA = """
CREATE TABLE IF NOT EXISTS valas_pos(tenant_id TEXT NOT NULL, ref TEXT NOT NULL, jenis TEXT NOT NULL, mata_uang TEXT NOT NULL,
 tanggal TEXT NOT NULL, PRIMARY KEY(tenant_id, ref));
CREATE TABLE IF NOT EXISTS valas_gerak(tenant_id TEXT NOT NULL, ref TEXT NOT NULL, bukti TEXT NOT NULL, asing BIGINT NOT NULL,
 buku BIGINT NOT NULL, tanggal TEXT NOT NULL, PRIMARY KEY(tenant_id, ref, bukti));
"""


def _saldo(ref: str, sampai: str = "9999") -> tuple:
    r = v.sql("SELECT COALESCE(SUM(asing),0), COALESCE(SUM(buku),0) FROM valas_gerak WHERE tenant_id=%s AND ref=%s AND tanggal<=%s",
              (erp.TENANT, ref, sampai)).fetchone()
    return int(r[0]), int(r[1])


def a_buka(d, u):
    jenis, ref = str(d.get("jenis", "")).upper(), erp.text(d.get("ref"), 40)
    if jenis not in AKUN:
        raise erp.Bad("jenis: KAS atau HUTANG")
    mu, asing = ent.cur_code(d.get("mata_uang")), erp.sen(d.get("jumlah"))
    if mu == ent.BASE or not asing:
        raise erp.Bad("mata uang harus asing dan jumlah > 0")
    hari = erp.day_of(d.get("tanggal") or erp.today())
    if hari > erp.today():
        raise erp.Bad("tanggal di masa depan")
    nilai = _sen(asing, ent.rate_of(mu, hari))
    lawan = "1000"
    if jenis == "HUTANG":
        lawan = str(d.get("akun_lawan") or "5200")
        if lawan not in LAWAN_HUTANG:
            raise erp.Bad("akun_lawan hutang: " + ", ".join(LAWAN_HUTANG))
    with v.tx():
        if not v.sql("INSERT INTO valas_pos VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING ref",
                     (erp.TENANT, ref, jenis, mu, hari)).fetchone():
            raise erp.Bad("ref sudah ada")
        v.sql("INSERT INTO valas_gerak VALUES(%s,%s,'buka',%s,%s,%s)", (erp.TENANT, ref, asing, nilai, hari))
        baris = [("1010", nilai, 0), ("1000", 0, nilai)] if jenis == "KAS" else [(lawan, nilai, 0), ("2050", 0, nilai)]
        erp.post(hari, f"Buka {jenis} valas {ref}", baris, f"valas:{erp.TENANT}:{ref}", u["name"])
    return {"nilai_buku": erp.rm(nilai)}


def a_lunas(d, u):
    """KAS: jual valas ke mata uang dasar. HUTANG: bayar. Selisih kurs masuk 4200/5500."""
    ref, bukti = erp.text(d.get("ref"), 40), erp.text(d.get("bukti"), 40)
    asing = erp.sen(d.get("jumlah"))
    hari = erp.day_of(d.get("tanggal") or erp.today())
    with v.tx():
        p = v.sql("SELECT * FROM valas_pos WHERE tenant_id=%s AND ref=%s FOR UPDATE", (erp.TENANT, ref)).fetchone()
        if not p:
            raise erp.Bad("pos valas tidak ditemukan")
        if v.sql("SELECT 1 FROM gl_entries WHERE src LIKE %s", (f"valasr:{erp.TENANT}:%",)).fetchone() and v.sql(
                "SELECT 1 FROM gl_entries WHERE src LIKE %s AND day>=%s", (f"valasr:{erp.TENANT}:%", hari)).fetchone():
            raise erp.Bad("tanggal sudah direvaluasi; pakai tanggal sesudahnya")
        sisa, buku = _saldo(ref)
        if not 0 < asing <= sisa or not p["tanggal"] <= hari <= erp.today():
            raise erp.Bad("jumlah melebihi sisa atau tanggal tidak sah")
        lepas = buku if asing == sisa else buku * asing // sisa
        kas = _sen(asing, ent.rate_of(p["mata_uang"], hari))
        if not v.sql("INSERT INTO valas_gerak VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING ref",
                     (erp.TENANT, ref, bukti, -asing, -lepas, hari)).fetchone():
            raise erp.Bad("bukti sudah dipakai")
        beda = kas - lepas if p["jenis"] == "KAS" else lepas - kas
        baris = [("1000", kas, 0), ("1010", 0, lepas)] if p["jenis"] == "KAS" else [("2050", lepas, 0), ("1000", 0, kas)]
        baris += [("5500", max(-beda, 0), 0), ("4200", 0, max(beda, 0))]
        erp.post(hari, f"Pelunasan valas {ref} {bukti}", baris, f"valasb:{erp.TENANT}:{ref}:{bukti}", u["name"])
    return {"selisih_kurs": erp.rm(abs(beda)), "laba": beda >= 0}


def a_reval(d, u):
    t = date.fromisoformat(erp.day_of(d.get("tanggal")))
    tanggal, besok = t.isoformat(), (t + timedelta(days=1)).isoformat()
    if tanggal >= erp.today():
        raise erp.Bad("revaluasi hanya untuk tanggal yang sudah lewat")
    total = 0
    with v.tx():
        pos = v.sql("SELECT * FROM valas_pos WHERE tenant_id=%s AND tanggal<=%s ORDER BY ref FOR UPDATE", (erp.TENANT, tanggal)).fetchall()
        if v.sql("SELECT 1 FROM gl_entries WHERE src LIKE %s", (f"valasr:{erp.TENANT}:{tanggal}:%",)).fetchone():
            raise erp.Bad(f"revaluasi {tanggal} sudah dibukukan")
        for p in pos:
            sisa, buku = _saldo(p["ref"], tanggal)
            beda = _sen(sisa, ent.rate_of(p["mata_uang"], tanggal)) - buku
            if not beda:
                continue
            akun = AKUN[p["jenis"]]
            naik = beda > 0  # nilai dasar pos naik: laba untuk aset, rugi untuk hutang
            laba = naik if p["jenis"] == "KAS" else not naik
            n = abs(beda)
            debit_akun = naik if p["jenis"] == "KAS" else not naik
            lr = "4200" if laba else "5500"
            baris = [(akun, n, 0), (lr, 0, n)] if debit_akun else [(lr, n, 0), (akun, 0, n)]
            erp.post(tanggal, f"Revaluasi {p['ref']}", baris, f"valasr:{erp.TENANT}:{tanggal}:{p['ref']}", u["name"])
            erp.post(besok, f"Balik revaluasi {p['ref']}", [(a, c, db) for a, db, c in baris], f"valasrb:{erp.TENANT}:{tanggal}:{p['ref']}", u["name"])
            total += n if laba else -n
    return {"selisih_belum_terealisasi": erp.rm(total)}


def a_daftar(d, u):
    out = []
    for p in erp.all_("SELECT ref,jenis,mata_uang,tanggal FROM valas_pos WHERE tenant_id=%s ORDER BY ref LIMIT 200", (erp.TENANT,)):
        sisa, buku = _saldo(p["ref"])
        out.append(dict(p, sisa_asing=erp.rm(sisa), nilai_buku=erp.rm(buku)))
    return out


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"valas_buka": ("gl", a_buka), "valas_lunas": ("gl", a_lunas), "valas_reval": ("gl", a_reval),
                        "valas_daftar": ("report", a_daftar)}, baca={"valas_daftar"})

