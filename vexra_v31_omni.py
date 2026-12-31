"""Order webstore dan marketplace (Shopify, WooCommerce, Shopee, Lazada, TikTok Shop) menjadi sales order: kotak masuk webhook, pemetaan SKU, stok ATP.

Alur: webhook bertanda tangan -> kanal_masuk (idempoten, tanpa data pribadi) -> sales order (vexra_v31_jual)
-> reservasi -> omni_kirim (surat jalan, faktur, HPP, GL). Gagal 5 kali -> MATI, tampil di dlq_daftar.
Tidak ada jalur stok atau jurnal kedua di sini.
Rujukan tanda tangan: shopify.dev "Verify webhook deliveries"; developer.woocommerce.com "Webhooks".
Rahasia webstore: env OMNI_SECRET_<AKUN>. Marketplace: lihat vexra_v31_pasar. Tes: python test_omni.py, test_pasar.py
"""
import asyncio
import base64
import csv
import hashlib
import hmac
import json
import os
import re
import time
from decimal import Decimal

import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_jual as jual
import vexra_v31_pasar as pasar
import vexra_v31_piutang as piutang

SKEMA = """
CREATE TABLE IF NOT EXISTS kanal_akun(tenant_id TEXT NOT NULL, akun TEXT NOT NULL, jenis TEXT NOT NULL,
 cabang TEXT NOT NULL DEFAULT '', buffer BIGINT NOT NULL DEFAULT 0 CHECK(buffer>=0), PRIMARY KEY(tenant_id, akun));
CREATE TABLE IF NOT EXISTS kanal_sku(tenant_id TEXT NOT NULL, akun TEXT NOT NULL, sku TEXT NOT NULL, grade TEXT NOT NULL,
 isi BIGINT NOT NULL CHECK(isi>0), PRIMARY KEY(tenant_id, akun, sku, grade));
CREATE TABLE IF NOT EXISTS kanal_masuk(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, akun TEXT NOT NULL, event_id TEXT NOT NULL,
 isi TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'BARU', coba BIGINT NOT NULL DEFAULT 0, lanjut BIGINT NOT NULL DEFAULT 0,
 galat TEXT NOT NULL DEFAULT '', UNIQUE(tenant_id, akun, event_id));
CREATE TABLE IF NOT EXISTS kanal_order(tenant_id TEXT NOT NULL, akun TEXT NOT NULL, no_luar TEXT NOT NULL,
 so_nomor TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, lain_sen BIGINT NOT NULL DEFAULT 0,
 selisih_sen BIGINT NOT NULL DEFAULT 0, PRIMARY KEY(tenant_id, akun, no_luar));
CREATE TABLE IF NOT EXISTS kanal_cair(tenant_id TEXT NOT NULL, akun TEXT NOT NULL, ref TEXT NOT NULL, tanggal TEXT NOT NULL,
 bank_sen BIGINT NOT NULL, sidik TEXT NOT NULL, oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, akun, ref));
CREATE TABLE IF NOT EXISTS kanal_pembeli(tenant_id TEXT NOT NULL, akun TEXT NOT NULL, no_luar TEXT NOT NULL,
 pembeli TEXT NOT NULL, telp TEXT NOT NULL DEFAULT '', PRIMARY KEY(tenant_id, akun, no_luar));
"""
JENIS = ("shopify", "woocommerce", *pasar.JENIS)
MAKS_COBA = 5
MAKS_BADAN = 1_000_000
#  potongan pencairan -> akun beban. IFRS 15 B34-B38: toko adalah principal, jadi penjualan bruto dan potongan platform beban
POTONGAN = {"KOMISI": "5230", "TRANSAKSI": "5230", "AFILIASI": "5400", "IKLAN": "5400", "ONGKIR": "5100", "PENALTI": "5200"}


def _akun(kode: str):
    r = v.sql("SELECT * FROM kanal_akun WHERE tenant_id=%s AND akun=%s", (erp.TENANT, kode)).fetchone()
    if not r:
        raise erp.Bad(f"akun kanal {kode} belum didaftarkan")
    return r


def _kode(x) -> str:
    k = str(x or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9_]{2,30}", k):
        raise erp.Bad("akun: 2-30 huruf, angka, atau _")
    return k


#  ---------- penerimaan ----------
def tanda_sah(rahasia: str, badan: bytes, tanda: str) -> bool:
    harap = base64.b64encode(hmac.new(rahasia.encode(), badan, hashlib.sha256).digest())
    return bool(rahasia) and hmac.compare_digest(harap, str(tanda or "").encode())


def normal(jenis: str, topik: str, o: dict) -> dict:
    """Bentuk seragam; hanya kolom yang diperlukan (tanpa nama dan alamat; ID dan telepon pembeli untuk Customer 360)."""
    if jenis == "shopify":
        batal = topik == "orders/cancelled" or bool(o.get("cancelled_at"))
        bayar = o.get("financial_status") == "paid"
        baris = [[str(b.get("sku") or ""), int(b["quantity"]),
                  str(Decimal(str(b["price"])) * int(b["quantity"])
                      - sum((Decimal(str(d["amount"])) for d in b.get("discount_allocations") or []), Decimal(0)))]
                 for b in o.get("line_items") or []]
    else:
        batal = o.get("status") in ("cancelled", "refunded", "failed")
        bayar = o.get("status") in ("processing", "completed")
        baris = [[str(b.get("sku") or ""), int(b["quantity"]), str(b["total"])] for b in o.get("line_items") or []]
    lat = lon = ""
    if jenis == "shopify":
        p = o.get("customer") or {}
        alamat = o.get("shipping_address") or {}
        id_pembeli, telp = p.get("id"), p.get("phone") or alamat.get("phone")
        #  dibulatkan 2 desimal (sekitar 1 km): cukup untuk memilih gudang, bukan alamat rumah
        if alamat.get("latitude") is not None and alamat.get("longitude") is not None:
            lat, lon = round(float(alamat["latitude"]), 2), round(float(alamat["longitude"]), 2)
    else:
        id_pembeli, telp = o.get("customer_id"), (o.get("billing") or {}).get("phone")
    return {"lat": lat, "lon": lon, "pembeli": str(id_pembeli or ""), "telp": str(telp or "")[:30], "no": str(o["id"]), "keadaan": "BATAL" if batal else "BAYAR" if bayar else "TUNGGU",
            "uang": str(o.get("currency") or ""), "pajak": str(o.get("total_tax") or "0"),
            "total": str(o.get("total_price" if jenis == "shopify" else "total") or "0"), "baris": baris}


def terima(akun: str, kepala: dict, badan: bytes) -> tuple:
    """(kode HTTP, id kotak masuk atau None). kepala: nama header huruf kecil."""
    a = v.sql("SELECT jenis FROM kanal_akun WHERE tenant_id=%s AND akun=%s", (erp.TENANT, akun)).fetchone()
    if not a:
        return 404, None
    if len(badan) > MAKS_BADAN:
        return 413, None
    if a[0] in pasar.JENIS:  # push hanya membawa nomor order; rinciannya ditarik saat diproses
        kode, no = pasar.push(a[0], akun, kepala, badan)
        return kode, _antre(akun, hashlib.sha256(badan).hexdigest(), {"no": no, "ambil": True}) if no else None
    awalan = "x-shopify" if a[0] == "shopify" else "x-wc-webhook"
    tanda = kepala.get(awalan + ("-hmac-sha256" if a[0] == "shopify" else "-signature"))
    if not tanda_sah(os.environ.get("OMNI_SECRET_" + akun, ""), badan, tanda):
        return 401, None
    topik = kepala.get(awalan + "-topic", "")
    if not topik.startswith(("orders/", "order.")):
        return 200, None
    try:
        isi = normal(a[0], topik, json.loads(badan))
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return 400, None
    #  header ID tidak ikut ditandatangani, jadi kunci idempoten diambil dari isi yang ditandatangani
    kunci = hashlib.sha256(badan).hexdigest()
    return 200, _antre(akun, kunci, isi)


def _antre(akun: str, kunci: str, isi: dict):
    r = v.sql("INSERT INTO kanal_masuk(tenant_id,akun,event_id,isi) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
              (erp.TENANT, akun, kunci, json.dumps(isi))).fetchone()
    return r[0] if r else None


#  ---------- pemrosesan ----------
def _baris_so(a, isi: dict) -> tuple:
    """SKU kanal (termasuk paket) -> {grade: [qty, sen]}. Nilai paket dibagi menurut jumlah unit komponen."""
    hasil: dict = {}
    for sku, qty, nilai in isi["baris"]:
        peta = v.sql("SELECT grade,isi FROM kanal_sku WHERE tenant_id=%s AND akun=%s AND sku=%s ORDER BY grade",
                     (erp.TENANT, a["akun"], sku)).fetchall()
        if not peta:
            raise erp.Bad(f"SKU '{sku}' belum dipetakan (kanal_sku_set)")
        sen, unit = erp.sen(nilai), sum(p["isi"] for p in peta)
        sisa = sen
        for i, p in enumerate(peta):
            bagian = sisa if i == len(peta) - 1 else sen * p["isi"] // unit
            sisa -= bagian
            h = hasil.setdefault(p["grade"], [0, 0])
            h[0] += qty * p["isi"]
            h[1] += bagian
    if not hasil:
        raise erp.Bad("order tanpa barang")
    return hasil


def _olah(a, isi: dict) -> None:
    kunci = (erp.TENANT, a["akun"], isi["no"])
    lama = v.sql("SELECT * FROM kanal_order WHERE tenant_id=%s AND akun=%s AND no_luar=%s FOR UPDATE", kunci).fetchone()
    u = {"name": "kanal:" + a["akun"], "role": "owner"}
    if lama and lama["status"] in ("BATAL", "DIKIRIM", "LUNAS"):
        if lama["status"] != "BATAL" and isi["keadaan"] == "BATAL":
            v.buat_tugas(erp.TENANT, u["name"], "batal_terkirim", f"order {isi['no']} dibatalkan sesudah dikirim: proses retur")
        return
    if isi["keadaan"] == "BATAL":
        if lama and lama["so_nomor"]:
            jual.a_so_batal({"nomor": lama["so_nomor"], "alasan": "dibatalkan di " + a["akun"]}, u)
        v.sql("INSERT INTO kanal_order(tenant_id,akun,no_luar,status) VALUES(%s,%s,%s,'BATAL') "
              "ON CONFLICT(tenant_id,akun,no_luar) DO UPDATE SET status='BATAL'", kunci)
        return
    if isi["keadaan"] != "BAYAR" or lama:
        return
    if isi["uang"] != ent.BASE:
        raise erp.Bad(f"mata uang {isi['uang']} belum didukung (buku {ent.BASE})")
    if Decimal(isi["pajak"]):
        raise erp.Bad("order berpajak: pemetaan pajak kanal belum ada, catat manual")
    baris = _baris_so(a, isi)
    teks, selisih, barang = [], 0, 0
    for g, (q, sen) in sorted(baris.items()):
        satuan = sen // q  # sisa pembagian dicatat, tidak dihilangkan
        if satuan <= 0:
            raise erp.Bad(f"harga {g} nol atau negatif")
        selisih += sen - satuan * q
        barang += sen
        teks.append(f"{g}:{q}:{satuan // 100}.{satuan % 100:02d}")
    so = jual.a_so_buat({"pelanggan": "KANAL:" + a["akun"], "barang": ",".join(teks), "cabang": a["cabang"],
                         "lat": isi.get("lat"), "lon": isi.get("lon")}, u)["nomor"]
    jual.reservasi(jual._ambil({"nomor": so}, "PENAWARAN"), "", u["name"])
    v.sql("INSERT INTO kanal_order VALUES(%s,%s,%s,%s,'DIPESAN',%s,%s)",
          (*kunci, so, erp.sen(isi["total"]) - barang, selisih))
    pembeli = isi.get("pembeli") or (isi.get("telp") and "tel:" + isi["telp"])
    if pembeli:
        v.sql("INSERT INTO kanal_pembeli VALUES(%s,%s,%s,%s,%s)", (*kunci, f"{a['akun']}:{pembeli}", isi.get("telp", "")))


def proses(idx: int) -> str:
    try:
        rinci = None
        p = v.sql("SELECT akun, isi FROM kanal_masuk WHERE id=%s AND tenant_id=%s AND status='BARU'",
                  (idx, erp.TENANT)).fetchone()
        if p and json.loads(p["isi"]).get("ambil"):  # jaringan di luar transaksi
            rinci = pasar.ambil(p["akun"], _akun(p["akun"])["jenis"], json.loads(p["isi"])["no"])
        with v.tx():
            r = v.sql("SELECT * FROM kanal_masuk WHERE id=%s AND tenant_id=%s AND status='BARU' FOR UPDATE",
                      (idx, erp.TENANT)).fetchone()
            if not r:
                return "LEWAT"
            _olah(_akun(r["akun"]), rinci or json.loads(r["isi"]))
            v.sql("UPDATE kanal_masuk SET status='SELESAI', galat='' WHERE id=%s", (idx,))
        return "SELESAI"
    except Exception as e:  # noqa: BLE001 - transaksi di atas sudah dibatalkan; catat percobaan
        coba = v.sql("UPDATE kanal_masuk SET coba=coba+1, galat=%s WHERE id=%s RETURNING coba",
                     (str(e)[:300], idx)).fetchone()[0]
        mati = coba >= MAKS_COBA
        v.sql("UPDATE kanal_masuk SET status=%s, lanjut=%s WHERE id=%s",
              ("MATI" if mati else "BARU", int(time.time()) + 60 * 2 ** coba, idx))
        if mati:
            v.buat_tugas(erp.TENANT, "kanal", "order_kanal_gagal", f"kanal_masuk {idx}: {str(e)[:200]}")
        return "MATI" if mati else "ULANG"


def proses_jatuh_tempo(batas: int = 50) -> int:
    r = v.sql("SELECT id FROM kanal_masuk WHERE tenant_id=%s AND status='BARU' AND lanjut<=%s ORDER BY id LIMIT %s",
              (erp.TENANT, int(time.time()), batas)).fetchall()
    for x in r:
        proses(x[0])
    return len(r)


def mati() -> list:
    return [{"antrean": "kanal", "id": str(r["id"]), "status": "MATI", "galat": r["galat"]} for r in erp.all_(
        "SELECT id,galat FROM kanal_masuk WHERE tenant_id=%s AND status='MATI' ORDER BY id DESC LIMIT 100", (erp.TENANT,))]


def ulang(idx: str) -> bool:
    return str(idx).isdigit() and bool(v.sql(
        "UPDATE kanal_masuk SET status='BARU', coba=0, lanjut=0 WHERE id=%s AND tenant_id=%s AND status='MATI'",
        (int(idx), erp.TENANT)).rowcount)


#  ---------- aksi web ----------
def a_akun_simpan(d, u):
    jenis = str(d.get("jenis") or "").lower()
    if jenis not in JENIS:
        raise erp.Bad("jenis: " + " atau ".join(JENIS))
    akun, buffer = _kode(d.get("akun")), int(str(d.get("buffer") or 0))
    if buffer < 0:
        raise erp.Bad("buffer tidak boleh negatif")
    #  batas dana yang boleh tertahan di kanal; tanpa ini faktur ditolak saat kirim
    batas = erp.sen(d.get("plafon"))
    v.sql("INSERT INTO kanal_akun VALUES(%s,%s,%s,%s,%s) ON CONFLICT(tenant_id,akun) DO UPDATE SET "
          "jenis=EXCLUDED.jenis, cabang=EXCLUDED.cabang, buffer=EXCLUDED.buffer",
          (erp.TENANT, akun, jenis, str(d.get("cabang") or "").strip().upper()[:8], buffer))
    piutang.plafon("KANAL:" + akun, batas, u["name"])
    env = f"PASAR_ID_{akun}, PASAR_KEY_{akun}" + (f", PASAR_URL_{akun}" if jenis == "shopee" else "") \
        if jenis in pasar.JENIS else "OMNI_SECRET_" + akun
    return {"akun": akun, "webhook": f"/omni/{akun}", "rahasia_env": env}


def a_sku_set(d, u):
    """komponen: "A:1" atau paket "A:2,B:1"."""
    akun, sku = _akun(_kode(d.get("akun")))["akun"], erp.text(d.get("sku"), 100)
    isi = {}
    for bagian in erp.text(d.get("komponen"), 300).split(","):
        g, _, n = bagian.partition(":")
        isi[erp.grade_of(g.strip())] = erp.whole(n.strip() or "1")
    with v.tx():
        v.sql("DELETE FROM kanal_sku WHERE tenant_id=%s AND akun=%s AND sku=%s", (erp.TENANT, akun, sku))
        for g, n in isi.items():
            v.sql("INSERT INTO kanal_sku VALUES(%s,%s,%s,%s,%s)", (erp.TENANT, akun, sku, g, n))
    return {"sku": sku, "komponen": isi}


def a_atp(d, u):
    """Jumlah yang aman ditayangkan per SKU: stok bebas dikurangi buffer, paket dibatasi komponen tersedikit."""
    a = _akun(_kode(d.get("akun")))
    hasil: dict = {}
    for r in erp.all_("SELECT sku,grade,isi FROM kanal_sku WHERE tenant_id=%s AND akun=%s ORDER BY sku,grade",
                      (erp.TENANT, a["akun"])):
        n = max(0, v.available(erp.TENANT, r["grade"], cabang=a["cabang"]) - a["buffer"]) // r["isi"]
        hasil[r["sku"]] = min(n, hasil.get(r["sku"], n))
    return [{"sku": s, "atp": n} for s, n in hasil.items()]


def a_daftar(d, u):
    return erp.all_("SELECT akun, no_luar, so_nomor AS so, status, lain_sen, selisih_sen FROM kanal_order WHERE tenant_id=%s "
                    "ORDER BY so_nomor DESC LIMIT 200", (erp.TENANT,))


def a_kirim(d, u):
    """Kirim seluruh sisa barang satu order kanal lewat a_so_kirim (idempoten per barang)."""
    akun, no = _kode(d.get("akun")), erp.text(d.get("no_luar"), 60)
    with v.tx():
        o = v.sql("SELECT * FROM kanal_order WHERE tenant_id=%s AND akun=%s AND no_luar=%s FOR UPDATE",
                  (erp.TENANT, akun, no)).fetchone()
        if not o or o["status"] == "BATAL":
            raise erp.Bad("order tidak ada atau sudah batal")
        if o["status"] in ("DIKIRIM", "LUNAS"):
            return {"so": o["so_nomor"], "ulang": True}
        so = jual._ambil({"nomor": o["so_nomor"]})
        kirim = [jual.a_so_kirim({"nomor": o["so_nomor"], "grade": b["grade"], "qty": b["qty"] - b["terkirim"],
                                  "ref": f"omni:{o['so_nomor']}:{b['grade']}"}, u)
                 for b in jual._baris(so["id"]) if b["qty"] > b["terkirim"]]
        v.sql("UPDATE kanal_order SET status='DIKIRIM' WHERE tenant_id=%s AND akun=%s AND no_luar=%s", (erp.TENANT, akun, no))
    return {"so": o["so_nomor"], "kirim": kirim}


#  ---------- pencairan (settlement / COD) ----------
def _baca_cair(teks) -> list:
    """Baris "no_luar,jenis,jumlah" (pemisah baris: enter atau ;). no_luar boleh kosong untuk potongan umum."""
    hasil = []
    for r in csv.reader(str(teks or "").replace(";", "\n").splitlines()):
        r = [x.strip() for x in r]
        if not any(r) or r[0].lower() == "no_luar":
            continue
        jenis = r[1].upper() if len(r) == 3 else ""
        if jenis not in ("PENJUALAN", "SUBSIDI") and jenis not in POTONGAN:
            raise erp.Bad("baris pencairan tidak sah: " + ",".join(r)[:80])
        hasil.append((r[0], jenis, erp.sen(r[2])))
    if not hasil or len(hasil) > 5000:
        raise erp.Bad("laporan pencairan 1 sampai 5000 baris")
    return hasil


def a_cair(d, u):
    """Satu pencairan = satu transaksi: lunasi faktur kanal, bukukan potongan, dan cocokkan dengan uang masuk bank."""
    akun, ref = _akun(_kode(d.get("akun")))["akun"], erp.text(d.get("ref"), 40)
    tanggal, bank = erp.day_of(d.get("tanggal") or erp.today()), erp.sen(d.get("bank"))
    baris = _baca_cair(d.get("baris"))
    sidik = hashlib.sha256(json.dumps([tanggal, bank, sorted(baris)]).encode()).hexdigest()
    with v.tx():
        lama = v.sql("SELECT sidik FROM kanal_cair WHERE tenant_id=%s AND akun=%s AND ref=%s", (erp.TENANT, akun, ref)).fetchone()
        if lama:
            if lama[0] != sidik:
                raise erp.Bad(f"ref {ref} sudah dipakai untuk laporan yang berbeda")
            return {"ref": ref, "ulang": True}
        jual_baris = [(no, sen) for no, jenis, sen in baris if jenis == "PENJUALAN"]
        if len({no for no, _ in jual_baris}) != len(jual_baris):
            raise erp.Bad("satu order hanya boleh satu baris PENJUALAN")
        net = sum(sen if jenis in ("PENJUALAN", "SUBSIDI") else -sen for _, jenis, sen in baris)
        if net != bank:
            raise erp.Bad(f"tidak seimbang: laporan {erp.rm(net)}, masuk bank {erp.rm(bank)}")
        salah, lunas, lain, bulat = [], [], 0, 0
        for no, sen in jual_baris:
            o = v.sql("SELECT * FROM kanal_order WHERE tenant_id=%s AND akun=%s AND no_luar=%s FOR UPDATE",
                      (erp.TENANT, akun, no)).fetchone()
            if not o or o["status"] != "DIKIRIM":
                salah.append(f"{no}: {o['status'] if o else 'tidak dikenal'}")
                continue
            faktur = erp.all_(
                "SELECT DISTINCT f.nomor, f.sisa_asing FROM so_order s JOIN so_kirim k ON k.so_id=s.id "
                "JOIN ar_faktur f ON f.tenant_id=k.tenant_id AND f.nomor=k.faktur WHERE s.tenant_id=%s AND s.nomor=%s",
                (erp.TENANT, o["so_nomor"]))
            #  nota kredit (retur) sudah mengurangi sisa faktur
            harap = sum(x["sisa_asing"] for x in faktur) + o["lain_sen"] + o["selisih_sen"]
            if sen != harap:
                salah.append(f"{no}: laporan {erp.rm(sen)}, buku {erp.rm(harap)}")
                continue
            lain, bulat = lain + o["lain_sen"], bulat + o["selisih_sen"]
            lunas.append((no, [(x["nomor"], x["sisa_asing"]) for x in faktur if x["sisa_asing"]]))
        if salah:
            raise erp.Bad("tidak cocok, tidak ada yang dibukukan: " + " | ".join(salah[:20]))
        for no, faktur in lunas:
            for nomor, sisa in faktur:
                piutang.bayar(nomor, f"cair:{akun}:{ref}:{nomor}", sisa, tanggal, u["name"])
            v.sql("UPDATE kanal_order SET status='LUNAS' WHERE tenant_id=%s AND akun=%s AND no_luar=%s", (erp.TENANT, akun, no))
        beban: dict = {}
        for _, jenis, sen in baris:
            if jenis in POTONGAN:
                beban[POTONGAN[jenis]] = beban.get(POTONGAN[jenis], 0) + sen
        subsidi = sum(sen for _, jenis, sen in baris if jenis == "SUBSIDI")
        kas = lain + bulat + subsidi - sum(beban.values())  # pelunasan faktur sudah mendebit bank
        jurnal = [("1000", max(kas, 0), max(-kas, 0)), ("4100", max(-lain, 0), max(lain, 0)),
                  ("4000", 0, bulat + subsidi)] + [(a, n, 0) for a, n in beban.items()]
        if any(x or y for _, x, y in jurnal):
            erp.post(tanggal, f"Pencairan {akun} {ref}", jurnal, f"cair:{erp.TENANT}:{akun}:{ref}", u["name"])
        v.sql("INSERT INTO kanal_cair VALUES(%s,%s,%s,%s,%s,%s,%s)", (erp.TENANT, akun, ref, tanggal, bank, sidik, u["name"]))
    return {"ref": ref, "order_lunas": len(lunas), "potongan": erp.rm(sum(beban.values())), "bank": erp.rm(bank)}


def a_belum_cair(d, u):
    return [{"akun": r["akun"], "no_luar": r["no_luar"], "so": r["so_nomor"], "nilai": erp.rm(r["nilai"])} for r in erp.all_(
        "SELECT o.akun, o.no_luar, o.so_nomor, o.lain_sen + o.selisih_sen + COALESCE((SELECT SUM(f.sisa_asing) FROM ar_faktur f "
        "WHERE f.tenant_id=o.tenant_id AND f.nomor IN (SELECT k.faktur FROM so_kirim k JOIN so_order s ON s.id=k.so_id "
        "WHERE s.tenant_id=o.tenant_id AND s.nomor=o.so_nomor)),0)::bigint nilai FROM kanal_order o "
        "WHERE o.tenant_id=%s AND o.status='DIKIRIM' ORDER BY o.so_nomor LIMIT 500", (erp.TENANT,))]


#  ---------- marketplace ----------
def _pasar(d) -> tuple:
    a = _akun(_kode(d.get("akun")))
    if a["jenis"] not in pasar.JENIS:
        raise erp.Bad("hanya untuk akun " + ", ".join(pasar.JENIS))
    return a["akun"], a["jenis"]


def a_token_set(d, u):
    akun, jenis = _pasar(d)
    return pasar.token_set(akun, jenis, erp.text(d.get("toko"), 40), str(d.get("refresh_token") or "").strip()[:500],
                           str(d.get("shop_cipher") or "").strip()[:200], str(d.get("kode") or "").strip()[:500])


def a_listing_set(d, u):
    akun, jenis = _pasar(d)
    sku = erp.text(d.get("sku"), 100)
    if not v.sql("SELECT 1 FROM kanal_sku WHERE tenant_id=%s AND akun=%s AND sku=%s",
                 (erp.TENANT, akun, sku)).fetchone():
        raise erp.Bad(f"petakan dulu SKU '{sku}' (kanal_sku_set)")
    return pasar.listing_set(akun, jenis, sku, erp.text(d.get("item_id"), 30),
                             str(d.get("model_id") or "0").strip()[:30], str(d.get("gudang") or "").strip()[:60])


def a_stok_dorong(d, u):
    akun, jenis = _pasar(d)
    return pasar.dorong_stok(akun, jenis, {r["sku"]: r["atp"] for r in a_atp({"akun": akun}, u)})


def a_tarik(d, u):
    """Ambil order yang berubah sejak tarikan terakhir (tumpang tindih 5 menit; paling jauh 14 hari)."""
    akun, jenis = _pasar(d)
    now = int(time.time())
    r = v.sql("SELECT tarik_sampai FROM kanal_token WHERE tenant_id=%s AND akun=%s", (erp.TENANT, akun)).fetchone()
    if not r:
        raise erp.Bad(f"{akun}: token toko belum diisi (kanal_token_set)")
    sejak = max(r[0] - 300 if r[0] else now - 86400, now - 14 * 86400)
    baru = 0
    for no, cap in pasar.daftar_berubah(akun, jenis, sejak, now):
        baru += bool(_antre(akun, f"tarik:{no}:{cap}", {"no": str(no), "ambil": True}))
    v.sql("UPDATE kanal_token SET tarik_sampai=%s WHERE tenant_id=%s AND akun=%s", (now, erp.TENANT, akun))
    return {"akun": akun, "antre": baru}


def sinkron_pasar() -> None:
    """Penjadwal: tarik order (tiap 10 menit per toko), proses antrean, lalu dorong stok yang berubah."""
    toko = erp.all_("SELECT akun, tarik_sampai FROM kanal_token WHERE tenant_id=%s ORDER BY akun", (erp.TENANT,))
    for langkah in (a_tarik, None, a_stok_dorong):
        if langkah is None:
            proses_jatuh_tempo()
            continue
        for t in toko:
            if langkah is a_tarik and t["tarik_sampai"] > time.time() - 600:
                continue
            try:
                langkah({"akun": t["akun"]}, {"name": "penjadwal", "role": "owner"})
            except Exception as e:  # noqa: BLE001 - satu toko gagal tidak menghentikan toko lain
                v.buat_tugas(erp.TENANT, "kanal:" + t["akun"], "sinkron_kanal_gagal", f"{t['akun']}: {str(e)[:150]}")


AKSI = {
    "kanal_token_set": ("owner", a_token_set), "kanal_listing_set": ("inv", a_listing_set),
    "kanal_stok_dorong": ("inv", a_stok_dorong), "kanal_tarik": ("inv", a_tarik),
    "kanal_cair": ("gl", a_cair), "kanal_belum_cair": ("gl", a_belum_cair),
    "kanal_akun_simpan": ("owner", a_akun_simpan), "kanal_sku_set": ("inv", a_sku_set),
    "kanal_atp": ("inv", a_atp), "kanal_order_daftar": ("self", a_daftar), "kanal_kirim": ("gl", a_kirim),
}


def pasang(app) -> None:
    from fastapi import BackgroundTasks, Request
    from fastapi.responses import JSONResponse

    v._db.executescript(SKEMA + pasar.SKEMA)
    erp.daftarkan_aksi(AKSI, baca={"kanal_atp", "kanal_order_daftar", "kanal_belum_cair"})

    @app.post("/omni/{akun}")
    async def omni_masuk(akun: str, request: Request, latar: BackgroundTasks):
        kode, idx = terima(akun.upper(), {k.lower(): x for k, x in request.headers.items()}, await request.body())
        if idx:
            latar.add_task(proses, idx)  # jawab cepat; diproses sesudah respons
        return JSONResponse({"ok": kode == 200}, status_code=kode)

    @v.daftar("kanal")
    async def putar():
        await asyncio.to_thread(sinkron_pasar)

