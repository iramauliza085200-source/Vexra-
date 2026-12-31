"""Order-to-cash: daftar harga bertingkat, penawaran, sales order, reservasi stok, pengiriman parsial, faktur.

Alur status: PENAWARAN -> DIKONFIRMASI -> SEBAGIAN -> SELESAI, atau BATAL.
- Konfirmasi memeriksa plafon kredit (piutang + order belum ditagih), lantai margin, dan stok bebas, lalu mereservasi.
- Stok bebas dihitung base.reserved(), sehingga bot dan penyesuaian stok ikut menghormati reservasi ini.
- Bawaan: setiap pengiriman membuat satu faktur lewat piutang.faktur (stok, HPP, piutang, pendapatan, PPN dalam satu transaksi).
- faktur=gabung: pengiriman dibukukan lewat piutang.serah, lalu so_tagih_gabung membuat satu faktur per pelanggan per bulan.
- Field `ref` pada pengiriman adalah kunci idempoten: permintaan ulang tidak mengirim dua kali.
Gudang pengirim dipilih vexra_v31_pemenuhan. Ambil di toko: so_ambil_siapkan (stok dikunci di satu gudang, kode sekali
tampil) lalu so_ambil_serahkan (kode cocok, barulah barang keluar lewat so_kirim).
Uang dalam sen. Tes: python test_alur_jual_beli.py
"""

import hashlib
import hmac
import secrets
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import vexra_v31_base as v
import vexra_v31_dokumen as dok
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_fondasi as fondasi
import vexra_v31_migrasi as migrasi
import vexra_v31_gudang as gudang
import vexra_v31_pemenuhan as pemenuhan
import vexra_v31_piutang as piutang
from vexra_v31_aura import credit_gate, margin_guard
from vexra_v31_lokal import lantai
from vexra_v31_uang import desimal

SKEMA = """
CREATE TABLE IF NOT EXISTS dh_harga(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, segmen TEXT NOT NULL, grade TEXT NOT NULL,
 min_qty BIGINT NOT NULL CHECK(min_qty>0), harga BIGINT NOT NULL CHECK(harga>0), dari TEXT NOT NULL, sampai TEXT NOT NULL,
 UNIQUE(tenant_id, segmen, grade, min_qty, dari));
CREATE TABLE IF NOT EXISTS dh_segmen(tenant_id TEXT NOT NULL, pelanggan TEXT NOT NULL, segmen TEXT NOT NULL, PRIMARY KEY(tenant_id, pelanggan));
CREATE TABLE IF NOT EXISTS so_order(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, nomor TEXT NOT NULL, pelanggan TEXT NOT NULL,
 status TEXT NOT NULL, ppn NUMERIC(7,4) NOT NULL DEFAULT 0, berlaku TEXT NOT NULL, janji TEXT, oleh TEXT NOT NULL, dibuat TEXT NOT NULL,
 UNIQUE(tenant_id, nomor));
CREATE TABLE IF NOT EXISTS so_baris(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, so_id BIGINT NOT NULL REFERENCES so_order(id),
 grade TEXT NOT NULL, qty BIGINT NOT NULL CHECK(qty>0), harga BIGINT NOT NULL CHECK(harga>0), harga_daftar BIGINT,
 terkirim BIGINT NOT NULL DEFAULT 0 CHECK(terkirim>=0 AND terkirim<=qty), UNIQUE(so_id, grade));
CREATE TABLE IF NOT EXISTS so_kirim(tenant_id TEXT NOT NULL, ref TEXT NOT NULL, so_id BIGINT NOT NULL, baris BIGINT NOT NULL,
 qty BIGINT NOT NULL, nomor_kirim TEXT NOT NULL, faktur TEXT NOT NULL, tanggal TEXT NOT NULL, PRIMARY KEY(tenant_id, ref));
"""


def harga_daftar(pelanggan: str, grade: str, qty: int, hari: str = ""):
    """Harga (sen) dari tingkat min_qty tertinggi yang terpenuhi; segmen pelanggan dulu, lalu UMUM. None bila belum ada."""
    s = v.sql("SELECT segmen FROM dh_segmen WHERE tenant_id=%s AND pelanggan=%s", (erp.TENANT, pelanggan)).fetchone()
    for segmen in ([s[0]] if s else []) + ["UMUM"]:
        r = v.sql(
            "SELECT harga FROM dh_harga WHERE tenant_id=%s AND segmen=%s AND grade=%s AND min_qty<=%s AND dari<=%s AND sampai>=%s "
            "ORDER BY min_qty DESC, dari DESC LIMIT 1",
            (erp.TENANT, segmen, grade, qty, hari or erp.today(), hari or erp.today()),
        ).fetchone()
        if r:
            return r[0]
    return None


def a_harga_set(d, u):
    g, h = erp.grade_of(d.get("grade")), erp.sen(d.get("harga"))
    dari, sampai = erp.day_of(d.get("dari") or erp.today()), erp.day_of(d.get("sampai") or "2099-12-31")
    if not h or sampai < dari:
        raise erp.Bad("harga harus lebih dari 0 dan periode harus sah")
    v.sql(
        "INSERT INTO dh_harga(tenant_id,segmen,grade,min_qty,harga,dari,sampai) VALUES(%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (tenant_id,segmen,grade,min_qty,dari) DO UPDATE SET harga=excluded.harga, sampai=excluded.sampai",
        (erp.TENANT, str(d.get("segmen") or "UMUM").strip().upper()[:30], g, erp.whole(d.get("min_qty", 1)), h, dari, sampai),
    )
    return "harga tersimpan"


def a_segmen_set(d, u):
    v.sql("INSERT INTO dh_segmen VALUES(%s,%s,%s) ON CONFLICT (tenant_id,pelanggan) DO UPDATE SET segmen=excluded.segmen",
          (erp.TENANT, erp.text(d.get("pelanggan")), erp.text(d.get("segmen"), 30).upper()))
    return "segmen tersimpan"


def a_harga_daftar(d, u):
    return [dict(r, harga=erp.rm(r["harga"])) for r in erp.all_(
        "SELECT segmen,grade,min_qty,harga,dari,sampai FROM dh_harga WHERE tenant_id=%s ORDER BY segmen,grade,min_qty", (erp.TENANT,))]


def _ambil(d, *status):
    nomor = erp.text(d.get("nomor"), 30).upper()
    o = v.sql("SELECT * FROM so_order WHERE tenant_id=%s AND nomor=%s FOR UPDATE", (erp.TENANT, nomor)).fetchone()
    if not o:
        raise erp.Bad("sales order tidak ditemukan")
    if status and o["status"] not in status:
        raise erp.Bad(f"status {o['status']}: tindakan ini hanya untuk {', '.join(status)}")
    return o


def _baris(so_id):
    return erp.all_("SELECT * FROM so_baris WHERE so_id=%s AND tenant_id=%s ORDER BY id", (so_id, erp.TENANT))


def nilai_order(nomor: str) -> int:
    """Nilai kotor (termasuk PPN) seluruh baris, dalam sen."""
    o = _ambil({"nomor": nomor})
    dasar = sum(b["qty"] * b["harga"] for b in _baris(o["id"]))
    return dasar + erp.pajak_sen(dasar, o["ppn"])


def a_so_buat(d, u):
    """barang: "A:10,B:5" atau "A:10:125.50" (harga manual per satuan)."""
    pelanggan = erp.text(d.get("pelanggan"))
    ppn = desimal(d.get("ppn") or 0)
    erp.pajak_sen(0, ppn)
    baris = {}
    for bagian in erp.text(d.get("barang"), 300).split(","):
        isi = [x.strip() for x in bagian.split(":")]
        if len(isi) not in (2, 3):
            raise erp.Bad("barang: KODE:qty atau KODE:qty:harga, dipisah koma")
        g, q = erp.grade_of(isi[0]), erp.whole(isi[1])
        if g in baris:
            raise erp.Bad(f"kode {g} tertulis dua kali")
        daftar = harga_daftar(pelanggan, g, q)
        harga = erp.sen(isi[2]) if len(isi) == 3 else daftar
        if not harga:
            raise erp.Bad(f"belum ada harga untuk {g}: isi daftar harga atau tulis harga manual")
        baris[g] = (q, harga, daftar)
    berlaku = erp.day_of(d.get("berlaku") or (date.fromisoformat(erp.today()) + timedelta(14)).isoformat())
    if berlaku < erp.today():
        raise erp.Bad("masa berlaku sudah lewat")
    tujuan = pemenuhan.koordinat(d.get("lat"), d.get("lon"))
    with v.tx():
        nomor = dok.nomor("SO")
        sid = v.sql(
            "INSERT INTO so_order(tenant_id,nomor,pelanggan,status,ppn,berlaku,janji,oleh,dibuat,cabang) "
            "VALUES(%s,%s,%s,'PENAWARAN',%s,%s,%s,%s,%s,%s) RETURNING id",
            (erp.TENANT, nomor, pelanggan, ppn, berlaku, erp.day_of(d["janji"]) if d.get("janji") else None, u["name"], v.now(),
             fondasi.cabang_dokumen(d.get("cabang"), u["name"])),
        ).fetchone()[0]
        for g, (q, harga, daftar) in baris.items():
            v.sql("INSERT INTO so_baris(tenant_id,so_id,grade,qty,harga,harga_daftar) VALUES(%s,%s,%s,%s,%s,%s)",
                  (erp.TENANT, sid, g, q, harga, daftar))
        if tujuan:
            v.sql("INSERT INTO dom_tujuan VALUES(%s,%s,%s,%s)", (erp.TENANT, sid, *tujuan))
        dok.catat(nomor, "penawaran dibuat", u["name"])
    return {"nomor": nomor, "nilai": erp.rm(nilai_order(nomor))}


def _belum_ditagih(pelanggan: str) -> int:
    r = erp.all_(
        "SELECT o.ppn, SUM((b.qty-b.terkirim)*b.harga)::bigint dasar FROM so_order o JOIN so_baris b ON b.so_id=o.id "
        "WHERE o.tenant_id=%s AND o.pelanggan=%s AND o.status IN ('DIKONFIRMASI','SEBAGIAN') GROUP BY o.id,o.ppn",
        (erp.TENANT, pelanggan),
    )
    return sum(x["dasar"] + erp.pajak_sen(x["dasar"], x["ppn"]) for x in r)


def reservasi(o, asal: str, oleh: str) -> None:
    """Satu-satunya jalan PENAWARAN -> DIKONFIRMASI: cek stok bebas, reservasi, alokasi bin. Panggil di dalam v.tx()."""
    for b in _baris(o["id"]):
        v.stock_of(erp.TENANT, b["grade"])
        v.sql("SELECT qty FROM stock WHERE tenant_id=%s AND grade=%s FOR UPDATE", (erp.TENANT, b["grade"]))
        bebas = v.available(erp.TENANT, b["grade"])
        if b["qty"] > bebas:
            raise erp.Bad(f"stok {b['grade']} bebas {bebas}, diminta {b['qty']}; lihat janji_kirim")
        v.sql("INSERT INTO so_reservasi VALUES(%s,%s,%s,%s)", (erp.TENANT, b["grade"], o["id"], b["qty"]))
    #  bin direncanakan untuk seluruh order sekaligus; bila gudang disebut, gudang itu harus sanggup memenuhi semuanya
    kurang = pemenuhan.alokasikan_order(o, asal)
    if kurang and (asal or gudang.berbin(o["cabang"])):
        g, n = next(iter(kurang.items()))
        raise erp.Bad(f"stok {g} di {'gudang ' + asal if asal else 'cabang ' + o['cabang']} kurang {n}")
    v.sql("UPDATE so_order SET status='DIKONFIRMASI' WHERE id=%s", (o["id"],))
    dok.catat(o["nomor"], "PENAWARAN -> DIKONFIRMASI; stok direservasi", oleh)


def a_so_konfirmasi(d, u):
    asal = str(d.get("gudang") or "").strip().upper()[:30]
    with v.tx():
        o = _ambil(d, "PENAWARAN")
        if o["berlaku"] < erp.today():
            raise erp.Bad("penawaran sudah kedaluwarsa; buat penawaran baru")
        p = v.sql("SELECT batas FROM ar_plafon WHERE tenant_id=%s AND pelanggan=%s FOR UPDATE", (erp.TENANT, o["pelanggan"])).fetchone()
        if not p:
            raise erp.Bad("plafon kredit pelanggan belum ditetapkan")
        piu = v.sql("SELECT COALESCE(SUM(sisa),0), MIN(tempo) FROM ar_faktur WHERE tenant_id=%s AND pelanggan=%s AND sisa_asing>0",
                    (erp.TENANT, o["pelanggan"])).fetchone()
        telat = max(0, (date.fromisoformat(erp.today()) - date.fromisoformat(piu[1])).days) if piu[1] else 0
        hasil = credit_gate(p[0], int(piu[0]) + piutang.belum_difaktur(o["pelanggan"]) + _belum_ditagih(o["pelanggan"]), nilai_order(o["nomor"]), telat)
        if hasil != "BOLEH":
            raise erp.Bad(f"konfirmasi ditolak: {hasil}")
        for b in _baris(o["id"]):
            dasar = b["qty"] * b["harga"]
            if margin_guard(dasar, round(b["qty"] * erp.hpp(b["grade"], o["cabang"])), dasar, 0, lantai(erp.TENANT), 100)[0] != "AMAN":
                raise erp.Bad(f"konfirmasi ditolak: margin {b['grade']} di bawah lantai")
        reservasi(o, asal, u["name"])
    return {"nomor": o["nomor"], "status": "DIKONFIRMASI"}


def a_so_kirim(d, u):
    ref, g, q = erp.text(d.get("ref"), 60), erp.grade_of(d.get("grade")), erp.whole(d.get("qty"))
    hari = erp.today()
    tempo = erp.day_of(d.get("tempo") or (date.fromisoformat(hari) + timedelta(30)).isoformat())
    cara = str(d.get("faktur") or "langsung").strip().lower()
    if cara not in ("langsung", "gabung"):
        raise erp.Bad("faktur: langsung atau gabung")
    with v.tx():
        o = _ambil(d)
        lama = v.sql("SELECT k.so_id,k.qty,k.nomor_kirim,k.faktur,b.grade FROM so_kirim k JOIN so_baris b ON b.id=k.baris "
                     "WHERE k.tenant_id=%s AND k.ref=%s", (erp.TENANT, ref)).fetchone()
        if lama:
            if (lama["so_id"], lama["qty"], lama["grade"]) != (o["id"], q, g):
                raise erp.Bad("ref sudah dipakai untuk pengiriman lain")
            return {"surat_jalan": lama["nomor_kirim"], "faktur": lama["faktur"], "ulang": True}
        if o["status"] not in ("DIKONFIRMASI", "SEBAGIAN"):
            raise erp.Bad(f"status {o['status']}: belum bisa dikirim")
        b = v.sql("SELECT * FROM so_baris WHERE so_id=%s AND grade=%s FOR UPDATE", (o["id"], g)).fetchone()
        if not b or q > b["qty"] - b["terkirim"]:
            raise erp.Bad("jumlah melebihi sisa order")
        ambil = pemenuhan.gudang_ambil(o["id"])
        if ambil and ambil["status"] == "MENUNGGU":
            raise erp.Bad("order ambil di toko: serahkan lewat so_ambil_serahkan dengan kode pelanggan")
        asal = ambil["gudang"] if ambil else str(d.get("gudang") or "").strip().upper()[:30]
        #  reservasi dilepas dulu (dalam transaksi yang sama) supaya stok untuk order ini bisa keluar
        v.sql("UPDATE so_reservasi SET qty=qty-%s WHERE so_id=%s AND grade=%s", (q, o["id"], g))
        sj, inv = dok.nomor("SJ"), "" if cara == "gabung" else dok.nomor("INV")
        dari = gudang.ambil_untuk_kirim(o["id"], g, q, b["qty"] - b["terkirim"] - q, str(d.get("lokasi") or "").strip().upper()[:30],
                                       o["cabang"], asal)
        if inv:
            piutang.faktur(inv, o["pelanggan"], q * b["harga"], ent.BASE, hari, tempo, u["name"], (g, q, d.get("sku")), o["ppn"], cabang=o["cabang"])
        else:
            piutang.serah(sj, o["pelanggan"], q * b["harga"], hari, u["name"], (g, q, d.get("sku")), o["ppn"], o["cabang"])
        v.sql("UPDATE so_baris SET terkirim=terkirim+%s WHERE id=%s", (q, b["id"]))
        sisa = v.sql("SELECT SUM(qty-terkirim) FROM so_baris WHERE so_id=%s", (o["id"],)).fetchone()[0]
        status = "SEBAGIAN" if sisa else "SELESAI"
        v.sql("UPDATE so_order SET status=%s WHERE id=%s", (status, o["id"]))
        if not sisa:
            v.sql("DELETE FROM so_reservasi WHERE so_id=%s", (o["id"],))
            gudang.lepas(o["id"])
        v.sql("INSERT INTO so_kirim VALUES(%s,%s,%s,%s,%s,%s,%s,%s)", (erp.TENANT, ref, o["id"], b["id"], q, sj, inv, hari))
        dok.catat(o["nomor"], f"kirim {q} {g}: {sj}, faktur {inv or 'menyusul (gabungan)'}; status {status}", u["name"])
    return {"surat_jalan": sj, "faktur": inv, "status": status, "dari_bin": dari}


def _sidik_ambil(so_id: int, kode: str) -> str:
    return hashlib.sha256(f"{erp.TENANT}:{so_id}:{kode}".encode()).hexdigest()


def a_so_ambil_siapkan(d, u):
    """Kunci seluruh sisa order di satu gudang berlayanan ambil. Memanggil ulang menerbitkan kode baru."""
    asal = erp.text(d.get("gudang"), 30).upper()
    with v.tx():
        o = _ambil(d, "DIKONFIRMASI", "SEBAGIAN")
        if not v.sql("SELECT 1 FROM dom_titik WHERE tenant_id=%s AND gudang=%s AND ambil=1", (erp.TENANT, asal)).fetchone():
            raise erp.Bad(f"gudang {asal} belum melayani ambil di toko (titik_simpan ambil=ya)")
        gudang.lepas(o["id"])
        kurang = pemenuhan.alokasikan_order(o, asal)
        if kurang:
            raise erp.Bad(f"stok di {asal} tidak cukup: " + ", ".join(f"{g} kurang {n}" for g, n in kurang.items()))
        kode = f"{secrets.randbelow(1_000_000):06d}"
        v.sql("INSERT INTO dom_ambil(tenant_id,so_id,gudang,sidik) VALUES(%s,%s,%s,%s) ON CONFLICT(tenant_id,so_id) DO UPDATE "
              "SET gudang=excluded.gudang, sidik=excluded.sidik, coba=0, status='MENUNGGU'",
              (erp.TENANT, o["id"], asal, _sidik_ambil(o["id"], kode)))
        dok.catat(o["nomor"], f"siap diambil di {asal}", u["name"])
    return {"nomor": o["nomor"], "gudang": asal, "kode_ambil": kode}


def a_so_ambil_serahkan(d, u):
    """Cocokkan kode lalu keluarkan semua sisa barang. Lima kode salah mengunci sampai kode baru diterbitkan."""
    o = _ambil(d)
    a = pemenuhan.gudang_ambil(o["id"])
    if not a or a["status"] != "MENUNGGU":
        raise erp.Bad("order ini tidak sedang menunggu diambil")
    #  percobaan dicatat di luar transaksi penyerahan supaya tidak ikut dibatalkan
    if not v.sql("UPDATE dom_ambil SET coba=coba+1 WHERE tenant_id=%s AND so_id=%s AND coba<5 RETURNING coba",
                 (erp.TENANT, o["id"])).fetchone():
        raise erp.Bad("terlalu banyak kode salah: terbitkan kode baru (so_ambil_siapkan)")
    if not hmac.compare_digest(_sidik_ambil(o["id"], str(d.get("kode") or "").strip()), a["sidik"]):
        raise erp.Bad("kode ambil salah")
    with v.tx():
        o = _ambil(d, "DIKONFIRMASI", "SEBAGIAN")
        if not v.sql("UPDATE dom_ambil SET status='DISERAHKAN' WHERE tenant_id=%s AND so_id=%s AND status='MENUNGGU'",
                     (erp.TENANT, o["id"])).rowcount:
            raise erp.Bad("sudah diserahkan")
        kirim = [erp.jalankan("so_kirim", {"nomor": o["nomor"], "grade": b["grade"], "qty": b["qty"] - b["terkirim"],
                                           "ref": f"ambil:{o['nomor']}:{b['grade']}"}, u)
                 for b in _baris(o["id"]) if b["qty"] > b["terkirim"]]
        dok.catat(o["nomor"], f"diambil pelanggan di {a['gudang']}", u["name"])
    return {"nomor": o["nomor"], "kirim": kirim}


def a_so_tagih_gabung(d, u):
    pelanggan = erp.text(d.get("pelanggan"), 80)
    bulan = str(d.get("bulan") or erp.today()[:7]).strip()
    tempo = d.get("tempo") or (date.fromisoformat(erp.today()) + timedelta(30)).isoformat()
    with v.tx():
        hasil = piutang.gabung(dok.nomor("INV"), pelanggan, bulan, tempo, u["name"],
                               str(d.get("cabang") or "").strip().upper()[:8])
        for sj in hasil["surat_jalan"]:
            v.sql("UPDATE so_kirim SET faktur=%s WHERE tenant_id=%s AND nomor_kirim=%s", (hasil["faktur"], erp.TENANT, sj))
        for o in erp.all_("SELECT DISTINCT o.nomor FROM so_order o JOIN so_kirim k ON k.so_id=o.id WHERE k.tenant_id=%s AND k.faktur=%s",
                          (erp.TENANT, hasil["faktur"])):
            dok.catat(o["nomor"], f"ditagih pada faktur gabungan {hasil['faktur']}", u["name"])
    return hasil


def a_so_belum_faktur(d, u):
    r = erp.all_("SELECT pelanggan, substr(tanggal,1,7) bulan, COUNT(*) surat_jalan, SUM(dasar+pajak)::bigint nilai FROM ar_serah "
                 "WHERE tenant_id=%s AND faktur='' GROUP BY 1,2 ORDER BY 2,1", (erp.TENANT,))
    return [dict(x, nilai=erp.rm(x["nilai"])) for x in r]


def a_so_batal(d, u):
    with v.tx():
        o = _ambil(d, "PENAWARAN", "DIKONFIRMASI", "SEBAGIAN")
        alasan = erp.text(d.get("alasan"), 200)
        v.sql("DELETE FROM so_reservasi WHERE so_id=%s", (o["id"],))
        gudang.lepas(o["id"])
        v.sql("DELETE FROM dom_ambil WHERE tenant_id=%s AND so_id=%s", (erp.TENANT, o["id"]))
        #  yang sudah terkirim tetap tertagih; hanya sisa yang dibatalkan
        v.sql("UPDATE so_order SET status='BATAL' WHERE id=%s", (o["id"],))
        dok.catat(o["nomor"], f"{o['status']} -> BATAL: {alasan}", u["name"])
    return "dibatalkan"


def a_so_daftar(d, u):
    r = erp.all_(
        "SELECT o.nomor,o.pelanggan,o.status,o.berlaku,o.janji,o.cabang, string_agg(b.grade||' '||b.terkirim||'/'||b.qty, ', ' ORDER BY b.id) barang, "
        "SUM(b.qty*b.harga)::bigint dasar, o.ppn FROM so_order o JOIN so_baris b ON b.so_id=o.id WHERE o.tenant_id=%s "
        "GROUP BY o.id ORDER BY o.id DESC LIMIT 100", (erp.TENANT,))
    return [dict(nomor=x["nomor"], pelanggan=x["pelanggan"], status=x["status"], barang=x["barang"],
                 nilai=erp.rm(x["dasar"] + erp.pajak_sen(x["dasar"], x["ppn"])), berlaku=x["berlaku"], janji=x["janji"], cabang=x["cabang"]) for x in r]


def laba_order(nomor: str, bunga_tahunan: Decimal) -> dict:
    """Laba sejati: pendapatan - HPP terbukukan - biaya modal selama piutang belum dibayar."""
    o = _ambil({"nomor": nomor})
    jual = hpp = modal = Decimal(0)
    for k in erp.all_("SELECT nomor_kirim,faktur FROM so_kirim WHERE tenant_id=%s AND so_id=%s", (erp.TENANT, o["id"])):
        s = v.sql("SELECT dasar,pajak,tanggal FROM ar_serah WHERE tenant_id=%s AND surat_jalan=%s", (erp.TENANT, k["nomor_kirim"])).fetchone()
        f = v.sql("SELECT id,sisa,asing,pajak,tanggal FROM ar_faktur WHERE tenant_id=%s AND nomor=%s", (erp.TENANT, k["faktur"])).fetchone()
        #  gabungan: nilai dan HPP milik penyerahan ini saja; biaya modal dihitung sejak barang diserahkan
        src = f"serah:{erp.TENANT}:{k['nomor_kirim']}" if s else f"ar:{f['id']}"
        nilai, pajak, mulai = (s["dasar"] + s["pajak"], s["pajak"], s["tanggal"]) if s else (f["asing"], f["pajak"], f["tanggal"])
        h = v.sql("SELECT COALESCE(SUM(l.debit),0) FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id WHERE e.src=%s AND l.account='5000'",
                  (src,)).fetchone()[0]
        akhir = v.sql("SELECT MAX(tanggal) FROM ar_bayar WHERE tenant_id=%s AND faktur=%s", (erp.TENANT, f["id"])).fetchone()[0] if f else None
        sampai = akhir if f and not f["sisa"] and akhir else erp.today()
        hari = (date.fromisoformat(sampai) - date.fromisoformat(mulai)).days
        jual += nilai - pajak
        hpp += int(h)
        modal += nilai * bunga_tahunan / 100 * hari / 365
    modal = int(modal.to_integral_value(ROUND_HALF_UP))
    laba = int(jual - hpp) - modal
    return dict(nomor=o["nomor"], penjualan=erp.rm(int(jual)), hpp=erp.rm(int(hpp)), biaya_modal=erp.rm(modal),
                laba_sejati=erp.rm(laba), margin_persen=round(float(laba / jual * 100), 2) if jual else None)


def a_laba_order(d, u):
    bunga = desimal(d.get("bunga_tahunan"))
    if not 0 <= bunga <= 100:
        raise erp.Bad("bunga_tahunan 0..100 persen")
    return laba_order(erp.text(d.get("nomor"), 30).upper(), bunga)


AKSI = {
    "harga_set": ("owner", a_harga_set), "segmen_set": ("mkt", a_segmen_set), "harga_daftar": ("self", a_harga_daftar),
    "so_buat": ("mkt", a_so_buat), "so_konfirmasi": ("gl", a_so_konfirmasi), "so_kirim": ("inv", a_so_kirim),
    "so_batal": ("gl", a_so_batal),
    "so_ambil_siapkan": ("inv", a_so_ambil_siapkan), "so_ambil_serahkan": ("inv", a_so_ambil_serahkan), "so_tagih_gabung": ("gl", a_so_tagih_gabung),
    "so_belum_faktur": ("gl", a_so_belum_faktur), "so_daftar": ("self", a_so_daftar), "so_laba": ("report", a_laba_order),
}


def pasang() -> None:
    v._db.executescript(SKEMA)
    migrasi.naik(v._db, "019_so_cabang")
    erp.daftarkan_aksi(AKSI, baca={"harga_daftar", "so_daftar", "so_laba", "so_belum_faktur"})

