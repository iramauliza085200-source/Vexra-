"""Akun terikat cabang memakai kasir, opname, dan QC tanpa melihat cabang lain. Butuh DATABASE_URL non-superuser."""

import os
import tempfile
import uuid

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_lokal
import vexra_v31_segel as segel


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


SANDI = "sandi-uji-panjang-123"
vexra_v31_lokal.pasang()
erp.user_set("bos", SANDI, "owner")
tok = {"bos": erp.login("bos", SANDI)}


def api(siapa, aksi, **data):
    return erp.dispatch(aksi, data, tok[siapa])


def ok(siapa, aksi, **data):
    s, r = api(siapa, aksi, **data)
    assert s == 200, (siapa, aksi, s, r)
    return r["result"]


for kode, nama in (("MY-01", "KL"), ("MY-02", "Penang")):
    ok("bos", "lokal_kunci", cabang=kode, negara="MY", bahasa="ms", konfirmasi="MYR")
    ok("bos", "cabang_simpan", kode=kode, nama=nama, mata_uang="MYR", zona="Asia/Kuala_Lumpur")
for nama, peran, cab in (("gdkl", "gudang", "MY-01"), ("gdkl2", "gudang", "MY-01"), ("gdpg", "gudang", "MY-02"),
                         ("uangkl", "finance", "MY-01"), ("uangpg", "finance", "MY-02")):
    erp.user_set(nama, SANDI, peran, cab)
    tok[nama] = erp.login(nama, SANDI)

if not erp.saringan_berlaku():
    cek(api("gdkl", "pos_katalog")[0] == 403 and api("gdkl", "mutu_daftar")[0] == 403, "RLS dilewati: akun cabang ditolak")
    raise SystemExit(0)
g = next(iter(v.GRADES))
erp.move(g, 40, "uji", "bos")
ok("bos", "harga_set", grade=g, harga=1000, min_qty=1)
ok("bos", "pos_atur", pelanggan="Tunai", batas=1000000, ppn="0")
for cab in ("MY-01", "MY-02"):
    ok("bos", "lokasi_buat", lokasi=f"BIN-{cab[-2:]}", cabang=cab)
    ok("bos", "bin_taruh", kode=g, qty=10, lokasi=f"BIN-{cab[-2:]}")

nid = str(uuid.uuid4())
nota = dict(id=nid, hari=erp.today(), baris=[{"kode": g, "qty": 1, "harga": 100000}], metode="TUNAI")
ok("gdkl", "pos_katalog")
ok("gdkl", "pos_hitung", baris=nota["baris"])
ok("gdkl", "pos_jual", **nota)
cek(ok("gdkl", "pos_jual", **nota)["ulang"], "kasir cabang menjual, kirim ulang tidak dobel")
cek(len(ok("uangkl", "pos_daftar")) == 1 and ok("uangpg", "pos_daftar") == [], "nota hanya terlihat di cabangnya")
cek(api("gdkl", "pos_jual", **{**nota, "id": str(uuid.uuid4()), "cabang": "MY-02"})[0] == 400, "tidak bisa menjual atas cabang lain")

no = ok("gdkl", "opname_hitung", hitung=f"{g}:8")["nomor"]
cek(ok("gdpg", "opname_daftar") == [], "opname tersaring")
cek(api("uangpg", "opname_putus", nomor=no, keputusan="DISETUJUI")[0] == 400, "cabang lain tidak bisa menyetujui")
ok("uangkl", "opname_putus", nomor=no, keputusan="DISETUJUI")
cek(ok("gdkl", "opname_daftar")[0]["status"] == "DISETUJUI", "opname cabang selesai")

ok("gdkl", "mutu_catat", kode=g, qty=2, batch="B1", mutu="C", status="KARANTINA")
iid = ok("gdkl", "mutu_daftar")[0]["id"]
cek(ok("gdpg", "mutu_daftar") == [], "QC tersaring")
cek(api("gdpg", "mutu_putus", id=iid, keputusan="LULUS")[0] == 400, "cabang lain tidak bisa memutus QC")
ok("gdkl2", "mutu_putus", id=iid, keputusan="DITOLAK")
cek(ok("gdkl", "mutu_daftar")[0]["status"] == "DITOLAK", "QC cabang selesai")
sid = ok("uangkl", "sub_tambah", pelanggan="PT A", paket="P", harga=100, mulai="2026-01-01")["id"]
cek(ok("uangpg", "sub_daftar") == [] and ok("uangkl", "sub_daftar")[0]["cabang"] == "MY-01", "langganan tersaring per cabang")
cek(api("uangpg", "sub_berhenti", id=sid)[0] == 400, "cabang lain tidak bisa menghentikan")
cek(api("uangkl", "sub_tagih", periode="2026-11")[0] == 403, "penagihan tetap oleh pusat")
ok("bos", "piutang_plafon", pelanggan="PT A", batas=1000000)
no = ok("bos", "sub_tagih", periode="2026-11")["dibuat"]
cek(no and [x["nomor"] for x in ok("uangkl", "piutang_daftar") if x["nomor"] in no] == no, "faktur langganan membawa cabang")

for cab in ("MY-01", "MY-02"):
    ok("bos", "emp_add", name=f"K-{cab}", role="staf", country="MY", salary=2000, cabang=cab)
ok("bos", "payroll", period="2026-11")
beban = lambda cab: v.sql("SELECT COALESCE(SUM(l.debit),0) FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id "
                          "WHERE l.account='5300' AND e.cabang=%s", (cab,)).fetchone()[0]
cek(beban("MY-01") == beban("MY-02") == 200000, "beban gaji dibukukan per cabang")
for nama, cab in (("mkkl", "MY-01"), ("mkpg", "MY-02")):
    erp.user_set(nama, SANDI, "marketing", cab)
    tok[nama] = erp.login(nama, SANDI)
pid = ok("mkkl", "peluang_simpan", akun="PT A", judul="J", probabilitas=50)["id"]
cek(ok("mkpg", "peluang_daftar") == [] and ok("mkkl", "peluang_daftar")[0]["cabang"] == "MY-01", "peluang tersaring per cabang")
cek(api("mkpg", "peluang_get", id=pid)[0] == 400, "cabang lain tidak bisa membuka peluang")
cek(api("mkpg", "peluang_simpan", id=pid, judul="curi")[0] == 400, "cabang lain tidak bisa mengubah")
ok("mkkl", "peluang_tambah", id=pid, jenis="barang", produk="Jasa pasang", qty=1, harga=500)
ok("mkkl", "peluang_simpan", id=pid, hasil="MENANG")
no = ok("bos", "peluang_tagih", id=pid, jasa="1", tempo=erp.today())["faktur"]
cek(no in [x["nomor"] for x in ok("uangkl", "piutang_daftar")], "faktur peluang membawa cabang")
print("SEMUA LULUS")

