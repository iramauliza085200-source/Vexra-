"""Demo sandbox lokal: data SINTETIS lewat jalur asli (webhook bertanda tangan -> SO -> kirim -> jurnal).

Pakai: DATABASE_URL=postgresql://.../vexra_demo python demo_sandbox.py [--isi-saja]
Menolak database yang namanya tidak memuat "demo". Hanya mendengar di 127.0.0.1 (mode DEV, jangan
dibuka ke internet). Order berformat Shopify; BUKAN uji Shopee, TikTok Shop, atau Tokopedia.
Tes: python test_demo_sandbox.py
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from urllib.parse import urlsplit

AKUN = "DEMOTOKO"
#  satu-satunya aksi yang boleh dibaca kunci demo; Caddyfile.demo membuka jalur yang sama (dicek tes)
AKSI_DEMO = ["accounts", "kanal_atp", "kanal_order_daftar", "report", "stock"]


def siapkan_lingkungan(publik: bool = False) -> None:
    nama = urlsplit(os.environ.get("DATABASE_URL", "")).path.lstrip("/")
    if "demo" not in nama.lower():
        raise SystemExit('DATABASE_URL harus menunjuk database yang namanya memuat "demo"')
    #  nama tetap: schema PostgreSQL diturunkan dari nama ini, sehingga data demo bertahan antar-jalan
    os.environ.update(VEXRA_DEV="0" if publik else "1", VEXRA_DB="demo_sandbox.db", VEXRA_V26_DB="demo_sandbox_v26.db")
    os.environ["OMNI_SECRET_" + AKUN] = secrets.token_hex(32)


def isi() -> dict:
    """Mengisi database demo satu kali dan mengembalikan kredensial baru."""
    from fastapi.testclient import TestClient

    import vexra_app
    import vexra_v31_base as v
    import vexra_v31_enterprise as ent
    import vexra_v31_erp as erp

    sandi = secrets.token_urlsafe(15)
    erp.user_set("demo", sandi, "owner")
    v.sql("DELETE FROM ent_mfa WHERE name=%s", ("demo",))  # jalan ulang: daftarkan MFA baru
    token = erp.login("demo", sandi)
    if erp.mfa_wajib("demo", "owner"):  # produksi: daftarkan lewat aksi resmi, rahasia tidak disimpan
        rahasia = erp.dispatch("mfa_enroll", {}, token)[1]["result"]["secret"]
        langkah = int(time.time() // 30)
        kode, hasil = erp.dispatch("mfa_confirm", {"otp": ent.totp(rahasia, langkah - 1)}, token)
        if kode != 200:
            raise SystemExit(f"demo gagal mendaftarkan MFA: {hasil['error']}")
        token = erp.login("demo", sandi, ent.totp(rahasia, langkah))

    def aksi(_a, **data):
        kode, hasil = erp.dispatch(_a, data, token)
        if kode != 200:
            raise SystemExit(f"demo gagal di {_a}: {hasil['error']}")
        return hasil["result"]

    if not v.sql("SELECT 1 FROM kanal_akun WHERE tenant_id=%s AND akun=%s", (erp.TENANT, AKUN)).fetchone():
        if not v.GRADES:  # produksi mulai tanpa katalog: buat produk contoh lewat aksi yang sama dengan layar
            aksi("produk_simpan", kode="DEMO", nama="Produk Contoh (sintetis)", price=100, cogs=60, stock=50,
                 honesty="Data contoh untuk demo.", pitch="Data contoh untuk demo.")
        erp.opening_stock()
        barang = min(v.GRADES)
        aksi("kanal_akun_simpan", akun=AKUN, jenis="shopify", buffer=1, plafon=100000)
        aksi("kanal_sku_set", akun=AKUN, sku="DEMO-SKU", komponen=f"{barang}:1")
        klien = TestClient(vexra_app.app, base_url="http://127.0.0.1")
        for no in (1001, 1002, 1003):
            badan = json.dumps({
                "id": no, "financial_status": "paid", "currency": ent.BASE, "total_tax": "0.00",
                "total_price": "100.00", "line_items": [{"sku": "DEMO-SKU", "quantity": 1, "price": "100.00"}],
            }).encode()
            tanda = base64.b64encode(hmac.new(os.environ["OMNI_SECRET_" + AKUN].encode(), badan, hashlib.sha256).digest())
            r = klien.post("/omni/" + AKUN, content=badan, headers={
                "x-shopify-hmac-sha256": tanda.decode(), "x-shopify-topic": "orders/paid"})
            if r.status_code != 200:
                raise SystemExit(f"webhook demo ditolak: {r.status_code}")
        aksi("kanal_kirim", akun=AKUN, no_luar="1001")  # satu dikirim dan berjurnal, dua masih dipesan
    v.sql("DELETE FROM erp_api_key WHERE label=%s", ("demo-baca",))  # jalan ulang = ganti kunci
    kunci = aksi("kunci_buat", nama="demo-baca", hari=7, aksi=AKSI_DEMO).split()[-1]
    return {"pemakai": "demo", "sandi": sandi, "api_key_baca": kunci}


if __name__ == "__main__":
    publik = "--publik" in sys.argv
    siapkan_lingkungan(publik)
    k = isi()
    if publik:  # sandi pemilik sengaja tidak dicetak: layar /app tidak dibuka ke publik
        alamat = "https://" + os.environ.get("DOMAIN", "DOMAIN-ANDA")
        print(f"\nDEMO PUBLIK (data sintetis)\nMCP : {alamat}/mcp\nAPI : {alamat}/mitra/openapi.json")
        print(f"Kunci baca 7 hari: {k['api_key_baca']}\n")
        raise SystemExit(0)
    print("\nDEMO VEXRA (data sintetis)")
    print(f"Layar : http://127.0.0.1:8000/app   pemakai={k['pemakai']} sandi={k['sandi']}")
    print(f"MCP   : http://127.0.0.1:8000/mcp   Bearer {k['api_key_baca']}  (baca saja, 7 hari)")
    print("API   : http://127.0.0.1:8000/mitra/openapi.json\n")
    if "--isi-saja" not in sys.argv:
        import uvicorn

        import vexra_app

        uvicorn.run(vexra_app.app, host="127.0.0.1", port=8000)

