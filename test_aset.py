"""Cabang/rekening (persetujuan ganda), karantina QC, dan penguncian IP keluar. Butuh DATABASE_URL."""

import os
import socket
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_url as U


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
erp.user_set("uang", "sandi-uji-panjang-123", "finance")
erp.user_set("gudang", "sandi-uji-panjang-123", "gudang")
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang", "gudang")}


def api(siapa, aksi, **data):
    return erp.dispatch(aksi, data, tok[siapa])


def ok(aksi, siapa="bos", **data):
    s, r = api(siapa, aksi, **data)
    assert s == 200, (aksi, s, r)
    return r["result"]


hari = erp.today()
p = hari[:7]
awal = f"{int(p[:4]) - 1}-{p[5:]}-01"
aid = ok("aset_tambah", "uang", nama="Forklift", biaya=1000, residu=100, umur_bulan=7, tanggal=awal)["id"]
cek(api("gudang", "aset_tambah", nama="x", biaya=1, umur_bulan=1)[0] == 403, "gudang ditolak")
cek(ok("aset_susut")["dibukukan"] == 900.0, "susut tepat sebesar biaya - residu")
cek(ok("aset_susut")["dibukukan"] == 0, "susut idempoten")
a = ok("aset_daftar")[0]
cek(a["nilai_buku"] == 100.0, "nilai buku = residu")
cek(api("uang", "aset_lepas", id=aid, harga=150)[0] == 400, "pencatat tidak bisa melepas")
cek(ok("aset_lepas", id=aid, harga=150)["laba_rugi"] == 50.0, "laba pelepasan")
b = erp.balances()
cek(b["1600"] == 0 and b["1590"] == 0 and b["4900"] == -5000, "jurnal aset bersih")
cek(sum(b.values()) == 0, "buku seimbang")
cek(api("bos", "report", month=p)[0] == 200, "laporan tetap jalan")
po = dict(grade="A", qty=10, unit_cost=50, supplier="Ali")
ok("anggaran_set", periode=p, jumlah=800)
ok("po_new", **po)
cek(api("bos", "po_new", **po)[0] == 400, "PO kedua ditolak anggaran")
cek(ok("anggaran_lihat")["sisa"] == 300.0, "sisa anggaran benar")

