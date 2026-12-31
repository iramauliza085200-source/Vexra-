"""Pendapatan diterima di muka (IFRS 15) dan pemeriksa buku besar.

IFRS 15 par. 73-86: harga kontrak dibagi ke tiap kewajiban menurut harga jual berdiri sendiri (SSP).
par. 39-45: diakui sepanjang waktu (garis lurus per hari) atau pada satu titik (tanggal serah).
Metode BIAYA (input method, par. B18): kemajuan = biaya nyata / estimasi total biaya, selisih dibukukan kumulatif
(catch-up, bisa negatif saat estimasi naik). Kontrak merugi (IAS 37, metode BIAYA): provisi = rugi total - rugi yang sudah terasa lewat biaya, dijurnal 5650/2450.
Uang dalam sen; pembukuan hanya lewat erp.post. Kontrak dibayar penuh di muka. Tes: python test_akrual.py
"""

import secrets
from datetime import date, timedelta

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi
import vexra_v31_erp as erp
from vexra_v31_nexus import allocate

SKEMA = """
CREATE TABLE IF NOT EXISTS rev_kontrak(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, ref TEXT NOT NULL,
 pelanggan TEXT NOT NULL, total BIGINT NOT NULL CHECK(total>0), tanggal TEXT NOT NULL, oleh TEXT NOT NULL,
 UNIQUE(tenant_id, ref));
CREATE TABLE IF NOT EXISTS rev_kewajiban(id BIGSERIAL PRIMARY KEY, kontrak BIGINT NOT NULL REFERENCES rev_kontrak(id),
 nama TEXT NOT NULL, ssp BIGINT NOT NULL CHECK(ssp>0), alokasi BIGINT NOT NULL CHECK(alokasi>=0),
 mulai TEXT NOT NULL, akhir TEXT NOT NULL CHECK(akhir>=mulai),
 diakui BIGINT NOT NULL DEFAULT 0 CHECK(diakui>=0 AND diakui<=alokasi));
CREATE TABLE IF NOT EXISTS rev_biaya(tenant_id TEXT NOT NULL, kewajiban BIGINT NOT NULL REFERENCES rev_kewajiban(id),
 tanggal TEXT NOT NULL, biaya BIGINT NOT NULL CHECK(biaya>=0), estimasi BIGINT NOT NULL CHECK(estimasi>0),
 oleh TEXT NOT NULL, PRIMARY KEY(kewajiban, tanggal));
"""


def buat(ref: str, pelanggan: str, total: int, kewajiban: list, by: str, tanggal: str = "") -> int:
    """kewajiban: [(nama, ssp_sen, mulai, akhir)]; mulai == akhir berarti diakui pada satu titik."""
    tanggal = erp.day_of(tanggal) if tanggal else erp.today()
    if total <= 0 or not 1 <= len(kewajiban) <= 50 or tanggal > erp.today():
        raise erp.Bad("total, tanggal, atau jumlah kewajiban tidak sah")
    rinci = []
    for nama, ssp, mulai, akhir, *lain in kewajiban:
        metode = str(lain[0] if lain and lain[0] else "WAKTU").upper()
        if metode not in ("WAKTU", "BIAYA"):
            raise erp.Bad("metode: WAKTU atau BIAYA")
        mulai, akhir = erp.day_of(mulai), erp.day_of(akhir)
        if ssp <= 0 or akhir < mulai:
            raise erp.Bad("SSP harus positif dan tanggal akhir tidak boleh sebelum mulai")
        rinci.append((erp.text(nama, 80), ssp, mulai, akhir, metode))
    bagian = allocate(total, [x[1] for x in rinci])
    with v.tx():
        row = v.sql(
            "INSERT INTO rev_kontrak(tenant_id,ref,pelanggan,total,tanggal,oleh) VALUES(%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT DO NOTHING RETURNING id",
            (erp.TENANT, ref, pelanggan, total, tanggal, by),
        ).fetchone()
        if not row:
            raise erp.Bad(f"kontrak {ref} sudah ada")
        for (nama, ssp, mulai, akhir, metode), alokasi in zip(rinci, bagian):
            v.sql(
                "INSERT INTO rev_kewajiban(kontrak,nama,ssp,alokasi,mulai,akhir,metode) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (row[0], nama, ssp, alokasi, mulai, akhir, metode),
            )
        erp.post(tanggal, f"Uang muka kontrak {ref}", [("1000", total, 0), ("2400", 0, total)], f"rev:{row[0]}", by)
    return row[0]


def target(alokasi: int, mulai: str, akhir: str, per: str) -> int:
    """Pendapatan kumulatif yang sah sampai tanggal per (hari inklusif, sisa sen jatuh di hari terakhir)."""
    if per < mulai:
        return 0
    if per >= akhir:
        return alokasi
    if mulai == akhir:
        return 0
    a = date.fromisoformat(mulai)
    hari = (date.fromisoformat(akhir) - a).days + 1
    return alokasi * ((date.fromisoformat(per) - a).days + 1) // hari


def catat_biaya(kid: int, biaya: int, estimasi: int, tanggal: str, by: str) -> dict:
    """Biaya KUMULATIF sampai `tanggal` dan estimasi total terbaru."""
    tanggal = erp.day_of(tanggal) if tanggal else erp.today()
    if biaya < 0 or estimasi <= 0 or tanggal > erp.today():
        raise erp.Bad("biaya, estimasi, atau tanggal tidak sah")
    with v.tx():
        r = v.sql(
            "SELECT o.alokasi, o.diakui_per FROM rev_kewajiban o JOIN rev_kontrak k ON k.id=o.kontrak "
            "WHERE o.id=%s AND k.tenant_id=%s AND o.metode='BIAYA' FOR UPDATE OF o",
            (kid, erp.TENANT),
        ).fetchone()
        if not r:
            raise erp.Bad("kewajiban bermetode BIAYA tidak ditemukan")
        if tanggal < r[1]:
            raise erp.Bad(f"sudah diakui sampai {r[1]}; catat biaya pada tanggal itu atau sesudahnya")
        v.sql(
            "INSERT INTO rev_biaya VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (kewajiban,tanggal) "
            "DO UPDATE SET biaya=excluded.biaya, estimasi=excluded.estimasi, oleh=excluded.oleh",
            (erp.TENANT, kid, tanggal, biaya, estimasi, by),
        )
    return dict(kemajuan_persen=round(min(biaya, estimasi) * 100 / estimasi, 2), kontrak_merugi=estimasi > r[0])


def provisi_rugi(alokasi: int, biaya: int, estimasi: int) -> int:
    """Sisa rugi yang belum terjadi: (estimasi - harga) dikurangi (biaya - pendapatan diakui), tidak negatif."""
    diakui = alokasi * min(biaya, estimasi) // estimasi
    return max(0, estimasi - alokasi - max(0, biaya - diakui))


def akui(periode: str, by: str) -> int:
    """Akui pendapatan sampai akhir periode (tidak melewati hari ini). Aman diulang."""
    try:
        y, m = map(int, periode.split("-"))
        ujung = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).isoformat()
    except ValueError:
        raise erp.Bad("format periode harus YYYY-MM") from None
    if ujung[:7] != periode or periode > erp.today()[:7]:
        raise erp.Bad("periode tidak sah atau belum tiba")
    per, jumlah = min(ujung, erp.today()), 0
    with v.tx():
        for r in erp.all_(
            "SELECT o.*, k.ref FROM rev_kewajiban o JOIN rev_kontrak k ON k.id=o.kontrak "
            "WHERE k.tenant_id=%s AND (o.diakui<o.alokasi OR o.metode='BIAYA') ORDER BY o.id FOR UPDATE OF o",
            (erp.TENANT,),
        ):
            src = f"rev:{r['kontrak']}:{r['id']}:{per}"
            if r["metode"] == "BIAYA":
                b = v.sql(
                    "SELECT biaya, estimasi FROM rev_biaya WHERE kewajiban=%s AND tanggal<=%s ORDER BY tanggal DESC LIMIT 1",
                    (r["id"], per),
                ).fetchone()
                #  periode lebih lama dari pengakuan terakhir tidak boleh membalik angka yang lebih baru
                if not b or per < r["diakui_per"]:
                    continue
                selisih = r["alokasi"] * min(b[0], b[1]) // b[1] - r["diakui"]
                src += ":" + secrets.token_hex(6)  # kunci baris + kolom diakui yang menjaga idempotensi
                baru = provisi_rugi(r["alokasi"], b[0], b[1])
                ubah = baru - r["provisi"]
                if ubah:
                    tambah, lepas = max(ubah, 0), max(-ubah, 0)
                    erp.post(per, f"Provisi kontrak merugi {r['ref']} - {r['nama']}",
                             [("5650", tambah, lepas), ("2450", lepas, tambah)], "provisi:" + src, by)
                    v.sql("UPDATE rev_kewajiban SET provisi=%s, diakui_per=%s WHERE id=%s", (baru, per, r["id"]))
                if not selisih:
                    continue
            else:
                selisih = target(r["alokasi"], r["mulai"], r["akhir"], per) - r["diakui"]
                if selisih <= 0:
                    continue
            naik, turun = max(selisih, 0), max(-selisih, 0)
            erp.post(
                per,
                f"Pendapatan {r['ref']} - {r['nama']}",
                [("2400", naik, turun), ("4000", turun, naik)],
                src,
                by,
            )
            v.sql("UPDATE rev_kewajiban SET diakui=diakui+%s, diakui_per=%s WHERE id=%s", (selisih, per, r["id"]))
            jumlah += selisih
    return jumlah


def periksa() -> dict:
    """Invarian harian: tiap jurnal seimbang, tanpa baris yatim, buku pembantu cocok dengan akun 2400, 1100, dan 1110."""
    timpang = [
        r[0]
        for r in v.sql(
            "SELECT entry_id FROM gl_lines GROUP BY entry_id HAVING SUM(debit)<>SUM(credit) ORDER BY entry_id LIMIT 50"
        ).fetchall()
    ]
    yatim = v.sql(
        "SELECT COUNT(*) FROM gl_lines l LEFT JOIN gl_entries e ON e.id=l.entry_id WHERE e.id IS NULL"
    ).fetchone()[0]
    pembantu = v.sql(
        "SELECT COALESCE(SUM(o.alokasi-o.diakui),0) FROM rev_kewajiban o JOIN rev_kontrak k ON k.id=o.kontrak "
        "WHERE k.tenant_id=%s",
        (erp.TENANT,),
    ).fetchone()[0]
    buku = v.sql("SELECT COALESCE(SUM(credit-debit),0) FROM gl_lines WHERE account='2400'").fetchone()[0]
    piutang = v.sql("SELECT COALESCE(SUM(sisa),0) FROM ar_faktur WHERE tenant_id=%s", (erp.TENANT,)).fetchone()[0]
    kontrol = v.sql("SELECT COALESCE(SUM(debit-credit),0) FROM gl_lines WHERE account='1100'").fetchone()[0]
    serah = v.sql("SELECT COALESCE(SUM(dasar+pajak),0) FROM ar_serah WHERE tenant_id=%s AND faktur=''", (erp.TENANT,)).fetchone()[0]
    buku_serah = v.sql("SELECT COALESCE(SUM(debit-credit),0) FROM gl_lines WHERE account='1110'").fetchone()[0]
    provisi = v.sql(
        "SELECT COALESCE(SUM(o.provisi),0) FROM rev_kewajiban o JOIN rev_kontrak k ON k.id=o.kontrak WHERE k.tenant_id=%s",
        (erp.TENANT,),
    ).fetchone()[0]
    buku_provisi = v.sql("SELECT COALESCE(SUM(credit-debit),0) FROM gl_lines WHERE account='2450'").fetchone()[0]
    return dict(
        sehat=not timpang and not yatim and pembantu == buku and piutang == kontrol and provisi == buku_provisi and serah == buku_serah,
        selisih_provisi=erp.rm(int(buku_provisi) - int(provisi)),
        jurnal_timpang=timpang,
        baris_yatim=int(yatim),
        selisih_uang_muka=erp.rm(int(buku) - int(pembantu)),
        selisih_piutang=erp.rm(int(kontrol) - int(piutang)),
        selisih_belum_difaktur=erp.rm(int(buku_serah) - int(serah)),
    )


def a_baru(d, u):
    butir = d.get("kewajiban")
    if isinstance(butir, str):  # isian layar web: "Lisensi:800:2026-01-10:2026-01-10; Dukungan:400:..."
        butir = [dict(zip(("nama", "ssp", "mulai", "akhir", "metode"), map(str.strip, x.split(":")))) for x in butir.split(";") if x.strip()]
    if not isinstance(butir, list) or not all(isinstance(x, dict) for x in butir):
        raise erp.Bad("kewajiban harus daftar {nama, ssp, mulai, akhir}")
    k = [(x.get("nama"), erp.sen(x.get("ssp")), x.get("mulai"), x.get("akhir"), x.get("metode")) for x in butir]
    i = buat(
        erp.text(d.get("ref"), 60),
        erp.text(d.get("pelanggan"), 80),
        erp.sen(d.get("total")),
        k,
        u["name"],
        d.get("tanggal") or "",
    )
    return f"kontrak #{i} dicatat sebagai uang muka"


def a_akui(d, u):
    return dict(diakui=erp.rm(akui(str(d.get("periode", "")), u["name"])))


def a_daftar(d, u):
    return [
        dict(r, alokasi=erp.rm(r["alokasi"]), diakui=erp.rm(r["diakui"]), provisi=erp.rm(r["provisi"]))
        for r in erp.all_(
            "SELECT o.id,o.metode,k.ref,k.pelanggan,o.nama,o.alokasi,o.diakui,o.provisi,o.mulai,o.akhir FROM rev_kewajiban o "
            "JOIN rev_kontrak k ON k.id=o.kontrak WHERE k.tenant_id=%s ORDER BY o.id DESC LIMIT 100",
            (erp.TENANT,),
        )
    ]


AKSI = {
    "pendapatan_baru": ("gl", a_baru),
    "pendapatan_akui": ("gl", a_akui),
    "pendapatan_biaya": (
        "gl",
        lambda d, u: catat_biaya(
            erp.whole(d.get("id"), 1, 2_000_000_000), erp.sen(d.get("biaya")), erp.sen(d.get("estimasi")), d.get("tanggal") or "", u["name"]
        ),
    ),
    "pendapatan_daftar": ("gl", a_daftar),
    "buku_periksa": ("gl", lambda d, u: [periksa()]),
}


def pasang() -> None:
    v._db.executescript(SKEMA)
    migrasi.naik(v._db, "010_pendapatan_proyek")
    erp.daftarkan_aksi(AKSI, baca={"pendapatan_daftar", "buku_periksa"})

