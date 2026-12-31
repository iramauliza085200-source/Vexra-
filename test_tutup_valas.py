"""Nota kredit, revaluasi IAS 21, guncangan kurs. Butuh DATABASE_URL."""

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
d5, d3 = [(date.fromisoformat(hari) - timedelta(days=n)).isoformat() for n in (5, 3)]
ent.rate_set(d5, "USD", "4.00", "manual:uji")
ent.rate_set(d3, "USD", "4.50", "manual:uji")


def ok(aksi, **data):
    s, r = api(aksi, **data)
    cek(s == 200, f"{aksi} {'' if s == 200 else r}")
    return r["result"]


ok("piutang_plafon", pelanggan="PT Uji", batas=5000)
ok("piutang_faktur", nomor="F-1", pelanggan="PT Uji", jumlah=100, mata_uang="USD", tanggal=d5, tempo=hari)
cek(float(ok("valas_revaluasi", tanggal=d3)["selisih"]) == 50, "selisih belum terealisasi 100 x 0,50")
cek(api("valas_revaluasi", tanggal=d3)[0] != 200, "revaluasi ganda ditolak")
cek(api("valas_revaluasi", tanggal=hari)[0] != 200, "tanggal berjalan ditolak")
a = ok("piutang_nota_kredit", nomor="F-1", ref="NK-1", jumlah=40, alasan="potongan")
cek(ok("piutang_nota_kredit", nomor="F-1", ref="NK-1", jumlah=40, alasan="potongan") == a, "ref ulang aman")
cek(api("piutang_nota_kredit", nomor="F-1", ref="NK-2", jumlah=61, alasan="x")[0] != 200, "melebihi sisa ditolak")
cek(float(ok("valas_guncangan", persen=-10)[0]["USD"]) == 3, "guncangan: 60 x 4,05 - 240 = 3")
cek(float(ok("piutang_bayar", nomor="F-1", ref="B-1", jumlah=60)["selisih_kurs"]) == 30, "realisasi tidak dobel")
saldo = erp.balances()
cek(saldo["1100"] == 0, "akun piutang nol sesudah lunas")
cek(A.periksa()["sehat"], "buku sehat")
ok("piutang_faktur", nomor="F-9", pelanggan="PT Uji", jumlah=100, tempo=hari, ppn="11")
cek(erp.balances()["2200"] == -1100, "PPN keluaran 11% dipisah dari jualan")
ok("piutang_nota_kredit", nomor="F-9", ref="NK-9", jumlah=111, alasan="batal")
cek(erp.balances()["2200"] == 0 and erp.balances()["1100"] == 0, "nota kredit membalik PPN")
cek(erp.pajak_sen(10005, "2") == 200, "WHT setengah ke atas")
with v.tx():
    pid = v.sql("INSERT INTO pos(grade,qty,unit_cost,supplier,status,created_at) VALUES(%s,1,10000,'S','RECEIVED',%s) RETURNING id", (list(v.GRADES)[0], v.now())).fetchone()[0]
ok("po_pay", id=pid, wht="2")
cek(erp.balances()["2500"] == -200, "WHT terutang dibukukan")
cek(A.periksa()["sehat"], "buku sehat sesudah pajak")
print("TES TUTUP VALAS OK")

