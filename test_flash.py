"""Regresi Flash Stok Mati: ruang diskon tidak pernah menembus lantai margin (diuji acak dan ketat), tangga diskon,
penerima sah (opt-in, bukan opt-out, pernah lunas), promo hanya lewat promo_simpan, tidak ada pesan terkirim.
Jalankan: python test_flash.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import asyncio
import random
import time
from decimal import Decimal

import vexra_v31_base as v
import vexra_v31_flash as F

F.pasang()
F.pasang()  # idempoten


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


#  ---------- murni ----------
cek(F.ruang_pct(150, 90, 0.05) == 35, "ruang diskon 150/90 lantai 5% = 35%")
cek(F.ruang_pct(100, 99, 0.05) == 0 and F.ruang_pct(100, 120, 0.05) == 0 and F.ruang_pct(0, 0, 0.05) == 0, "tanpa ruang -> 0")
cek(F.usulan_pct(100, 35) == 20 and F.usulan_pct(None, 35) == 30 and F.usulan_pct(None, 12) == 12 and F.usulan_pct(10, 35) == 0, "tangga diskon dipotong ruang")
rng = random.Random(1221)
for _ in range(2000):
    h = Decimal(rng.randint(100, 100000)) / 100
    m = h * Decimal(rng.randint(10, 99)) / 100
    f = Decimal(rng.randint(0, 30)) / 100
    r = F.ruang_pct(h, m, f)
    assert (h * (100 - r) / 100) - m >= f * h or r == 0, ("melanggar lantai", h, m, f, r)
    if 0 < r < F.MAKS_PCT or (r == 0 and h - m - f * h > 0):
        assert (h * (100 - r - 1) / 100) - m < f * h, ("ruang terlalu pelit", h, m, f, r)
cek(True, "2000 kasus acak: ruang tepat (tidak melanggar lantai dan tidak terlalu pelit)")
g = {"A": {"price": 150.0, "cogs": 90.0}, "B": {"price": 110.0, "cogs": 65.0}, "C": {"price": 50.0, "cogs": 49.0}}
now = 1_800_000_000.0
k = F.kandidat({"A": 30, "B": 10, "C": 5, "Z": 4}, {"A": now - 100 * 86400, "B": now - 5 * 86400}, g, 0.05, now)
cek([x["grade"] for x in k] == ["A", "C"], "yang baru laku dan gred tak dikenal tidak diusulkan")
cek(k[0]["usulan_pct"] == 20 and k[1]["usulan_pct"] == 0 and k[1]["ruang_pct"] == 0, "A diskon 20%, C tanpa ruang tidak didiskon")
cek(k[0]["modal_tertahan_sen"] == 30 * 9000 and k[0]["margin_unit"] == 30.0, "modal tertahan dan margin per unit benar")

#  ---------- jalur nyata ----------
T = v.TENANT
gs = list(v.GRADES)
cek(len(gs) >= 2, "katalog demo tersedia")
A, B = gs[0], gs[1]
now = time.time()
for g_, q in ((A, 30), (B, 10)):
    v.sql("INSERT INTO stock(tenant_id,grade,qty) VALUES(%s,%s,%s) ON CONFLICT (tenant_id,grade) DO UPDATE SET qty=excluded.qty", (T, g_, q))


def faktur(no, buyer, grade, umur_hari):
    v.sql(
        "INSERT INTO invoices(tenant_id,order_id,buyer_id,grade,qty,total,quote,promo,expires,status) VALUES(%s,%s,%s,%s,1,10,'{}','',%s,'PAID')",
        (T, no, buyer, grade, now - umur_hari * 86400),
    )


for b, optin, optout in (("f1", 1, 0), ("f2", 1, 1), ("f3", 0, 0)):
    v.cust(T, b, b)
    v.sql("UPDATE customers SET optin=%s, optout=%s WHERE tenant_id=%s AND buyer_id=%s", (optin, optout, T, b))
    faktur("ORD-" + b, b, A, 100)
faktur("ORD-baru", "f1", B, 5)
cek(F.penerima(T, A) == 1, "penerima sah hanya opt-in aktif yang pernah lunas")
d = F.daftar(T)
cek([x["grade"] for x in d if x["grade"] in (A, B)] == [A], "hanya gred yang lama diam masuk daftar")

teks = " ".join(asyncio.run(v.admin_cmd(T, "/flash")))
cek("Stok mati" in teks and A in teks, "/flash menampilkan daftar")
tolak = " ".join(asyncio.run(v.admin_cmd(T, f"/flash buat {A} 99")))
cek("di luar ruang" in tolak and not v.sql("SELECT 1 FROM promos WHERE tenant_id=%s AND code=%s", (T, "FLASH" + A)).fetchone(), "pct di atas ruang ditolak, promo tidak dibuat")
cek("bukan stok mati" in " ".join(asyncio.run(v.admin_cmd(T, f"/flash buat {B}"))), "gred yang masih laku ditolak")
ok = " ".join(asyncio.run(v.admin_cmd(T, f"/flash buat {A}")))
pr = v.sql("SELECT pct, quota, until FROM promos WHERE tenant_id=%s AND code=%s", (T, "FLASH" + A)).fetchone()
cek(pr and abs(pr["pct"] - d[0]["usulan_pct"] / 100) < 1e-9 and pr["quota"] == 30 and abs(pr["until"] - (time.time() + 2 * 86400)) < 60, "promo FLASH dibuat sesuai usulan lewat promo_simpan")
cek("tidak ada pesan yang dikirim" in ok and "1 pembeli" in ok, "hasil menyebut penerima sah dan tidak mengirim apa pun")
cek(v.audit_verify(), "rantai audit utuh")
try:
    v.promo_simpan(T, "X", A, 0.9, 1, 1, 1)
    raise AssertionError("pct 90% harus ditolak")
except ValueError:
    pass
cek(" ".join(asyncio.run(v.admin_cmd(T, f"/promo P1 {A} 10 1 5 2"))) == "Promo aktif.", "/promo lama tetap jalan lewat penulis yang sama")
cek("pct mesti" in " ".join(asyncio.run(v.admin_cmd(T, f"/promo P2 {A} 80 1 5 2"))), "/promo menolak pct 80 dengan pesan yang sama")
print("\nSEMUA TES FLASH LULUS")

