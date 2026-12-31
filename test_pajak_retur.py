"""PPN masukan, PPN jual, retur ke lot asal. Butuh DATABASE_URL."""

import os
import tempfile
from datetime import date, timedelta

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_akrual as A
import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def api(aksi, **data):
    return erp.dispatch(aksi, data, tok)


hari = erp.today()


def ok(aksi, **data):
    s, r = api(aksi, **data)
    cek(s == 200, f"{aksi} {'' if s == 200 else r}")
    return r["result"]


g = list(v.GRADES)[0]
pid = erp.po_create(g, 10, 90, "Ali")
erp.po_receive(pid, False, "uji")
ok("tagihan_catat", po=pid, nomor="I-1", qty=10, harga=90, ppn="11")
cek(erp.balances()["1500"] == 9900, "PPN masukan 11%")
ok("tagihan_batal", po=pid)
cek(erp.balances()["1500"] == 0, "batal membalik PPN")
ok("tagihan_catat", po=pid, nomor="I-2", qty=10, harga=90, ppn="11")
kas = erp.balances()["1000"]
ok("po_pay", id=pid, wht="2")
b = erp.balances()
cek(kas - b["1000"] == 90000 + 9900 - 1800 and b["2000"] == 0 and b["2500"] == -1800, "bayar = dasar + PPN - WHT")

os.environ.update(PPN_PERSEN="11", PPN_MULAI="2000-01-01")
cek(erp.ppn_jual(11100, hari) == 1100 and erp.ppn_jual(11100, "1999-12-31") == 0, "PPN terkandung dalam harga jual")

lama = [x for x in ok("lot_daftar") if x["grade"] == g][0]
cek(api("lot_label", id=lama["id"], lot="X", kedaluwarsa="2000-01-01")[0] != 200, "tanggal lewat ditahan")
ok("lot_label", id=lama["id"], lot="ASAL", kedaluwarsa="2099-01-01")
ok("piutang_plafon", pelanggan="PT Uji", batas=100000)
ok("piutang_faktur", nomor="F-R", pelanggan="PT Uji", jumlah=100000, tempo=hari, grade=g, qty=3)


def sisa():
    return v.sql("SELECT sisa FROM stok_lot WHERE id=%s", (lama["id"],)).fetchone()[0]


sesudah_jual = sisa()
erp.user_set("gudang", "sandi-uji-panjang-456", "owner")
g2 = erp.login("gudang", "sandi-uji-panjang-456")
tk = ok("tiket_buat", judul="rusak", prioritas="TINGGI")["id"]
rm = ok("rma_ajukan", tiket=tk, kode=g, qty=2)["id"]
s, r = erp.dispatch("rma_putus", dict(id=rm, keputusan="DITERIMA", pesanan="F-R"), g2)
cek(s == 200, f"retur diterima {r}")
cek(sisa() == sesudah_jual, "masuk lalu karantina pada lot yang sama")
q = v.sql("SELECT id FROM qm_inspections ORDER BY id DESC LIMIT 1").fetchone()[0]
ok("mutu_putus", id=q, keputusan="LULUS")
cek(sisa() == sesudah_jual + 2, "lulus QC kembali ke lot asal")
cek(A.periksa()["sehat"], "buku sehat")
print("TES PAJAK RETUR OK")

