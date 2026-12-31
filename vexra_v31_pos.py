"""Halaman /app/pos dan aksi kasir/gudang di server (pos_jual sinkron tepat satu kali lewat jalur faktur).

Void membalik lewat nota kredit dan modul stok; tutup kasir memakai modul kas laci.
"""

import calendar
import re
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi.responses import HTMLResponse

import vexra_v31_base as v
import vexra_v31_varian as varian
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_flash as flash
import vexra_v31_fondasi as fondasi
import vexra_v31_gudang as gudang
import vexra_v31_jual as jual
import vexra_v31_kas as kas
import vexra_v31_loyalti as loyalti
import vexra_v31_migrasi as migrasi
import vexra_v31_piutang as piutang
import vexra_v31_portal as portal
import vexra_v31_tutup_valas as tutup_valas

SKEMA = """
CREATE TABLE IF NOT EXISTS wms_seri(tenant_id TEXT NOT NULL, gtin TEXT NOT NULL, serial TEXT NOT NULL,
 keluar BOOLEAN NOT NULL DEFAULT FALSE, oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, gtin, serial));
CREATE TABLE IF NOT EXISTS prod_gtin(tenant_id TEXT NOT NULL, gtin TEXT NOT NULL, kode TEXT NOT NULL, sku TEXT NOT NULL DEFAULT '',
 PRIMARY KEY(tenant_id, gtin));
CREATE TABLE IF NOT EXISTS pos_atur(tenant_id TEXT PRIMARY KEY, pelanggan TEXT, ppn TEXT);
CREATE TABLE IF NOT EXISTS pos_nota(tenant_id TEXT, id TEXT, sidik TEXT, hasil TEXT, hari TEXT, total BIGINT, oleh TEXT,
 PRIMARY KEY(tenant_id, id));
CREATE TABLE IF NOT EXISTS pos_batal(tenant_id TEXT NOT NULL, id TEXT NOT NULL, alasan TEXT NOT NULL, oleh TEXT NOT NULL,
 hari TEXT NOT NULL, PRIMARY KEY(tenant_id, id));
"""
HALAMAN = Path(__file__).with_name("vexra_v31_pos.html")
MUNDUR_HARI = 30


def _atur() -> dict:
    r = v.sql("SELECT pelanggan,ppn FROM pos_atur WHERE tenant_id=%s", (erp.TENANT,)).fetchone()
    if not r:
        raise erp.Bad("POS belum diatur (pos_atur)")
    return dict(r)


def a_atur(d, u):
    pelanggan = erp.text(d.get("pelanggan"), 80)
    batas, ppn = erp.sen(d.get("batas")), str(d.get("ppn", "0"))
    erp.pajak_sen(0, ppn)  # validasi tarif
    if not batas:
        raise erp.Bad("batas per nota harus lebih dari 0")
    with v.tx():
        piutang.plafon(pelanggan, batas, u["name"])
        v.sql("INSERT INTO pos_atur VALUES(%s,%s,%s) ON CONFLICT (tenant_id) DO UPDATE SET "
              "pelanggan=excluded.pelanggan, ppn=excluded.ppn", (erp.TENANT, pelanggan, ppn))
    return "pengaturan POS tersimpan"


def gtin14(x) -> str:
    """GTIN-8/12/13/14 sah (cek digit mod 10 GS1), disimpan 14 digit sesuai anjuran GS1."""
    s = str(x or "").strip()
    if not (s.isascii() and s.isdigit() and len(s) in (8, 12, 13, 14)):
        raise erp.Bad("GTIN harus 8, 12, 13 atau 14 digit")
    g = s.zfill(14)
    if not int(g) or sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(g)) % 10:
        raise erp.Bad("cek digit GTIN salah")
    return g


def a_gtin_set(d, u):
    """Pasang barcode ke produk atau varian; kode kosong = lepas. GTIN terpakai tidak dipindah diam-diam."""
    import vexra_v31_varian as varian
    g, kode = gtin14(d.get("gtin")), str(d.get("kode") or "").strip()
    with v.tx():
        if not kode:
            v.sql("DELETE FROM prod_gtin WHERE tenant_id=%s AND gtin=%s", (erp.TENANT, g))
            return "barcode dilepas"
        kode = erp.grade_of(kode)
        sku = varian.wajib(erp.TENANT, kode, d.get("sku"))
        lama = v.sql("SELECT kode,sku FROM prod_gtin WHERE tenant_id=%s AND gtin=%s", (erp.TENANT, g)).fetchone()
        if lama and (lama[0], lama[1]) != (kode, sku):
            raise erp.Bad(f"GTIN sudah dipakai {lama[1] or lama[0]}; lepas dulu")
        v.sql("INSERT INTO prod_gtin VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING", (erp.TENANT, g, kode, sku))
    return {"gtin": g, "kode": kode, "sku": sku}


def a_gtin_daftar(d, u):
    return erp.all_("SELECT gtin,kode,sku FROM prod_gtin WHERE tenant_id=%s ORDER BY kode,sku LIMIT 5000", (erp.TENANT,))


def _flash(grade: str, harga: int, hari: str) -> tuple:
    """(harga flash sen, kode, sisa kuota, min_qty) dari tabel promos, dibatasi lantai margin; (harga, "", 0, 1) bila tidak ada."""
    awal = datetime.fromisoformat(hari).timestamp()
    r = v.sql("SELECT code,pct,quota-used,min_qty FROM promos WHERE tenant_id=%s AND grade=%s AND code=%s AND until>=%s AND quota>used",
              (erp.TENANT, grade, "FLASH" + grade, awal)).fetchone()
    if r:
        ruang = flash.ruang_pct(Decimal(harga) / 100, v.GRADES[grade]["cogs"], v.fpct(erp.TENANT))
        pct = min(Decimal(str(r[1])), Decimal(ruang) / 100)
        if pct > 0:
            return int((harga * (1 - pct)).quantize(Decimal(1))), r[0], int(r[2]), int(r[3])
    return harga, "", 0, 1


def _potong(harga: int, pct: Decimal) -> int:
    return int((harga * (1 - pct)).quantize(Decimal(1)))


def _fefo_aturan() -> list:
    """[(sisa hari maksimum, persen)] pilihan owner, urut dari yang paling mendesak. Kosong = mati."""
    teks = v.kv_get(f"pos_fefo:{erp.TENANT}")
    return sorted(tuple(map(int, x.split(":"))) for x in teks.split(",")) if teks else []


def a_fefo(d, u):
    try:
        aturan = [tuple(map(int, x.split(":"))) for x in str(d.get("aturan") or "").replace(" ", "").split(",") if x]
        sah = len(aturan) <= 5 and len({h for h, _ in aturan}) == len(aturan) and all(0 <= h <= 365 and 1 <= p <= 50 for h, p in aturan)
    except ValueError:
        sah = False
    if not sah:
        raise erp.Bad("format: sisa_hari:persen, mis. 30:10,14:20,7:30 (maks 5 tingkat, persen 1-50)")
    teks = ",".join(f"{h}:{p}" for h, p in sorted(aturan))
    v.kv_set(f"pos_fefo:{erp.TENANT}", teks)
    return {"fefo": teks}


def _fefo(grade: str, harga: int, hari: str, cabang: str) -> tuple:
    """(potongan pecahan, unit yang berhak) dari lot terdekat di cabang ini, dibatasi lantai margin."""
    aturan = _fefo_aturan()
    if not aturan or not harga:
        return Decimal(0), 0
    lot = v.sql("SELECT w.kedaluwarsa - %s::date, w.qty FROM wms_lot w JOIN wms_locations l ON l.tenant_id=w.tenant_id "
                "AND l.lokasi=w.lokasi WHERE w.tenant_id=%s AND w.kode=%s AND (%s='' OR l.cabang=%s) AND w.kedaluwarsa>=%s::date",
                (hari, erp.TENANT, grade, cabang, cabang, hari)).fetchall()
    if not lot:
        return Decimal(0), 0
    dekat = min(r[0] for r in lot)
    for batas, pct in aturan:
        if dekat <= batas:
            ruang = flash.ruang_pct(Decimal(harga) / 100, v.GRADES[grade]["cogs"], v.fpct(erp.TENANT))
            return Decimal(max(0, min(pct, ruang))) / 100, sum(int(r[1]) for r in lot if r[0] <= batas)
    return Decimal(0), 0


def _harga_kasir(pelanggan: str, grade: str, qty: int, hari: str, cabang: str):
    """Harga tampil di katalog: yang termurah antara daftar, FEFO, dan flash (tidak ditumpuk)."""
    daftar = jual.harga_daftar(pelanggan, grade, qty, hari)
    if not daftar:
        return daftar
    pct, dekat = _fefo(grade, daftar, hari, cabang)
    murah, _, _, min_qty = _flash(grade, daftar, hari)
    return min(daftar, _potong(daftar, pct) if qty <= dekat else daftar, murah if qty >= min_qty else daftar)


def a_katalog(d, u):
    import vexra_v31_varian as varian
    atur = _atur()
    cabang = fondasi.cabang_dokumen(d.get("cabang"), u["name"])
    barang = []
    for g in v.GRADES:
        tingkat = {r["min_qty"] for r in erp.all_("SELECT DISTINCT min_qty FROM dh_harga WHERE tenant_id=%s AND grade=%s",
                                                  (erp.TENANT, g))}
        dasar = jual.harga_daftar(atur["pelanggan"], g, min(tingkat)) if tingkat else 0
        pct, dekat = _fefo(g, dasar, erp.today(), cabang)
        titik = tingkat | ({dekat + 1} if pct and dekat else set())
        harga = [[n, h] for n in sorted(titik) if (h := _harga_kasir(atur["pelanggan"], g, n, erp.today(), cabang))]
        if harga:
            stok = gudang.bebas_milik(g, cabang)
            ragam = erp.all_("SELECT sku FROM ent_varian WHERE tenant_id=%s AND kode=%s ORDER BY sku", (erp.TENANT, g))
            nama = v.label(g)
            barang += [{"kode": g, "nama": f"{nama} {r['sku']}", "sku": r["sku"], "stok": min(stok, varian.bebas(erp.TENANT, r["sku"])), "harga": harga}
                       for r in ragam] or [{"kode": g, "nama": nama, "stok": stok, "harga": harga}]
    kamus = {}
    for r in erp.all_("SELECT gtin,kode,sku FROM prod_gtin WHERE tenant_id=%s", (erp.TENANT,)):
        kamus.setdefault((r["kode"], r["sku"]), []).append(r["gtin"])
    foto = portal.kategori()
    for b in barang:
        b["gtin"] = kamus.get((b["kode"], b.get("sku", "")), [])
        b["img"] = (foto.get(b["kode"]) or {}).get("gambar", "")
    return {"fefo": v.kv_get(f"pos_fefo:{erp.TENANT}"), "ppn": atur["ppn"], "cabang": cabang, "hari": erp.today(), "kasir": u["name"], "barang": barang}


def _baris(baris) -> list:
    if not isinstance(baris, list) or not 0 < len(baris) <= 50:
        raise erp.Bad("nota harus berisi 1 sampai 50 baris")
    out = [(erp.grade_of(b["kode"]), erp.whole(b["qty"]), erp.whole(b["harga"], 1, 10_000_000_000),
            *([str(b["sku"]).upper()] if b.get("sku") else [])) for b in baris]
    if len({(b[0], b[3:]) for b in out}) != len(out):
        raise erp.Bad("satu barang satu baris")
    return out


def _bagi(jumlah: int, bobot: list) -> list:
    """Bagi sen sebanding bobot tanpa sisa hilang."""
    total, lalu, acc, out = sum(bobot), 0, 0, []
    for b in bobot:
        acc += b
        kini = jumlah * acc // total
        out.append(kini - lalu)
        lalu = kini
    return out


def _susun(baris: list, ppn: str, potongan: int) -> tuple:
    """(dasar per baris sesudah potongan poin, nilai termasuk pajak per baris)."""
    kotor = [q * h for _, q, h, *_ in baris]
    potong = _bagi(potongan, kotor)
    if any(k - p <= 0 for k, p in zip(kotor, potong)):
        raise erp.Bad("potongan poin harus lebih kecil dari nilai belanja")
    dasar = [k - p for k, p in zip(kotor, potong)]
    return dasar, [n + erp.pajak_sen(n, ppn) for n in dasar]


def a_hitung(d, u):
    """Kutipan sebelum uang diterima: tidak menulis apa pun."""
    atur, baris = _atur(), _baris(d.get("baris"))
    poin, potongan = erp.whole(d.get("poin") or 0, 0, 10_000_000), 0
    with v.tx():
        if poin:
            a = loyalti.atur()
            if not a or poin > loyalti.saldo(loyalti.telp_sah(d.get("telp"))):
                raise erp.Bad("poin tidak cukup atau program belum diatur")
            potongan = poin * a["nilai_poin"]
        total = sum(_susun(baris, atur["ppn"], potongan)[1])
        voucher = min(loyalti.sisa_voucher(d.get("voucher")), total) if d.get("voucher") else 0
    return {"total": total, "potongan_poin": potongan, "voucher": voucher, "bayar": total - voucher}


def a_jual(d, u):
    try:
        nid = str(uuid.UUID(str(d.get("id"))))
    except ValueError:
        raise erp.Bad("id nota harus UUID") from None
    hari, baris = erp.day_of(d.get("hari")), _baris(d.get("baris"))
    akun = loyalti.akun_metode(d.get("metode"))
    telp = loyalti.telp_sah(d.get("telp")) if d.get("telp") else ""
    poin, kode = erp.whole(d.get("poin") or 0, 0, 10_000_000), str(d.get("voucher") or "").strip().upper()
    if poin and not telp:
        raise erp.Bad("tebus poin perlu nomor anggota")
    bagian = d.get("bagian") or {}
    if not isinstance(bagian, dict):
        raise erp.Bad("pembayaran terbagi tidak sah")
    bagian = {str(m).upper(): erp.whole(n, 1, 10_000_000_000) for m, n in bagian.items()}
    utama = str(d.get("metode") or "TUNAI").upper()
    if utama in bagian:
        raise erp.Bad("metode terbagi harus berbeda dari metode sisa")
    for m in bagian:
        loyalti.akun_metode(m)
    sidik = hashlib.sha256(json.dumps([hari, sorted(baris), akun, telp, poin, kode, *([str(d["cabang"])] if d.get("cabang") else []), *([sorted(bagian.items())] if bagian else [])]).encode()).hexdigest()
    with v.tx():
        lama = v.sql("SELECT sidik,hasil FROM pos_nota WHERE tenant_id=%s AND id=%s", (erp.TENANT, nid)).fetchone()
        if lama:
            if lama["sidik"] != sidik:
                raise erp.Bad("id nota sudah dipakai untuk isi berbeda")
            return {**json.loads(lama["hasil"]), "ulang": True}
        atur, kini = _atur(), date.fromisoformat(erp.today())
        if not kini - timedelta(MUNDUR_HARI) <= date.fromisoformat(hari) <= kini:
            raise erp.Bad(f"tanggal nota harus dalam {MUNDUR_HARI} hari terakhir")
        promo, diambil = {}, {}
        cabang = fondasi.cabang_dokumen(d.get("cabang"), u["name"])
        for g, q, harga, *_ in baris:
            daftar = jual.harga_daftar(atur["pelanggan"], g, q, hari)
            diambil[g] = diambil.get(g, 0) + q
            if daftar == harga:
                continue
            pct, dekat = _fefo(g, daftar, hari, cabang)
            if pct and diambil[g] <= dekat and _potong(daftar, pct) == harga:
                continue
            murah, kode_flash, sisa_kuota, min_qty = _flash(g, daftar, hari) if daftar else (None, "", 0, 1)
            if not kode_flash or murah != harga or q < min_qty:
                raise erp.Bad(f"harga {g} tidak sama dengan daftar harga tanggal {hari}")
            if not v.sql("UPDATE promos SET used=used+%s WHERE tenant_id=%s AND code=%s AND quota-used>=%s RETURNING 1",
                         (q, erp.TENANT, kode_flash, q)).fetchone():
                raise erp.Bad(f"kuota flash {g} tidak cukup (tadi tersisa {sisa_kuota})")
            promo[kode_flash] = promo.get(kode_flash, 0) + q
        potongan, akui = loyalti.tebus(telp, poin, nid, u["name"]) if poin else (0, 0)
        dasar, nilai = _susun(baris, atur["ppn"], potongan)
        sisa = min(loyalti.sisa_voucher(kode), sum(nilai)) if kode else 0
        if sisa:
            loyalti.pakai_voucher(kode, sisa)
        voucher, faktur = sisa, []
        tagih = sum(nilai) - voucher
        if bagian and sum(bagian.values()) >= tagih:
            raise erp.Bad("jumlah terbagi harus lebih kecil dari yang harus dibayar")
        bayar = {**bagian, utama: tagih - sum(bagian.values())}
        antre = dict(bayar)
        cabang = fondasi.cabang_dokumen(d.get("cabang"), u["name"])
        for i, ((g, q, _, *sku), n, total, tambah) in enumerate(zip(baris, dasar, nilai, _bagi(akui, dasar))):
            nomor = jual.dok.nomor("INV")
            piutang.faktur(nomor, atur["pelanggan"], n, ent.BASE, hari, hari, u["name"], (g, q, *sku), atur["ppn"], tambah, cabang)
            pakai = min(sisa, total)
            sisa -= pakai
            if pakai:
                piutang.bayar(nomor, f"pos:{nid}:{i}:v", pakai, hari, u["name"], "2430")
            kurang = total - pakai
            for m in antre:
                porsi = min(antre[m], kurang)
                if porsi:
                    ref = f"pos:{nid}:{i}" + (f":{m}" if bagian else "")
                    piutang.bayar(nomor, ref, porsi, hari, u["name"], loyalti.akun_metode(m))
                    antre[m] -= porsi
                    kurang -= porsi
            faktur.append(nomor)
        dapat = loyalti.peroleh(telp, sum(dasar), nid, u["name"]) if telp else 0
        hasil = {"faktur": faktur, "total": sum(nilai), "voucher": voucher, "poin_didapat": dapat,
                 "metode": utama, "bayar": bayar, "promo": promo,
                 "cabang": cabang, "baris": baris,
                 "voucher_sidik": loyalti._sidik(kode) if voucher else ""}
        v.sql("INSERT INTO pos_nota(tenant_id,id,sidik,hasil,hari,total,oleh,cabang) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
              (erp.TENANT, nid, sidik, json.dumps(hasil), hari, sum(nilai), u["name"], cabang))
    return hasil


def a_daftar(d, u):
    return erp.all_("SELECT n.id,n.hari,n.total/100.0::float AS total,n.oleh,n.hasil,b.oleh AS batal FROM pos_nota n "
                    "LEFT JOIN pos_batal b ON b.tenant_id=n.tenant_id AND b.id=n.id WHERE n.tenant_id=%s "
                    "ORDER BY n.hari DESC, n.id LIMIT 200", (erp.TENANT,))


def a_batal(d, u):
    """Void nota hari ini oleh orang kedua: uang, pajak, pendapatan, HPP, dan stok kembali. Semua atau tidak."""
    nid, alasan = erp.text(d.get("id"), 36), erp.text(d.get("alasan"), 200)
    with v.tx():
        n = v.sql("SELECT hasil,hari,oleh FROM pos_nota WHERE tenant_id=%s AND id=%s FOR UPDATE", (erp.TENANT, nid)).fetchone()
        if not n:
            raise erp.Bad("nota tidak ditemukan")
        if v.sql("SELECT 1 FROM pos_batal WHERE tenant_id=%s AND id=%s", (erp.TENANT, nid)).fetchone():
            raise erp.Bad("nota sudah di-void")
        if n["oleh"] == u["name"]:
            raise erp.Bad("kasir tidak boleh mem-void notanya sendiri")
        if n["hari"] != erp.today():
            raise erp.Bad("void hanya untuk nota hari ini; selebihnya lewat retur (RMA)")
        h = json.loads(n["hasil"])
        if "baris" not in h:
            raise erp.Bad("nota format lama: selesaikan lewat retur (RMA)")
        loyalti.batal(nid, u["name"])
        for kode_flash, q in h.get("promo", {}).items():
            v.sql("UPDATE promos SET used=GREATEST(used-%s,0) WHERE tenant_id=%s AND code=%s", (q, erp.TENANT, kode_flash))
        if h["voucher"]:
            loyalti.kembalikan_voucher(h["voucher_sidik"], h["voucher"])
        akun = loyalti.akun_metode(h["metode"])
        for i, ((g, q, _, *sku), nomor) in enumerate(zip(h["baris"], h["faktur"])):
            f = v.sql("SELECT id,asing FROM ar_faktur WHERE tenant_id=%s AND nomor=%s", (erp.TENANT, nomor)).fetchone()
            hpp = int(v.sql("SELECT COALESCE(SUM(l.credit),0) FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id "
                            "WHERE e.src=%s AND l.account='1200'", (f"ar:{f['id']}",)).fetchone()[0])
            bayar = v.sql("SELECT ref,kas FROM ar_bayar WHERE tenant_id=%s AND faktur=%s", (erp.TENANT, f["id"])).fetchall()
            tutup_valas.nota_kredit(nomor, f"void:{nid}:{i}", f["asing"], alasan, u["name"],
                                    kembali=[("2430" if r[0].endswith(":v") else loyalti.METODE.get(r[0].rsplit(":", 1)[-1], akun), r[1])
                                             for r in bayar])
            erp.terima_hpp(g, q, round(hpp / q), h["cabang"])
            v.sql("SELECT set_config('vexra.ref', %s, true)", (f"jual:{nomor}",))
            erp.move(g, q, f"Void {nomor}", u["name"], h["cabang"], sku=sku[0] if sku else "")
            erp.post(erp.today(), f"Void HPP {nomor}", [("1200", hpp, 0), ("5000", 0, hpp)], f"void:{erp.TENANT}:{nid}:{i}",
                     u["name"], cabang=h["cabang"])
        v.sql("INSERT INTO pos_batal VALUES(%s,%s,%s,%s,%s)", (erp.TENANT, nid, alasan, u["name"], erp.today()))
    return "nota di-void"


def a_tutup(d, u):
    """Hitung fisik laci. Pembukuan selisih lewat modul kas yang sama dengan perintah /kas tutup."""
    cab = fondasi.cabang_dokumen(d.get("cabang"), u["name"])
    r_kas = kas.tutup(erp.TENANT, erp.sen(d.get("fisik")), cab)
    per = {}
    for r in v.sql("SELECT n.hasil,n.total FROM pos_nota n LEFT JOIN pos_batal b ON b.tenant_id=n.tenant_id AND b.id=n.id "
                   "WHERE n.tenant_id=%s AND n.hari=%s AND n.cabang=%s AND b.id IS NULL", (erp.TENANT, erp.today(), cab)).fetchall():
        h = json.loads(r[0])
        for m, n in (h.get("bayar") or {h["metode"]: int(r[1]) - h.get("voucher", 0)}).items():
            x = per.setdefault(m, {"metode": m, "nota": 0, "total": 0})
            x["nota"] += 1
            x["total"] += n
    return {**r_kas, "penjualan": list(per.values())}


def a_analitik(d, u):
    """Omzet nota POS yang tidak di-void, dari buku nota server; cabang mengikuti hak pemakai."""
    hari = erp.whole(d.get("hari") or 30, 1, 366)
    cab = fondasi.cabang_dokumen(d.get("cabang"), u["name"])
    sejak = (date.fromisoformat(erp.today()) - timedelta(hari - 1)).isoformat()
    per_hari, metode, barang = {}, {}, {}
    for r in v.sql("SELECT n.hari,n.total,n.hasil FROM pos_nota n LEFT JOIN pos_batal b ON b.tenant_id=n.tenant_id AND b.id=n.id "
                   "WHERE n.tenant_id=%s AND n.cabang=%s AND n.hari>=%s AND b.id IS NULL", (erp.TENANT, cab, sejak)).fetchall():
        h = json.loads(r[2])
        per_hari[str(r[0])] = per_hari.get(str(r[0]), 0) + int(r[1])
        for m, n in (h.get("bayar") or {h["metode"]: int(r[1]) - h.get("voucher", 0)}).items():
            metode[m] = metode.get(m, 0) + n
        for g, q, *_ in h.get("baris", []):
            barang[g] = barang.get(g, 0) + q
    return {"nota_total": sum(per_hari.values()), "per_hari": sorted(per_hari.items()), "per_metode": metode,
            "terlaris": sorted(barang.items(), key=lambda x: -x[1])[:10]}


@erp.app.get("/app/pos")
async def halaman_pos():
    return HTMLResponse(HALAMAN.read_text(encoding="utf-8"), headers={**erp.HEAD, "Content-Security-Policy": erp._csp(HALAMAN)})


def jejak(kode: str, lot: str = "") -> list:
    """Letak lot di bin (termasuk dalam perjalanan), urut FEFO: untuk pemandu pick dan penarikan barang."""
    q = "SELECT lokasi,lot,kedaluwarsa::text AS kedaluwarsa,qty FROM wms_lot WHERE tenant_id=%s AND kode=%s"
    a = [erp.TENANT, kode]
    if lot:
        q, a = q + " AND lot=%s", a + [lot]
    return [dict(r) for r in erp.all_(q + " ORDER BY wms_lot.kedaluwarsa,lokasi", tuple(a))]


def a_radar_exp(d, u):
    """Unit yang diperkirakan kedaluwarsa sebelum terjual: simulasi FEFO dengan laju keluar 30 hari."""
    laju = {r["grade"]: r["n"] / 30 for r in erp.all_(
        "SELECT grade,SUM(qty)::bigint AS n FROM wms_pindah WHERE tenant_id=%s AND status='KELUAR' "
        "AND waktu > now() - interval '30 days' GROUP BY grade", (erp.TENANT,))}
    hari_ini, dipakai, hasil = date.fromisoformat(erp.today()), {}, []
    for r in erp.all_("SELECT kode,lot,kedaluwarsa,SUM(qty)::bigint AS qty FROM wms_lot WHERE tenant_id=%s AND "
                      "kedaluwarsa < DATE '9999-12-31' AND left(kode,4)<>'sku:' GROUP BY kode,lot,kedaluwarsa ORDER BY kode,kedaluwarsa,lot", (erp.TENANT,)):
        sisa = max(0, (r["kedaluwarsa"] - hari_ini).days + 1)
        bisa = min(r["qty"], max(0, int(laju.get(r["kode"], 0) * sisa) - dipakai.get(r["kode"], 0)))
        dipakai[r["kode"]] = dipakai.get(r["kode"], 0) + bisa
        if r["qty"] > bisa:
            hasil.append({"kode": r["kode"], "lot": r["lot"], "kedaluwarsa": r["kedaluwarsa"].isoformat(),
                          "hari": sisa, "berisiko": r["qty"] - bisa})
    return sorted(hasil, key=lambda x: (x["hari"], -x["berisiko"]))


def _baca(foto) -> list:
    """Semua barcode dalam satu foto, di server dengan ZXing-C++."""
    import base64
    import binascii
    import io

    import zxingcpp
    from PIL import Image

    s = str(foto or "")
    if not 0 < len(s) <= 1_900_000:
        raise erp.Bad("foto kosong atau terlalu besar")
    try:
        img = Image.open(io.BytesIO(base64.b64decode(s, validate=True)))
        if max(img.size) > 4096:
            raise erp.Bad("resolusi foto terlalu besar")
        hasil = zxingcpp.read_barcodes(img.convert("L"))
    except (binascii.Error, OSError):
        raise erp.Bad("foto tidak bisa dibaca")
    return [h.bytes.decode("utf-8", "replace") for h in hasil]


def a_baca_foto(d, u):
    """Barcode dari foto. Biasa: tepat satu. semua=1 (palet): semua label yang terbaca."""
    hasil = _baca(d.get("foto"))
    if d.get("semua"):
        return {"label": hasil}
    if len(hasil) != 1:
        raise erp.Bad("arahkan ke satu barcode saja, dekat dan terang")
    return {"data": hasil[0]}


def _palet(d, u):
    """Cocokkan label (satu daftar per foto) dengan PO. Identitas SSCC/serial mencegah hitung ganda antar foto."""
    p = v.sql("SELECT grade,qty,cabang FROM pos WHERE id=%s AND status='ORDERED'", (erp.whole(d.get("po")),)).fetchone()
    if not p or (u.get("cabang") and p[2] != u["cabang"]):
        raise erp.Bad("PO tidak ditemukan atau sudah diterima")
    foto = d.get("label")
    if not isinstance(foto, list) or not 1 <= len(foto) <= 12 or not all(isinstance(f, list) and len(f) <= 500 for f in foto):
        raise erp.Bad("kirim 1-12 foto berisi label")
    r = {"dipesan": p[1], "kode": p[0], "terbaca": 0, "ganda": 0, "basi": 0, "tanpa_id": 0, "asing": []}
    lihat, unit = {}, []
    for no, label in enumerate(foto):
        for x in label:
            x = str(x)[:200]
            if re.fullmatch(r"(\]C1)?\(?00\)?\d{18}", x):
                continue  # barcode SSCC terpisah: identitas karton, bukan isi
            try:
                g = gs1(x)
            except erp.Bad:
                g = {}
            k = g.get("gtin") and v.sql("SELECT kode,sku FROM prod_gtin WHERE tenant_id=%s AND gtin=%s", (erp.TENANT, g["gtin"])).fetchone()
            if not k or k[0] != p[0]:
                r["asing"].append(x[:60])
                continue
            kunci = g.get("sscc") or ("serial" in g and (g["gtin"], g["serial"]))
            if kunci:
                if kunci in lihat:
                    r["ganda"] += lihat[kunci] == no  # foto lain: sekadar tumpang tindih
                    continue
                lihat[kunci] = no
            else:
                r["tanpa_id"] += len(foto) > 1
            n = g.get("isi", 1)
            r["terbaca"] += n
            r["basi"] += n * (g.get("kedaluwarsa", "9999") < erp.today())
            unit.append((x, n, k[1]))
    r["selisih"] = r["terbaca"] - r["dipesan"]
    r["cocok"] = not (r["selisih"] or r["ganda"] or r["basi"] or r["tanpa_id"] or r["asing"])
    return r, unit


def a_hitung_palet(d, u):
    return _palet(d, u)[0]


def a_terima_palet(d, u):
    """Hitung ulang di server, terima PO, lalu taruh ke bin beserta lot/serial. Semua atau tidak sama sekali."""
    with v.tx():
        r, unit = _palet(d, u)
        if not r["cocok"]:
            raise erp.Bad("belum COCOK: barang tidak diterima")
        erp.po_receive(erp.whole(d.get("po")), False, u["name"], "")
        for x, n, sku in unit:
            if sku:  # stok varian naik bersama stok induk, lewat modul varian
                varian.a_varian_stok({"sku": sku, "qty": n}, u)
            a_scan_gudang({"data": x, "mode": "taruh", "lokasi": d.get("lokasi"), "qty": n}, u)
    return {**r, "diterima": True}


def a_lacak_lot(d, u):
    """Penarikan barang: letak lot sekarang dan nomor pesanan yang sudah menerimanya."""
    k = str(d.get("kode") or "")
    kode, lot = k[:80] if k.startswith("sku:") else erp.grade_of(k), erp.text(d.get("lot"), 20)
    return {"gudang": jejak(kode, lot), "terkirim": [dict(r) for r in erp.all_(
        "SELECT so_id,lot,SUM(qty)::bigint AS qty,MAX(waktu)::text AS waktu FROM wms_lot_keluar "
        "WHERE tenant_id=%s AND kode=%s AND lot=%s GROUP BY so_id,lot ORDER BY so_id", (erp.TENANT, kode, lot))]}


def gs1(x, kini=None) -> dict:
    """Urai element string GS1 AI 00/01/02/10/17/21/37 (GS1 General Specifications bab 3 dan 7); GTIN polos juga diterima."""
    s = re.sub(r"^\][A-Za-z]\d", "", str(x or "").strip()).lstrip("\x1d")
    if re.fullmatch(r"\d{8}|\d{12,14}", s):
        return {"gtin": gtin14(s)}
    s = re.sub(r"\((00|01|02|10|17|21|37)\)", "\x1d\\1", s).lstrip("\x1d")
    hasil = {}
    while s:
        ai = s[:2]
        if ai in ("00", "01", "02", "17"):
            n = {"00": 18, "01": 14, "02": 14, "17": 6}[ai]
            isi, s = s[2:2 + n], s[2 + n:].lstrip("\x1d")
            if len(isi) != n or not isi.isdigit():
                raise erp.Bad(f"AI {ai} tidak lengkap")
        elif ai == "37":
            isi, _, s = s[2:].partition("\x1d")
            if not re.fullmatch(r"\d{1,8}", isi) or not int(isi):
                raise erp.Bad("AI 37 harus angka lebih dari nol")
            isi = int(isi)
        elif ai in ("10", "21"):
            isi, _, s = s[2:].partition("\x1d")
            if not 1 <= len(isi) <= 20:
                raise erp.Bad(f"AI {ai} harus 1-20 karakter")
        else:
            raise erp.Bad(f"AI {ai} belum didukung")
        kunci = {"00": "sscc", "01": "gtin", "02": "isi_gtin", "37": "isi", "10": "lot", "17": "kedaluwarsa", "21": "serial"}[ai]
        if kunci in hasil:
            raise erp.Bad(f"AI {ai} ganda")
        hasil[kunci] = isi
    if ("isi_gtin" in hasil) != ("isi" in hasil) or ("isi_gtin" in hasil and "gtin" in hasil):
        raise erp.Bad("AI 02 dan 37 harus berpasangan, tanpa AI 01")
    if "isi_gtin" in hasil:
        hasil["gtin"] = hasil.pop("isi_gtin")
    if "gtin" not in hasil:
        raise erp.Bad("barcode tanpa GTIN")
    hasil["gtin"] = gtin14(hasil["gtin"])
    if "kedaluwarsa" in hasil:
        kini = kini or date.fromisoformat(erp.today())
        yy, mm, dd = (int(hasil["kedaluwarsa"][i:i + 2]) for i in (0, 2, 4))
        beda = yy - kini.year % 100
        th = (kini.year // 100 - (beda >= 51) + (beda <= -50)) * 100 + yy
        try:  # DD=00 berarti hari terakhir bulan itu
            hasil["kedaluwarsa"] = date(th, mm, dd or calendar.monthrange(th, mm)[1]).isoformat()
        except ValueError:
            raise erp.Bad("tanggal kedaluwarsa tidak sah")
    return hasil


def a_scan_gudang(d, u):
    """Satu scan HP: cek, taruh ke bin, atau pick. Barang kedaluwarsa ditolak; stok lewat modul gudang."""
    mode = str(d.get("mode") or "cek")
    if mode not in ("cek", "taruh", "pick"):
        raise erp.Bad("mode: cek, taruh, atau pick")
    h = gs1(d.get("data"))
    r = v.sql("SELECT kode,sku FROM prod_gtin WHERE tenant_id=%s AND gtin=%s", (erp.TENANT, h["gtin"])).fetchone()
    if not r:
        raise erp.Bad("barcode belum terdaftar")
    h.update(kode=r[0], sku=r[1], mode=mode)
    basi = h.get("kedaluwarsa", "9999") < erp.today()
    if mode == "cek":
        kunci = f"sku:{r[1]}" if r[1] else r[0]
        letak = jejak(kunci, h.get("lot", ""))
        if r[1] and not letak and not h.get("lot"):
            letak = [dict(x) for x in erp.all_("SELECT lokasi,qty,'' AS lot FROM wms_bin_varian WHERE tenant_id=%s AND kode=%s "
                                               "AND qty>0 ORDER BY lokasi", (erp.TENANT, kunci))]
        if u.get("cabang"):  # akun cabang hanya melihat bin miliknya
            letak = [x for x in letak if not x["lokasi"].startswith("~") and gudang.cabang_lokasi(x["lokasi"]) == u["cabang"]]
        return {**h, "basi": basi, "letak": letak[:20]}
    if basi:
        raise erp.Bad(f"DITOLAK: kedaluwarsa {h['kedaluwarsa']}")
    sku = r[1]
    kunci = f"sku:{sku}" if sku else r[0]  # lot dan letak varian memakai kunci sendiri
    qty = erp.whole(d.get("qty") or h.get("isi") or 1)
    isi = {"lokasi": d.get("lokasi"), "kode": r[0], "qty": qty}
    with v.tx():
        kode, cab = erp.grade_of(r[0]), u.get("cabang") or ""
        lok = gudang._nama(d.get("lokasi"))
        if cab and gudang.cabang_lokasi(lok) != cab:
            raise erp.Bad("bin ini bukan milik cabang Anda")
        if h.get("lot") and v.sql("SELECT 1 FROM qm_inspections WHERE tenant_id=%s AND kode=%s AND batch=%s AND status='KARANTINA'",
                                  (erp.TENANT, kode, h["lot"])).fetchone():
            raise erp.Bad(f"DITOLAK: lot {h['lot']} sedang dikarantina QC")
        if "serial" in h:  # GTIN+serial unik: tolak terima ganda dan keluar ganda
            if qty != 1:
                raise erp.Bad("barang berserial: satu per scan")
            s = v.sql("SELECT keluar FROM wms_seri WHERE tenant_id=%s AND gtin=%s AND serial=%s",
                      (erp.TENANT, h["gtin"], h["serial"])).fetchone()
            if mode == "taruh":
                if s and not s[0]:
                    raise erp.Bad("serial sudah ada di gudang: kemungkinan ganda atau palsu")
                v.sql("INSERT INTO wms_seri(tenant_id,gtin,serial,oleh) VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id,gtin,serial) "
                      "DO UPDATE SET keluar=FALSE, oleh=excluded.oleh", (erp.TENANT, h["gtin"], h["serial"], u["name"]))
            elif s:
                if s[0]:
                    raise erp.Bad("serial sudah pernah keluar")
                v.sql("UPDATE wms_seri SET keluar=TRUE, oleh=%s WHERE tenant_id=%s AND gtin=%s AND serial=%s",
                      (u["name"], erp.TENANT, h["gtin"], h["serial"]))
        if mode == "pick":
            if "kedaluwarsa" in h and v.sql(
                    "SELECT 1 FROM wms_lot WHERE tenant_id=%s AND lokasi=%s AND kode=%s AND kedaluwarsa>=%s AND kedaluwarsa<%s",
                    (erp.TENANT, lok, kunci, erp.today(), h["kedaluwarsa"])).fetchone():
                raise erp.Bad("FEFO: ambil dulu lot yang lebih cepat kedaluwarsa")
            if not sku:
                gudang.a_pick(isi, u)
            elif not v.sql("UPDATE wms_bin_varian SET qty=qty-%s WHERE tenant_id=%s AND lokasi=%s AND kode=%s AND qty>=%s",
                           (qty, erp.TENANT, lok, kunci, qty)).rowcount:
                raise erp.Bad("isi bin varian tidak cukup")
        else:
            if not sku:
                gudang.a_taruh(isi, u)
            else:
                gudang._lokasi(lok)
                ada = v.sql("SELECT qty FROM ent_varian WHERE tenant_id=%s AND sku=%s FOR UPDATE", (erp.TENANT, sku)).fetchone()
                di_bin = v.sql("SELECT COALESCE(SUM(qty),0) FROM wms_bin_varian WHERE tenant_id=%s AND kode=%s",
                               (erp.TENANT, kunci)).fetchone()[0]
                if not ada or di_bin + qty > ada[0]:
                    raise erp.Bad(f"melebihi stok varian: belum ditempatkan {(ada[0] if ada else 0) - di_bin}")
                v.sql("INSERT INTO wms_bin_varian VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id,lokasi,kode) "
                      "DO UPDATE SET qty=wms_bin_varian.qty+excluded.qty", (erp.TENANT, lok, kunci, qty))
            if "lot" in h or "kedaluwarsa" in h:
                v.sql("INSERT INTO wms_lot VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,lokasi,kode,lot,kedaluwarsa) "
                      "DO UPDATE SET qty=wms_lot.qty+excluded.qty",
                      (erp.TENANT, lok, kunci, h.get("lot", ""), h.get("kedaluwarsa", "9999-12-31"), qty))
    return h


def a_modal(d, u):
    """Isi modal laci cabang dari kas/bank, lewat modul kas yang sama."""
    sen = erp.sen(d.get("jumlah"))
    if not sen:
        raise erp.Bad("modal harus lebih dari 0")
    cab = fondasi.cabang_dokumen(d.get("cabang"), u["name"])
    return kas.gerak(erp.TENANT, "modal", sen, "modal kasir " + u["name"], cabang=cab)


def pasang() -> None:
    v._db.executescript(SKEMA)
    loyalti.pasang()
    migrasi.naik(v._db, "026_nota_cabang")
    erp.daftarkan_aksi(
        {"pos_atur": ("owner", a_atur), "pos_fefo": ("owner", a_fefo), "pos_analitik": ("gl", a_analitik), "pos_katalog": ("inv", a_katalog), "pos_jual": ("inv", a_jual), "pos_hitung": ("inv", a_hitung),
         "pos_daftar": ("inv", a_daftar), "pos_batal": ("gl", a_batal), "pos_tutup": ("inv", a_tutup), "pos_modal": ("inv", a_modal),
         "scan_gudang": ("inv", a_scan_gudang), "radar_exp": ("inv", a_radar_exp), "baca_foto": ("inv", a_baca_foto), "hitung_palet": ("inv", a_hitung_palet), "terima_palet": ("inv", a_terima_palet), "lacak_lot": ("inv", a_lacak_lot),
         "gtin_set": ("inv", a_gtin_set), "gtin_daftar": ("inv", a_gtin_daftar)},
        baca={"pos_analitik", "pos_katalog", "pos_daftar", "pos_hitung", "gtin_daftar", "radar_exp", "baca_foto", "hitung_palet", "lacak_lot"},
    )

