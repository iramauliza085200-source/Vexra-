"""Biaya produksi: standard costing beserta selisih, produk sampingan, dan subkontrak (maklon).

Acuan: IAS 2 par. 21 (biaya standar boleh bila mendekati biaya; ditinjau berkala), par. 14 (produk sampingan diukur
pada nilai realisasi neto dan mengurangi biaya produk utama), par. 9 dan 12 (biaya konversi; barang titipan di vendor
tetap persediaan sendiri). Dipakai langsung oleh vexra_v31_operasi.a_wo_selesai.

Standar disusun dari data sistem (BOM, standar/HPP komponen, rute dan tarif pusat kerja); overhead, ukuran lot, dan
NRV diisi pemilik beserta dasarnya. Tes: python test_biaya_produksi.py
"""

import json
from decimal import Decimal as D, ROUND_HALF_UP

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS mfg_standar(tenant_id TEXT, kode TEXT, berlaku TEXT, bom BIGINT, komponen TEXT, bahan BIGINT,
 tenaga BIGINT, overhead BIGINT, dasar TEXT, oleh TEXT, PRIMARY KEY(tenant_id, kode, berlaku));
CREATE TABLE IF NOT EXISTS mfg_selisih(tenant_id TEXT, wo BIGINT, harga_bahan BIGINT, pakai_bahan BIGINT, tenaga BIGINT,
 overhead BIGINT, total BIGINT, PRIMARY KEY(tenant_id, wo));
CREATE TABLE IF NOT EXISTS mfg_samping(tenant_id TEXT, bom BIGINT, kode TEXT, qty BIGINT CHECK(qty>0), nrv BIGINT CHECK(nrv>=0),
 dasar TEXT, PRIMARY KEY(tenant_id, bom, kode));
CREATE TABLE IF NOT EXISTS mfg_titipan(tenant_id TEXT, wo BIGINT, kode TEXT, qty BIGINT, biaya DOUBLE PRECISION, vendor TEXT,
 PRIMARY KEY(tenant_id, wo, kode));
CREATE TABLE IF NOT EXISTS mfg_jasa(tenant_id TEXT, wo BIGINT, vendor TEXT, nilai BIGINT, oleh TEXT, dibayar TEXT DEFAULT '',
 PRIMARY KEY(tenant_id, wo));
"""


def _sen(x) -> int:
    return int(D(str(x)).to_integral_value(ROUND_HALF_UP))


def _id(x) -> int:
    return erp.whole(x, 1, 2_000_000_000)


def _dasar(x) -> str:
    s = str(x or "").strip()[:300]
    if len(s) < 10:
        raise erp.Bad("dasar/sumber angka wajib diisi (min. 10 huruf)")
    return s


def daftar_qty(teks) -> dict:
    """"A:2,B:1" -> {"A": 2, "B": 1}; nol diperbolehkan."""
    out = {}
    for bagian in filter(None, str(teks or "").split(",")):
        k, _, q = bagian.partition(":")
        out[erp.grade_of(k.strip())] = erp.whole(q.strip(), 0, 100_000_000)
    return out


def _bom(bom: int) -> tuple:
    h = v.sql("SELECT id,hasil FROM mfg_bom_headers WHERE id=%s AND tenant_id=%s", (bom, erp.TENANT)).fetchone()
    if not h:
        raise erp.Bad("BOM tidak ditemukan")
    komp = {r["kode"]: r["qty"] for r in erp.all_("SELECT kode,qty FROM mfg_bom_lines WHERE bom=%s ORDER BY kode", (bom,))}
    return h["hasil"], komp


def standar(kode: str) -> dict | None:
    r = v.sql(
        "SELECT * FROM mfg_standar WHERE tenant_id=%s AND kode=%s AND berlaku<=%s ORDER BY berlaku DESC LIMIT 1",
        (erp.TENANT, kode, erp.today()),
    ).fetchone()
    return dict(r) if r else None


def a_standar(d, u):
    bom, dasar = _id(d.get("bom")), _dasar(d.get("dasar"))
    lot, overhead = erp.whole(d.get("lot"), 1, 1_000_000), erp.sen(d.get("overhead", 0))
    berlaku = erp.day_of(d.get("berlaku") or erp.today())
    if berlaku < erp.today():
        raise erp.Bad("standar tidak boleh berlaku mundur")
    hasil, komp = _bom(bom)
    harga = {}
    for k in komp:
        s = standar(k)
        harga[k] = s["bahan"] + s["tenaga"] + s["overhead"] if s else _sen(erp.hpp(k))
    bahan = sum(q * harga[k] for k, q in komp.items())
    tenaga = _sen(sum(
        (D(r["setup"]) / lot + r["per_unit"]) * r["tarif_jam"] / 60
        for r in erp.all_(
            "SELECT o.setup,o.per_unit,p.tarif_jam FROM rute_operasi o JOIN rute_pusat p ON p.tenant_id=o.tenant_id "
            "AND p.kode=o.pusat WHERE o.tenant_id=%s AND o.bom=%s", (erp.TENANT, bom))
    ))
    #  standar bersih: kredit produk sampingan per unit (IAS 2 par. 14) mengurangi bahan
    bahan -= sum(r["qty"] * r["nrv"] for r in erp.all_("SELECT qty,nrv FROM mfg_samping WHERE tenant_id=%s AND bom=%s", (erp.TENANT, bom)))
    v.sql(
        "INSERT INTO mfg_standar VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,kode,berlaku) DO UPDATE SET "
        "bom=excluded.bom, komponen=excluded.komponen, bahan=excluded.bahan, tenaga=excluded.tenaga, "
        "overhead=excluded.overhead, dasar=excluded.dasar, oleh=excluded.oleh",
        (erp.TENANT, hasil, berlaku, bom, json.dumps(harga), bahan, tenaga, overhead, dasar, u["name"]),
    )
    return {"kode": hasil, "bahan": erp.rm(bahan), "tenaga": erp.rm(tenaga), "overhead": erp.rm(overhead),
            "total": erp.rm(bahan + tenaga + overhead)}


def a_samping(d, u):
    bom, kode = _id(d.get("bom")), erp.grade_of(d.get("kode"))
    hasil, komp = _bom(bom)
    if kode == hasil or kode in komp:
        raise erp.Bad("produk sampingan tidak boleh sama dengan produk utama atau komponen")
    v.sql(
        "INSERT INTO mfg_samping VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,bom,kode) "
        "DO UPDATE SET qty=excluded.qty, nrv=excluded.nrv, dasar=excluded.dasar",
        (erp.TENANT, bom, kode, erp.whole(d.get("qty")), erp.sen(d.get("nrv")), _dasar(d.get("dasar"))),
    )
    return "produk sampingan tersimpan"


def terima_samping(wo, baik: int, aktual, batas: float, oleh: str, lokasi: str = "") -> int:
    """Masukkan produk sampingan ke stok pada NRV; kembalikan nilainya (pengurang biaya produk utama)."""
    daftar = erp.all_("SELECT kode,qty,nrv FROM mfg_samping WHERE tenant_id=%s AND bom=%s ORDER BY kode", (erp.TENANT, wo["bom"]))
    nyata = daftar_qty(aktual)
    if set(nyata) - {r["kode"] for r in daftar}:
        raise erp.Bad("produk sampingan belum terdaftar pada BOM ini")
    jumlah = [(r["kode"], nyata.get(r["kode"], r["qty"] * baik), r["nrv"]) for r in daftar]
    nilai = sum(n * nrv for _, n, nrv in jumlah)
    if nilai > batas:
        raise erp.Bad("nilai produk sampingan melebihi biaya produksi")
    for kode, n, nrv in jumlah:
        if n:
            erp.terima_hpp(kode, n, nrv, wo["cabang"], lokasi)
            erp.move(kode, n, f"WO#{wo['id']} sampingan", oleh, wo["cabang"], lokasi)
    return nilai


def a_subkon_kirim(d, u):
    """Bahan keluar gudang ke vendor; nilainya tetap di persediaan (akun 1200)."""
    vendor = erp.text(d.get("vendor"), 80)
    with v.tx():
        w = v.sql("SELECT * FROM mfg_work_orders WHERE id=%s AND tenant_id=%s AND status='DIRENCANAKAN' FOR UPDATE",
                  (_id(d.get("id")), erp.TENANT)).fetchone()
        if not w:
            raise erp.Bad("WO terencana tidak ditemukan")
        if v.sql("SELECT 1 FROM rute_lapor WHERE tenant_id=%s AND wo=%s LIMIT 1", (erp.TENANT, w["id"])).fetchone():
            raise erp.Bad("WO sudah dikerjakan di pabrik sendiri")
        for k, q in _bom(w["bom"])[1].items():
            n = q * w["qty"]
            v.sql("INSERT INTO mfg_titipan VALUES(%s,%s,%s,%s,%s,%s)", (erp.TENANT, w["id"], k, n, erp.hpp(k, w["cabang"]), vendor))
            erp.move(k, -n, f"WO#{w['id']} titip {vendor}", u["name"], w["cabang"])
        v.sql("UPDATE mfg_work_orders SET status='DI_VENDOR' WHERE id=%s", (w["id"],))
    return "bahan dikirim ke vendor"


def titipan(wo: int) -> list:
    return erp.all_("SELECT kode,qty,biaya,vendor FROM mfg_titipan WHERE tenant_id=%s AND wo=%s ORDER BY kode", (erp.TENANT, wo))


def kembalikan(wo, kode: str, n: int, biaya: float, oleh: str, lokasi: str) -> None:
    erp.terima_hpp(kode, n, biaya, wo["cabang"], lokasi)
    erp.move(kode, n, f"WO#{wo['id']} sisa titipan", oleh, wo["cabang"], lokasi)


def a_subkon_batal(d, u):
    with v.tx():
        w = v.sql("SELECT * FROM mfg_work_orders WHERE id=%s AND tenant_id=%s AND status='DI_VENDOR' FOR UPDATE",
                  (_id(d.get("id")), erp.TENANT)).fetchone()
        if not w:
            raise erp.Bad("WO di vendor tidak ditemukan")
        for t in titipan(w["id"]):
            kembalikan(w, t["kode"], t["qty"], t["biaya"], u["name"], str(d.get("lokasi") or "").strip().upper())
        v.sql("DELETE FROM mfg_titipan WHERE tenant_id=%s AND wo=%s", (erp.TENANT, w["id"]))
        v.sql("UPDATE mfg_work_orders SET status='DIRENCANAKAN' WHERE id=%s", (w["id"],))
    return "titipan ditarik kembali"


def catat_jasa(wo: int, vendor: str, nilai: int, oleh: str) -> None:
    if not nilai:
        return
    v.sql("INSERT INTO mfg_jasa(tenant_id,wo,vendor,nilai,oleh) VALUES(%s,%s,%s,%s,%s)", (erp.TENANT, wo, vendor, nilai, oleh))
    erp.post(erp.today(), f"Jasa maklon WO#{wo}", [("1200", nilai, 0), ("2110", 0, nilai)], f"subkon:{erp.TENANT}:{wo}", oleh)


def a_subkon_bayar(d, u):
    with v.tx():
        j = v.sql("SELECT * FROM mfg_jasa WHERE tenant_id=%s AND wo=%s AND dibayar='' FOR UPDATE",
                  (erp.TENANT, _id(d.get("id")))).fetchone()
        if not j:
            raise erp.Bad("tagihan maklon terbuka tidak ditemukan")
        if j["oleh"] == u["name"]:
            raise erp.Bad("pencatat jasa tidak boleh membayarnya sendiri")
        erp.post(erp.today(), f"Bayar maklon WO#{j['wo']}", [("2110", j["nilai"], 0), ("1000", 0, j["nilai"])],
                 f"subkonbayar:{erp.TENANT}:{j['wo']}", u["name"])
        v.sql("UPDATE mfg_jasa SET dibayar=%s WHERE tenant_id=%s AND wo=%s", (erp.today(), erp.TENANT, j["wo"]))
    return "maklon dibayar"


def catat_selisih(wo, s: dict, pakai: list, baik: int, tenaga: int, overhead: int, nyata: float, oleh: str) -> int:
    """pakai = [(kode, qty nyata, biaya satuan nyata)]. Jurnal selisih; kembalikan total (positif = merugikan)."""
    std = json.loads(s["komponen"])
    komp = _bom(wo["bom"])[1]
    if set(komp) - set(std):
        raise erp.Bad("standar tidak cocok dengan BOM; tetapkan ulang standar")
    harga = _sen(sum(D(n) * (D(str(c)) - std[k]) for k, n, c in pakai))
    upah, ovh = tenaga - s["tenaga"] * baik, overhead - s["overhead"] * baik
    total = _sen(nyata - (s["bahan"] + s["tenaga"] + s["overhead"]) * baik)
    pemakaian = total - harga - upah - ovh
    v.sql("INSERT INTO mfg_selisih VALUES(%s,%s,%s,%s,%s,%s,%s)",
          (erp.TENANT, wo["id"], harga, pemakaian, upah, ovh, total))
    if total:
        baris = [("5020", total, 0), ("1200", 0, total)] if total > 0 else [("1200", -total, 0), ("5020", 0, -total)]
        erp.post(erp.today(), f"Selisih standar WO#{wo['id']}", baris, f"wovar:{erp.TENANT}:{wo['id']}", oleh)
    return total


def a_selisih(d, u):
    return erp.all_(
        "SELECT wo, harga_bahan/100.0::float AS harga_bahan, pakai_bahan/100.0::float AS pemakaian_bahan, "
        "tenaga/100.0::float AS tenaga, overhead/100.0::float AS overhead, total/100.0::float AS total "
        "FROM mfg_selisih WHERE tenant_id=%s ORDER BY wo DESC LIMIT 100", (erp.TENANT,))


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {"standar_tetapkan": ("gl", a_standar), "sampingan_set": ("inv", a_samping), "selisih_produksi": ("report", a_selisih),
         "subkon_kirim": ("inv", a_subkon_kirim), "subkon_batal": ("inv", a_subkon_batal), "subkon_bayar": ("gl", a_subkon_bayar)},
        baca={"selisih_produksi"},
    )

