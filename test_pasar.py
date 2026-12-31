"""Marketplace: push bertanda tangan -> tarik rincian -> sales order -> dorong stok. Butuh DATABASE_URL.
simulator_pasar memeriksa tanda tangan sendiri (tidak memakai fungsi tanda tangan modul)."""
import base64
import json
import logging
import os
import tempfile
import threading
import time

import simulator_pasar as sim
from simulator_pasar import KUNCI, catat, h, mode

log: list = []
rekam = logging.Handler()
rekam.emit = lambda r: log.append(r.getMessage())
logging.getLogger("httpx").addHandler(rekam)
logging.getLogger("httpx").setLevel(logging.INFO)
srv = sim.layani(0)
threading.Thread(target=srv.serve_forever, daemon=True).start()
d = tempfile.mkdtemp()
URL = "https://toko.contoh/omni/SHO"
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  FIELD_KEY=base64.b64encode(os.urandom(32)).decode(), PASAR_URL_SHO=URL)
for a in ("SHO", "LAZ", "TTS"):
    os.environ.update({f"PASAR_ID_{a}": "1001", f"PASAR_KEY_{a}": KUNCI,
                       f"PASAR_HOST_{a}": f"http://127.0.0.1:{srv.server_port}"})

from fastapi.testclient import TestClient

import vexra_app
import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_omni as omni
import vexra_v31_putar_kunci as putar

os.environ["SIM_UANG"] = ent.BASE


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def panggil(_a, **data):
    return erp.dispatch(_a, data, tok)


def ok(_a, **data):
    s, r = panggil(_a, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


erp.opening_stock()
g = min(v.GRADES)
c = TestClient(vexra_app.susun())
for akun, jenis in (("SHO", "shopee"), ("LAZ", "lazada"), ("TTS", "tiktok")):
    ok("kanal_akun_simpan", akun=akun, jenis=jenis, plafon=100000)
    ok("kanal_sku_set", akun=akun, sku="S1", komponen=f"{g}:1")
    ok("kanal_token_set", akun=akun, toko="555", refresh_token="R1", shop_cipher="C" if jenis == "tiktok" else "")
    ok("kanal_listing_set", akun=akun, sku="S1", item_id="9", model_id="5", gudang="W1" if jenis == "tiktok" else "")
for akun in ("SHO", "LAZ", "TTS"):
    ok("kanal_token_set", akun=akun, toko="555", kode="KODE", shop_cipher="C" if akun == "TTS" else "")
cek(all(r[0] and r[1] > time.time() for r in v.sql("SELECT akses, habis FROM kanal_token").fetchall()),
    "kode otorisasi ditukar menjadi token (3 platform)")
cek(panggil("kanal_token_set", akun="SHO", toko="555")[0] != 200, "token tanpa kode atau refresh ditolak")
v.sql("UPDATE kanal_token SET habis=0")
cek(panggil("kanal_listing_set", akun="SHO", sku="TAK", item_id="1")[0] != 200, "listing tanpa pemetaan SKU ditolak")
cek(v.sql("SELECT segar FROM kanal_token WHERE akun='SHO'").fetchone()[0] != "R1", "token tersandi di database")


def push(akun, badan, tanda=None):
    b = json.dumps(badan).encode()
    awal = (URL + "|").encode() if akun == "SHO" else b"1001"
    return c.post("/omni/" + akun, content=b, headers={"authorization": tanda or h(awal + b)}).status_code


def order(akun, no):
    return v.sql("SELECT * FROM kanal_order WHERE tenant_id=%s AND akun=%s AND no_luar=%s", (erp.TENANT, akun, no)).fetchone()


awal = v.available(erp.TENANT, g)
sho = {"code": 3, "shop_id": 555, "data": {"ordersn": "SP1", "status": "READY_TO_SHIP"}}
cek(push("SHO", sho, "0" * 64) == 401 and not order("SHO", "SP1"), "push palsu ditolak")
cek(push("SHO", {**sho, "shop_id": 1}) == 403, "push toko lain ditolak")
b_sim, k_sim = sim.push("shopee", "SHO", "SP2", "https://toko.contoh")
cek(c.post("/omni/SHO", content=b_sim, headers=k_sim).status_code == 200 and order("SHO", "SP2"), "push dari simulator diterima")
awal = v.available(erp.TENANT, g)
cek(push("SHO", sho) == 200 and order("SHO", "SP1")["status"] == "DIPESAN", "push Shopee menjadi sales order")
cek(push("LAZ", {"seller_id": "555", "data": {"trade_order_id": "LZ1"}}) == 200 and order("LAZ", "LZ1"), "push Lazada menjadi sales order")
cek(push("TTS", {"shop_id": "555", "data": {"order_id": "TT1"}}) == 200 and order("TTS", "TT1"), "push TikTok menjadi sales order")
cek(v.available(erp.TENANT, g) == awal - 5, "stok direservasi 2+2+1")
push("SHO", {**sho, "timestamp": 2})
cek(v.available(erp.TENANT, g) == awal - 5, "push kedua untuk order sama tidak menggandakan")
for akun in ("SHO", "LAZ", "TTS"):
    cek(ok("kanal_stok_dorong", akun=akun) == {"terkirim": 1, "gagal": 0}, "stok terkirim " + akun)
    cek(ok("kanal_stok_dorong", akun=akun) == {"terkirim": 0, "gagal": 0}, "stok tak berubah tidak dikirim lagi " + akun)
kirim = [i for j, i, _ in catat if "stock" in j or "inventory" in j]
cek(all(str(awal - 5) in i for i in kirim) and len(kirim) == 3, "jumlah yang didorong = ATP")
mode["tolak"] = True
ok("kanal_listing_set", akun="SHO", sku="S1", item_id="9", model_id="5")
cek(ok("kanal_stok_dorong", akun="SHO")["gagal"] == 1, "penolakan sebagian terdeteksi")
mode["tolak"] = False
cek(ok("kanal_stok_dorong", akun="SHO")["terkirim"] == 1, "yang gagal dicoba lagi")
cek(ok("kanal_tarik", akun="SHO")["antre"] == 1, "tarikan menangkap order yang push-nya hilang")
omni.proses_jatuh_tempo()
cek(order("SHO", "SP9")["status"] == "DIPESAN", "order hasil tarikan diproses")
v.sql("UPDATE kanal_token SET tarik_sampai=%s", (int(time.time()),))
omni.sinkron_pasar()
cek(all(x[2] for x in catat), "semua panggilan bertanda tangan sah")
cek(putar.putar(False) == 0, "token terdaftar di rotasi kunci")
cek(log and not any("kunci-uji" in x or "access_token=A" in x or "refresh_token=R" in x for x in log), "log tidak memuat token atau rahasia")
srv.shutdown()

