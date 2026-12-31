"""Kurir, AWB, pelacakan, dan COD untuk surat jalan sales order.

Alur: so_kirim (surat jalan + faktur) -> awb_buat -> webhook status bertanda tangan -> cod_setor
(melunasi faktur lewat piutang.bayar, biaya kurir ke akun 5100). Tidak ada jalur stok atau jurnal kedua.
Juga satu-satunya pencatat kiriman picking wave gudang (wave=N, tanpa COD); menggantikan TMS lama.
Ongkir dibukukan sekali: ongkir_bayar (tagihan kurir) atau potongan di cod_setor, tidak keduanya.
Order marketplace (pelanggan KANAL:) memakai logistik dan pencairan kanalnya sendiri (kanal_cair).
Nama, telepon, dan alamat penerima hanya diteruskan ke kurir, tidak disimpan.

Acuan:
  Ninja Van API, api-docs.ninjavan.co: OAuth 2.0 client credentials; Create Order 4.2; tanda tangan webhook
  X-Ninjavan-Hmac-Sha256 = base64(HMAC-SHA256(badan, client secret)); daftar "Webhook events".
  Wilson 1927, JASA 22(158); Brown, Cai & DasGupta 2001, Statistical Science 16(2): batas bawah proporsi.
Payload order mengikuti dokumentasi publik dan BELUM pernah dicoba ke sandbox Ninja Van.
Env: KURIR_NV_ID, KURIR_NV_SECRET, KURIR_NV_NEGARA (my), KURIR_NV_URL, KURIR_NV_PENGIRIM (JSON blok "from"),
     KURIR_SIM_SECRET (menyalakan kurir SIMULATOR). Tes: python test_kurir.py
"""
import asyncio
import base64
import csv
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from math import sqrt

import httpx

import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_dokumen as dok
import vexra_v31_jual as jual
import vexra_v31_migrasi as migrasi
import vexra_v31_pemenuhan as pemenuhan
import vexra_v31_piutang as piutang

SKEMA = """
CREATE TABLE IF NOT EXISTS kurir_kiriman(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, surat_jalan TEXT NOT NULL,
 kurir TEXT NOT NULL, awb TEXT NOT NULL DEFAULT '', so_nomor TEXT NOT NULL, faktur TEXT NOT NULL,
 cod_sen BIGINT NOT NULL DEFAULT 0 CHECK(cod_sen>=0), status TEXT NOT NULL, dibuat BIGINT NOT NULL,
 waktu_status BIGINT NOT NULL, selesai BIGINT NOT NULL DEFAULT 0, setoran TEXT NOT NULL DEFAULT '',
 ekspedisi TEXT NOT NULL DEFAULT '', ongkir_sen BIGINT NOT NULL DEFAULT 0, ongkir_ref TEXT NOT NULL DEFAULT '');
CREATE UNIQUE INDEX IF NOT EXISTS kurir_sj ON kurir_kiriman(tenant_id, surat_jalan) WHERE status<>'BATAL';
CREATE UNIQUE INDEX IF NOT EXISTS kurir_cod ON kurir_kiriman(tenant_id, faktur) WHERE cod_sen>0 AND status<>'BATAL';
CREATE UNIQUE INDEX IF NOT EXISTS kurir_awb ON kurir_kiriman(tenant_id, kurir, awb) WHERE awb<>'';
CREATE TABLE IF NOT EXISTS kurir_peristiwa(tenant_id TEXT NOT NULL, kurir TEXT NOT NULL, awb TEXT NOT NULL,
 sidik TEXT NOT NULL, peristiwa TEXT NOT NULL, waktu BIGINT NOT NULL, PRIMARY KEY(tenant_id, kurir, awb, sidik));
CREATE TABLE IF NOT EXISTS kurir_setoran(tenant_id TEXT NOT NULL, kurir TEXT NOT NULL, ref TEXT NOT NULL,
 sidik TEXT NOT NULL, bank_sen BIGINT NOT NULL, biaya_sen BIGINT NOT NULL, tanggal TEXT NOT NULL,
 oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, kurir, ref));
"""

KURIR = ("NINJAVAN", "SIMULATOR", "MANUAL")
AKHIR = ("TERKIRIM", "RETUR", "BATAL", "GAGAL_JEMPUT")
STATUS = ("DIBUAT", "DIJEMPUT", "JALAN", "DIANTAR", "GAGAL_ANTAR", "RETUR_JALAN", *AKHIR)
#  nama peristiwa persis dari dokumen Ninja Van; peristiwa lain dicatat tetapi tidak mengubah status
PERISTIWA = {
    "Pending Pickup": "DIBUAT", "Cancelled": "BATAL",
    "Pickup Exception, Max Attempts Reached": "GAGAL_JEMPUT",
    "Picked Up, In Transit to Origin Hub": "DIJEMPUT", "Arrived at Origin Hub": "JALAN",
    "On Vehicle for Delivery": "DIANTAR",
    "Delivery Exception, Pending Reschedule": "GAGAL_ANTAR",
    "Delivery Exception, Max Attempts Reached": "GAGAL_ANTAR",
    "Delivery Exception, Return to Sender Initiated": "RETUR_JALAN",
    "Delivered, Received by Customer": "TERKIRIM", "Returned to Sender": "RETUR",
}
ZONA = {"my": "Asia/Kuala_Lumpur", "sg": "Asia/Singapore", "id": "Asia/Jakarta", "ph": "Asia/Manila",
        "th": "Asia/Bangkok", "vn": "Asia/Ho_Chi_Minh"}
MACET_JAM = 72  # ambang operasional untuk tugas staf, bukan standar industri
_token = ["", 0.0]


def _kurir(x) -> str:
    k = str(x or "").strip().upper()
    if k not in KURIR:
        raise erp.Bad("kurir: " + ", ".join(KURIR))
    if k == "SIMULATOR" and not os.environ.get("KURIR_SIM_SECRET"):
        raise erp.Bad("simulator mati (isi KURIR_SIM_SECRET; jangan dipakai di produksi)")
    return k


def _rahasia(kurir: str) -> str:
    return os.environ.get({"NINJAVAN": "KURIR_NV_SECRET", "SIMULATOR": "KURIR_SIM_SECRET"}.get(kurir, ""), "")


#  ---------- adaptor Ninja Van ----------
def _nv(metode: str, jalur: str, badan: dict | None = None) -> dict:
    cid, rahasia = os.environ.get("KURIR_NV_ID", ""), _rahasia("NINJAVAN")
    if not cid or not rahasia:
        raise erp.Bad("KURIR_NV_ID dan KURIR_NV_SECRET belum diisi")
    dasar = os.environ.get("KURIR_NV_URL", "https://api.ninjavan.co").rstrip("/")
    dasar += "/" + os.environ.get("KURIR_NV_NEGARA", "my").lower()
    try:
        if time.time() >= _token[1]:
            r = httpx.post(dasar + "/2.0/oauth/access_token", timeout=15, json={
                "client_id": cid, "client_secret": rahasia, "grant_type": "client_credentials"})
            r.raise_for_status()
            j = r.json()
            _token[:] = [j["access_token"], time.time() + int(j.get("expires_in", 600)) - 60]
        r = httpx.request(metode, dasar + jalur, json=badan, timeout=20,
                          headers={"Authorization": "Bearer " + _token[0]})
        if r.status_code == 401:
            _token[1] = 0.0
        r.raise_for_status()
        return r.json() if r.content else {}
    except httpx.HTTPStatusError as e:
        raise erp.Bad(f"Ninja Van {e.response.status_code}: {e.response.text[:200]}") from e
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise erp.Bad(f"Ninja Van tidak bisa dihubungi: {type(e).__name__}") from e


def muatan_nv(sj: str, cod_sen: int, d: dict) -> dict:
    negara = os.environ.get("KURIR_NV_NEGARA", "my").lower()
    try:
        dari = json.loads(os.environ["KURIR_NV_PENGIRIM"])
    except (KeyError, ValueError) as e:
        raise erp.Bad("KURIR_NV_PENGIRIM harus JSON blok pengirim") from e
    ke = {"name": erp.text(d.get("nama"), 100), "phone_number": erp.text(d.get("telp"), 30),
          "address": {"address1": erp.text(d.get("alamat"), 200), "city": erp.text(d.get("kota"), 60),
                      "state": str(d.get("negeri") or "")[:60], "country": negara.upper(),
                      "postcode": erp.text(d.get("poskod"), 12)}}
    paket = {"is_pickup_required": False, "delivery_start_date": erp.today(),
             "delivery_timeslot": {"start_time": "09:00", "end_time": "18:00", "timezone": ZONA.get(negara, "UTC")},
             "dimensions": {"weight": erp.sen(d.get("berat_kg")) / 100}}
    if paket["dimensions"]["weight"] <= 0:
        raise erp.Bad("berat_kg harus lebih dari nol")
    if cod_sen:
        paket["cash_on_delivery"] = cod_sen / 100
    #  nomor permintaan turunan dari surat jalan: panggilan ulang tidak membuat paket kedua
    minta = hashlib.sha256(f"{erp.TENANT}:{sj}".encode()).hexdigest()[:9].upper()
    return {"service_type": "Parcel", "service_level": "Standard", "requested_tracking_number": minta,
            "reference": {"merchant_order_number": sj}, "from": dari, "to": ke, "parcel_job": paket}


#  ---------- status ----------
def _terapkan(baris_id: int) -> None:
    """Hitung ulang status dari peristiwa tersimpan; aman untuk kiriman ganda dan urutan terbalik."""
    k = v.sql("SELECT * FROM kurir_kiriman WHERE id=%s FOR UPDATE", (baris_id,)).fetchone()
    if not k["awb"]:
        return
    status, waktu = k["status"], k["waktu_status"]
    for p in erp.all_("SELECT peristiwa,waktu FROM kurir_peristiwa WHERE tenant_id=%s AND kurir=%s AND awb=%s "
                      "ORDER BY waktu,sidik", (erp.TENANT, k["kurir"], k["awb"])):
        baru = p["peristiwa"] if p["peristiwa"] in STATUS else PERISTIWA.get(p["peristiwa"])
        if not baru or status in AKHIR or (status == "RETUR_JALAN" and baru != "RETUR"):
            continue
        if baru in AKHIR or p["waktu"] >= waktu:
            status, waktu = baru, max(waktu, p["waktu"])
    if status == k["status"] and waktu == k["waktu_status"]:
        return
    v.sql("UPDATE kurir_kiriman SET status=%s, waktu_status=%s, selesai=%s WHERE id=%s",
          (status, waktu, waktu if status in AKHIR else 0, baris_id))
    if status != k["status"]:
        dok.catat(k["so_nomor"] or k["surat_jalan"], f"AWB {k['awb']} ({k['kurir']}): {status}", "kurir")
        if status in ("RETUR", "GAGAL_JEMPUT"):
            v.buat_tugas(erp.TENANT, "kurir", "kurir_" + status.lower(),
                         f"{k['so_nomor'] or k['surat_jalan']} AWB {k['awb']}: {'proses retur dan nota kredit' if status == 'RETUR' else 'jemput gagal'}")


def _catat(kurir: str, awb: str, peristiwa: str, waktu: int, sidik: str) -> None:
    with v.tx():
        v.sql("INSERT INTO kurir_peristiwa VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
              (erp.TENANT, kurir, awb, sidik, peristiwa[:100], waktu))
        k = v.sql("SELECT id FROM kurir_kiriman WHERE tenant_id=%s AND kurir=%s AND awb=%s",
                  (erp.TENANT, kurir, awb)).fetchone()
        if k:
            _terapkan(k[0])


def tanda(kurir: str, badan: bytes) -> str:
    return base64.b64encode(hmac.new(_rahasia(kurir).encode(), badan, hashlib.sha256).digest()).decode()


def terima(kurir: str, kepala: dict, badan: bytes) -> int:
    """Kode HTTP untuk webhook kurir. Peristiwa yang datang sebelum AWB tersimpan tetap dicatat."""
    if kurir not in ("NINJAVAN", "SIMULATOR") or not _rahasia(kurir):
        return 404
    if len(badan) > 100_000:
        return 413
    diberi = kepala.get("x-ninjavan-hmac-sha256", "").strip()
    if not hmac.compare_digest(tanda(kurir, badan).encode(), diberi.encode()):
        return 401
    try:
        j = json.loads(badan)
        awb, nama = str(j["tracking_id"])[:60], str(j.get("event") or j["status"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return 400
    try:
        waktu = int(datetime.fromisoformat(str(j.get("timestamp"))).timestamp())
    except ValueError:
        waktu = int(time.time())
    _catat(kurir, awb, nama, min(waktu, int(time.time()) + 300), hashlib.sha256(badan).hexdigest())
    return 200


#  ---------- aksi ----------
def _wave(x) -> int:
    return erp.whole(x, 1, 2_000_000_000)


def _sasaran(d) -> str:
    """Kunci kiriman: nomor surat jalan, atau WAVE-n untuk picking wave gudang."""
    if d.get("wave") and d.get("surat_jalan"):
        raise erp.Bad("isi surat_jalan atau wave, jangan keduanya")
    return f"WAVE-{_wave(d['wave'])}" if d.get("wave") else erp.text(d.get("surat_jalan"), 30).upper()


def _sumber(sj: str) -> dict:
    """Surat jalan sales order yang boleh dikirim kurir."""
    s = v.sql("SELECT k.faktur, k.so_id, o.nomor, o.pelanggan FROM so_kirim k JOIN so_order o ON o.id=k.so_id "
              "WHERE k.tenant_id=%s AND k.nomor_kirim=%s", (erp.TENANT, sj)).fetchone()
    if not s:
        raise erp.Bad("surat jalan tidak ditemukan")
    jual._ambil({"nomor": s["nomor"]}, "DIKONFIRMASI", "SEBAGIAN", "SELESAI")  # batas cabang pemakai
    if s["pelanggan"].startswith("KANAL:"):
        raise erp.Bad("order marketplace memakai logistik kanalnya")
    if pemenuhan.gudang_ambil(s["so_id"]):
        raise erp.Bad("order ambil di toko tidak dikirim kurir")
    return {"faktur": s["faktur"], "so": s["nomor"]}


def a_awb_buat(d, u):
    """surat_jalan atau wave. cod=ya menagih seluruh sisa faktur. MANUAL memerlukan awb dan ekspedisi."""
    kurir, sj = _kurir(d.get("kurir")), _sasaran(d)
    mau_cod = str(d.get("cod") or "").strip().lower() in ("ya", "1", "true")
    ekspedisi = erp.text(d.get("ekspedisi"), 40).upper() if kurir == "MANUAL" else ""
    resi = erp.text(d.get("awb"), 60).upper() if kurir == "MANUAL" else ""
    ongkir = erp.sen(d.get("ongkir") or 0)
    if ongkir < 0 or (ongkir and mau_cod):
        raise erp.Bad("ongkir tidak boleh negatif; biaya COD dicatat di cod_setor")
    wave = int(sj[5:]) if sj.startswith("WAVE-") else 0
    now = int(time.time())
    with v.tx():
        s = {"faktur": "", "so": ""} if wave else _sumber(sj)
        k = v.sql("SELECT * FROM kurir_kiriman WHERE tenant_id=%s AND surat_jalan=%s AND status<>'BATAL' FOR UPDATE",
                  (erp.TENANT, sj)).fetchone()
        if k and k["awb"]:
            return {"awb": k["awb"], "status": k["status"], "cod": erp.rm(k["cod_sen"]), "ulang": True}
        cod = 0
        if mau_cod:
            f = v.sql("SELECT sisa_asing, mata_uang FROM ar_faktur WHERE tenant_id=%s AND nomor=%s FOR UPDATE",
                      (erp.TENANT, s["faktur"])).fetchone()
            if not f or f["mata_uang"] != ent.BASE or f["sisa_asing"] <= 0:
                raise erp.Bad(f"COD perlu faktur {ent.BASE} yang belum lunas (faktur gabungan diterbitkan dulu)")
            cod = f["sisa_asing"]
        if k and (k["kurir"], k["cod_sen"]) != (kurir, cod):
            raise erp.Bad(f"pemesanan {sj} masih tertunda ke {k['kurir']}; batalkan dulu (awb_batal)")
        if wave and not k and not v.sql(
                "UPDATE wms_picking_waves SET status='DIKIRIM' WHERE id=%s AND tenant_id=%s AND status='DIAMBIL'",
                (wave, erp.TENANT)).rowcount:
            raise erp.Bad("wave tidak ditemukan atau bukan berstatus DIAMBIL")
        kid = k["id"] if k else v.sql(
            "INSERT INTO kurir_kiriman(tenant_id,surat_jalan,kurir,so_nomor,faktur,cod_sen,status,dibuat,waktu_status,"
            "ekspedisi,ongkir_sen) VALUES(%s,%s,%s,%s,%s,%s,'MEMESAN',%s,0,%s,%s) RETURNING id",
            (erp.TENANT, sj, kurir, s["so"], s["faktur"], cod, now, ekspedisi, ongkir)).fetchone()[0]
    #  panggilan kurir di luar transaksi modul; baris MEMESAN tinggal bila gagal dan bisa diulang
    if kurir == "NINJAVAN":
        awb = str(_nv("POST", "/4.2/orders", muatan_nv(sj, cod, d)).get("tracking_number") or "")
        if not awb:
            raise erp.Bad("Ninja Van tidak mengembalikan tracking_number")
    elif kurir == "SIMULATOR":
        awb = "SIM" + hashlib.sha256(f"{erp.TENANT}:{sj}:{kid}".encode()).hexdigest()[:10].upper()
    else:
        awb = resi
    with v.tx():
        v.sql("UPDATE kurir_kiriman SET awb=%s, status='DIBUAT' WHERE id=%s AND awb=''", (awb, kid))
        dok.catat(s["so"] or sj, f"AWB {awb} ({kurir}) untuk {sj}, COD {erp.rm(cod)}", u["name"])
        _terapkan(kid)
    return {"awb": awb, "status": "DIBUAT", "cod": erp.rm(cod)}


def _satu(d):
    sj = _sasaran(d)
    k = v.sql("SELECT * FROM kurir_kiriman WHERE tenant_id=%s AND surat_jalan=%s ORDER BY id DESC LIMIT 1",
              (erp.TENANT, sj)).fetchone()
    if not k:
        raise erp.Bad("belum ada kiriman kurir untuk surat jalan atau wave itu")
    if k["so_nomor"]:
        jual._ambil({"nomor": k["so_nomor"]}, "DIKONFIRMASI", "SEBAGIAN", "SELESAI")
    return k


def a_awb_batal(d, u):
    k = _satu(d)
    if k["status"] not in ("MEMESAN", "DIBUAT"):
        raise erp.Bad(f"status {k['status']}: paket sudah bergerak, tidak bisa dibatalkan")
    if k["kurir"] == "NINJAVAN" and k["awb"]:
        _nv("DELETE", "/2.2/orders/" + k["awb"])
    with v.tx():
        if not v.sql("UPDATE kurir_kiriman SET status='BATAL' WHERE id=%s AND status IN ('MEMESAN','DIBUAT')",
                     (k["id"],)).rowcount:
            raise erp.Bad("status sudah berubah, muat ulang")
        if k["surat_jalan"].startswith("WAVE-"):  # barang kembali menunggu dikirim
            v.sql("UPDATE wms_picking_waves SET status='DIAMBIL' WHERE id=%s AND tenant_id=%s",
                  (int(k["surat_jalan"][5:]), erp.TENANT))
        dok.catat(k["so_nomor"] or k["surat_jalan"], f"AWB {k['awb'] or '(belum terbit)'} dibatalkan", u["name"])
    return "dibatalkan"


def a_awb_status(d, u):
    """Status kurir MANUAL (tanpa API)."""
    k = _satu(d)
    status = str(d.get("status") or "").strip().upper()
    if k["kurir"] != "MANUAL" or status not in STATUS[1:] or k["status"] in AKHIR:
        raise erp.Bad("hanya kiriman MANUAL yang belum selesai; status: " + ", ".join(STATUS[1:]))
    now = int(time.time())
    _catat("MANUAL", k["awb"], status, now, f"{now}:{status}:{u['name']}"[:200])
    return {"awb": k["awb"], "status": _satu(d)["status"]}


def a_sim_maju(d, u):
    """Kirim satu peristiwa bertanda tangan lewat pintu webhook yang sama dengan kurir asli."""
    k = _satu(d)
    nama = str(d.get("peristiwa") or "")
    if k["kurir"] != "SIMULATOR" or nama not in PERISTIWA:
        raise erp.Bad("hanya kiriman SIMULATOR; peristiwa: " + " | ".join(PERISTIWA))
    badan = json.dumps({"tracking_id": k["awb"], "event": nama,
                        "timestamp": datetime.now(timezone.utc).isoformat()}).encode()
    terima("SIMULATOR", {"x-ninjavan-hmac-sha256": tanda("SIMULATOR", badan)}, badan)
    return {"awb": k["awb"], "status": _satu(d)["status"]}


def a_awb_daftar(d, u):
    return [{**r, "cod": erp.rm(r.pop("cod_sen")), "ongkir": erp.rm(r.pop("ongkir_sen"))} for r in erp.all_(
        "SELECT surat_jalan,so_nomor,kurir,ekspedisi,awb,status,cod_sen,setoran,ongkir_sen,ongkir_ref FROM kurir_kiriman "
        "WHERE tenant_id=%s ORDER BY id DESC LIMIT 200", (erp.TENANT,))]


def a_ongkir_bayar(d, u):
    """Bayar tagihan ongkir satu kiriman selesai (Dr 5100, Cr 1000). COD terkirim memakai cod_setor."""
    with v.tx():
        k = v.sql("SELECT * FROM kurir_kiriman WHERE id=%s FOR UPDATE", (_satu(d)["id"],)).fetchone()
        if k["ongkir_ref"]:
            raise erp.Bad("ongkir kiriman ini sudah dibukukan")
        if k["status"] not in ("TERKIRIM", "RETUR") or (k["cod_sen"] and k["status"] != "RETUR"):
            raise erp.Bad("ongkir dibayar setelah TERKIRIM atau RETUR; biaya COD terkirim lewat cod_setor")
        sen = erp.sen(d.get("jumlah")) if d.get("jumlah") else k["ongkir_sen"]
        if sen <= 0:
            raise erp.Bad("jumlah ongkir harus lebih dari nol")
        ref = f"ongkir:{erp.TENANT}:{k['id']}"
        erp.post(erp.day_of(d.get("tanggal") or erp.today()), f"Ongkir {k['surat_jalan']} AWB {k['awb']}",
                 [("5100", sen, 0), ("1000", 0, sen)], ref, u["name"])
        v.sql("UPDATE kurir_kiriman SET ongkir_sen=%s, ongkir_ref=%s WHERE id=%s", (sen, ref, k["id"]))
    return {"awb": k["awb"], "ongkir": erp.rm(sen)}


def a_awb_jejak(d, u):
    k = _satu(d)
    return [{"peristiwa": r["peristiwa"], "waktu": datetime.fromtimestamp(r["waktu"], timezone.utc).isoformat()}
            for r in erp.all_("SELECT peristiwa,waktu FROM kurir_peristiwa WHERE tenant_id=%s AND kurir=%s AND awb=%s "
                              "ORDER BY waktu,sidik", (erp.TENANT, k["kurir"], k["awb"]))]


#  ---------- setoran COD ----------
def a_cod_setor(d, u):
    """baris: "awb,jumlah_tertagih,biaya_kurir" dipisah ; atau enter. Semua cocok atau tidak ada yang dibukukan."""
    kurir, ref = _kurir(d.get("kurir")), erp.text(d.get("ref"), 40)
    tanggal, bank = erp.day_of(d.get("tanggal") or erp.today()), erp.sen(d.get("bank"))
    baris = []
    for r in csv.reader(str(d.get("baris") or "").replace(";", "\n").splitlines()):
        r = [x.strip() for x in r]
        if not any(r) or r[0].lower() == "awb":
            continue
        if len(r) != 3:
            raise erp.Bad("baris setoran: awb,jumlah,biaya")
        baris.append((r[0].upper(), erp.sen(r[1]), erp.sen(r[2])))
    if not baris or len(baris) > 5000 or len({b[0] for b in baris}) != len(baris):
        raise erp.Bad("setoran 1 sampai 5000 baris, tiap AWB sekali")
    if any(n <= 0 or biaya < 0 for _, n, biaya in baris):
        raise erp.Bad("jumlah harus positif dan biaya tidak negatif")
    biaya = sum(b[2] for b in baris)
    sidik = hashlib.sha256(json.dumps([tanggal, bank, sorted(baris)]).encode()).hexdigest()
    with v.tx():
        lama = v.sql("SELECT sidik FROM kurir_setoran WHERE tenant_id=%s AND kurir=%s AND ref=%s",
                     (erp.TENANT, kurir, ref)).fetchone()
        if lama:
            if lama[0] != sidik:
                raise erp.Bad(f"ref {ref} sudah dipakai untuk laporan yang berbeda")
            return {"ref": ref, "ulang": True}
        if sum(n for _, n, _ in baris) - biaya != bank:
            raise erp.Bad(f"tidak seimbang: tertagih dikurangi biaya {erp.rm(sum(n for _, n, _ in baris) - biaya)}, "
                          f"masuk bank {erp.rm(bank)}")
        salah, cocok = [], []
        for awb, jumlah, _ in baris:
            k = v.sql("SELECT k.*, f.sisa_asing FROM kurir_kiriman k JOIN ar_faktur f ON f.tenant_id=k.tenant_id "
                      "AND f.nomor=k.faktur WHERE k.tenant_id=%s AND k.kurir=%s AND k.awb=%s FOR UPDATE",
                      (erp.TENANT, kurir, awb)).fetchone()
            if not k or k["status"] != "TERKIRIM" or k["setoran"] or not k["cod_sen"]:
                salah.append(f"{awb}: {'bukan COD terkirim yang belum disetor' if k else 'tidak dikenal'}")
            elif jumlah != k["cod_sen"] or jumlah > k["sisa_asing"]:
                salah.append(f"{awb}: laporan {erp.rm(jumlah)}, COD {erp.rm(k['cod_sen'])}, sisa faktur {erp.rm(k['sisa_asing'])}")
            else:
                cocok.append(k)
        if salah:
            raise erp.Bad("tidak cocok, tidak ada yang dibukukan: " + " | ".join(salah[:20]))
        for k in cocok:
            piutang.bayar(k["faktur"], f"cod:{kurir}:{ref}:{k['awb']}", k["cod_sen"], tanggal, u["name"])
            v.sql("UPDATE kurir_kiriman SET setoran=%s WHERE id=%s", (ref, k["id"]))
        if biaya:  # pelunasan faktur mendebit bank penuh; biaya dipotong kurir sebelum masuk
            erp.post(tanggal, f"Biaya COD {kurir} {ref}", [("5100", biaya, 0), ("1000", 0, biaya)],
                     f"cod:{erp.TENANT}:{kurir}:{ref}", u["name"])
        v.sql("INSERT INTO kurir_setoran VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
              (erp.TENANT, kurir, ref, sidik, bank, biaya, tanggal, u["name"]))
    return {"ref": ref, "awb_lunas": len(cocok), "biaya": erp.rm(biaya), "bank": erp.rm(bank)}


def a_cod_belum(d, u):
    """COD sudah diterima pembeli tetapi uangnya belum disetor kurir."""
    now = time.time()
    return [{"kurir": r["kurir"], "awb": r["awb"], "so": r["so_nomor"], "cod": erp.rm(r["cod_sen"]),
             "umur_hari": int((now - r["selesai"]) // 86400)} for r in erp.all_(
        "SELECT kurir,awb,so_nomor,cod_sen,selesai FROM kurir_kiriman WHERE tenant_id=%s AND status='TERKIRIM' "
        "AND cod_sen>0 AND setoran='' ORDER BY selesai LIMIT 500", (erp.TENANT,))]


#  ---------- rapor dan pengawasan ----------
def wilson_bawah(sukses: int, n: int, z: float = 1.959963984540054) -> float:
    """Batas bawah selang Wilson 95%: kurir dengan sedikit data tidak tampak sempurna."""
    if n <= 0:
        return 0.0
    p = sukses / n
    return max(0.0, (p + z * z / (2 * n) - z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n))


def a_kurir_rapor(d, u):
    hasil = []
    for r in erp.all_(
            "SELECT COALESCE(NULLIF(ekspedisi,''),kurir) AS nama, CASE WHEN cod_sen>0 THEN 'COD' ELSE 'PREPAID' END AS jenis, "
            "COUNT(*) FILTER (WHERE status='TERKIRIM') AS terkirim, COUNT(*) FILTER (WHERE status='RETUR') AS retur, "
            "percentile_cont(0.5) WITHIN GROUP (ORDER BY selesai-dibuat) FILTER (WHERE status='TERKIRIM') AS median "
            "FROM kurir_kiriman WHERE tenant_id=%s GROUP BY 1,2 ORDER BY 1,2", (erp.TENANT,)):
        n = r["terkirim"] + r["retur"]
        hasil.append({"kurir": r["nama"], "jenis": r["jenis"], "selesai": n, "retur": r["retur"],
                      "sukses_persen": round(100 * r["terkirim"] / n, 1) if n else None,
                      "batas_bawah_95": round(100 * wilson_bawah(r["terkirim"], n), 1) if n else None,
                      "median_hari": round(float(r["median"]) / 86400, 1) if r["median"] is not None else None})
    return hasil


def periksa_macet() -> int:
    batas = int(time.time()) - MACET_JAM * 3600
    macet = erp.all_("SELECT so_nomor,awb,surat_jalan FROM kurir_kiriman WHERE tenant_id=%s AND status<>ALL(%s) "
                     "AND GREATEST(dibuat,waktu_status)<%s ORDER BY id LIMIT 200", (erp.TENANT, list(AKHIR), batas))
    for k in macet:
        v.buat_tugas(erp.TENANT, "kurir", "kurir_macet",
                     f"{k['so_nomor']} {k['awb'] or k['surat_jalan']}: tidak ada kabar lebih dari {MACET_JAM} jam")
    return len(macet)


def pindah_tms() -> int:
    """Salin baris TMS lama (tms_shipments) perusahaan ini ke kurir_kiriman, lalu hapus asalnya. Aman diulang."""
    with v.tx():
        if not v.sql("SELECT to_regclass('tms_shipments')").fetchone()[0]:
            return 0
        lama = erp.all_("SELECT * FROM tms_shipments WHERE tenant_id=%s ORDER BY id FOR UPDATE", (erp.TENANT,))
        now = int(time.time())
        for r in lama:
            awb = r["resi"].strip().upper()
            if v.sql("SELECT 1 FROM kurir_kiriman WHERE tenant_id=%s AND kurir='MANUAL' AND awb=%s",
                     (erp.TENANT, awb)).fetchone():
                awb = f"{awb}-{r['id']}"  # resi kembar di data lama tidak boleh menghilangkan baris
            tiba = r["status"] == "TIBA"
            #  baris TIBA sudah dijurnal oleh TMS lama dengan sumber tms:<perusahaan>:<id>
            v.sql("INSERT INTO kurir_kiriman(tenant_id,surat_jalan,kurir,awb,so_nomor,faktur,status,dibuat,waktu_status,"
                  "selesai,ekspedisi,ongkir_sen,ongkir_ref) VALUES(%s,%s,'MANUAL',%s,'','',%s,%s,%s,%s,%s,%s,%s)",
                  (erp.TENANT, f"WAVE-{r['wave']}", awb, "TERKIRIM" if tiba else "JALAN", now, now,
                   now if tiba else 0, r["kurir"].strip().upper(), r["ongkir"],
                   f"tms:{erp.TENANT}:{r['id']}" if tiba else ""))
        v.sql("DELETE FROM tms_shipments WHERE tenant_id=%s", (erp.TENANT,))
        #  tabel dibuang hanya bila pasti kosong untuk semua perusahaan (RLS tidak menyembunyikan baris)
        if not v.sql("SELECT row_security_active('tms_shipments'::regclass)").fetchone()[0] \
                and not v.sql("SELECT 1 FROM tms_shipments LIMIT 1").fetchone():
            v.sql("DROP TABLE tms_shipments")
    return len(lama)


AKSI = {
    "awb_buat": ("inv", a_awb_buat), "awb_batal": ("inv", a_awb_batal), "awb_status": ("inv", a_awb_status),
    "awb_daftar": ("inv", a_awb_daftar), "awb_jejak": ("inv", a_awb_jejak), "kurir_sim_maju": ("owner", a_sim_maju),
    "ongkir_bayar": ("gl", a_ongkir_bayar),
    "cod_setor": ("gl", a_cod_setor), "cod_belum": ("gl", a_cod_belum), "kurir_rapor": ("inv", a_kurir_rapor),
}


def pasang(app) -> None:
    from fastapi import Request
    from fastapi.responses import JSONResponse

    v._db.executescript(SKEMA)
    migrasi.naik(v._db, "034_kurir_gabung_tms")
    pindah_tms()
    erp.daftarkan_aksi(AKSI, baca={"awb_daftar", "awb_jejak", "cod_belum", "kurir_rapor"})

    @app.post("/kurir/{kurir}")
    async def kurir_masuk(kurir: str, request: Request):
        badan = await request.body()
        kode = await asyncio.to_thread(terima, kurir.upper(), {k.lower(): x for k, x in request.headers.items()}, badan)
        return JSONResponse({"ok": kode == 200}, status_code=kode)

    @v.daftar("kurir_macet")
    async def awasi():
        await asyncio.to_thread(periksa_macet)

