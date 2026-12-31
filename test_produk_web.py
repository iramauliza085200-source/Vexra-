"""Produk dari web: owner/admin pusat menambah, mengubah, menambah stok, menghapus produk TANPA menyentuh kode; bot
langsung menjualnya di WhatsApp dan Telegram. Butuh DATABASE_URL. python test_produk_web.py"""

import os
import json
import asyncio
import tempfile

d = tempfile.mkdtemp()
os.environ.update(
    VEXRA_DEV="1", DEBOUNCE_SEC="0", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
    V26_KEYS="OWNER:kunci-owner-1234567890|bos|*,ADMIN:kunci-admin-1234567890|adm|*,ADMIN:kunci-cabang-123456789|ani|KL,VIEWER:kunci-lihat-1234567890|vw|*",
    VEXRA_CABANG="KL", TELEGRAM_BOT_TOKEN="1:abc", ADMIN_API_KEY="a" * 30, RECEIPT_HMAC_KEY="h" * 30, V26_RATE="100000",
    VEXRA_KATALOG=os.path.join(d, "lama.json"),
)
json.dump({"LAMA1": {"price": 30, "cogs": 10, "stock": 7, "honesty": "bekas", "pitch": "murah"},
           "RUSAK": {"price": 5, "cogs": 10, "stock": 1, "honesty": "x", "pitch": "y"}}, open(os.environ["VEXRA_KATALOG"], "w"))
from fastapi.testclient import TestClient
import vexra_app
import vexra_v31_base as v
import vexra_v31_telegram as TG
import vexra_v31_portal as P

c = TestClient(vexra_app.app)
P.kurs_usd = lambda: (0.2, "2026-12-18")  # tanpa jaringan: kurs ECB dipalsukan hanya di tes
kirim = []


async def tg_palsu(m, data=None, files=None):
    kirim.append((m, data))
    return 200, {"ok": True}


TG.panggil = tg_palsu


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


import vexra_v31_erp as erp

erp.mfa_wajib = None
v.sql("INSERT INTO ent_branches VALUES(%s,'KL-01','Kuala Lumpur','MYR','Asia/Kuala_Lumpur','','','','','tes','2026-12-25') ON CONFLICT DO NOTHING", (v.TENANT,))


def akun(nama, peran, cabang=""):
    erp.user_set(nama, "Sandi-Uji-" + nama + "-9x", peran, cabang)
    return erp.dispatch("login", {"name": nama, "password": "Sandi-Uji-" + nama + "-9x"}, "")[1]["token"]


OWN, ADM, CAB, LIHAT = akun("bos1", "owner"), akun("adm1", "admin_pusat"), akun("kl1", "cabang", "kl-01"), akun("lht1", "finance")


def pos(aksi, t, b=None):
    return c.post("/api/" + aksi, headers={"Authorization": "Bearer " + t}, json=b or {})


baju = dict(kode="topi", nama="Topi", price=40, cogs=20, stock=5, honesty="bekas ringan", pitch="laku musim hujan")
cek(c.get("/pusat").status_code == 404 and c.get("/cabang").status_code == 404 and c.get("/v31/web/pusat").status_code == 404, "portal terpisah dibuang")
cek(pos("produk_simpan", LIHAT, baju).status_code == 403 and pos("produk_simpan", CAB, baju).status_code == 403, "finance dan cabang ditolak")
cek(pos("produk_simpan", "salah", baju).status_code == 401, "tanpa sesi sah ditolak")
r = pos("produk_simpan", OWN, baju)
cek(r.status_code == 200 and r.json()["result"]["kode"] == "TOPI" and r.json()["result"]["bobot"]["margin"] == 0.5, "owner menambah produk dari web")
cek(r.json()["result"]["bobot"]["usd"]["tanggal"] == "2026-12-18" and r.json()["result"]["bobot"]["harga_dasar_nego"] == 25.0, "bobot: margin, harga dasar nego, acuan ECB bersumber")
cek(pos("produk_simpan", ADM, dict(baju, kode="KAOS", nama="Kaos")).status_code == 200, "admin pusat boleh menambah")
for salah in (dict(baju, price=10), dict(baju, kode="a b"), dict(baju, honesty=""), dict(baju, kode="BARU1", stock=-1), dict(baju, cogs=0)):
    cek(pos("produk_simpan", OWN, salah).status_code == 400, "isian tidak sah ditolak: " + ",".join(k for k in salah if salah[k] != baju[k]))
cek(pos("produk_simpan", OWN, dict(baju, price=21, cogs=20)).json()["result"]["peringatan"], "margin di bawah MIN_MARGIN diberi peringatan")
pos("produk_simpan", OWN, baju)
cek("TOPI" in v.GRADES and v.GRADES["TOPI"]["price"] == 40, "bot langsung menjual produk baru")
cek("LAMA1" in v.GRADES and "RUSAK" not in v.GRADES, "berkas katalog lama diimpor sekali; yang rusak ditolak")
d1 = pos("produk_list", OWN).json()["result"]
t = [x for x in d1 if x["kode"] == "TOPI"][0]
cek(t["stok_nyata"] == 5 and 0 < t["bobot_laba_persediaan"] < 1 and abs(sum(x["bobot_laba_persediaan"] for x in d1) - 1) < 1e-3, "bobot laba persediaan berjumlah 1")
cek(any(x["bagian"] == "Telegram" and x["status"] == "aktif" for x in pos("saluran_status", OWN).json()["result"]), "panel melaporkan kanal Telegram")
cek("cogs" not in json.dumps(pos("produk_cabang", CAB).json()), "cabang tidak melihat modal")
for aksi in ("produk_list", "web_ringkas", "cari", "so_daftar", "operasi_daftar", "berkas_unggah", "katalog", "inbox", "user_daftar"):
    cek(pos(aksi, CAB).status_code == 403, "akun cabang ditolak: " + aksi)
milik = pos("arahan_buat", OWN, {"tujuan": "KL-01", "teks": "cek stok"}).json()["result"]
pusat = pos("arahan_buat", OWN, {"tujuan": "HQ", "teks": "rapat"}).json()["result"]
cek([x["id"] for x in pos("arahan_daftar", CAB).json()["result"]] == [milik], "cabang hanya melihat arahan untuknya")
cek(pos("arahan_baca", CAB, {"id": milik}).status_code == 200 and pos("arahan_baca", CAB, {"id": pusat}).status_code == 400, "baca hanya arahan sendiri")
cek(pos("arahan_putus", CAB, {"id": milik, "status": "DICABUT"}).status_code == 403, "cabang tidak memutus arahan")
cek(pos("user", OWN, {"name": "x1", "password": "Sandi-Uji-x1-9xyz", "role": "cabang", "cabang": "ZZ-99"}).status_code == 400, "akun cabang tak terdaftar ditolak")
cek(pos("produk_simpan", OWN, dict(baju, stock=999, price=45)).status_code == 200, "ubah produk (harga 45, stok awal 999 diabaikan)")
t = [x for x in pos("produk_list", OWN).json()["result"] if x["kode"] == "TOPI"][0]
cek(t["price"] == 45 and t["stok_nyata"] == 5, "ubah harga tidak mengubah stok nyata (stok awal hanya saat baru)")
cek(pos("stok_tambah", OWN, {"kode": "TOPI", "qty": 10}).json()["result"]["stok"] == 15, "tambah stok lewat jalur restock")
cek(pos("stok_tambah", OWN, {"kode": "TOPI", "qty": 0}).status_code == 400 and pos("stok_tambah", OWN, {"kode": "NONE", "qty": 1}).status_code == 400, "stok tidak sah ditolak")

#  dijual di kedua kanal
async def chat():
    async def wa(nomor, teks):
        out = []

        async def rec(b, _ob=False):
            out.append(b)
            return True

        asli, v.wa_post = v.wa_post, rec
        try:
            await v.handle(v.TENANT, {"id": "wamid." + nomor + teks[:3], "from": nomor, "type": "text", "text": {"body": teks}}, "A")
            await asyncio.sleep(0.2)
            for x in list(v.BG):
                await x
        finally:
            v.wa_post = asli
        return json.dumps(out)

    s_wa = await wa("60177123456", "nak order topi 3 unit")
    kirim.clear()
    m, nama, _ = TG.ke_pesan({"update_id": 9001, "message": {"message_id": 1, "from": {"id": 4242, "is_bot": False, "first_name": "B"}, "chat": {"id": 4242, "type": "private"}, "text": "nak order topi 3 unit"}})
    await v.handle(v.TENANT, m, nama)
    await asyncio.sleep(0.2)
    for x in list(v.BG):
        await x
    s_tg = json.dumps([d for mt, d in kirim if mt == "sendMessage"])
    for n, teks in enumerate(("ok setuju ambil", "ambil sendiri saja")):  # lanjut sampai invois terbuka
        m, nama, _ = TG.ke_pesan({"update_id": 9010 + n, "message": {"message_id": 5 + n, "from": {"id": 4242, "is_bot": False, "first_name": "B"}, "chat": {"id": 4242, "type": "private"}, "text": teks}})
        await v.handle(v.TENANT, m, nama)
        await asyncio.sleep(0.2)
        for x in list(v.BG):
            await x
    return s_wa, s_tg


s_wa, s_tg = asyncio.run(chat())
cek("Topi" in s_wa or "TOPI" in s_wa or "Topi" in s_tg, "produk baru dijual tanpa mengubah kode")
cek("TOPI" in s_tg.upper() and "135" in s_tg, "Telegram menghitung harga produk web (3 x 45)")
cek("135" in s_wa, "WhatsApp menghitung harga yang sama")

#  nonaktif, hapus
cek(pos("produk_simpan", OWN, dict(baju, aktif=False)).status_code == 200 and "TOPI" not in v.GRADES, "nonaktif langsung berhenti dijual")
cek(v.sql("SELECT 1 FROM invoices WHERE grade='TOPI' AND status IN ('OPEN','HELD')").fetchone() is not None, "ada invois terbuka dari pembeli Telegram")
cek(pos("produk_hapus", OWN, {"kode": "TOPI"}).status_code == 400, "hapus ditolak selagi ada invois terbuka")
v.sql("UPDATE invoices SET status='VOID' WHERE grade='TOPI'")
cek(pos("produk_hapus", CAB, {"kode": "TOPI"}).status_code == 403, "cabang tidak boleh menghapus")
cek(pos("produk_hapus", OWN, {"kode": "TOPI"}).status_code == 200, "hapus setelah invois selesai")
cek("TOPI" not in [x["kode"] for x in pos("produk_list", OWN).json()["result"]] and "TOPI" not in v.GRADES, "produk hilang dari daftar dan bot")
cek(pos("produk_hapus", OWN, {"kode": "TOPI"}).status_code == 400, "hapus dua kali ditolak")
cek(P.impor_berkas() == 0, "impor berkas tidak menghidupkan lagi yang sudah ada/dihapus")
print("LULUS produk web")

