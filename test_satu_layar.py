"""Satu layar: halaman terpisah hilang, fungsinya ada di /app, dan MFA/peran berlaku juga untuk aksi async. Butuh DATABASE_URL, VEXRA_DEV=1."""

import re
from pathlib import Path

import vexra_app

from fastapi.testclient import TestClient

import vexra_v31_erp as erp
import vexra_v31_growth as g


def cek(syarat, apa):
    assert syarat, apa
    print("OK", apa)


c = TestClient(vexra_app.app, base_url="http://localhost")
for p in ("/app/toko", "/app/modul", "/v27/panel", "/v27/data", "/omega", "/omega/data", "/omega/harga", "/v26/ui"):
    cek(c.get(p).status_code == 404, "halaman/rute lama dibuang " + p)

html = Path("vexra_v31_baru.html").read_text(encoding="utf-8")
semua = {**erp.API, **g.ASYNC_API}
for a in ("lokal_daftar", "lokal_kunci", "produk_list", "produk_simpan", "stok_tambah", "panel_chat", "handoff", "omega_ringkas", "omega_harga", "rumus_daftar", "rumus_hitung"):
    cek(a in semua and re.search("'" + a + "'", html), "tersambung ke layar " + a)

u = {"name": "o", "role": "owner"}
erp.who = lambda t: u if t == "t" else None
erp.mfa_wajib = lambda n, r: True
import asyncio

for a in ("send", "balas", "handoff", "panel_chat"):
    kode, _ = asyncio.run(erp.web_dispatch(a, {}, "t"))
    cek(kode == 403, "MFA wajib berlaku untuk " + a)
erp.mfa_wajib = None
cek(asyncio.run(erp.web_dispatch("handoff", {"buyer": "x"}, "salah"))[0] == 401, "tanpa sesi ditolak")
u = {"name": "h", "role": "hr"}
cek(asyncio.run(erp.web_dispatch("handoff", {"buyer": "x"}, "t"))[0] == 403, "peran hr tidak boleh ambil alih")
u = {"name": "o", "role": "owner"}
for a in ("panel_chat", "omega_ringkas", "omega_harga", "rumus_daftar", "produk_list", "lokal_daftar"):
    cek(asyncio.run(erp.web_dispatch(a, {}, "t"))[0] == 200, "aksi layar berjalan " + a)
kode, r = asyncio.run(erp.web_dispatch("rumus_hitung", {"nama": "tidak_ada"}, "t"))
cek(kode == 400, "rumus tak dikenal ditolak")
kode, r = asyncio.run(erp.web_dispatch("produk_simpan", {"kode": "UJI1", "nama": "Uji", "price": "40", "cogs": "20", "stock": "3", "honesty": "baru", "pitch": "kuat"}, "t"))
cek(kode == 200 and r["result"]["kode"] == "UJI1", "formulir produk benar-benar menyimpan ke katalog")
try:
    erp.daftarkan_aksi({"produk_simpan": ("inv", lambda d, u: None)})
    raise AssertionError("aksi ganda lolos")
except RuntimeError:
    print("OK nama aksi ganda ditolak saat dipasang")
kode, r = asyncio.run(erp.web_dispatch("katalog", {}, "t"))
cek(kode == 200 and any(x["aksi"] == "produk_simpan" and x["modul"] == "portal" for x in r["result"]), "katalog semua modul terbuka dan benar")
print("SATU LAYAR LULUS")

