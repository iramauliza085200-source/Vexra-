"""Aturan pajak bertanggal dan bea impor.

Rumus: berat volumetrik = P x L x T / pembagi (6000 cm3/kg: IATA TACT 3.9.4; 5000: kurir ekspres).
Bea impor = CIF x tarif; cukai = (CIF + bea) x tarif; pajak impor = (CIF + bea + cukai) x tarif
(urutan yang dipakai di Malaysia, lihat panduan bea DHL Express MY). Tarif SELALU diisi pengguna dari
tarif resmi per kode HS; tidak ada tarif bawaan. Tes: python test_blueprint_baru.py
"""

from decimal import Decimal, ROUND_HALF_UP

import vexra_v31_base as v
import vexra_v31_biaya_tiba as tiba
import vexra_v31_erp as erp
from vexra_v31_uang import desimal

JENIS = ("PPN", "WHT", "BEA", "CUKAI")

SKEMA = """
CREATE TABLE IF NOT EXISTS pajak_aturan(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, jenis TEXT NOT NULL,
 asal TEXT NOT NULL, tujuan TEXT NOT NULL, kategori TEXT NOT NULL, tarif TEXT NOT NULL, dari TEXT NOT NULL, sampai TEXT NOT NULL,
 sumber TEXT NOT NULL, oleh TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS impor_deklarasi(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, po_id BIGINT NOT NULL, nomor TEXT NOT NULL,
 hs TEXT NOT NULL, asal TEXT NOT NULL, incoterm TEXT NOT NULL, cif BIGINT NOT NULL, bea BIGINT NOT NULL, cukai BIGINT NOT NULL,
 pajak BIGINT NOT NULL, dikreditkan BIGINT NOT NULL, oleh TEXT NOT NULL, UNIQUE(tenant_id, nomor));
"""


def _bulat(x: Decimal) -> int:
    return int(x.to_integral_value(ROUND_HALF_UP))


def berat_tagih(panjang, lebar, tinggi, aktual, pembagi=6000) -> tuple:
    """(volumetrik_kg, kena_tagih_kg)."""
    p, l, t, a, d = map(desimal, (panjang, lebar, tinggi, aktual, pembagi))
    if min(p, l, t, d) <= 0 or a < 0:
        raise erp.Bad("ukuran harus positif")
    vol = (p * l * t / d).quantize(Decimal("0.001"), ROUND_HALF_UP)
    return vol, max(vol, a)


def cari_tarif(jenis: str, asal: str, tujuan: str, kategori: str, tanggal: str) -> Decimal:
    """Aturan yang berlaku pada tanggal itu. '*' = semua; yang paling spesifik menang."""
    r = v.sql(
        "SELECT tarif FROM pajak_aturan WHERE tenant_id=%s AND jenis=%s AND asal IN (%s,'*') AND tujuan IN (%s,'*') "
        "AND kategori IN (%s,'*') AND dari<=%s AND sampai>=%s "
        "ORDER BY (kategori<>'*') DESC, (asal<>'*') DESC, (tujuan<>'*') DESC, dari DESC LIMIT 1",
        (erp.TENANT, jenis, asal, tujuan, kategori, tanggal, tanggal),
    ).fetchone()
    if not r:
        raise erp.Bad(f"belum ada aturan {jenis} untuk {asal}->{tujuan} kategori {kategori} pada {tanggal}")
    return Decimal(r[0])


def hitung(nilai: int, tarif: Decimal, inklusif: bool) -> tuple:
    """(dasar, pajak, total) dalam sen; dasar + pajak == total selalu."""
    if inklusif:
        dasar = _bulat(nilai * Decimal(100) / (100 + tarif))
        return dasar, nilai - dasar, nilai
    pajak = erp.pajak_sen(nilai, tarif)
    return nilai, pajak, nilai + pajak


def _negara(x) -> str:
    s = str(x or "*").strip().upper()
    if s != "*" and not (len(s) == 2 and s.isalpha()):
        raise erp.Bad("negara: kode ISO 2 huruf atau *")
    return s


def a_aturan(d, u):
    jenis = str(d.get("jenis", "")).upper()
    if jenis not in JENIS:
        raise erp.Bad("jenis: " + ", ".join(JENIS))
    tarif = desimal(d.get("tarif"))
    if not 0 <= tarif <= 1000:
        raise erp.Bad("tarif persen di luar batas")
    dari, sampai = erp.day_of(d.get("dari")), erp.day_of(d.get("sampai") or "9999-12-31")
    if sampai < dari:
        raise erp.Bad("tanggal akhir sebelum tanggal mulai")
    kunci = (erp.TENANT, jenis, _negara(d.get("asal")), _negara(d.get("tujuan")), erp.text(d.get("kategori") or "*", 40).upper())
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", ("pajak:" + "|".join(kunci),))
        if v.sql(
            "SELECT 1 FROM pajak_aturan WHERE tenant_id=%s AND jenis=%s AND asal=%s AND tujuan=%s AND kategori=%s AND dari<=%s AND sampai>=%s",
            (*kunci, sampai, dari),
        ).fetchone():
            raise erp.Bad("periode bertumpang tindih dengan aturan lain; isi 'sampai' pada aturan lama")
        aid = v.sql(
            "INSERT INTO pajak_aturan(tenant_id,jenis,asal,tujuan,kategori,tarif,dari,sampai,sumber,oleh) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (*kunci, str(tarif), dari, sampai, erp.text(d.get("sumber"), 200), u["name"]),
        ).fetchone()[0]
    return {"id": aid}


def a_aturan_tutup(d, u):
    sampai = erp.day_of(d.get("sampai"))
    r = v.sql(
        "UPDATE pajak_aturan SET sampai=%s WHERE id=%s AND tenant_id=%s AND dari<=%s AND sampai>%s RETURNING id",
        (sampai, erp.whole(d.get("id"), 1, 2_000_000_000), erp.TENANT, sampai, sampai),
    ).fetchone()
    if not r:
        raise erp.Bad("aturan tidak ditemukan atau tanggal tidak mempersingkat masa berlakunya")
    return "ditutup"


def a_hitung(d, u):
    tanggal = erp.day_of(d.get("tanggal") or erp.today())
    tarif = cari_tarif(str(d.get("jenis", "PPN")).upper(), _negara(d.get("asal")), _negara(d.get("tujuan")),
                       str(d.get("kategori") or "*").upper(), tanggal)
    dasar, pajak, total = hitung(erp.sen(d.get("nilai")), tarif, str(d.get("inklusif", "")).lower() in ("1", "ya", "true"))
    return {"tarif_persen": str(tarif), "dasar": erp.rm(dasar), "pajak": erp.rm(pajak), "total": erp.rm(total)}


def a_berat(d, u):
    vol, tagih = berat_tagih(d.get("panjang"), d.get("lebar"), d.get("tinggi"), d.get("aktual"), d.get("pembagi") or 6000)
    return {"volumetrik_kg": str(vol), "berat_tagih_kg": str(tagih)}


def a_impor(d, u):
    """Deklarasi impor atas PO yang sudah diterima: bea + cukai masuk nilai persediaan; pajak impor masuk
    PPN masukan bila boleh dikreditkan, jika tidak ikut nilai persediaan (IAS 2 par. 11)."""
    po = erp.whole(d.get("po_id"), 1, 2_000_000_000)
    nomor, hs = erp.text(d.get("nomor"), 40).upper(), erp.text(d.get("hs"), 14).replace(".", "")
    if not hs.isdigit() or not 6 <= len(hs) <= 10:
        raise erp.Bad("kode HS: 6-10 angka")
    asal, incoterm = _negara(d.get("asal")), erp.text(d.get("incoterm"), 3).upper()
    if incoterm not in ("EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FAS", "FOB", "CFR", "CIF"):
        raise erp.Bad("incoterm tidak dikenal (Incoterms 2020)")
    cif = erp.sen(d.get("barang")) + erp.sen(d.get("asuransi", 0)) + erp.sen(d.get("ongkos_angkut", 0))
    if not cif:
        raise erp.Bad("nilai CIF harus lebih dari 0")
    tujuan, hari = _negara(d.get("tujuan")), erp.today()

    def tarif(jenis, wajib):
        if d.get(f"tarif_{jenis.lower()}") not in (None, ""):
            return desimal(d[f"tarif_{jenis.lower()}"])
        try:
            return cari_tarif(jenis, asal, tujuan, hs, hari)
        except erp.Bad:
            if wajib:
                raise
            return Decimal(0)

    bea = erp.pajak_sen(cif, tarif("BEA", True))
    cukai = erp.pajak_sen(cif + bea, tarif("CUKAI", False))
    pajak = erp.pajak_sen(cif + bea + cukai, tarif("PPN", True))
    kredit = str(d.get("dikreditkan", "")).lower() in ("1", "ya", "true")
    with v.tx():
        r = v.sql(
            "INSERT INTO impor_deklarasi(tenant_id,po_id,nomor,hs,asal,incoterm,cif,bea,cukai,pajak,dikreditkan,oleh) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (erp.TENANT, po, nomor, hs, asal, incoterm, cif, bea, cukai, pajak, int(kredit), u["name"]),
        ).fetchone()
        if not r:
            raise erp.Bad(f"deklarasi {nomor} sudah ada")
        kapital = bea + cukai + (0 if kredit else pajak)
        if kapital:
            tiba.catat(po, f"BEA-{nomor}", kapital, u["name"])
        if kredit and pajak:
            erp.post(hari, f"Pajak impor {nomor}", [("1500", pajak, 0), ("1000", 0, pajak)], f"impor:{erp.TENANT}:{nomor}", u["name"])
    return {"cif": erp.rm(cif), "bea": erp.rm(bea), "cukai": erp.rm(cukai), "pajak_impor": erp.rm(pajak), "masuk_biaya_persediaan": erp.rm(kapital)}


def a_daftar(d, u):
    return erp.all_("SELECT id,jenis,asal,tujuan,kategori,tarif,dari,sampai,sumber FROM pajak_aturan WHERE tenant_id=%s ORDER BY id DESC LIMIT 200", (erp.TENANT,))


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {"pajak_aturan": ("gl", a_aturan), "pajak_aturan_tutup": ("gl", a_aturan_tutup), "pajak_hitung": ("report", a_hitung),
         "pajak_daftar": ("report", a_daftar), "berat_tagih": ("inv", a_berat), "impor_catat": ("gl", a_impor)},
        baca={"pajak_hitung", "pajak_daftar", "berat_tagih"},
    )

