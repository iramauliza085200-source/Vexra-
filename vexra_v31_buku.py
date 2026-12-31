"""Buku multi-GAAP, soft close, buku aset pajak (pajak tangguhan), dan netting antar-entitas.

Buku utama = IFRS. Buku LOCAL dan TAX = buku utama + jurnal penyesuaian di tabel terpisah, jadi buku utama
tidak pernah tercampur. IAS 12: liabilitas pajak tangguhan = (nilai buku - nilai pajak) x tarif.
"""

from decimal import Decimal, ROUND_HALF_UP

import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_netting as netting
from vexra_v31_aset import _akumulasi
from vexra_v31_uang import desimal

BUKU = ("LOCAL", "TAX")

SKEMA = """
CREATE TABLE IF NOT EXISTS gl_adj(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, buku TEXT NOT NULL, day TEXT NOT NULL,
 debit TEXT NOT NULL, kredit TEXT NOT NULL, sen BIGINT NOT NULL CHECK(sen>0), memo TEXT NOT NULL, oleh TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fa_pajak(tenant_id TEXT NOT NULL, asset_id BIGINT NOT NULL, awal TEXT NOT NULL, tahunan TEXT NOT NULL,
 tahun_mulai BIGINT NOT NULL, PRIMARY KEY(tenant_id, asset_id));
"""


def a_adj(d, u):
    buku, debit, kredit = str(d.get("buku", "")).upper(), str(d.get("debit")), str(d.get("credit"))
    if buku not in BUKU or debit not in erp.ACCOUNTS or kredit not in erp.ACCOUNTS or debit == kredit:
        raise erp.Bad("buku LOCAL/TAX dan dua akun sah yang berbeda")
    sen = erp.sen(d.get("amount"))
    if not sen:
        raise erp.Bad("jumlah > 0")
    hari = erp.day_of(d.get("day") or erp.today())
    if erp.closed(hari):
        raise erp.Bad("periode sudah ditutup")
    v.sql("INSERT INTO gl_adj(tenant_id,buku,day,debit,kredit,sen,memo,oleh) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
          (erp.TENANT, buku, hari, debit, kredit, sen, erp.text(d.get("memo"), 200), u["name"]))
    return "penyesuaian dicatat"


def neraca_saldo(buku: str, sampai: str) -> dict:
    saldo = erp.balances(to=sampai)
    if buku != "IFRS":
        for r in erp.all_("SELECT debit,kredit,sen FROM gl_adj WHERE tenant_id=%s AND buku=%s AND day<=%s", (erp.TENANT, buku, sampai)):
            saldo[r["debit"]] += r["sen"]
            saldo[r["kredit"]] -= r["sen"]
    return saldo


def a_neraca_buku(d, u):
    buku = str(d.get("buku", "IFRS")).upper()
    if buku not in ("IFRS", *BUKU):
        raise erp.Bad("buku: IFRS, LOCAL, TAX")
    s = neraca_saldo(buku, erp.day_of(d.get("sampai") or erp.today()))
    return [{"akun": a, "nama": erp.ACCOUNTS[a][0], "saldo": erp.rm(n)} for a, n in sorted(s.items()) if n]


def a_soft_tutup(d, u):
    periode = erp.day_of(f"{d.get('periode')}-01")[:7]
    if str(d.get("buka", "")).lower() == "ya":
        v.sql("DELETE FROM ent_soft WHERE period=%s", (periode,))
        return "soft close dibuka"
    v.sql("INSERT INTO ent_soft VALUES(%s,%s) ON CONFLICT DO NOTHING", (periode, u["name"]))
    return "soft close: jurnal manual periode ini hanya oleh owner"


def a_aset_pajak(d, u):
    """Capital allowance: awal% (initial) di tahun perolehan + tahunan% tiap tahun; tarif dari Anda."""
    aid = erp.whole(d.get("id"), 1, 2_000_000_000)
    awal, tahunan = desimal(d.get("awal")), desimal(d.get("tahunan"))
    if not (0 <= awal <= 100 and 0 < tahunan <= 100):
        raise erp.Bad("persen 0-100")
    a = v.sql("SELECT tanggal FROM fa_assets WHERE id=%s AND tenant_id=%s", (aid, erp.TENANT)).fetchone()
    if not a:
        raise erp.Bad("aset tidak ditemukan")
    v.sql("INSERT INTO fa_pajak VALUES(%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,asset_id) DO UPDATE SET awal=excluded.awal, tahunan=excluded.tahunan",
          (erp.TENANT, aid, str(awal), str(tahunan), int(a[0][:4])))
    return "buku pajak aset tersimpan"


def nilai_pajak(biaya: int, awal: Decimal, tahunan: Decimal, tahun_ke: int) -> int:
    pakai = biaya * (awal + tahunan * tahun_ke) / 100
    return max(0, biaya - int(pakai.to_integral_value(ROUND_HALF_UP)))


def a_pajak_tangguhan(d, u):
    """Posisi akhir TAHUN BERJALAN menurut penyusutan yang sudah dibukukan; laporan, tidak dijurnal."""
    tarif = desimal(d.get("tarif"))
    if not 0 <= tarif <= 100:
        raise erp.Bad("tarif 0-100")
    tahun, baris, total = int(erp.today()[:4]), [], 0
    for r in erp.all_("SELECT a.id,a.nama,a.biaya,a.tanggal,p.awal,p.tahunan FROM fa_assets a JOIN fa_pajak p ON p.asset_id=a.id AND p.tenant_id=a.tenant_id "
                      "WHERE a.tenant_id=%s AND a.status='AKTIF' ORDER BY a.id", (erp.TENANT,)):
        buku = r["biaya"] - _akumulasi(r["id"])
        pajak = nilai_pajak(r["biaya"], Decimal(r["awal"]), Decimal(r["tahunan"]), tahun - int(r["tanggal"][:4]) + 1)
        dtl = int(((buku - pajak) * tarif / 100).to_integral_value(ROUND_HALF_UP))
        total += dtl
        baris.append({"id": r["id"], "nama": r["nama"], "nilai_buku": erp.rm(buku), "nilai_pajak": erp.rm(pajak), "pajak_tangguhan": erp.rm(dtl)})
    return {"liabilitas_bersih": erp.rm(total), "baris": baris}


def a_netting_ic(d, u):
    """Selesaikan semua saldo antar-entitas: saling hapus di tiap entitas, sisanya lewat kas.
    Hanya bila semua entitas bersaldo memakai mata uang dasar dan posisi bersih total nol."""
    jalankan = str(d.get("jalankan", "")).lower() == "ya"
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"netting_ic:{erp.TENANT}",))
        unit = [("", ent.BASE)] + [(e["code"], e["currency"]) for e in erp.all_("SELECT code,currency FROM ent_entity ORDER BY code")]
        posisi = []
        for kode, mu in unit:
            s = erp.balances(entity=kode)
            piutang, hutang = s["1300"], -s["2300"]
            if not piutang and not hutang:
                continue
            if mu != ent.BASE:
                raise erp.Bad(f"entitas {kode} memakai {mu}: netting otomatis hanya untuk mata uang dasar")
            posisi.append((kode, piutang, hutang))
        if sum(p - h for _, p, h in posisi):
            raise erp.Bad("posisi antar-entitas tidak seimbang; periksa jurnal dulu")
        hasil = [{"entitas": k or "UTAMA", "piutang": erp.rm(p), "hutang": erp.rm(h), "kas": erp.rm(p - h)} for k, p, h in posisi]
        if jalankan and posisi:
            kunci = erp.text(d.get("kunci"), 40)
            for kode, p, h in posisi:
                if not erp.post(erp.today(), f"Netting antar-entitas {kunci}",
                                [("2300", h, 0), ("1000", max(p - h, 0), 0), ("1300", 0, p), ("1000", 0, max(h - p, 0))],
                                f"icnet:{erp.TENANT}:{kunci}:{kode}", u["name"], entity=kode):
                    raise erp.Bad("kunci netting sudah dipakai")
    transfer, _ = netting.transfer_dari_posisi({k or "UTAMA": p - h for k, p, h in posisi if p != h})
    kotor, bersih = sum(p for _, p, _ in posisi), sum(s for _, _, s in transfer)
    return {"dibukukan": bool(jalankan and posisi), "baris": hasil,
            "transfer": [{"dari": a, "ke": b, "jumlah": erp.rm(s)} for a, b, s in transfer],
            "dana_tidak_perlu_dikirim": erp.rm(kotor - bersih)}


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {"buku_adj": ("gl", a_adj), "buku_neraca": ("report", a_neraca_buku), "soft_tutup": ("owner", a_soft_tutup),
         "aset_pajak": ("gl", a_aset_pajak), "pajak_tangguhan": ("report", a_pajak_tangguhan), "netting_antar_entitas": ("gl", a_netting_ic)},
        baca={"buku_neraca", "pajak_tangguhan"},
    )

