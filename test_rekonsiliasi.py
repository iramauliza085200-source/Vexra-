"""Rekonsiliasi MT940, saldo menurun ganda, batas klaim, forensik. Butuh DATABASE_URL."""

import os
import tempfile
from datetime import date, timedelta

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_akrual as A
import vexra_v31_aset as aset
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


def ok(aksi, **data):
    s, r = api(aksi, **data)
    cek(s == 200, f"{aksi} {'' if s == 200 else r}")
    return r["result"]


#  saldo menurun ganda: seluruh bulan tepat = biaya - residu, tahun pertama 2/5 = 40%
for biaya, residu, umur in ((1_000_000, 100_000, 60), (999_999, 0, 36), (500_00, 400_00, 24), (7, 0, 12)):
    for m in ("GL", "SMG"):
        x = [aset.susut_bulan(m, biaya, residu, umur, k) for k in range(1, umur + 1)]
        assert sum(x) == biaya - residu and min(x) >= 0, (m, biaya, residu, umur)
cek(True, "jadwal penyusutan tepat ke nilai sisa")
cek(sum(aset.susut_bulan("SMG", 1_000_000, 100_000, 60, k) for k in range(1, 13)) == 400_000, "tahun pertama 40%")
cek(api("aset_tambah", nama="x", biaya=100, umur_bulan=18, metode="SMG")[0] != 200, "SMG umur 18 bulan ditolak")

hari = date.fromisoformat(erp.today())
awal = hari - timedelta(days=5)
h = lambda n: (hari - timedelta(days=n)).isoformat()


def jurnal(tgl, sen, src):
    with v.tx():
        erp.post(tgl, src, [("1000", max(sen, 0), max(-sen, 0)), ("3000", max(-sen, 0), max(sen, 0))], src, "uji")


jurnal(h(8), 100000, "modal")  # sebelum penyata: masuk saldo pembuka
jurnal(h(3), 25000, "setor-cocok")
jurnal(h(1), 7000, "dalam-perjalanan")
f = lambda x: x.strftime("%y%m%d")
mt = f""":20:UJI
:25:123456
:28C:1/1
:60F:C{f(awal)}{ent.BASE}1000,00
:61:{f(hari - timedelta(3))}C250,00NTRFNONREF
:86:setoran pelanggan
:61:{f(hari - timedelta(1))}D5,50NCHGNONREF
:86:biaya bank
:62F:C{f(hari - timedelta(1))}{ent.BASE}1244,50
-"""
cek(api("rek_impor", isi=mt.replace("1244,50", "1244,00"))[0] != 200, "saldo tidak cocok ditolak")
r = ok("rek_impor", isi=mt)
cek(r == {"mutasi": 2, "cocok_otomatis": 1}, f"satu cocok otomatis {r}")
cek(api("rek_impor", isi=mt)[0] != 200, "impor ganda ditolak")
lap = ok("rek_laporan")
cek(lap["seimbang"] and lap["bank_disesuaikan"] == 1314.5, f"rekonsiliasi seimbang {lap}")
biaya = lap["bank_belum_di_buku"][0]
cek(biaya["jumlah"] == -5.5 and len(lap["buku_belum_di_bank"]) == 1, "biaya bank dan setoran dalam perjalanan terpisah")
jurnal(h(1), -550, "biaya-bank")
cek(ok("rek_laporan")["bank_belum_di_buku"] == [], "biaya bank cocok sesudah dibukukan")
cek(A.periksa()["sehat"], "buku sehat")

with v.tx():
    eid = v.sql("INSERT INTO employees(name,salary,active) VALUES('Ani',0,1) RETURNING id").fetchone()[0]
erp.user_set("fin", "sandi-uji-panjang-456", "owner")
ok("klaim_biaya_kebijakan", kategori="makan", batas=50)
kid = ok("klaim_biaya_ajukan", emp=eid, jumlah=80, bukti="R1", ket="makan", kategori="makan")["id"]
tok = erp.login("fin", "sandi-uji-panjang-456")
ok("klaim_biaya_putus", id=kid, keputusan="DISETUJUI")
ok("klaim_biaya_bayar", id=kid)
cek(erp.balances()["2150"] == 0 and erp.balances()["5200"] == 5000, "klaim dibayar sebatas kebijakan")

cek("belum cukup" in ok("forensik_benford")["hasil"], "Benford menolak sampel kecil")
for i in range(1, 320):
    jurnal(h(0), int(10 ** (1 + 3 * (i / 319))), f"bf{i}")
b = ok("forensik_benford")
cek(b["hasil"] in ("dekat", "wajar"), f"deret log-seragam sesuai Benford {b}")
cek(ok("forensik_rsf") == [], "RSF perlu minimal tiga transaksi per pihak")

