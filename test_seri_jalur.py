"""Nomor seri, recall + legal hold, jalur kritis. Butuh DATABASE_URL."""
import base64
import os

os.environ.setdefault("VEXRA_DEV", "1")
os.environ["FIELD_KEY"] = base64.b64encode(os.urandom(32)).decode()

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


tok = {}
for nama in ("bos", "bos2"):
    erp.user_set(nama, "sandi-uji-panjang-123", "owner")
    tok[nama] = erp.login(nama, "sandi-uji-panjang-123")


def api(_a, siapa="bos", **data):
    return erp.dispatch(_a, data, tok[siapa])


def ok(_a, siapa="bos", **data):
    s, r = api(_a, siapa, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


erp.opening_stock()
g = sorted(v.GRADES)[0]
stok = v.stock_of(erp.TENANT, g)
assert stok >= 3, stok
ok("seri_daftarkan", grade=g, lot="L1", serial="A1,A2,A3")
cek(api("seri_daftarkan", grade=g, lot="L1", serial="A1")[0] == 400, "seri ganda ditolak")
ok("piutang_plafon", pelanggan="PT Maju", batas=100000)
ok("harga_set", grade=g, harga=100, min_qty=1)
so = ok("so_buat", pelanggan="PT Maju", barang=f"{g}:2")["nomor"]
ok("so_konfirmasi", nomor=so)
cek(api("seri_kirim", grade=g, nomor=so, serial="A1")[0] == 400, "seri tidak keluar sebelum barang dikirim")
ok("so_kirim", nomor=so, grade=g, qty=2, ref="k1")
ok("seri_kirim", grade=g, nomor=so, serial="A1,A2")
cek(api("seri_kirim", grade=g, nomor=so, serial="A3")[0] == 400, "seri tidak melebihi kiriman")
sebelum = v.stock_of(erp.TENANT, g)
def saldo(akun, cab=None):
    q = "SELECT COALESCE(SUM(l.debit-l.credit),0) FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id WHERE l.account=%s"
    return int(v.sql(q + ("" if cab is None else " AND e.cabang=%s"), (akun,) if cab is None else (akun, cab)).fetchone()[0])


awal = {a: saldo(a) for a in ("1200", "1210", "5900")}
r = ok("seri_tarik", grade=g, lot="L1", alasan="cacat produksi")
cek(r["ditarik"] == 3 and r["dikarantina"] == 1 and "PT Maju" in r["pelanggan"], "recall menemukan pelanggan")
cek(v.stock_of(erp.TENANT, g) == sebelum - 1, "unit di gudang dikarantina")
k = ok("karantina_daftar")[0]
n = round(k["nilai"] * 100)
cek(n > 0 and saldo("1210") - awal["1210"] == n and awal["1200"] - saldo("1200") == n and saldo("5900") == awal["5900"],
    "nilai pindah ke karantina, belum jadi beban")
cek(api("karantina_susulan")[1]["result"]["baris"] == [], "recall berjurnal tidak dikoreksi lagi")
ok("karantina_musnahkan", id=k["id"], bukti="berita acara 1")
cek(saldo("1210") == awal["1210"] and saldo("5900") - awal["5900"] == n, "musnah menjadi beban")
cek(api("karantina_musnahkan", id=k["id"], bukti="ulang")[0] == 400, "tidak bisa dihapus buku dua kali")
cek(len(ok("seri_riwayat", grade=g, serial="A1")) == 3, "riwayat unit lengkap")
try:
    v.sql("DELETE FROM seri_peristiwa")
    cek(False, "riwayat terhapus")
except Exception as e:
    cek("riwayat seri" in str(e), "riwayat seri tidak bisa dihapus")
ok("pii_simpan", subjek="PT Maju", nama="Maju")
cek(api("pii_musnahkan", subjek="PT Maju", konfirmasi="PT Maju")[0] == 400, "legal hold menahan pemusnahan")
hid = v.sql("SELECT id FROM tahan_hukum").fetchone()[0]
cek(api("hukum_lepas", id=hid)[0] == 400, "pemasang tidak bisa melepas sendiri")
ok("hukum_lepas", "bos2", id=hid)
ok("pii_musnahkan", subjek="PT Maju", konfirmasi="PT Maju")

#  keluar dari karantina dicatat per unit: retur ke pemasok lalu musnah
g3 = sorted(v.GRADES)[2]
po = erp.po_create(g3, 4, 90, "Ali")
erp.po_receive(po, False, "uji")
ok("seri_daftarkan", grade=g3, lot="K1", serial="C1,C2,C3,C4")
ok("seri_tarik", grade=g3, lot="K1", alasan="cacat bahan")
baris = [x for x in ok("karantina_daftar") if x["lot"] == "K1"]
kid = baris[0]["id"]
cek(len(baris) == 1 and baris[0]["qty"] == 4, "empat unit di karantina")
cek(api("retur_beli_ajukan", po=po, qty=2, karantina=kid, alasan="x")[0] == 400, "sebagian unit wajib menyebut seri")
cek(api("retur_beli_ajukan", po=po, qty=2, karantina=kid, alasan="x", serial="C1,ZZ")[0] == 400, "seri asing ditolak")
r1 = ok("retur_beli_ajukan", po=po, qty=2, karantina=kid, alasan="cacat", serial="C1,C2")
cek(api("retur_beli_ajukan", po=po, qty=1, karantina=kid, alasan="x", serial="C1")[0] == 400, "seri tidak dipesan dua kali")
ok("retur_beli_putus", "bos2", id=r1["id"], keputusan="DISETUJUI")
h = ok("seri_riwayat", grade=g3, serial="C1")
cek(h[-1]["langkah"] == "shipping" and h[-1]["disposisi"] == "returned" and h[-1]["rujukan"].startswith("ND-"),
    "unit yang diretur tercatat dengan nomor nota debit")
ok("karantina_musnahkan", id=kid, bukti="berita acara 2")
h = [ok("seri_riwayat", grade=g3, serial=s)[-1]["langkah"] for s in ("C1", "C2", "C3", "C4")]
cek(h == ["shipping", "shipping", "destroying", "destroying"], "sisa unit dimusnahkan, yang diretur tidak ikut")

p = ok("proyek_buat", nama="Gudang baru", pelanggan="PT Maju", akun="PT Maju")
pid = p["id"] if isinstance(p, dict) else p
for k, d, pra in (("A", 3, ""), ("B", 5, "A"), ("C", 2, "A"), ("D", 1, "B,C")):
    ok("tugas_simpan", proyek=pid, kode=k, nama=k, durasi=d, pendahulu=pra)
j = ok("jalur_kritis", proyek=pid)
cek(j["durasi_proyek"] == 9 and j["kritis"] == ["A", "B", "D"], "jalur kritis benar")
cek([t for t in j["tugas"] if t["kode"] == "C"][0]["longgar"] == 3, "kelonggaran benar")
cek(api("tugas_simpan", proyek=pid, kode="A", nama="A", durasi=3, pendahulu="D")[0] == 400, "siklus ditolak")
#  retur berseri: ajukan -> terima (karantina) -> QC
g2 = sorted(v.GRADES)[1]
ok("seri_daftarkan", grade=g2, lot="R1", serial="B1,B2,B3")
ok("harga_set", grade=g2, harga=100, min_qty=1)
so2 = ok("so_buat", pelanggan="PT Maju", barang=f"{g2}:2")["nomor"]
ok("so_konfirmasi", nomor=so2)
ok("so_kirim", nomor=so2, grade=g2, qty=2, ref="k2")
ok("seri_kirim", grade=g2, nomor=so2, serial="B1,B2")
tk = ok("tiket_buat", judul="rusak", prioritas="TINGGI")["id"]
for salah, m in ((None, "seri wajib"), ("B3", "seri yang belum keluar ditolak"), ("B1,B2", "jumlah seri harus sama")):
    cek(api("rma_ajukan", tiket=tk, kode=g2, qty=1, serial=salah)[0] == 400, m)
rm = ok("rma_ajukan", tiket=tk, kode=g2, qty=1, serial="b1")["id"]
cek(api("rma_ajukan", tiket=tk, kode=g2, qty=1, serial="B1")[0] == 400, "klaim ganda ditolak")
awal = v.stock_of(erp.TENANT, g2)
ok("rma_putus", "bos2", id=rm, keputusan="DITERIMA")


def status(s):
    return v.sql("SELECT status FROM seri_unit WHERE grade=%s AND serial=%s", (g2, s)).fetchone()[0]


cek(status("B1") == "KARANTINA" and v.stock_of(erp.TENANT, g2) == awal, "retur masuk karantina, belum bisa dijual")
cek(api("seri_kirim", grade=g2, nomor=so2, serial="B3")[0] == 400, "retur tidak membuka jatah seri SO lama")
iid = v.sql("SELECT MAX(id) FROM qm_inspections").fetchone()[0]
ok("mutu_putus", id=iid, keputusan="LULUS")
cek(status("B1") == "DI_GUDANG" and v.stock_of(erp.TENANT, g2) == awal + 1, "lulus QC kembali ke stok")
cek(len(ok("seri_riwayat", grade=g2, serial="B1")) == 4, "riwayat: daftar, kirim, terima, inspeksi")
#  unit recall yang dikembalikan tidak boleh diluluskan
ok("seri_tarik", grade=g2, lot="R1", alasan="cacat")
rm = ok("rma_ajukan", tiket=tk, kode=g2, qty=1, serial="B2")["id"]
ok("rma_putus", "bos2", id=rm, keputusan="DITERIMA")
iid = v.sql("SELECT MAX(id) FROM qm_inspections").fetchone()[0]
awal = v.stock_of(erp.TENANT, g2)
cek(api("mutu_putus", id=iid, keputusan="LULUS")[0] == 400 and v.stock_of(erp.TENANT, g2) == awal, "unit recall tidak bisa lulus")
ok("mutu_putus", id=iid, keputusan="DITOLAK")
cek(status("B2") == "DITARIK", "unit recall tetap ditarik")
print("TES OK")

