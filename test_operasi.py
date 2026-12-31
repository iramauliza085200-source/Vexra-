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


def stok(k):
    return v.stock_of(erp.TENANT, k)


ok("adjust", kode="A", grade="A", qty=20, reason="awal")
a0, b0 = stok("A"), stok("B")
ok("sku_simpan", sku="s1", nama="Bale", kode="A")
cek(api("bos", "sku_simpan", sku="S1", nama="x", kode="A")[0] == 400, "SKU unik")
ok("lokasi_buat", lokasi="r1", cabang="my-01")
cek(api("bos", "bin_taruh", lokasi="r1", kode="A", qty=a0 + 1)[0] == 400, "bin tidak melebihi stok")
ok("bin_taruh", lokasi="r1", kode="A", qty=5)
w = ok("pick", lokasi="r1", kode="A", qty=2)["id"]
ok("awb_buat", wave=w, kurir="MANUAL", ekspedisi="J&T", awb="R1", ongkir=10)
cek(api("bos", "ongkir_bayar", wave=w)[0] == 400, "ongkir belum boleh sebelum tiba")
ok("awb_status", wave=w, status="TERKIRIM")
ok("ongkir_bayar", wave=w)
cek(api("bos", "ongkir_bayar", wave=w)[0] == 400, "kiriman tidak dibukukan dua kali")
bom = ok("bom_buat", hasil="B", komponen="A:2")["id"]
wo = ok("wo_buat", bom=bom, qty=3)["id"]
ok("wo_selesai", id=wo)
cek(stok("A") == a0 - 6 and stok("B") == b0 + 3, "produksi memindah stok")
wy = ok("wo_buat", bom=bom, qty=4)["id"]
ok("wo_selesai", id=wy, baik=3)
y = ok("produksi_yield")[0]
cek(y["wo"] == wy and y["susut"] == 1 and y["yield_pct"] == 75.0, "yield dari unit baik nyata")
a0, b0 = a0 - 8, b0 + 3
besar = ok("wo_buat", bom=bom, qty=100000)["id"]
cek(api("bos", "wo_selesai", id=besar)[0] == 400 and stok("A") == a0 - 6, "bahan kurang: tidak ada perubahan")
aset = ok("aset_tambah", nama="Mesin", biaya=1000, umur_bulan=12)["id"]
jd = ok("jadwal_buat", aset=aset, tugas="ganti oli", interval_hari=30)["id"]
sv = ok("servis_minta", jadwal=jd)["id"]
ok("servis_selesai", id=sv, biaya=25, downtime_jam=2)
cek(ok("operasi_daftar", tabel="eam_schedules")[0]["berikut"] > erp.today(), "jadwal servis maju")
pr = ok("proyek_buat", nama="Instalasi")["id"]
tm = ok("termin_buat", proyek=pr, nama="DP", nilai=500)["id"]
cek(api("bos", "termin_tagih", id=tm)[0] == 400, "pembuat tidak menagih sendiri")
ok("termin_tagih", "uang", id=tm)
ok("termin_lunas", "uang", id=tm)
tk = ok("tiket_buat", judul="rusak", prioritas="TINGGI")["id"]
rm = ok("rma_ajukan", tiket=tk, kode="A", qty=1)["id"]
sebelum = stok("A")
cek(api("bos", "rma_putus", id=rm, keputusan="DITERIMA")[0] == 400, "RMA perlu orang kedua")
ok("rma_putus", "gudang", id=rm, keputusan="DITERIMA")
cek(stok("A") == sebelum, "barang retur tertahan karantina")
cek(ok("tiket_selesai", id=tk)["lewat_sla"] is False, "SLA dihitung")
lw = ok("lowongan_buat", posisi="staf", negara="MY", gaji=2000)["id"]
pl = ok("pelamar_tambah", lowongan=lw, nama="Ani")["id"]
cek(api("bos", "pelamar_tahap", id=pl, tahap="DITERIMA")[0] == 400, "tahap tidak bisa dilompati")
for t in ("WAWANCARA", "TAWARAN", "DITERIMA"):
    r = ok("pelamar_tahap", id=pl, tahap=t)
cek(r["emp"] and len(ok("operasi_daftar", tabel="hr_onboarding")) == 4, "diterima jadi karyawan + onboarding")
cek(api("gudang", "operasi_daftar", tabel="hr_candidates")[0] == 400, "gudang tidak melihat data HR")
b = erp.balances()
cek(sum(b.values()) == 0 and b["1150"] == 0 and b["4300"] == -50000, "buku seimbang")

from fastapi.testclient import TestClient

h = TestClient(vexra_app.app, base_url="http://localhost").get("/app")
cek(h.status_code == 200 and "sha256-" in h.headers["content-security-policy"], "layar tunggal /app tersaji")

