"""Piutang dagang: faktur kredit, plafon, umur, pelunasan, dan selisih kurs terealisasi (IAS 21 par. 28).

Uang dalam sen (mata uang berdesimal dua). Faktur membukukan Dr 1100 / Cr 4000; faktur barang juga memotong stok dan membukukan HPP (Dr 5000 / Cr 1200).
Faktur gabungan: barang diserahkan dulu (Dr 1110 / Cr 4000, PPN dan HPP saat penyerahan), lalu semua penyerahan satu
pelanggan dalam satu bulan kalender ditagih dalam satu faktur (Dr 1100 / Cr 1110). Penyerahan belum ditagih ikut memakan plafon.
Acuan: PER-11/PJ/2025 Pasal 32 (faktur pajak gabungan paling lama akhir bulan penyerahan); IFRS 15 par. 105 dan 108
(hak tanpa syarat atas imbalan adalah piutang walau belum difakturkan).
Plafon dan umur memakai fungsi yang sudah ada (aura.credit_gate, titan.aging). Tes: python test_piutang.py
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_fondasi as fondasi
from vexra_v31_uang import desimal
from vexra_v31_aura import credit_gate, margin_guard
from vexra_v31_lokal import lantai
from vexra_v31_titan import aging

SKEMA = """
CREATE TABLE IF NOT EXISTS ar_plafon(tenant_id TEXT NOT NULL, pelanggan TEXT NOT NULL, batas BIGINT NOT NULL CHECK(batas>=0),
 oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, pelanggan));
CREATE TABLE IF NOT EXISTS ar_faktur(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, nomor TEXT NOT NULL,
 pelanggan TEXT NOT NULL, mata_uang TEXT NOT NULL, asing BIGINT NOT NULL CHECK(asing>0), kurs TEXT NOT NULL,
 sisa_asing BIGINT NOT NULL CHECK(sisa_asing>=0), sisa BIGINT NOT NULL CHECK(sisa>=0),
 tanggal TEXT NOT NULL, tempo TEXT NOT NULL CHECK(tempo>=tanggal), UNIQUE(tenant_id, nomor));
CREATE TABLE IF NOT EXISTS ar_bayar(tenant_id TEXT NOT NULL, ref TEXT NOT NULL, faktur BIGINT NOT NULL REFERENCES ar_faktur(id),
 asing BIGINT NOT NULL CHECK(asing>0), kas BIGINT NOT NULL, selisih BIGINT NOT NULL, tanggal TEXT NOT NULL,
 PRIMARY KEY(tenant_id, ref));
CREATE TABLE IF NOT EXISTS ar_rebate(tenant_id TEXT NOT NULL, faktur BIGINT NOT NULL REFERENCES ar_faktur(id),
 sen BIGINT NOT NULL CHECK(sen>=0), dibayar SMALLINT NOT NULL DEFAULT 0, oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, faktur));
CREATE TABLE IF NOT EXISTS ar_serah(tenant_id TEXT NOT NULL, surat_jalan TEXT NOT NULL, pelanggan TEXT NOT NULL, tanggal TEXT NOT NULL,
 dasar BIGINT NOT NULL CHECK(dasar>0), pajak BIGINT NOT NULL CHECK(pajak>=0), faktur TEXT NOT NULL DEFAULT '', PRIMARY KEY(tenant_id, surat_jalan));
"""


def _sen(asing: int, kurs: Decimal) -> int:
    return int((asing * kurs).to_integral_value(ROUND_HALF_UP))


def plafon(pelanggan: str, batas: int, by: str) -> None:
    if batas < 0:
        raise erp.Bad("plafon tidak boleh negatif")
    v.sql(
        "INSERT INTO ar_plafon VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id,pelanggan) DO UPDATE SET batas=excluded.batas, oleh=excluded.oleh",
        (erp.TENANT, pelanggan, batas, by),
    )


def belum_difaktur(pelanggan: str) -> int:
    """Nilai (sen, termasuk PPN) barang yang sudah diserahkan tetapi belum difakturkan."""
    return int(v.sql("SELECT COALESCE(SUM(dasar+pajak),0) FROM ar_serah WHERE tenant_id=%s AND pelanggan=%s AND faktur=''",
                     (erp.TENANT, pelanggan)).fetchone()[0])


def _jaga_plafon(pelanggan: str, nilai: int) -> None:
    """Panggil di dalam transaksi. Baris plafon dikunci: dua penjualan serentak tidak bisa sama-sama lolos."""
    p = v.sql("SELECT batas FROM ar_plafon WHERE tenant_id=%s AND pelanggan=%s FOR UPDATE", (erp.TENANT, pelanggan)).fetchone()
    if not p:
        raise erp.Bad("plafon kredit pelanggan belum ditetapkan")
    r = v.sql(
        "SELECT COALESCE(SUM(sisa),0), MIN(tempo) FROM ar_faktur WHERE tenant_id=%s AND pelanggan=%s AND sisa_asing>0",
        (erp.TENANT, pelanggan),
    ).fetchone()
    telat = max(0, (date.fromisoformat(erp.today()) - date.fromisoformat(r[1])).days) if r[1] else 0
    hasil = credit_gate(p[0], int(r[0]) + belum_difaktur(pelanggan), nilai, telat)
    if hasil != "BOLEH":
        raise erp.Bad(f"faktur ditolak: {hasil}")


def _keluar_barang(dokumen: str, keterangan: str, barang: tuple, dasar: int, margin_tambah: int, by: str, cabang: str = "") -> list:
    """Keluarkan stok dan kembalikan baris HPP. dokumen = kunci asal lot untuk retur (pesanan pada RMA)."""
    import vexra_v31_varian as varian
    grade, qty, *sku = barang
    sku = varian.wajib(erp.TENANT, grade, sku[0] if sku else "")
    v.sql("SELECT set_config('vexra.ref', %s, true)", (f"jual:{dokumen}",))
    erp.move(grade, -qty, keterangan, by, cabang, sku=sku)  # mengunci baris stok; menolak bila kurang
    hpp = round(qty * erp.hpp(grade, cabang))
    #  lantai margin yang sama dengan mesin bot (satu sumber), diperiksa sebelum dibukukan
    if margin_guard(dasar + margin_tambah, hpp, dasar + margin_tambah, 0, lantai(erp.TENANT), 100)[0] != "AMAN":
        raise erp.Bad("faktur ditolak: margin di bawah lantai")
    return [("5000", hpp, 0), ("1200", 0, hpp)]


def serah(surat_jalan: str, pelanggan: str, dasar: int, tanggal: str, by: str, barang: tuple, ppn=0, cabang: str = "") -> None:
    """Penyerahan barang yang akan ditagih lewat faktur gabungan."""
    if dasar <= 0:
        raise erp.Bad("nilai penyerahan tidak sah")
    with v.tx():
        pajak = erp.pajak_sen(dasar, ppn)
        _jaga_plafon(pelanggan, dasar + pajak)
        v.sql("INSERT INTO ar_serah(tenant_id,surat_jalan,pelanggan,tanggal,dasar,pajak,cabang) VALUES(%s,%s,%s,%s,%s,%s,%s)",
              (erp.TENANT, surat_jalan, pelanggan, tanggal, dasar, pajak, cabang))
        baris = [("1110", dasar + pajak, 0), ("4000", 0, dasar), ("2200", 0, pajak)]
        baris += _keluar_barang(surat_jalan, f"Surat jalan {surat_jalan}", barang, dasar, 0, by, cabang)
        erp.post(tanggal, f"Penyerahan {surat_jalan}", baris, f"serah:{erp.TENANT}:{surat_jalan}", by, cabang=cabang)


def gabung(nomor: str, pelanggan: str, bulan: str, tempo: str, by: str, cabang: str = "") -> dict:
    """Satu faktur untuk semua penyerahan belum ditagih milik satu pelanggan dalam bulan 'YYYY-MM'."""
    awal = erp.day_of(f"{bulan}-01")
    hari, tempo = erp.today(), erp.day_of(tempo)
    if awal > hari:
        raise erp.Bad("bulan belum berjalan")
    with v.tx():
        v.sql("SELECT 1 FROM ar_plafon WHERE tenant_id=%s AND pelanggan=%s FOR UPDATE", (erp.TENANT, pelanggan))
        saring, arg = (" AND cabang=%s", (cabang,)) if cabang else ("", ())
        rows = v.sql("SELECT surat_jalan,dasar,pajak,cabang FROM ar_serah WHERE tenant_id=%s AND pelanggan=%s AND faktur='' "  # nosec B608
                     f"AND tanggal LIKE %s{saring} ORDER BY surat_jalan FOR UPDATE",
                     (erp.TENANT, pelanggan, awal[:7] + "-%", *arg)).fetchall()
        if len({r["cabang"] for r in rows}) > 1:
            raise erp.Bad("penyerahan berasal dari beberapa cabang: isi cabang")
        cabang = rows[0]["cabang"] if rows else cabang
        if not rows:
            raise erp.Bad("tidak ada penyerahan belum ditagih pada bulan itu")
        #  bertanggal akhir bulan penyerahan, atau hari ini bila bulan itu masih berjalan
        akhir = (date.fromisoformat(awal) + timedelta(31)).replace(day=1) - timedelta(1)
        tanggal = min(hari, akhir.isoformat())
        if tempo < tanggal:
            raise erp.Bad("tempo sebelum tanggal faktur")
        pajak = sum(int(r["pajak"]) for r in rows)
        nilai = sum(int(r["dasar"]) for r in rows) + pajak
        row = v.sql(
            "INSERT INTO ar_faktur(tenant_id,nomor,pelanggan,mata_uang,asing,kurs,sisa_asing,sisa,tanggal,tempo,pajak,cabang) "
            "VALUES(%s,%s,%s,%s,%s,'1',%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (erp.TENANT, nomor, pelanggan, ent.BASE, nilai, nilai, nilai, tanggal, tempo, pajak, cabang),
        ).fetchone()
        if not row:
            raise erp.Bad(f"faktur {nomor} sudah ada")
        for r in rows:
            v.sql("UPDATE ar_serah SET faktur=%s WHERE tenant_id=%s AND surat_jalan=%s", (nomor, erp.TENANT, r["surat_jalan"]))
        erp.post(tanggal, f"Faktur gabungan {nomor}", [("1100", nilai, 0), ("1110", 0, nilai)], f"ar:{row[0]}", by, cabang=cabang)
    return {"faktur": nomor, "tanggal": tanggal, "nilai": erp.rm(nilai), "surat_jalan": [r["surat_jalan"] for r in rows],
            #  dibuat sesudah akhir bulan penyerahan = melewati batas PER-11/PJ/2025 bila penjualannya ber-PPN Indonesia
            "lewat_batas": hari > akhir.isoformat()}


def faktur(
    nomor: str, pelanggan: str, asing: int, mata_uang: str, tanggal: str, tempo: str, by: str, barang: tuple | None = None, ppn=0, margin_tambah: int = 0,
    cabang: str = ""
) -> int:
    """barang: (grade, qty) untuk penjualan barang; kosong untuk jasa."""
    tanggal, tempo = erp.day_of(tanggal), erp.day_of(tempo)
    if asing <= 0 or tempo < tanggal or tanggal > erp.today():
        raise erp.Bad("nilai atau tanggal faktur tidak sah")
    mu = ent.cur_code(mata_uang)
    with v.tx():
        kurs = ent.rate_of(mu, tanggal)
        #  asing = dasar kena pajak; yang ditagih = dasar + PPN (eksklusif)
        dasar = _sen(asing, kurs)
        asing += erp.pajak_sen(asing, ppn)
        nilai = _sen(asing, kurs)
        pajak = nilai - dasar
        _jaga_plafon(pelanggan, nilai)
        row = v.sql(
            "INSERT INTO ar_faktur(tenant_id,nomor,pelanggan,mata_uang,asing,kurs,sisa_asing,sisa,tanggal,tempo,pajak,cabang) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (erp.TENANT, nomor, pelanggan, mu, asing, str(kurs), asing, nilai, tanggal, tempo, pajak, cabang),
        ).fetchone()
        if not row:
            raise erp.Bad(f"faktur {nomor} sudah ada")
        baris = [("1100", nilai, 0), ("4000", 0, dasar), ("2200", 0, pajak)]
        if barang:
            baris += _keluar_barang(nomor, f"Faktur {nomor}", barang, dasar, margin_tambah, by, cabang)
        erp.post(tanggal, f"Faktur {nomor}", baris, f"ar:{row[0]}", by, cabang=cabang)
    return row[0]


def bayar(nomor: str, ref: str, asing: int, tanggal: str, by: str, akun: str = "1000") -> int:
    """Kembalikan selisih kurs dalam sen (positif = laba). Ref yang sama aman diulang."""
    tanggal = erp.day_of(tanggal)
    with v.tx():
        f = v.sql("SELECT * FROM ar_faktur WHERE tenant_id=%s AND nomor=%s FOR UPDATE", (erp.TENANT, nomor)).fetchone()
        if not f:
            raise erp.Bad("faktur tidak ditemukan")
        lama = v.sql("SELECT faktur,asing,selisih FROM ar_bayar WHERE tenant_id=%s AND ref=%s", (erp.TENANT, ref)).fetchone()
        if lama:
            if (lama[0], lama[1]) != (f["id"], asing):
                raise erp.Bad("ref pembayaran sudah dipakai")
            return lama[2]
        if not 0 < asing <= f["sisa_asing"] or not f["tanggal"] <= tanggal <= erp.today():
            raise erp.Bad("jumlah melebihi sisa, atau tanggal bayar tidak sah")
        #  pelunasan terakhir menghabiskan sisa buku, sehingga tidak ada sen tertinggal
        lepas = f["sisa"] if asing == f["sisa_asing"] else f["sisa"] * asing // f["sisa_asing"]
        kas = _sen(asing, ent.rate_of(f["mata_uang"], tanggal))
        beda = kas - lepas
        v.sql("INSERT INTO ar_bayar VALUES(%s,%s,%s,%s,%s,%s,%s)", (erp.TENANT, ref, f["id"], asing, kas, beda, tanggal))
        v.sql("UPDATE ar_faktur SET sisa_asing=sisa_asing-%s, sisa=sisa-%s WHERE id=%s", (asing, lepas, f["id"]))
        erp.post(
            tanggal,
            f"Pelunasan {nomor} {ref}",
            [(akun, kas, 0), ("5500", max(-beda, 0), 0), ("1100", 0, lepas), ("4200", 0, max(beda, 0))],
            f"arb:{erp.TENANT}:{ref}",
            by,
            cabang=f["cabang"],
        )
    return beda


def umur() -> dict:
    rows = v.sql("SELECT sisa,tempo FROM ar_faktur WHERE tenant_id=%s AND sisa>0", (erp.TENANT,)).fetchall()
    ember, _ = aging([(r[0], date.fromisoformat(r[1])) for r in rows], date.fromisoformat(erp.today()), None)
    return {k: erp.rm(n) for k, n in ember.items()}


def a_plafon(d, u):
    plafon(erp.text(d.get("pelanggan"), 80), erp.sen(d.get("batas")), u["name"])
    return "plafon disimpan"


def a_faktur(d, u):
    i = faktur(
        erp.text(d.get("nomor"), 60),
        erp.text(d.get("pelanggan"), 80),
        erp.sen(d.get("jumlah")),
        d.get("mata_uang") or ent.BASE,
        d.get("tanggal") or erp.today(),
        d.get("tempo"),
        u["name"],
        (erp.grade_of(d["grade"]), erp.whole(d.get("qty"))) if d.get("grade") else None,
        d.get("ppn"),
        cabang=fondasi.cabang_dokumen(d.get("cabang"), u["name"]),
    )
    return f"faktur #{i} dibukukan"


def a_bayar(d, u):
    beda = bayar(
        erp.text(d.get("nomor"), 60),
        erp.text(d.get("ref"), 80),
        erp.sen(d.get("jumlah")),
        d.get("tanggal") or erp.today(),
        u["name"],
    )
    return dict(selisih_kurs=erp.rm(beda))


def rebate(pelanggan: str, tarif, by: str) -> int:
    """Rebate = penjualan bersih LUNAS x tarif (%). Nota kredit dan PPN tidak dihitung; tiap faktur sekali."""
    persen = desimal(tarif)
    if not 0 < persen <= 50:
        raise erp.Bad("tarif rebate harus di atas 0 sampai 50 persen")
    with v.tx():
        rows = v.sql(
            "SELECT f.id, f.asing, f.kurs, f.pajak, COALESCE((SELECT SUM(b.kas-b.selisih) FROM ar_bayar b WHERE b.faktur=f.id),0), f.cabang"
            " FROM ar_faktur f WHERE f.tenant_id=%s AND f.pelanggan=%s AND f.sisa_asing=0"
            " AND NOT EXISTS(SELECT 1 FROM ar_rebate r WHERE r.tenant_id=f.tenant_id AND r.faktur=f.id) ORDER BY f.id FOR UPDATE",
            (erp.TENANT, pelanggan),
        ).fetchall()
        total = 0
        for f in rows:
            lunas = int(f[4])  # nilai buku yang benar-benar dibayar (nota kredit sudah di luar)
            bersih = lunas - lunas * f[3] // _sen(f[1], Decimal(f[2]))
            n = int((bersih * persen / 100).to_integral_value(ROUND_HALF_UP))
            v.sql("INSERT INTO ar_rebate(tenant_id,faktur,sen,oleh) VALUES(%s,%s,%s,%s)", (erp.TENANT, f[0], n, by))
            if n:
                erp.post(erp.today(), f"Rebate faktur #{f[0]}", [("4000", n, 0), ("2650", 0, n)], f"rebate:{erp.TENANT}:{f[0]}", by, cabang=f[5])
            total += n
    return total


def rebate_bayar(pelanggan: str, by: str) -> int:
    with v.tx():
        rows = v.sql(
            "SELECT r.faktur, r.sen, f.cabang FROM ar_rebate r JOIN ar_faktur f ON f.id=r.faktur"
            " WHERE r.tenant_id=%s AND f.pelanggan=%s AND r.dibayar=0 AND r.oleh<>%s FOR UPDATE OF r",
            (erp.TENANT, pelanggan, by),
        ).fetchall()
        for fid, n, cab in rows:
            v.sql("UPDATE ar_rebate SET dibayar=1 WHERE tenant_id=%s AND faktur=%s", (erp.TENANT, fid))
            if n:
                erp.post(erp.today(), f"Bayar rebate faktur #{fid}", [("2650", n, 0), ("1000", 0, n)], f"rebatepay:{erp.TENANT}:{fid}", by, cabang=cab)
    return sum(int(r[1]) for r in rows)


def a_daftar(d, u):
    return [
        dict(nomor=r[0], pelanggan=r[1], mata_uang=r[2], sisa_asing=erp.rm(r[3]), sisa=erp.rm(r[4]), tempo=r[5], cabang=r[6])
        for r in v.sql(
            "SELECT nomor,pelanggan,mata_uang,sisa_asing,sisa,tempo,cabang FROM ar_faktur WHERE tenant_id=%s ORDER BY id DESC LIMIT 100",
            (erp.TENANT,),
        ).fetchall()
    ]


AKSI = {
    "piutang_daftar": ("gl", a_daftar),
    "piutang_plafon": ("owner", a_plafon),
    "piutang_faktur": ("gl", a_faktur),
    "piutang_bayar": ("gl", a_bayar),
    "rebate_akui": ("gl", lambda d, u: dict(rebate=erp.rm(rebate(erp.text(d.get("pelanggan"), 80), d.get("tarif"), u["name"])))),
    "rebate_bayar": ("owner", lambda d, u: dict(dibayar=erp.rm(rebate_bayar(erp.text(d.get("pelanggan"), 80), u["name"])))),
    "piutang_umur": ("gl", lambda d, u: [umur()]),
}


def pasang() -> None:
    v._db.executescript(SKEMA)
    migrasi.naik(v._db, "009_piutang_pajak")
    migrasi.naik(v._db, "018_piutang_cabang")
    erp.daftarkan_aksi(AKSI, baca={"piutang_umur", "piutang_daftar"})

