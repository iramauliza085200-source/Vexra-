"""Faktur kredit sampai pelunasan valas. Butuh DATABASE_URL."""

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
lalu = (date.fromisoformat(hari) - timedelta(days=5)).isoformat()
ent.rate_set(lalu, "USD", "4.10", "manual:uji")
ent.rate_set(hari, "USD", "4.30", "manual:uji")
f = dict(nomor="F-1", pelanggan="PT Uji", jumlah=100, mata_uang="USD", tanggal=lalu, tempo=hari)
cek(api("piutang_faktur", **f)[0] != 200, "tanpa plafon ditolak")
api("piutang_plafon", pelanggan="PT Uji", batas=500)
s, r = api("piutang_faktur", **f)
cek(s == 200, f"faktur dibukukan {r}")
cek(api("piutang_faktur", **{**f, "nomor": "F-2"})[0] != 200, "melewati plafon ditolak")
cek(api("piutang_umur")[1] and A.periksa()["sehat"], "umur jalan dan buku cocok")
s, r = api("piutang_bayar", nomor="F-1", ref="B-1", jumlah=33.33)
cek(s == 200, f"bayar sebagian {r}")
cek(api("piutang_bayar", nomor="F-1", ref="B-1", jumlah=33.33) == (s, r), "ref diulang tidak membukukan lagi")
cek(api("piutang_bayar", nomor="F-1", ref="B-2", jumlah=99)[0] != 200, "lebih bayar ditolak")
api("piutang_bayar", nomor="F-1", ref="B-3", jumlah=66.67)


def saldo(akun):
    return v.sql("SELECT COALESCE(SUM(debit-credit),0) FROM gl_lines WHERE account=%s", (akun,)).fetchone()[0]


cek(saldo("1100") == 0 and saldo("1000") == 43000 and saldo("4200") == -2000, "lunas: kas 430, laba kurs 20")
cek(A.periksa()["sehat"], "buku sehat setelah lunas")
print("TES PIUTANG OK")

