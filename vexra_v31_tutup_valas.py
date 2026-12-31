"""Nota kredit piutang, revaluasi valas akhir periode, dan uji guncangan kurs.

IAS 21 par. 23(a): pos moneter valas dijabarkan dengan kurs penutup; par. 28: selisihnya masuk laba rugi.
https://www.ifrs.org/content/dam/ifrs/publications/html-standards/english/2022/issued/ias21.html
Revaluasi dibalik sehari sesudahnya, sehingga buku pembantu piutang tetap pada kurs faktur dan
selisih terealisasi saat pelunasan tidak terhitung dua kali. Uang dalam sen. Tes: python test_tutup_valas.py
"""

from datetime import date, timedelta
from decimal import Decimal

import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
from vexra_v31_piutang import _sen

SKEMA = """
CREATE TABLE IF NOT EXISTS ar_nota(tenant_id TEXT NOT NULL, ref TEXT NOT NULL,
 faktur BIGINT NOT NULL REFERENCES ar_faktur(id), asing BIGINT NOT NULL CHECK(asing>0),
 nilai BIGINT NOT NULL CHECK(nilai>=0), alasan TEXT NOT NULL, oleh TEXT NOT NULL, tanggal TEXT NOT NULL,
 PRIMARY KEY(tenant_id, ref));
"""


def nota_kredit(nomor: str, ref: str, asing: int, alasan: str, by: str, kembali: list | None = None) -> int:
    """Potongan harga pada kurs faktur (Dr 4000 / Cr 1100). Tidak mengembalikan stok. Ref sama aman diulang."""
    with v.tx():
        f = v.sql("SELECT * FROM ar_faktur WHERE tenant_id=%s AND nomor=%s FOR UPDATE", (erp.TENANT, nomor)).fetchone()
        if not f:
            raise erp.Bad("faktur tidak ditemukan")
        lama = v.sql("SELECT faktur,asing,nilai FROM ar_nota WHERE tenant_id=%s AND ref=%s", (erp.TENANT, ref)).fetchone()
        if lama:
            if (lama[0], lama[1]) != (f["id"], asing):
                raise erp.Bad("ref nota kredit sudah dipakai")
            return lama[2]
        if kembali:  # pengembalian uang: hanya penuh, faktur lunas, belum pernah dinotakan
            if f["sisa_asing"] or asing != f["asing"] or v.sql("SELECT 1 FROM ar_nota WHERE tenant_id=%s AND faktur=%s", (erp.TENANT, f["id"])).fetchone():
                raise erp.Bad("pengembalian penuh hanya untuk faktur lunas tanpa nota kredit")
        elif not 0 < asing <= f["sisa_asing"]:
            raise erp.Bad("nota kredit melebihi sisa faktur")
        if kembali:
            nilai = _sen(asing, Decimal(f["kurs"]))
        else:
            nilai = f["sisa"] if asing == f["sisa_asing"] else f["sisa"] * asing // f["sisa_asing"]
        pajak = nilai * f["pajak"] // _sen(f["asing"], Decimal(f["kurs"]))
        hari = erp.today()
        v.sql(
            "INSERT INTO ar_nota VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
            (erp.TENANT, ref, f["id"], asing, nilai, alasan, by, hari),
        )
        if not kembali:
            v.sql("UPDATE ar_faktur SET sisa_asing=sisa_asing-%s, sisa=sisa-%s WHERE id=%s", (asing, nilai, f["id"]))
        erp.post(hari, f"Nota kredit {ref} atas {nomor}", [("4000", nilai - pajak, 0), ("2200", pajak, 0), *[(a, 0, n) for a, n in (kembali or [("1100", nilai)])]], f"nk:{erp.TENANT}:{ref}", by, cabang=f["cabang"])
    return nilai


def revaluasi(tanggal: str, by: str) -> int:
    """Selisih belum terealisasi per `tanggal` (sen, positif = laba). Satu kali per tanggal."""
    d = date.fromisoformat(erp.day_of(tanggal))
    tanggal, besok = d.isoformat(), (d + timedelta(days=1)).isoformat()
    if tanggal >= erp.today():
        raise erp.Bad("revaluasi hanya untuk tanggal yang sudah lewat")
    src = f"reval:{erp.TENANT}:{tanggal}"
    with v.tx():
        #  kunci faktur agar pelunasan serentak tidak menggeser saldo yang sedang dihitung
        v.sql("SELECT id FROM ar_faktur WHERE tenant_id=%s FOR UPDATE", (erp.TENANT,)).fetchall()
        if v.sql("SELECT 1 FROM gl_entries WHERE src=%s OR starts_with(src,%s)", (src, src + ":")).fetchone():
            raise erp.Bad(f"revaluasi {tanggal} sudah dibukukan")
        rows = v.sql(
            "SELECT id,mata_uang,asing,kurs,cabang FROM ar_faktur WHERE tenant_id=%s AND tanggal<=%s AND mata_uang<>%s",
            (erp.TENANT, tanggal, ent.BASE),
        ).fetchall()
        per_cabang: dict = {}
        for f in rows:
            #  saldo per tanggal itu, bukan saldo hari ini
            b = v.sql(
                "SELECT COALESCE(SUM(asing),0), COALESCE(SUM(kas-selisih),0) FROM ar_bayar WHERE faktur=%s AND tanggal<=%s",
                (f["id"], tanggal),
            ).fetchone()
            n = v.sql(
                "SELECT COALESCE(SUM(asing),0), COALESCE(SUM(nilai),0) FROM ar_nota WHERE faktur=%s AND tanggal<=%s",
                (f["id"], tanggal),
            ).fetchone()
            sisa_asing = f["asing"] - int(b[0]) - int(n[0])
            if sisa_asing:
                buku = _sen(f["asing"], Decimal(f["kurs"])) - int(b[1]) - int(n[1])
                selisih = _sen(sisa_asing, ent.rate_of(f["mata_uang"], tanggal)) - buku
                per_cabang[f["cabang"]] = per_cabang.get(f["cabang"], 0) + selisih
        #  satu pasang jurnal per cabang, supaya laba rugi cabang ikut benar
        for cab, n in sorted(per_cabang.items()):
            if not n:
                continue
            laba, rugi = max(n, 0), max(-n, 0)
            kunci = f"{src}:{cab}" if cab else src
            erp.post(tanggal, f"Revaluasi valas {tanggal}", [("1100", laba, rugi), ("4200", 0, laba), ("5500", rugi, 0)], kunci, by, cabang=cab)
            erp.post(besok, f"Balik revaluasi {tanggal}", [("1100", rugi, laba), ("4200", laba, 0), ("5500", 0, rugi)], f"{kunci}:balik", by, cabang=cab)
    return sum(per_cabang.values())


def guncangan(persen: Decimal) -> dict:
    """Simulasi baca saja: dampak perubahan kurs `persen`% terhadap piutang valas terbuka."""
    if not persen.is_finite() or not -50 <= persen <= 50:
        raise erp.Bad("persen harus antara -50 dan 50")
    hasil: dict = {}
    for f in v.sql(
        "SELECT mata_uang,sisa_asing,sisa FROM ar_faktur WHERE tenant_id=%s AND sisa_asing>0 AND mata_uang<>%s",
        (erp.TENANT, ent.BASE),
    ).fetchall():
        kurs = ent.rate_of(f[0], erp.today()) * (1 + persen / 100)
        hasil[f[0]] = hasil.get(f[0], 0) + _sen(f[1], kurs) - f[2]
    return {k: erp.rm(n) for k, n in hasil.items()}


def a_nota(d, u):
    n = nota_kredit(
        erp.text(d.get("nomor"), 60),
        erp.text(d.get("ref"), 80),
        erp.sen(d.get("jumlah")),
        erp.text(d.get("alasan"), 200),
        u["name"],
    )
    return dict(nilai_buku=erp.rm(n))


AKSI = {
    "piutang_nota_kredit": ("owner", a_nota),
    "valas_revaluasi": ("owner", lambda d, u: dict(selisih=erp.rm(revaluasi(d.get("tanggal"), u["name"])))),
    "valas_guncangan": ("gl", lambda d, u: [guncangan(Decimal(str(d.get("persen", "-10"))))]),
}


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(AKSI, baca={"valas_guncangan"})

