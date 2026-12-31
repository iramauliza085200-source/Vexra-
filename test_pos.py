"""POS: pembukuan lewat jalur faktur, kirim ulang tidak dobel, harga dijaga; juga isian menu modul baru."""

import os
import uuid

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")

import vexra_app
import vexra_v31_base as v
import vexra_v31_erp as erp
from starlette.testclient import TestClient


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def api(_a, **data):
    return erp.dispatch(_a, data, tok)


def ok(_a, **data):
    s, r = api(_a, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


cek(api("pos_katalog")[0] == 400, "belum diatur: ditolak")
ok("adjust", kode="A", grade="A", qty=10, reason="awal")
ok("harga_set", grade="A", harga="100")
ok("pos_atur", pelanggan="TUNAI", batas="100000", ppn="10")
k = ok("pos_katalog")
cek(k["barang"][0]["harga"][0] == [1, 10000], f"katalog dari daftar harga {k['barang']}")
nid, b0, s0 = str(uuid.uuid4()), erp.balances(), v.stock_of(erp.TENANT, "A")
nota = dict(id=nid, hari=erp.today(), baris=[{"kode": "A", "qty": 2, "harga": 10000}])
r = ok("pos_jual", **nota)
cek(r["total"] == 22000 and v.stock_of(erp.TENANT, "A") == s0 - 2, "stok keluar, total termasuk pajak")
b1 = erp.balances()
cek(b1["1050"] - b0["1050"] == 22000 and b1["2200"] - b0["2200"] == -2000 and b1["1100"] == b0["1100"], "kas, pajak, piutang lunas")
cek(ok("pos_jual", **nota)["ulang"] and erp.balances() == b1, "kirim ulang tidak membukukan dua kali")
cek(api("pos_jual", **{**nota, "baris": [{"kode": "A", "qty": 3, "harga": 10000}]})[0] == 400, "id sama isi beda ditolak")
cek(api("pos_jual", id=str(uuid.uuid4()), hari=erp.today(), baris=[{"kode": "A", "qty": 1, "harga": 1}])[0] == 400, "harga diubah ditolak")
cek(api("pos_jual", id=str(uuid.uuid4()), hari=erp.today(), baris=[{"kode": "A", "qty": 99, "harga": 10000}])[0] == 400, "stok kurang ditolak")
cek(erp.balances() == b1, "nota ditolak tidak meninggalkan jejak")
c = TestClient(vexra_app.app, base_url="http://localhost")
h = c.get("/app/pos")
cek(h.status_code == 200 and "sha256-" in h.headers["content-security-policy"] and "cdn.tailwindcss.com/3.4.17" in h.headers["content-security-policy"], "halaman kasir dan izin pustakanya")
isian = {a["aksi"]: set(a["isian"]) for a in ok("katalog")}
harap = {"standar_tetapkan": {"bom", "lot", "overhead", "berlaku", "dasar"}, "sampingan_set": {"bom", "kode", "qty", "nrv", "dasar"},
         "mps": {"kode", "minggu", "pagar", "aman", "lot"}, "mps_rilis": {"kode", "periode", "minggu", "pagar", "aman", "lot"}}
cek(all(harap[n] <= isian[n] for n in harap), "formulir menu memuat semua isian")
print("LULUS pos")


erp.user_set("sup", "sandi-uji-panjang-456", "owner")
sup = erp.login("sup", "sandi-uji-panjang-456")
ok("pos_atur", pelanggan="TUNAI", batas="100000", ppn="10")
b2, s2, n2 = erp.balances(), v.stock_of(erp.TENANT, "A"), str(uuid.uuid4())
ok("pos_jual", id=n2, hari=erp.today(), baris=[{"kode": "A", "qty": 3, "harga": 10000}])
cek(api("pos_batal", id=n2, alasan="salah input")[0] == 400, "kasir tidak boleh void sendiri")
s, r = erp.dispatch("pos_batal", {"id": n2, "alasan": "salah input"}, sup)
cek(s == 200, f"supervisor void {r}")
b3 = erp.balances()
cek(all(b3.get(a, 0) == b2.get(a, 0) for a in ("1050", "4000", "2200", "5000", "1200", "1100")) and v.stock_of(erp.TENANT, "A") == s2, "void mengembalikan buku dan stok")
cek(erp.dispatch("pos_batal", {"id": n2, "alasan": "lagi"}, sup)[0] == 400 and erp.balances() == b3, "void dua kali ditolak")
laci = erp.balances().get("1050", 0)
t = ok("pos_tutup", fisik=str((laci - 100) / 100))
cek(t["selisih"] == -100 and erp.balances().get("1050", 0) == laci - 100, f"tutup kas membukukan selisih {t}")
print("LULUS void dan tutup kas")

import vexra_v31_loyalti as loy
ok("poin_atur", belanja_per_poin="1", nilai_poin="0.05", tebus_persen="80", umur_hari=365, dasar="perkiraan uji penebusan")
ok("anggota_daftar", telp="0123456789", nama="Uji", persetujuan="ya")
def jual1(q, **k):
    i = str(uuid.uuid4())
    ok("pos_jual", id=i, hari=erp.today(), baris=[{"kode": "A", "qty": q, "harga": 10000}], **k)
    return i
jual1(2, telp="0123456789")
vc = ok("voucher_terbit", nilai="50", kedaluwarsa="2099-01-01")
awal, poin, sv, st = erp.balances(), ok("poin_cek", telp="0123456789")["poin"], loy.sisa_voucher(vc["kode"]), v.stock_of(erp.TENANT, "A")
n3 = jual1(2, telp="0123456789", poin=1, voucher=vc["kode"])
s, r = erp.dispatch("pos_batal", {"id": n3, "alasan": "uji void poin"}, sup)
cek(s == 200, f"void nota berpoin dan bervoucher {r}")
kini = erp.balances()
beda = {a: kini.get(a, 0) - awal.get(a, 0) for a in set(kini) | set(awal) if kini.get(a, 0) != awal.get(a, 0)}
cek(not beda and ok("poin_cek", telp="0123456789")["poin"] == poin and loy.sisa_voucher(vc["kode"]) == sv and v.stock_of(erp.TENANT, "A") == st, f"poin, voucher, buku, stok pulih {beda}")
ok("pos_modal", jumlah="100")
cek(ok("pos_tutup", fisik=str(erp.balances()["1050"] / 100))["selisih"] == 0, "modal laci lalu tutup pas")
print("LULUS void poin voucher")



def web(aksi, **data):
    r = c.post("/api/" + aksi, headers={"Authorization": "Bearer " + tok}, json=data)
    cek(r.status_code == 200, f"web {aksi} {'' if r.status_code == 200 else r.text}")
    return r.json().get("result")


web("produk_simpan", kode="TOPI", nama="Topi", price="40", cogs="20", stock="5", honesty="baru", pitch="kuat")
web("harga_set", grade="TOPI", harga="40")
web("stok_tambah", kode="TOPI", qty="3")
t = [x for x in web("pos_katalog")["barang"] if x["kode"] == "TOPI"]
cek(t and t[0]["stok"] == 8, f"produk baru dari POS langsung bisa dijual {t}")
web("anggota_daftar", telp="0198765432", nama="Siti", persetujuan="ya")
cek(web("poin_cek", telp="0198765432")["nama"] == "Siti", "pelanggan tersimpan")
print("LULUS produk dan pelanggan POS")

b4, s4, n4 = erp.balances(), v.stock_of(erp.TENANT, "A"), str(uuid.uuid4())
web("pos_jual", id=n4, hari=erp.today(), baris=[{"kode": "A", "qty": 2, "harga": 10000}], metode="TUNAI", bagian={"QR": 5000})
b5 = erp.balances()
cek(b5["1050"] - b4["1050"] == 17000 and b5.get("1020", 0) - b4.get("1020", 0) == 5000, "split: tunai dan QR ke akun masing-masing")
s, r = erp.dispatch("pos_batal", {"id": n4, "alasan": "uji split"}, sup)
b6 = erp.balances()
cek(s == 200 and all(b6.get(a, 0) == b4.get(a, 0) for a in ("1050", "1020", "1100", "2200")) and v.stock_of(erp.TENANT, "A") == s4, f"void split kembali ke akun asal {r}")
print("LULUS split payment")

v.promo_simpan(erp.TENANT, "FLASHTOPI", "TOPI", 0.10, 1, 2, 1)
pakai = lambda: v.sql("SELECT used FROM promos WHERE tenant_id=%s AND code='FLASHTOPI'", (erp.TENANT,)).fetchone()[0]
h = [x for x in web("pos_katalog")["barang"] if x["kode"] == "TOPI"][0]["harga"]
cek(h == [[1, 3600]], f"katalog memakai harga flash {h}")
n5 = str(uuid.uuid4())
web("pos_jual", id=n5, hari=erp.today(), baris=[{"kode": "TOPI", "qty": 2, "harga": 3600}])
cek(pakai() == 2, "kuota flash terpakai")
cek(api("pos_jual", id=str(uuid.uuid4()), hari=erp.today(), baris=[{"kode": "TOPI", "qty": 1, "harga": 3600}])[0] == 400, "kuota habis: harga flash ditolak")
cek(erp.dispatch("pos_batal", {"id": n5, "alasan": "uji flash"}, sup)[0] == 200 and pakai() == 0, "void mengembalikan kuota")
print("LULUS flash")

F = "data:image/jpeg;base64,/9j/4AAQSkZJRg=="
web("produk_gambar", kode="TOPI", gambar=F)
cek([x for x in web("pos_katalog")["barang"] if x["kode"] == "TOPI"][0]["img"] == F, "foto tampil di katalog kasir")
print("LULUS foto")

a = web("pos_analitik")
cek(a["nota_total"] > 0 and a["terlaris"] and a["per_metode"], "analytics dari nota server")
cek(any(x["aksi"] == "pos_analitik" for x in web("katalog")), "ERP & CRM membaca katalog perintah")
print("LULUS analytics")

