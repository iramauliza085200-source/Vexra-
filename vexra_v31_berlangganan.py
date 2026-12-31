"""Langganan pelanggan (bukan langganan SaaS VEXRA): prorata harian, tagihan bulanan di belakang, MRR/ARR,
nilai seumur hidup pelanggan, dan komisi penjualan bertingkat.

Tagihan dibuat lewat vexra_v31_piutang.faktur (satu jalur piutang: plafon, PPN, jurnal). Nomor faktur
SUB-<id>-<periode> membuat penagihan aman diulang.
"""

import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_fondasi as fondasi
import vexra_v31_migrasi as migrasi
import vexra_v31_piutang as piutang
from vexra_v31_uang import desimal

SKEMA = """
CREATE TABLE IF NOT EXISTS sub_pelanggan(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, pelanggan TEXT NOT NULL, paket TEXT NOT NULL,
 harga BIGINT NOT NULL CHECK(harga>0), mulai TEXT NOT NULL, akhir TEXT, ppn TEXT NOT NULL DEFAULT '0', oleh TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS komisi_tingkat(tenant_id TEXT NOT NULL, batas BIGINT NOT NULL CHECK(batas>=0), tarif TEXT NOT NULL, PRIMARY KEY(tenant_id, batas));
CREATE TABLE IF NOT EXISTS komisi_jalan(tenant_id TEXT NOT NULL, sales TEXT NOT NULL, periode TEXT NOT NULL, dasar BIGINT NOT NULL,
 komisi BIGINT NOT NULL, status TEXT NOT NULL DEFAULT 'AKRUAL', PRIMARY KEY(tenant_id, sales, periode));
"""


def _bulan(periode: str) -> tuple:
    awal = date.fromisoformat(erp.day_of(f"{periode}-01"))
    return awal, awal.replace(day=calendar.monthrange(awal.year, awal.month)[1])


def prorata(harga: int, mulai: date, akhir, awal_bulan: date, akhir_bulan: date) -> int:
    """harga x hari_aktif / hari_dalam_bulan, setengah ke atas."""
    dari, sampai = max(mulai, awal_bulan), min(akhir or akhir_bulan, akhir_bulan)
    aktif = max(0, (sampai - dari).days + 1)
    return int((Decimal(harga) * aktif / akhir_bulan.day).to_integral_value(ROUND_HALF_UP))


def komisi_bertingkat(dasar: int, tingkat: list) -> int:
    """tingkat: [(batas_bawah_sen, tarif_persen)] progresif; dibulatkan sekali di akhir."""
    t = sorted(tingkat)
    total = Decimal(0)
    for i, (bawah, tarif) in enumerate(t):
        atas = t[i + 1][0] if i + 1 < len(t) else dasar
        total += max(0, min(dasar, atas) - bawah) * Decimal(tarif) / 100
    return int(total.to_integral_value(ROUND_HALF_UP))


def a_tambah(d, u):
    harga, mulai = erp.sen(d.get("harga")), erp.day_of(d.get("mulai") or erp.today())
    if not harga:
        raise erp.Bad("harga bulanan harus lebih dari 0")
    ppn = desimal(d.get("ppn") or 0)
    erp.pajak_sen(harga, ppn)  # memvalidasi rentang tarif
    sid = v.sql(
        "INSERT INTO sub_pelanggan(tenant_id,pelanggan,paket,harga,mulai,ppn,oleh,cabang) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (erp.TENANT, erp.text(d.get("pelanggan"), 80), erp.text(d.get("paket"), 80), harga, mulai, str(ppn), u["name"], fondasi.cabang_dokumen(d.get("cabang"), u["name"])),
    ).fetchone()[0]
    return {"id": sid}


def a_berhenti(d, u):
    akhir = erp.day_of(d.get("akhir") or erp.today())
    r = v.sql("UPDATE sub_pelanggan SET akhir=%s WHERE id=%s AND tenant_id=%s AND akhir IS NULL AND mulai<=%s RETURNING id",
              (akhir, erp.whole(d.get("id"), 1, 2_000_000_000), erp.TENANT, akhir)).fetchone()
    if not r:
        raise erp.Bad("langganan aktif tidak ditemukan atau tanggal akhir sebelum mulai")
    return "dihentikan"


def a_tagih(d, u):
    """Tagih satu bulan yang SUDAH selesai. Gagal per pelanggan (mis. plafon) dilaporkan, tidak disembunyikan."""
    periode = str(d.get("periode", ""))
    awal, akhir = _bulan(periode)
    if akhir.isoformat() >= erp.today():
        raise erp.Bad("penagihan di belakang: bulan itu belum selesai")
    dibuat, gagal = [], []
    for s in erp.all_("SELECT * FROM sub_pelanggan WHERE tenant_id=%s AND mulai<=%s AND (akhir IS NULL OR akhir>=%s) ORDER BY id",
                      (erp.TENANT, akhir.isoformat(), awal.isoformat())):
        nomor = f"SUB-{s['id']}-{periode}"
        if v.sql("SELECT 1 FROM ar_faktur WHERE tenant_id=%s AND nomor=%s", (erp.TENANT, nomor)).fetchone():
            continue
        nilai = prorata(s["harga"], date.fromisoformat(s["mulai"]), s["akhir"] and date.fromisoformat(s["akhir"]), awal, akhir)
        if not nilai:
            continue
        try:
            piutang.faktur(nomor, s["pelanggan"], nilai, ent.BASE, erp.today(),
                           (date.fromisoformat(erp.today()) + timedelta(days=14)).isoformat(), u["name"], ppn=s["ppn"], cabang=s["cabang"])
            dibuat.append(nomor)
        except erp.Bad as e:
            gagal.append(f"{nomor}: {e}")
    return {"dibuat": dibuat, "gagal": gagal}


def a_mrr(d, u):
    hari = erp.today()
    r = v.sql("SELECT COALESCE(SUM(harga),0), COUNT(*), COUNT(DISTINCT pelanggan) FROM sub_pelanggan "
              "WHERE tenant_id=%s AND mulai<=%s AND (akhir IS NULL OR akhir>=%s)", (erp.TENANT, hari, hari)).fetchone()
    return {"mrr": erp.rm(int(r[0])), "arr": erp.rm(int(r[0]) * 12), "langganan_aktif": r[1], "pelanggan": r[2]}


def a_ltv(d, u):
    """LTV = rata-rata nilai faktur x frekuensi per tahun x umur (tahun) x margin kotor %.
    Frekuensi dari rentang data nyata (minimal 90 hari). Umur dan margin adalah isian Anda, bukan tebakan."""
    nama = erp.text(d.get("pelanggan"), 80)
    umur, margin = desimal(d.get("umur_tahun")), desimal(d.get("margin_persen"))
    if not (0 < umur <= 50 and 0 <= margin <= 100):
        raise erp.Bad("umur_tahun 0-50, margin_persen 0-100")
    r = v.sql("SELECT COUNT(*), SUM(asing*kurs::numeric-pajak), MIN(tanggal) FROM ar_faktur WHERE tenant_id=%s AND pelanggan=%s",
              (erp.TENANT, nama)).fetchone()
    if not r[0]:
        raise erp.Bad("pelanggan belum punya faktur")
    rentang = max(90, (date.fromisoformat(erp.today()) - date.fromisoformat(r[2])).days + 1)
    aov = Decimal(r[1]) / r[0]
    freq = Decimal(r[0]) * 365 / rentang
    ltv = aov * freq * umur * margin / 100
    return {"pesanan": r[0], "rata_nilai": float(round(aov / 100, 2)), "frekuensi_per_tahun": float(round(freq, 2)),
            "ltv": float(round(ltv / 100, 2))}


def a_tingkat(d, u):
    tarif = desimal(d.get("tarif"))
    if not 0 <= tarif <= 100:
        raise erp.Bad("tarif 0-100 persen")
    v.sql("INSERT INTO komisi_tingkat VALUES(%s,%s,%s) ON CONFLICT (tenant_id,batas) DO UPDATE SET tarif=excluded.tarif",
          (erp.TENANT, erp.sen(d.get("batas", 0)), str(tarif)))
    return "tersimpan"


def a_komisi_hitung(d, u):
    """Dasar komisi = faktur (tanpa PPN) yang sudah LUNAS dan tanggalnya di periode itu."""
    sales, periode = erp.text(d.get("sales"), 40), str(d.get("periode", ""))
    awal, akhir = _bulan(periode)
    if akhir.isoformat() >= erp.today():
        raise erp.Bad("periode belum selesai")
    nomor = d.get("faktur")
    if isinstance(nomor, str):
        nomor = [x.strip() for x in nomor.split(",") if x.strip()]
    if not nomor:
        raise erp.Bad("daftar nomor faktur milik sales ini wajib diisi")
    nomor = sorted(set(map(str, nomor)))
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"komisi:{erp.TENANT}",))
        tingkat = [(r[0], Decimal(r[1])) for r in v.sql("SELECT batas,tarif FROM komisi_tingkat WHERE tenant_id=%s", (erp.TENANT,)).fetchall()]
        if not tingkat:
            raise erp.Bad("tingkat komisi belum diatur")
        dasar = 0
        for n in nomor:
            f = v.sql("SELECT sisa_asing,asing,kurs,pajak,tanggal FROM ar_faktur WHERE tenant_id=%s AND nomor=%s", (erp.TENANT, n)).fetchone()
            if not f or f["sisa_asing"] or not awal.isoformat() <= f["tanggal"] <= akhir.isoformat():
                raise erp.Bad(f"faktur {n}: tidak ada, belum lunas, atau di luar periode")
            if not v.sql("INSERT INTO komisi_faktur VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING faktur", (erp.TENANT, n, sales)).fetchone():
                raise erp.Bad(f"faktur {n} sudah pernah dikomisikan")
            dasar += int((f["asing"] * Decimal(f["kurs"])).to_integral_value(ROUND_HALF_UP)) - f["pajak"]
        komisi = komisi_bertingkat(dasar, tingkat)
        if not komisi:
            raise erp.Bad("komisi nol untuk dasar ini")
        if not v.sql("INSERT INTO komisi_jalan(tenant_id,sales,periode,dasar,komisi) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING sales",
                     (erp.TENANT, sales, periode, dasar, komisi)).fetchone():
            raise erp.Bad("komisi sales ini untuk periode itu sudah dihitung")
        erp.post(erp.today(), f"Akrual komisi {sales} {periode}", [("5350", komisi, 0), ("2160", 0, komisi)],
                 f"kom:{erp.TENANT}:{sales}:{periode}", u["name"])
    return {"dasar": erp.rm(dasar), "komisi": erp.rm(komisi)}


def a_komisi_bayar(d, u):
    sales, periode = erp.text(d.get("sales"), 40), str(d.get("periode", ""))
    if sales == u["name"]:
        raise erp.Bad("tidak boleh membayar komisi sendiri")
    with v.tx():
        r = v.sql("UPDATE komisi_jalan SET status='DIBAYAR' WHERE tenant_id=%s AND sales=%s AND periode=%s AND status='AKRUAL' RETURNING komisi",
                  (erp.TENANT, sales, periode)).fetchone()
        if not r:
            raise erp.Bad("tidak ada komisi terutang")
        erp.post(erp.today(), f"Bayar komisi {sales} {periode}", [("2160", r[0], 0), ("1000", 0, r[0])],
                 f"kombayar:{erp.TENANT}:{sales}:{periode}", u["name"])
    return {"dibayar": erp.rm(r[0])}


def a_daftar(d, u):
    return [dict(r, harga=erp.rm(r["harga"])) for r in
            erp.all_("SELECT id,pelanggan,paket,harga,mulai,akhir,ppn,cabang FROM sub_pelanggan WHERE tenant_id=%s ORDER BY id DESC LIMIT 200", (erp.TENANT,))]


def pasang() -> None:
    v._db.executescript(SKEMA + "CREATE TABLE IF NOT EXISTS komisi_faktur(tenant_id TEXT NOT NULL, faktur TEXT NOT NULL, sales TEXT NOT NULL, PRIMARY KEY(tenant_id, faktur));")
    migrasi.naik(v._db, "027_langganan_cabang")
    erp.daftarkan_aksi(
        {"sub_tambah": ("gl", a_tambah), "sub_berhenti": ("gl", a_berhenti), "sub_tagih": ("gl", a_tagih),
         "sub_daftar": ("report", a_daftar), "sub_mrr": ("report", a_mrr), "ltv": ("report", a_ltv),
         "komisi_tingkat": ("gl", a_tingkat), "komisi_hitung": ("gl", a_komisi_hitung), "komisi_bayar": ("gl", a_komisi_bayar)},
        baca={"sub_daftar", "sub_mrr", "ltv"},
    )

