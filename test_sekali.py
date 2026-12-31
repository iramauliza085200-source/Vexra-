"""Ketuk dua kali / kirim ulang tidak mencatat ganda. Butuh DATABASE_URL, VEXRA_DEV=1."""

import asyncio

from fastapi.testclient import TestClient

import vexra_app
import vexra_v31_erp as erp
import vexra_v31_sekali as S


def cek(syarat, apa):
    assert syarat, apa
    print("OK", apa)


erp.mfa_wajib = None
erp.user_set("bos9", "Sandi-Uji-bos9-9x", "owner", "")
tok = erp.dispatch("login", {"name": "bos9", "password": "Sandi-Uji-bos9-9x"}, "")[1]["token"]
c = TestClient(vexra_app.app, base_url="http://localhost")


def pos(aksi, isi, kunci=None):
    h = {"Authorization": "Bearer " + tok}
    if kunci:
        h["Idempotency-Key"] = kunci
    return c.post("/api/" + aksi, headers=h, json=isi)


barang = dict(kode="SKL", nama="Uji", price=40, cogs=20, stock=5, honesty="baru", pitch="kuat")
cek(pos("produk_simpan", barang).status_code == 200, "produk dibuat")
K = "kunci-uji-0000000001"
a, b = pos("stok_tambah", {"kode": "SKL", "qty": 10}, K), pos("stok_tambah", {"kode": "SKL", "qty": 10}, K)
stok = [x for x in pos("produk_list", {}).json()["result"] if x["kode"] == "SKL"][0]["stok_nyata"]
cek(a.status_code == b.status_code == 200 and b.json() == a.json() and stok == 15, "kirim ulang: jawaban asli diputar, stok bertambah sekali")
simpan = erp.v.sql("SELECT jawab FROM web_sekali WHERE jawab IS NOT NULL ORDER BY dibuat DESC LIMIT 1").fetchone()[0]
cek("result" not in simpan and bytes.fromhex(simpan).find(b"result") < 0, "jawaban tersimpan dalam bentuk sandi")
cek(pos("stok_tambah", {"kode": "SKL", "qty": 99}, K).status_code == 422, "kunci sama isi beda ditolak")
K2 = "kunci-uji-0000000002"
cek(pos("stok_tambah", {"kode": "SKL", "qty": 0}, K2).status_code == 400 and pos("stok_tambah", {"kode": "SKL", "qty": 1}, K2).status_code == 200, "isian salah melepas kunci")


async def serentak():
    async def kerja():
        await asyncio.sleep(0.3)
        return 200, {"result": "ok"}

    return await asyncio.gather(*[S.jalankan("kunci-uji-0000000003", "bos9", "owner", "x", {}, kerja) for _ in range(5)])


cek(sorted(x[0] for x in asyncio.run(serentak())) == [200, 409, 409, 409, 409], "lima ketukan serentak: satu jalan")
cek(pos("stok_tambah", {"kode": "SKL", "qty": 1}, "pendek").status_code == 400, "kunci terlalu pendek ditolak")


def jalan(kunci, peran, aksi, isi):
    async def kerja():
        return 200, {"result": isi}

    return asyncio.run(S.jalankan(kunci, "bos9", peran, aksi, {}, kerja))


jalan("kunci-uji-0000000004", "owner", "x", "rahasia-a")
cek(jalan("kunci-uji-0000000004", "owner", "x", "lain")[1]["result"] == "rahasia-a", "putar ulang tanpa menjalankan lagi")
cek(jalan("kunci-uji-0000000004", "kasir", "x", "lain")[1]["result"] == S.ULANG, "peran berubah: jawaban lama tidak dibuka")
jalan("kunci-uji-0000000005", "owner", "kunci_buat", "vx_sekali")
cek(jalan("kunci-uji-0000000005", "owner", "kunci_buat", "x")[1]["result"] == S.ULANG, "rahasia sekali tampil tidak disimpan")
jalan("kunci-uji-0000000006", "owner", "x", "z" * 300000)
cek(jalan("kunci-uji-0000000006", "owner", "x", "x")[1]["result"] == S.ULANG, "jawaban terlalu besar tidak disimpan")
erp.v.sql("UPDATE web_sekali SET jawab='00ff'")
cek(jalan("kunci-uji-0000000004", "owner", "x", "lain")[1]["result"] == S.ULANG, "data rusak: tetap tidak dijalankan ulang")
print("SEKALI JALAN LULUS")

