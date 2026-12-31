"""PO diterima, biaya tiba, lalu faktur barang memotong stok dan membukukan HPP. Butuh DATABASE_URL."""

import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_akrual as A
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def api(aksi, **data):
    return erp.dispatch(aksi, data, tok)


def stok():
    return v.stock_of(erp.TENANT, g)


def saldo(akun):
    return v.sql("SELECT COALESCE(SUM(debit-credit),0) FROM gl_lines WHERE account=%s", (akun,)).fetchone()[0]


g = next(iter(v.GRADES))
pid = erp.po_create(g, 10, 1000, "Pemasok Uji")
cek(api("biaya_tiba", po_id=pid, ref="LC-0", nilai=1)[0] != 200, "biaya sebelum barang diterima ditolak")
erp.po_receive(pid, True, "bos")
awal, rata = stok(), float(erp.hpp(g))
s, r = api("biaya_tiba", po_id=pid, ref="LC-1", nilai=50)
cek(s == 200 and r, f"biaya tiba dicatat {r}")
cek(abs(float(erp.hpp(g)) - (rata + 5000 / awal)) < 0.001, "rata-rata naik sebesar biaya / stok")
cek(api("biaya_tiba", po_id=pid, ref="LC-1", nilai=50) == (s, r), "ref diulang tidak membukukan lagi")

api("piutang_plafon", pelanggan="PT Uji", batas=100000)
f = dict(nomor="F-1", pelanggan="PT Uji", jumlah=round(4 * float(erp.hpp(g)) / 100 * 1.5, 2), tempo=erp.today(), grade=g, qty=4)
hpp_sebelum = saldo("5000")
s, r = api("piutang_faktur", **f)
cek(s == 200, f"faktur barang dibukukan {r}")
cek(stok() == awal - 4, "stok berkurang 4")
cek(saldo("5000") - hpp_sebelum == round(4 * erp.hpp(g)), "HPP memakai rata-rata berjalan")
cek(api("piutang_faktur", **f)[0] != 200 and stok() == awal - 4, "faktur ganda tidak memotong stok lagi")
cek(api("piutang_faktur", **{**f, "nomor": "F-2", "qty": 10**6})[0] != 200, "stok kurang ditolak")
cek(v.sql("SELECT COUNT(*) FROM ar_faktur").fetchone()[0] == 1 and A.periksa()["sehat"], "gagal = tidak ada sisa; buku sehat")
print("TES STOK FAKTUR OK")

