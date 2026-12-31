"""Order webstore -> sales order -> kirim -> buku besar. Butuh DATABASE_URL."""
import base64, hashlib, hmac, json, os, tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  OMNI_SECRET_TOKO="rahasia-toko", OMNI_SECRET_WOO="rahasia-woo")

from fastapi.testclient import TestClient

import vexra_app
import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_omni as omni


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def ok(_a, **data):
    s, r = erp.dispatch(_a, data, tok)
    assert s == 200, (_a, s, r)
    return r["result"]


erp.opening_stock()
g1, g2 = sorted(v.GRADES)[:2]
c = TestClient(vexra_app.susun())


def kirim(akun, o, topik="orders/paid", rahasia="rahasia-toko"):
    b = json.dumps(o).encode()
    s = base64.b64encode(hmac.new(rahasia.encode(), b, hashlib.sha256).digest()).decode()
    woo = akun == "WOO"
    return c.post("/omni/" + akun, content=b, headers={
        ("x-wc-webhook-signature" if woo else "x-shopify-hmac-sha256"): s,
        ("x-wc-webhook-topic" if woo else "x-shopify-topic"): topik}).status_code


def order(no, sku="PAKET", qty=2, harga="500.00", **lain):
    return {"id": no, "financial_status": "paid", "currency": ent.BASE, "total_tax": "0.00",
            "total_price": f"{float(harga) * qty + 10:.2f}", "line_items": [{"sku": sku, "quantity": qty, "price": harga}], **lain}


def baris(no, akun="TOKO"):
    return v.sql("SELECT * FROM kanal_order WHERE tenant_id=%s AND akun=%s AND no_luar=%s", (erp.TENANT, akun, str(no))).fetchone()


ok("kanal_akun_simpan", akun="toko", jenis="shopify", buffer=1, plafon=100000)
ok("kanal_akun_simpan", akun="woo", jenis="woocommerce", plafon=100000)
ok("kanal_sku_set", akun="TOKO", sku="PAKET", komponen=f"{g1}:1,{g2}:1")
ok("kanal_sku_set", akun="WOO", sku="S1", komponen=f"{g1}:1")
a1, a2 = v.available(erp.TENANT, g1), v.available(erp.TENANT, g2)
cek(ok("kanal_atp", akun="TOKO") == [{"sku": "PAKET", "atp": min(a1, a2) - 1}], "ATP paket = komponen tersedikit dikurangi buffer")

cek(kirim("TOKO", order(1), rahasia="salah") == 401 and baris(1) is None, "tanda tangan salah ditolak")
cek(kirim("TIDAKADA", order(1)) == 404, "akun tak dikenal ditolak")
cek(kirim("TOKO", order(1)) == 200 and baris(1)["status"] == "DIPESAN", "order berbayar menjadi sales order")
cek((v.available(erp.TENANT, g1), v.available(erp.TENANT, g2)) == (a1 - 2, a2 - 2), "stok komponen direservasi")
cek(kirim("TOKO", order(1)) == 200 and v.available(erp.TENANT, g1) == a1 - 2, "webhook ulang tidak memesan dua kali")
cek(kirim("TOKO", order(1, updated_at="x")) == 200 and v.available(erp.TENANT, g1) == a1 - 2, "kiriman lain untuk order sama diabaikan")
cek(baris(1)["lain_sen"] == 1000, "ongkir dicatat untuk rekonsiliasi")

hasil = ok("kanal_kirim", akun="TOKO", no_luar="1")
cek(baris(1)["status"] == "DIKIRIM" and len(hasil["kirim"]) == 2, "kirim membuat surat jalan dan faktur per barang")
cek(ok("kanal_kirim", akun="TOKO", no_luar="1")["ulang"], "kirim ulang tidak menggandakan")
cek(v.available(erp.TENANT, g1) == a1 - 2 and v.stock_of(erp.TENANT, g1) == a1 - 2, "stok fisik berkurang, reservasi lepas")
f = v.sql("SELECT SUM(asing) FROM ar_faktur WHERE tenant_id=%s AND pelanggan='KANAL:TOKO'", (erp.TENANT,)).fetchone()[0]
cek(int(f) == 100000, "piutang kanal sama dengan nilai barang")

kirim("TOKO", order(2))
kirim("TOKO", order(2, cancelled_at="2026-12-27"), "orders/cancelled")
cek(baris(2)["status"] == "BATAL" and v.available(erp.TENANT, g1) == a1 - 2, "batal melepas reservasi")
kirim("TOKO", order(3, cancelled_at="2026-12-27"), "orders/cancelled")
kirim("TOKO", order(3))
cek(baris(3)["status"] == "BATAL" and not baris(3)["so_nomor"], "batal yang tiba lebih dulu menang")

w = {"id": 9, "status": "processing", "currency": ent.BASE, "total_tax": "0", "total": "100.00",
     "line_items": [{"sku": "S1", "quantity": 3, "total": "100.00"}]}
kirim("WOO", w, "order.updated", "rahasia-woo")
cek(baris(9, "WOO")["status"] == "DIPESAN" and baris(9, "WOO")["selisih_sen"] == 1, "WooCommerce: sisa pembulatan dicatat")

kirim("TOKO", order(4, sku="ASING"))
r = v.sql("SELECT * FROM kanal_masuk WHERE status='BARU' AND galat<>''").fetchone()
cek(r["coba"] == 1 and baris(4) is None, "SKU belum dipetakan: tidak ada order setengah jadi")
for _ in range(4):
    omni.proses(r["id"])
cek(any(x["antrean"] == "kanal" for x in ok("dlq_daftar")), "gagal 5 kali masuk DLQ yang sama")
ok("kanal_sku_set", akun="TOKO", sku="ASING", komponen=f"{g1}:1")
ok("dlq_ulang", antrean="kanal", id=str(r["id"]))
omni.proses_jatuh_tempo()
cek(baris(4)["status"] == "DIPESAN", "sesudah diperbaiki, ulang dari DLQ berhasil")

sebelum = v.available(erp.TENANT, g1)
kirim("TOKO", order(5, sku="ASING", qty=sebelum + 1))
cek(baris(5) is None and v.available(erp.TENANT, g1) == sebelum
    and not v.sql("SELECT 1 FROM so_order o LEFT JOIN kanal_order k ON k.so_nomor=o.nomor WHERE k.so_nomor IS NULL").fetchone(),
    "stok kurang: tidak oversell dan tidak ada SO yatim")

def saldo():
    return {r[0]: int(r[1]) for r in v.sql("SELECT account, SUM(debit-credit) FROM gl_lines GROUP BY account").fetchall()}


ok("kanal_kirim", akun="TOKO", no_luar="4")
belum = {x["no_luar"]: x["nilai"] for x in ok("kanal_belum_cair")}
cek(belum == {"1": 1010.0, "4": 1010.0}, "daftar belum cair = barang + ongkir")
awal = saldo()
lap = "no_luar,jenis,jumlah\n1,PENJUALAN,1010\n4,PENJUALAN,1010\n1,KOMISI,50\n,IKLAN,20\n4,ONGKIR,8\n1,SUBSIDI,5"
net = "1947.00"


def cair(ref="P1", bank=net, baris=lap):
    return erp.dispatch("kanal_cair", {"akun": "TOKO", "ref": ref, "bank": bank, "baris": baris}, tok)


cek(cair(bank="1946")[0] == 400 and saldo() == awal, "selisih bank ditolak utuh")
cek(cair(bank="1946", baris=lap.replace("4,PENJUALAN,1010", "4,PENJUALAN,1009"))[0] == 400 and saldo() == awal,
    "satu order tidak cocok: tidak ada yang dibukukan")
cek(cair()[0] == 200, "pencairan dibukukan")
akhir = saldo()
beda = {a: akhir.get(a, 0) - awal.get(a, 0) for a in akhir if akhir.get(a, 0) != awal.get(a, 0)}
cek(beda == {"1000": 194700, "1100": -200000, "4100": -2000, "4000": -500, "5230": 5000, "5400": 2000, "5100": 800},
    f"jurnal seimbang dan tepat {beda}")
cek(cair()[1]["result"]["ulang"] and saldo() == akhir, "impor ulang tidak menggandakan")
cek(cair(bank="1", baris="4,PENJUALAN,1")[0] == 400, "ref sama dengan isi berbeda ditolak")
cek(cair("P2", "1010", "1,PENJUALAN,1010")[0] == 400, "order lunas tidak bisa dicairkan lagi")
cek(ok("kanal_belum_cair") == [] and baris(1)["status"] == "LUNAS", "tidak ada sisa piutang order")
daftar = {x["no_luar"]: x for x in ok("kanal_order_daftar")}
cek(daftar["1"]["status"] == "LUNAS" and daftar["1"]["so"].startswith("SO-"), "daftar order berisi data, bukan nama kolom")
print("LULUS omni")

