"""Jalur uang: (1) pembersih invois kedaluwarsa tidak boleh menimpa status yang baru berubah;
(2) uang berujukan invois lain (apa pun statusnya) tidak boleh diklaim pesanan orang lain."""
import os

os.environ["VEXRA_DEV"] = "1"

import vexra_v31_plus  # noqa: E402,F401  (membuat tabel mutasi bank)
import vexra_v31_base as v  # noqa: E402
import vexra_v31_rujukan as rujukan  # noqa: E402


def invois(order, status, expires, ref):
    v.sql("INSERT INTO invoices(tenant_id,order_id,buyer_id,grade,qty,total,quote,promo,expires,status,pay_ref)"
          " VALUES('T',%s,'b','G',1,50,'{}','',%s,%s,%s)", (order, expires, status, ref))


def status(order):
    return v.sql("SELECT status FROM invoices WHERE tenant_id='T' AND order_id=%s", (order,)).fetchone()[0]


#  1) pembayaran selesai di pekerja lain tepat sesudah pembersih membaca daftar invois
invois("b-1", "OPEN", 1.0, rujukan.rujukan_baru())
asli = v.sql
sempat = []


def selipkan(q, *a):
    hasil = asli(q, *a)
    if "invoices" in q and "'OPEN' AND" in q.replace("i.", ""):
        v.sql = asli
        sempat.append(asli("UPDATE invoices SET status='PAID' WHERE tenant_id='T' AND order_id='b-1' AND status='OPEN'").rowcount)
    return hasil


v.sql = selipkan
baris = v.expire_invoices()
v.sql = asli
#  sah: pembersih menang lebih dulu (EXPIRED) atau pembayaran menang (PAID); yang salah: PAID lalu ditimpa EXPIRED
assert sempat and status("b-1") == ("PAID" if sempat[0] else "EXPIRED"), "status lunas ditimpa EXPIRED"
assert sempat[0] or [r["order_id"] for r in baris] == ["b-1"]
invois("b-2", "PAID", 1.0, rujukan.rujukan_baru())
assert v.expire_invoices() == [] and status("b-2") == "PAID"

#  2) Ali membayar terlambat memakai rujukan invois kedaluwarsanya; Budi berutang jumlah yang sama
ref_ali, ref_budi = rujukan.rujukan_baru(), rujukan.rujukan_baru()
invois("ali-1", "EXPIRED", 1.0, ref_ali)
invois("budi-1", "OPEN", 9e12, ref_budi)
v.sql("INSERT INTO bank_mutations(tenant_id,txid,amount,note,status) VALUES('T','TX-ALI',50,%s,'UNMATCHED')",
      (f"bayar {rujukan.tampil(ref_ali)}",))
assert v.bukti_bank("T", 50.0, "budi-1") == "", "uang Ali diklaim Budi"
assert v.bukti_bank("T", 50.0, "ali-1") == "TX-ALI"
print("LULUS bayar balapan")

