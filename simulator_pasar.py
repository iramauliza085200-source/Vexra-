"""Simulator Shopee, Lazada, TikTok Shop untuk mencoba alur tanpa kunci asli. Bukan bagian produksi.

Pakai database TERPISAH: order simulasi benar-benar memesan stok.
  python simulator_pasar.py                               # server di 127.0.0.1:8900
  python simulator_pasar.py push shopee SHO ORDER1        # kirim notifikasi order ke aplikasi (SIM_APP)
Env aplikasi: PASAR_HOST_<AKUN>=http://127.0.0.1:8900, PASAR_ID_<AKUN>=1001, PASAR_KEY_<AKUN>=kunci-uji,
FIELD_KEY, (Shopee) PASAR_URL_<AKUN>=<SIM_APP>/omni/<AKUN>. Toko di kanal_token_set: 555, kode apa saja.
SKU order: SIM_SKU (S1), mata uang: SIM_UANG (MYR). Pindah ke asli: hapus PASAR_HOST_<AKUN>, isi ID/KEY asli.
"""
import hashlib
import hmac
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import httpx

KUNCI, TOKO = "kunci-uji", "555"
catat: list = []
mode = {"tolak": False}


def h(teks):
    return hmac.new(KUNCI.encode(), teks.encode() if isinstance(teks, str) else teks, hashlib.sha256).hexdigest()


def push(jenis: str, akun: str, nomor: str, app: str) -> tuple:
    """(badan, header) notifikasi order bertanda tangan."""
    if jenis == "shopee":
        isi = {"code": 3, "shop_id": int(TOKO), "data": {"ordersn": nomor}}
        awal = f"{app}/omni/{akun}|"
    else:
        kunci_toko, kunci_no = ("seller_id", "trade_order_id") if jenis == "lazada" else ("shop_id", "order_id")
        isi, awal = {kunci_toko: TOKO, "data": {kunci_no: nomor}}, "1001"
    b = json.dumps(isi).encode()
    return b, {"authorization": h(awal.encode() + b)}


class Tiruan(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.layani("")

    def do_POST(self):
        self.layani(self.rfile.read(int(self.headers.get("content-length") or 0)).decode())

    def layani(self, isi):
        u = urlsplit(self.path)
        j, q = u.path, dict(parse_qsl(u.query))
        if j in ("/api/v2/token/get", "/api/v2/token/refresh"):  # TikTok
            return self.kirim({"code": 0, "data": {"access_token": "A", "refresh_token": "R2",
                                                   "access_token_expire_in": int(time.time()) + 9000}})
        if j in ("/api/v2/auth/token/get", "/api/v2/auth/access_token/get"):
            sah = q["sign"] == h(q["partner_id"] + j + q["timestamp"])
            return self.kirim({"error": "" if sah else "error_sign", "access_token": "A", "refresh_token": "R2", "expire_in": 14400})
        if j.startswith("/auth/token/") or "sign_method" in q or "sign_method" in isi:
            p = q or dict(parse_qsl(isi))
            sah = p.pop("sign", "") == h(j + "".join(k + p[k] for k in sorted(p))).upper()
        elif "x-tts-access-token" in self.headers:
            s = q.pop("sign", "")
            sah = s == h(KUNCI + j + "".join(k + q[k] for k in sorted(q)) + isi + KUNCI)
        else:
            sah = q.get("sign") == h(q.get("partner_id", "") + j + "".join(q.get(k, "") for k in ("timestamp", "access_token", "shop_id")))
        catat.append((j, isi, sah))
        if not sah:
            return self.kirim({"error": "error_sign", "code": "IncompleteSignature"})
        self.kirim(self.jawab(j, q))

    def jawab(self, j, q):
        mata, sku = os.environ.get("SIM_UANG", "MYR"), os.environ.get("SIM_SKU", "S1")
        if j.startswith("/auth/token/"):
            return {"code": "0", "access_token": "A", "refresh_token": "R2", "expires_in": 9000}
        if j.endswith("get_order_detail"):
            return {"error": "", "response": {"order_list": [{"order_status": "READY_TO_SHIP", "currency": mata, "buyer_user_id": 77,
                    "item_list": [{"model_sku": sku, "model_quantity_purchased": 2, "model_discounted_price": 50}]}]}}
        if j.endswith("get_order_list"):
            return {"error": "", "response": {"order_list": [{"order_sn": "SP9"}], "more": False}}
        if j.endswith("update_stock"):
            return {"error": "", "response": {"failure_list": [{"model_id": 5}] if mode["tolak"] else []}}
        if j == "/order/items/get":
            baris = {"sku": sku, "item_price": "50.00", "voucher_seller": 0, "status": "pending", "currency": mata}
            return {"code": "0", "data": [baris, baris]}
        if j == "/order/202309/orders":
            return {"code": 0, "data": {"orders": [{"status": "AWAITING_SHIPMENT", "payment": {"currency": mata, "tax": "0"},
                    "line_items": [{"seller_sku": sku, "sale_price": "50.00"}]}]}}
        return {"code": "0" if j.startswith("/product/stock") else 0, "data": {}}

    def kirim(self, d):
        b = json.dumps(d).encode()
        self.send_response(200)
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


def layani(port: int = 8900) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Tiruan)


if __name__ == "__main__":
    if sys.argv[1:2] == ["push"]:
        jenis, akun, nomor = sys.argv[2:5]
        app = os.environ.get("SIM_APP", "http://127.0.0.1:8000")
        badan, kepala = push(jenis, akun, nomor, app)
        print(httpx.post(f"{app}/omni/{akun}", content=badan, headers=kepala, timeout=10).status_code)
    else:
        print("simulator di http://127.0.0.1:8900 (Ctrl+C untuk berhenti)")
        layani().serve_forever()

