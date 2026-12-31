"""Smart order routing: perencana diuji terhadap pencarian brute force, lalu alur SO, paket, dan ambil di toko. Butuh DATABASE_URL."""
import os
import random
import tempfile
from itertools import combinations

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_omni as omni
import vexra_v31_pemenuhan as dom


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


#  ---------- perencana murni ----------
acak = random.Random(7)
for uji in range(3000):
    stok = {f"G{i}": {k: acak.randint(0, 6) for k in "ABC"} for i in range(acak.randint(1, 6))}
    butuh = {k: acak.randint(1, 9) for k in acak.sample("ABC", acak.randint(1, 3))}
    nilai = {g: (acak.randint(0, 1), 0, float(acak.randint(1, 500)), 100) for g in stok}
    paket, kurang = dom.rencana(butuh, stok, nilai)
    target = {k: min(n, sum(s[k] for s in stok.values())) for k, n in butuh.items()}
    dapat = {k: sum(isi.get(k, 0) for _, isi in paket) for k in butuh}
    assert dapat == target and kurang == {k: n - target[k] for k, n in butuh.items() if n > target[k]}, (uji, paket, kurang)
    assert all(0 < n <= stok[g][k] for g, isi in paket for k, n in isi.items()), uji
    if not any(target.values()):
        continue

    def sah(p):
        return all(sum(stok[g][k] for g in p) >= n for k, n in target.items())

    semua = [p for r in range(1, len(stok) + 1) for p in combinations(stok, r) if sah(p)]
    lowong = [p for p in semua if not any(nilai[g][0] for g in p)]
    kolam = lowong or semua
    terbaik = min((sum(nilai[g][0] for g in p), len(p), sum(nilai[g][2] for g in p)) for p in kolam) if lowong else min(
        (len(p), sum(nilai[g][0] for g in p), sum(nilai[g][2] for g in p)) for p in kolam)
    pakai = [g for g, _ in paket]
    ini = (sum(nilai[g][0] for g in pakai), len(pakai), sum(nilai[g][2] for g in pakai)) if lowong else (
        len(pakai), sum(nilai[g][0] for g in pakai), sum(nilai[g][2] for g in pakai))
    assert ini == terbaik, (uji, ini, terbaik, butuh, stok, nilai)
cek(True, "3000 kasus acak sama dengan pencarian brute force (paket paling sedikit, lalu jarak)")
cek(abs(dom.jarak_km((3.139, 101.6869), (1.4927, 103.7414)) - 293) < 3, "haversine Kuala Lumpur - Johor Bahru sekitar 293 km")

#  ---------- alur nyata ----------
erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def panggil(_a, **data):
    return erp.dispatch(_a, data, tok)


def ok(_a, **data):
    s, r = panggil(_a, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


erp.opening_stock()
g1, g2 = sorted(v.GRADES)[:2]
for lok, gud in (("K1", "KL"), ("J1", "JB"), ("P1", "PG")):
    ok("lokasi_buat", lokasi=lok, cabang="HQ", gudang=gud)
for g in (g1, g2):
    ok("adjust", grade=g, qty=100 - v.stock_of(erp.TENANT, g), reason="set 100")
#  KL hanya punya g1, JB punya keduanya, PG punya g2
for lok, g, n in (("K1", g1, 10), ("J1", g1, 6), ("J1", g2, 6), ("P1", g2, 10)):
    ok("bin_taruh", lokasi=lok, kode=g, qty=n)
ok("titik_simpan", gudang="KL", lat=3.139, lon=101.687, ambil="ya")
ok("titik_simpan", gudang="JB", lat=1.493, lon=103.741, ambil="ya")
ok("titik_simpan", gudang="PG", lat=5.414, lon=100.329)
cek(panggil("titik_simpan", gudang="TIDAKADA")[0] == 400, "gudang tanpa lokasi ditolak")
cek(panggil("titik_simpan", gudang="KL", lat=3)[0] == 400, "koordinat setengah ditolak")
ok("harga_set", grade=g1, harga=100000)
ok("harga_set", grade=g2, harga=100000)
ok("piutang_plafon", pelanggan="ALI", batas=100_000_000)


def so(barang, **lain):
    n = ok("so_buat", pelanggan="ALI", barang=barang, **lain)["nomor"]
    ok("so_konfirmasi", nomor=n)
    return n


def gudang_paket(n):
    return {p["gudang"]: {x["barang"]: x["qty"] for x in p["isi"]} for p in ok("so_rencana", nomor=n)["paket"]}


a = so(f"{g1}:4,{g2}:4", lat=3.14, lon=101.69)
cek(gudang_paket(a) == {"JB": {g1: 4, g2: 4}}, "satu paket dari JB, walau KL paling dekat dan punya bin paling penuh")
ok("so_batal", nomor=a, alasan="uji")
b = so(f"{g1}:4", lat=3.14, lon=101.69)
cek(gudang_paket(b) == {"KL": {g1: 4}}, "satu barang: gudang terdekat dari tujuan")
ok("so_batal", nomor=b, alasan="uji")

c = so(f"{g1}:4,{g2}:12", lat=3.14, lon=101.69)
p = gudang_paket(c)
cek(len(p) == 2 and sum(x.get(g2, 0) for x in p.values()) == 12, "tidak muat di satu gudang: dipecah jadi dua paket")
gud = sorted(p)[0]
grade, n = next(iter(p[gud].items()))
cek(panggil("so_kirim", nomor=c, grade=grade, qty=n + 1, ref="lebih", gudang=gud)[0] == 400, "kirim melebihi alokasi gudang ditolak")
for gud, isi in p.items():
    for grade, n in isi.items():
        hasil = ok("so_kirim", nomor=c, grade=grade, qty=n, ref=f"{gud}-{grade}", gudang=gud)
        sumber = {r[0] for r in v.sql("SELECT lokasi FROM wms_locations WHERE tenant_id=%s AND gudang=%s", (erp.TENANT, gud)).fetchall()}
        cek(set(hasil["dari_bin"]) <= sumber and sum(hasil["dari_bin"].values()) == n, f"paket {gud}/{grade} keluar dari gudang itu")
cek(ok("so_daftar")[0]["status"] == "SELESAI", "order selesai setelah semua paket terkirim")

#  kapasitas: KL sudah memegang satu order, order berikutnya pindah ke gudang lain
ok("titik_simpan", gudang="KL", lat=3.139, lon=101.687, ambil="ya", kapasitas=1)
e = so(f"{g1}:1", lat=3.14, lon=101.69)
f = so(f"{g1}:1", lat=3.14, lon=101.69)
cek(set(gudang_paket(e)) == {"KL"} and set(gudang_paket(f)) != {"KL"}, "gudang penuh dilewati")
ok("so_batal", nomor=e, alasan="uji")
ok("so_alokasi", nomor=f, ulang="ya")
cek(set(gudang_paket(f)) == {"KL"}, "evaluasi ulang memindah order ke gudang terdekat yang sudah lowong")
ok("so_batal", nomor=f, alasan="uji")

#  ambil di toko
h = so(f"{g1}:2", lat=1.5, lon=103.7)
cek(panggil("so_ambil_siapkan", nomor=h, gudang="PG")[0] == 400, "gudang tanpa layanan ambil ditolak")
kode = ok("so_ambil_siapkan", nomor=h, gudang="KL")["kode_ambil"]
cek(len(kode) == 6 and set(gudang_paket(h)) == {"KL"}, "stok dikunci di toko pilihan")
ok("so_alokasi", nomor=h, ulang="ya")
cek(set(gudang_paket(h)) == {"KL"}, "evaluasi ulang tidak memindah order ambil di toko")
cek(panggil("so_kirim", nomor=h, grade=g1, qty=2, ref="curang")[0] == 400, "so_kirim tanpa kode ditolak")
salah = "000000" if kode != "000000" else "111111"
for _ in range(5):
    cek(panggil("so_ambil_serahkan", nomor=h, kode=salah)[0] == 400, "kode salah ditolak")
cek(panggil("so_ambil_serahkan", nomor=h, kode=kode)[0] == 400, "terkunci setelah lima percobaan")
kode = ok("so_ambil_siapkan", nomor=h, gudang="KL")["kode_ambil"]
stok = v.stock_of(erp.TENANT, g1)
ok("so_ambil_serahkan", nomor=h, kode=kode)
cek(v.stock_of(erp.TENANT, g1) == stok - 2 and gudang_paket(h) == {}, "diserahkan: stok keluar, faktur dan jurnal lewat so_kirim")
cek(panggil("so_ambil_serahkan", nomor=h, kode=kode)[0] == 400, "tidak bisa diserahkan dua kali")

#  order webstore membawa koordinat yang sudah dibulatkan
isi = omni.normal("shopify", "orders/paid", {"id": 1, "financial_status": "paid", "line_items": [],
                                           "shipping_address": {"latitude": "3.13912", "longitude": "101.68687"}})
cek((isi["lat"], isi["lon"]) == (3.14, 101.69), "koordinat Shopify dibulatkan 2 desimal")
print("LULUS pemenuhan")

