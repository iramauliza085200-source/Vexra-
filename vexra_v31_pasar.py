"""Adapter Shopee, Lazada, TikTok Shop: tanda tangan, token, verifikasi push, tarik order, dorong stok.

Hanya lapisan jaringan. Order, stok, piutang, dan jurnal tetap diurus vexra_v31_omni (tidak ada jalur kedua).
Rahasia aplikasi: env PASAR_ID_<AKUN> (partner_id/app_key), PASAR_KEY_<AKUN> (partner_key/app_secret),
PASAR_URL_<AKUN> (Shopee: URL push persis seperti di konsol), PASAR_HOST_<AKUN> (opsional: sandbox atau negara lain,
dipakai juga untuk penyegaran token). Token toko disandikan dengan FIELD_KEY.
Rujukan: open.shopee.com/developer-guide; open.lazada.com (Signature algorithm, Push Mechanism);
partner.tiktokshop.com/docv2. BELUM diuji ke sandbox resmi: kunci aplikasi diperlukan.
Tanpa kunci: jalankan simulator_pasar.py dan arahkan PASAR_HOST_<AKUN> ke sana. Tes: python test_pasar.py
"""
import hashlib
import hmac
import json
import logging
import os
import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import urlencode
from xml.sax.saxutils import escape

import httpx

import vexra_v31_base as v
import vexra_v31_erp as erp
from vexra_v31_rahasia import buka, sandi

JENIS = ("shopee", "lazada", "tiktok")
HOST = {"shopee": "https://partner.shopeemobile.com", "lazada": "https://api.lazada.com.my/rest",
        "tiktok": "https://open-api.tiktokglobalshop.com"}
AUTH = {"lazada": "https://auth.lazada.com/rest", "tiktok": "https://auth.tiktok-shops.com"}

SKEMA = """
CREATE TABLE IF NOT EXISTS kanal_token(tenant_id TEXT NOT NULL, akun TEXT NOT NULL, toko TEXT NOT NULL,
 cipher TEXT NOT NULL DEFAULT '', akses TEXT NOT NULL DEFAULT '', segar TEXT NOT NULL,
 habis BIGINT NOT NULL DEFAULT 0, klaim BIGINT NOT NULL DEFAULT 0, tarik_sampai BIGINT NOT NULL DEFAULT 0,
 PRIMARY KEY(tenant_id, akun));
CREATE TABLE IF NOT EXISTS kanal_listing(tenant_id TEXT NOT NULL, akun TEXT NOT NULL, sku TEXT NOT NULL,
 item_id TEXT NOT NULL, model_id TEXT NOT NULL DEFAULT '0', gudang TEXT NOT NULL DEFAULT '',
 terkirim BIGINT NOT NULL DEFAULT -1, galat TEXT NOT NULL DEFAULT '', PRIMARY KEY(tenant_id, akun, sku));
"""


_RAHASIA_URL = re.compile(r"\b(access_token|app_secret|refresh_token|sign)=[^&\s\"]+")


def _samarkan(catatan: logging.LogRecord) -> bool:
    """httpx mencatat URL utuh pada INFO; token dan rahasia disamarkan sebelum ditulis."""
    teks = catatan.getMessage()
    bersih = _RAHASIA_URL.sub(r"\1=***", teks)
    if bersih != teks:
        catatan.msg, catatan.args = bersih, ()
    return True


logging.getLogger("httpx").addFilter(_samarkan)


def _hmac(kunci: str, teks) -> str:
    teks = teks.encode() if isinstance(teks, str) else teks
    return hmac.new(kunci.encode(), teks, hashlib.sha256).hexdigest()


def _env(nama: str, akun: str) -> str:
    x = os.environ.get(f"PASAR_{nama}_{akun}", "")
    if not x:
        raise erp.Bad(f"env PASAR_{nama}_{akun} belum diisi")
    return x


def _host(akun: str, baku: str) -> str:
    h = os.environ.get("PASAR_HOST_" + akun, "").rstrip("/")
    if h and not h.startswith(("https://", "http://127.0.0.1:")):
        raise erp.Bad(f"env PASAR_HOST_{akun} wajib https")
    return h or baku


#  ---------- tanda tangan ----------
def tanda_shopee(kunci, partner, jalur, ts, token="", toko="") -> str:
    return _hmac(kunci, f"{partner}{jalur}{ts}{token}{toko}")


def tanda_lazada(rahasia, jalur, param: dict) -> str:
    return _hmac(rahasia, jalur + "".join(f"{k}{param[k]}" for k in sorted(param) if k != "sign")).upper()


def tanda_tiktok(rahasia, jalur, param: dict, badan: str = "") -> str:
    q = "".join(f"{k}{param[k]}" for k in sorted(param) if k not in ("sign", "access_token"))
    return _hmac(rahasia, rahasia + jalur + q + badan + rahasia)


#  ---------- push ----------
def push(jenis: str, akun: str, kepala: dict, badan: bytes) -> tuple:
    """(kode HTTP, nomor order atau None). Tanda tangan diperiksa sebelum JSON dibaca."""
    kunci = os.environ.get("PASAR_KEY_" + akun, "")
    awal = os.environ.get("PASAR_URL_" + akun, "") + "|" if jenis == "shopee" else os.environ.get("PASAR_ID_" + akun, "")
    tanda = str(kepala.get("authorization") or "").lower()
    if not (kunci and awal.strip("|") and tanda.isascii()
            and hmac.compare_digest(_hmac(kunci, awal.encode() + badan), tanda)):
        return 401, None
    try:
        p = json.loads(badan)
        d = p.get("data") or {}
        no = d.get({"shopee": "ordersn", "lazada": "trade_order_id", "tiktok": "order_id"}[jenis])
        toko = str(p.get("seller_id" if jenis == "lazada" else "shop_id") or d.get("seller_id") or "")
    except (ValueError, AttributeError):
        return 400, None
    r = v.sql("SELECT toko FROM kanal_token WHERE tenant_id=%s AND akun=%s", (erp.TENANT, akun)).fetchone()
    if not r or toko != r[0]:
        return 403 if no else 200, None
    return 200, str(no)[:60] if no else None


#  ---------- transport ----------
def _http(metode: str, url: str, **kw) -> dict:
    try:
        r = httpx.request(metode, url, timeout=10, **kw)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as e:
        #  URL sengaja tidak disertakan: memuat token dan tanda tangan
        kode = getattr(getattr(e, "response", None), "status_code", "")
        raise erp.Bad(f"marketplace tidak terjangkau ({type(e).__name__} {kode})".strip()) from None


def _sah(jenis: str, j: dict) -> dict:
    galat = j.get("error") if jenis == "shopee" else str(j.get("code", "0")) not in ("0", "")
    if galat:
        raise erp.Bad(f"{jenis}: {str(j.get('message') or j.get('error') or j.get('code'))[:200]}")
    return j


def _tukar(akun: str, jenis: str, toko: str, segar: str = "", kode: str = "") -> tuple:
    """Satu-satunya pintu token: kode otorisasi (pertama kali) atau refresh token -> (akses, segar, habis)."""
    now, aid, kunci = int(time.time()), _env("ID", akun), _env("KEY", akun)
    if jenis == "shopee":
        jalur = "/api/v2/auth/token/get" if kode else "/api/v2/auth/access_token/get"
        q = {"partner_id": aid, "timestamp": now, "sign": tanda_shopee(kunci, aid, jalur, now)}
        badan = {"partner_id": int(aid), "shop_id": int(toko), **({"code": kode} if kode else {"refresh_token": segar})}
        j = _sah(jenis, _http("POST", f"{_host(akun, HOST[jenis])}{jalur}?{urlencode(q)}", json=badan))
        return j["access_token"], j["refresh_token"], now + int(j["expire_in"])
    if jenis == "lazada":
        jalur = "/auth/token/create" if kode else "/auth/token/refresh"
        p = {"app_key": aid, "sign_method": "sha256", "timestamp": str(now * 1000),
             **({"code": kode} if kode else {"refresh_token": segar})}
        p["sign"] = tanda_lazada(kunci, jalur, p)
        j = _sah(jenis, _http("POST", _host(akun, AUTH[jenis]) + jalur, data=p))
        return j["access_token"], j["refresh_token"], now + int(j["expires_in"])
    jalur = "/api/v2/token/get" if kode else "/api/v2/token/refresh"
    p = {"app_key": aid, "app_secret": kunci, "grant_type": "authorized_code" if kode else "refresh_token",
         **({"auth_code": kode} if kode else {"refresh_token": segar})}
    j = _sah(jenis, _http("GET", _host(akun, AUTH[jenis]) + jalur, params=p))["data"]
    return j["access_token"], j["refresh_token"], int(j["access_token_expire_in"])


def _segarkan(akun: str, jenis: str) -> None:
    """Satu penyegar pada satu waktu (refresh token berputar); jaringan di luar transaksi."""
    now, k = int(time.time()), (erp.TENANT, akun)
    r = v.sql("UPDATE kanal_token SET klaim=%s WHERE tenant_id=%s AND akun=%s AND klaim<%s RETURNING segar,toko",
              (now + 30, *k, now)).fetchone()
    if not r:
        raise erp.Bad("token sedang disegarkan; dicoba lagi")
    try:
        akses, baru, habis = _tukar(akun, jenis, r[1], segar=buka(r[0]))
        v.sql("UPDATE kanal_token SET akses=%s, segar=%s, habis=%s, klaim=0 WHERE tenant_id=%s AND akun=%s",
              (sandi(akses), sandi(baru), habis, *k))
    except Exception:
        v.sql("UPDATE kanal_token SET klaim=0 WHERE tenant_id=%s AND akun=%s", k)
        raise


def _token(akun: str, jenis: str):
    q = "SELECT * FROM kanal_token WHERE tenant_id=%s AND akun=%s"
    r = v.sql(q, (erp.TENANT, akun)).fetchone()
    if not r:
        raise erp.Bad(f"{akun}: token toko belum diisi (kanal_token_set)")
    if r["habis"] < time.time() + 600:
        _segarkan(akun, jenis)
        r = v.sql(q, (erp.TENANT, akun)).fetchone()
    return r


def panggil(akun: str, jenis: str, jalur: str, query: dict | None = None, badan: dict | None = None) -> dict:
    """Panggilan API toko bertanda tangan. badan != None berarti POST."""
    t, aid, kunci = _token(akun, jenis), _env("ID", akun), _env("KEY", akun)
    akses, ts, q = buka(t["akses"]), int(time.time()), dict(query or {})
    metode, kw = "GET" if badan is None else "POST", {}
    if jenis == "shopee":
        q.update(partner_id=aid, timestamp=ts, access_token=akses, shop_id=t["toko"],
                 sign=tanda_shopee(kunci, aid, jalur, ts, akses, t["toko"]))
        if badan is not None:
            kw["json"] = badan
    elif jenis == "lazada":
        q.update(badan or {})
        q.update(app_key=aid, access_token=akses, sign_method="sha256", timestamp=str(ts * 1000))
        q = {k: str(x) for k, x in q.items()}
        q["sign"] = tanda_lazada(kunci, jalur, q)
        if badan is not None:
            kw["data"], q = q, {}
    else:
        q.update(app_key=aid, timestamp=str(ts))
        if t["cipher"]:
            q["shop_cipher"] = t["cipher"]
        isi = "" if badan is None else json.dumps(badan, separators=(",", ":"))
        q["sign"] = tanda_tiktok(kunci, jalur, q, isi)
        kw["headers"] = {"x-tts-access-token": akses, "content-type": "application/json"}
        if badan is not None:
            kw["content"] = isi.encode()
    return _sah(jenis, _http(metode, _host(akun, HOST[jenis]) + jalur, params=q or None, **kw))


#  ---------- order ----------
def _bentuk(no, keadaan, uang, pajak, baris: dict, pembeli="") -> dict:
    """Bentuk sama dengan omni.normal. total = nilai barang; ongkir/biaya platform masuk lewat laporan pencairan."""
    daftar = [[s, q, str(n)] for s, (q, n) in baris.items()]
    return {"no": str(no), "keadaan": keadaan, "uang": uang, "pajak": str(pajak), "baris": daftar,
            "total": str(sum((n for _, n in baris.values()), Decimal(0))), "pembeli": str(pembeli or ""),
            "telp": "", "lat": "", "lon": ""}


def _tambah(baris: dict, sku, qty: int, nilai) -> None:
    b = baris.setdefault(str(sku or ""), [0, Decimal(0)])
    b[0] += qty
    b[1] += Decimal(str(nilai))


def ambil(akun: str, jenis: str, no: str) -> dict:
    baris: dict = {}
    if jenis == "shopee":
        o = panggil(akun, jenis, "/api/v2/order/get_order_detail", {
            "order_sn_list": no, "response_optional_fields": "item_list,total_amount,buyer_user_id"
        })["response"]["order_list"][0]
        for b in o.get("item_list") or []:
            n = int(b["model_quantity_purchased"])
            _tambah(baris, b.get("model_sku") or b.get("item_sku"), n, Decimal(str(b["model_discounted_price"])) * n)
        s = o["order_status"]
        keadaan = ("BATAL" if s == "CANCELLED" else
                   "BAYAR" if s in ("READY_TO_SHIP", "PROCESSED", "SHIPPED", "TO_CONFIRM_RECEIVE", "COMPLETED") else "TUNGGU")
        return _bentuk(no, keadaan, o.get("currency") or "", 0, baris, o.get("buyer_user_id"))
    if jenis == "lazada":
        semua = panggil(akun, jenis, "/order/items/get", {"order_id": no})["data"]
        hidup = [b for b in semua if str(b.get("status")).lower() not in ("canceled", "failed")]
        pajak = Decimal(0)
        for b in hidup:  # satu baris Lazada = satu unit
            _tambah(baris, b.get("sku"), 1, Decimal(str(b["item_price"])) - Decimal(str(b.get("voucher_seller") or 0)))
            pajak += Decimal(str(b.get("tax_amount") or 0))
        status = {str(b.get("status")).lower() for b in hidup}
        keadaan = "BATAL" if semua and not hidup else "TUNGGU" if not status or "unpaid" in status else "BAYAR"
        return _bentuk(no, keadaan, str((semua or [{}])[0].get("currency") or ""), pajak, baris)
    o = panggil(akun, jenis, "/order/202309/orders", {"ids": no})["data"]["orders"][0]
    for b in o.get("line_items") or []:
        _tambah(baris, b.get("seller_sku"), int(b.get("quantity") or 1),
                Decimal(str(b["sale_price"])) * int(b.get("quantity") or 1))
    s, bayar = o["status"], o.get("payment") or {}
    keadaan = "BATAL" if s == "CANCELLED" else "TUNGGU" if s in ("UNPAID", "ON_HOLD") else "BAYAR"
    return _bentuk(no, keadaan, bayar.get("currency") or "", bayar.get("tax") or 0, baris, o.get("user_id"))


def daftar_berubah(akun: str, jenis: str, sejak: int, sampai: int) -> list:
    """[(nomor, penanda perubahan)] dalam jendela waktu: jaring pengaman bila push hilang."""
    hasil, lanjut = [], ""
    for _ in range(50):
        if jenis == "shopee":
            r = panggil(akun, jenis, "/api/v2/order/get_order_list", {
                "time_range_field": "update_time", "time_from": sejak, "time_to": sampai,
                "page_size": 100, "cursor": lanjut})["response"]
            hasil += [(o["order_sn"], sampai) for o in r.get("order_list") or []]
            lanjut = r.get("next_cursor") if r.get("more") else ""
        elif jenis == "lazada":
            r = panggil(akun, jenis, "/orders/get", {
                "update_after": datetime.fromtimestamp(sejak, UTC).isoformat(timespec="seconds"),
                "offset": len(hasil), "limit": 100, "sort_by": "updated_at", "sort_direction": "ASC"})["data"]
            hasil += [(str(o["order_id"]), o.get("updated_at")) for o in r.get("orders") or []]
            lanjut = "1" if r.get("orders") and len(hasil) < int(r.get("countTotal") or 0) else ""
        else:
            q = {"page_size": 100, **({"page_token": lanjut} if lanjut else {})}
            r = panggil(akun, jenis, "/order/202309/orders/search", q, {"update_time_ge": sejak})["data"]
            hasil += [(o["id"], o.get("update_time")) for o in r.get("orders") or []]
            lanjut = r.get("next_page_token")
        if not lanjut:
            return hasil
    raise erp.Bad(f"{akun}: order berubah melebihi 50 halaman")


#  ---------- stok ----------
def dorong_stok(akun: str, jenis: str, atp: dict) -> dict:
    """Kirim hanya SKU yang jumlahnya berubah. atp: {sku: jumlah} dari omni (sudah dikurangi buffer)."""
    ubah: dict = {}
    for r in erp.all_("SELECT * FROM kanal_listing WHERE tenant_id=%s AND akun=%s ORDER BY item_id, sku",
                      (erp.TENANT, akun)):
        n = atp.get(r["sku"], 0)  # pemetaan dihapus = stok nol, bukan angka lama
        if n != r["terkirim"]:
            ubah.setdefault(r["item_id"], []).append((r, n))
    berhasil = gagal = 0
    for item, semua in ubah.items():
        for i in range(0, len(semua), 20):
            kelompok = semua[i:i + 20]
            try:
                _kirim(akun, jenis, item, kelompok)
                galat, berhasil = "", berhasil + len(kelompok)
            except erp.Bad as e:
                galat, gagal = str(e)[:300], gagal + len(kelompok)
                v.buat_tugas(erp.TENANT, "kanal:" + akun, "stok_kanal_gagal", f"{akun} item {item}: {galat[:150]}")
            for r, n in kelompok:  # gagal: terkirim=-1 supaya dicoba lagi
                v.sql("UPDATE kanal_listing SET terkirim=%s, galat=%s WHERE tenant_id=%s AND akun=%s AND sku=%s",
                      (-1 if galat else n, galat, erp.TENANT, akun, r["sku"]))
    return {"terkirim": berhasil, "gagal": gagal}


def _kirim(akun: str, jenis: str, item: str, kelompok: list) -> None:
    if jenis == "shopee":
        daftar = [{"model_id": int(r["model_id"]), "seller_stock": [
            {**({"location_id": r["gudang"]} if r["gudang"] else {}), "stock": n}]} for r, n in kelompok]
        j = panggil(akun, jenis, "/api/v2/product/update_stock", badan={"item_id": int(item), "stock_list": daftar})
        salah = (j.get("response") or {}).get("failure_list")
    elif jenis == "lazada":
        sku = ""
        for r, n in kelompok:
            jml = f"<SellableQuantity>{n}</SellableQuantity>"
            if r["gudang"]:
                jml = (f"<MultiWarehouseInventories><MultiWarehouseInventory><WarehouseCode>{escape(r['gudang'])}"
                       f"</WarehouseCode>{jml}</MultiWarehouseInventory></MultiWarehouseInventories>")
            sku += f"<Sku><ItemId>{item}</ItemId><SkuId>{r['model_id']}</SkuId>{jml}</Sku>"
        panggil(akun, jenis, "/product/stock/sellable/update",
                badan={"payload": f"<Request><Product><Skus>{sku}</Skus></Product></Request>"})
        salah = None
    else:
        daftar = [{"id": r["model_id"], "inventory": [{"warehouse_id": r["gudang"], "quantity": n}]} for r, n in kelompok]
        j = panggil(akun, jenis, f"/product/202309/products/{item}/inventory/update", badan={"skus": daftar})
        salah = (j.get("data") or {}).get("errors")
    if salah:
        raise erp.Bad(f"{jenis} menolak sebagian: {json.dumps(salah)[:200]}")


#  ---------- pengaturan ----------
def token_set(akun: str, jenis: str, toko: str, segar: str = "", cipher: str = "", kode: str = "") -> dict:
    if not os.getenv("FIELD_KEY"):
        raise erp.Bad("FIELD_KEY wajib diisi sebelum menyimpan token marketplace")
    if jenis in ("shopee", "tiktok") and not toko.isdigit():
        raise erp.Bad("ID toko harus angka")
    if jenis == "tiktok" and not cipher:
        raise erp.Bad("TikTok Shop butuh shop_cipher")
    if bool(segar) == bool(kode):
        raise erp.Bad("isi salah satu: kode otorisasi atau refresh token")
    akses, habis = "", 0
    if kode:
        akses, segar, habis = _tukar(akun, jenis, toko, kode=kode)
        akses = sandi(akses)
    v.sql("INSERT INTO kanal_token(tenant_id,akun,toko,cipher,segar,akses,habis) VALUES(%s,%s,%s,%s,%s,%s,%s) "
          "ON CONFLICT(tenant_id,akun) DO UPDATE SET toko=EXCLUDED.toko, cipher=EXCLUDED.cipher, "
          "segar=EXCLUDED.segar, akses=EXCLUDED.akses, habis=EXCLUDED.habis, klaim=0",
          (erp.TENANT, akun, toko, cipher, sandi(segar), akses, habis))
    return {"akun": akun, "toko": toko}


def listing_set(akun: str, jenis: str, sku: str, item_id: str, model_id: str, gudang: str) -> dict:
    if not (item_id.isdigit() and model_id.isdigit()):
        raise erp.Bad("item_id dan model_id harus angka")
    if jenis == "tiktok" and not gudang:
        raise erp.Bad("TikTok Shop butuh warehouse_id")
    v.sql("INSERT INTO kanal_listing(tenant_id,akun,sku,item_id,model_id,gudang) VALUES(%s,%s,%s,%s,%s,%s) "
          "ON CONFLICT(tenant_id,akun,sku) DO UPDATE SET item_id=EXCLUDED.item_id, model_id=EXCLUDED.model_id, "
          "gudang=EXCLUDED.gudang, terkirim=-1, galat=''",
          (erp.TENANT, akun, sku, item_id, model_id, gudang))
    return {"sku": sku, "item_id": item_id, "model_id": model_id}

