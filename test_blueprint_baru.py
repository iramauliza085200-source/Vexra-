"""Modul blueprint baru, dari aksi web sampai jurnal. Butuh DATABASE_URL."""

import base64
import os
import tempfile
from datetime import date, timedelta
from decimal import Decimal

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  FIELD_KEY=base64.b64encode(os.urandom(32)).decode())

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_berlangganan as sub
import vexra_v31_erp as erp
import vexra_v31_pabean as pabean
import vexra_v31_sdm as sdm
import vexra_v31_gaji_sandi as G


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


for n, r in (("bos", "owner"), ("uang", "finance"), ("uang2", "finance"), ("hr", "hr"), ("gudang", "gudang"), ("pusat", "admin_pusat")):
    erp.user_set(n, "sandi-uji-panjang-123", r)
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang", "uang2", "hr", "gudang", "pusat")}


def api(siapa, _a, **data):
    return erp.dispatch(_a, data, tok[siapa])


def ok(_a, siapa="bos", **data):
    s, r = api(siapa, _a, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


def tolak(_a, siapa="bos", **data):
    s, r = api(siapa, _a, **data)
    return s in (400, 403)


hari = date.fromisoformat(erp.today())
lalu = (hari.replace(day=1) - timedelta(days=1))
periode = lalu.isoformat()[:7]
grade = sorted(v.GRADES)[0]

#  rumus murni
cek(pabean.berat_tagih(100, 50, 60, 20)[1] == Decimal("50.000"), "berat volumetrik 6000")
cek(pabean.berat_tagih(100, 50, 60, 20, 5000)[1] == Decimal("60.000"), "berat volumetrik kurir 5000")
cek(pabean.hitung(10600, Decimal(6), True) == (10000, 600, 10600), "pajak inklusif")
cek(all(sum(pabean.hitung(n, Decimal(8), True)[:2]) == n for n in range(1, 500)), "inklusif tidak pernah selisih sen")
cek(sub.prorata(3100, date(2026, 1, 17), None, date(2026, 1, 1), date(2026, 1, 31)) == 1500, "prorata 15/31 hari")
cek(sub.komisi_bertingkat(1_500_000, [(0, 1), (1_000_000, 2)]) == 20000, "komisi progresif")
cek(sdm.lembur_sen(260000, Decimal(8), Decimal("1.5"), Decimal(8)) == 15000, "lembur gaji/26/8 x 1.5")

#  aturan pajak
ok("pajak_aturan", "uang", jenis="BEA", asal="CN", tujuan="MY", kategori="87112093", tarif="30", dari="2020-01-01", sumber="uji")
ok("pajak_aturan", "uang", jenis="PPN", tujuan="MY", tarif="10", dari="2020-01-01", sumber="uji")
cek(tolak("pajak_aturan", "uang", jenis="PPN", tujuan="MY", tarif="8", dari="2024-01-01", sumber="uji"), "periode tumpang tindih ditolak")
cek(ok("pajak_hitung", jenis="PPN", asal="MY", tujuan="MY", nilai=100)["pajak"] == 10.0, "determinasi pajak")

#  satuan ukur + PO
ok("uom_set", "gudang", grade=grade, satuan="karton", faktor="12")
po = ok("po_new", grade=grade, qty="2.5", unit_cost="120", supplier="Ali", satuan="karton")["id"]
r = v.sql("SELECT qty,unit_cost FROM pos WHERE id=%s", (po,)).fetchone()
cek((r[0], r[1]) == (30, 1000), "PO karton tersimpan dalam satuan dasar, nilai sama")
cek(tolak("po_new", grade=grade, qty="1", unit_cost="100", supplier="Ali", satuan="karton"), "konversi tak bulat ditolak")
ok("po_receive", id=po)

#  impor: bea masuk nilai persediaan
x = ok("impor_catat", "uang", po_id=po, nomor="K1-1", hs="8711.20.93", asal="CN", tujuan="MY", incoterm="cif", barang=300)
cek((x["bea"], x["pajak_impor"], x["masuk_biaya_persediaan"]) == (90.0, 39.0, 129.0), "bea 30% lalu pajak 10% atas CIF+bea")
cek(tolak("impor_catat", "uang", po_id=po, nomor="K1-1", hs="871120", asal="CN", tujuan="MY", incoterm="CIF", barang=300), "deklarasi ganda ditolak")

#  approval bertingkat
ok("alur_aturan", aksi="piutang_plafon", minimum=1000, peran="finance", langkah=1)
ok("alur_aturan", aksi="piutang_plafon", minimum=1000, peran="owner", langkah=2)
cek(isinstance(ok("piutang_plafon", "pusat", pelanggan="Kecil", batas=500), str), "di bawah ambang langsung jalan")
a = ok("piutang_plafon", "pusat", pelanggan="PT Besar", batas=100000)["menunggu_persetujuan"]
cek(not v.sql("SELECT 1 FROM ar_plafon WHERE pelanggan='PT Besar'").fetchone(), "plafon belum berubah")
cek(tolak("alur_putus", "pusat", id=a, keputusan="DISETUJUI"), "pengaju tidak bisa menyetujui")
cek(tolak("alur_putus", "gudang", id=a, keputusan="DISETUJUI"), "peran salah ditolak")
ok("alur_putus", "uang2", id=a, keputusan="DISETUJUI")
cek(ok("alur_putus", "bos", id=a, keputusan="DISETUJUI")["status"] == "DIJALANKAN", "langkah terakhir menjalankan")
cek(v.sql("SELECT batas FROM ar_plafon WHERE pelanggan='PT Besar'").fetchone()[0] == 10_000_000, "plafon berubah setelah disetujui")

#  langganan -> faktur -> MRR, LTV, komisi
awal = lalu.replace(day=1).isoformat()
sid = ok("sub_tambah", "uang", pelanggan="PT Besar", paket="Pro", harga=1000, mulai=awal)["id"]
cek(ok("sub_mrr")["arr"] == 12000.0, "MRR/ARR")
t = ok("sub_tagih", "uang", periode=periode)
cek(t["dibuat"] == [f"SUB-{sid}-{periode}"] and not t["gagal"], "tagihan bulanan dibuat")
cek(ok("sub_tagih", "uang", periode=periode)["dibuat"] == [], "penagihan ulang tidak menggandakan")
cek(ok("ltv", pelanggan="PT Besar", umur_tahun=3, margin_persen=50)["ltv"] > 0, "LTV dari faktur nyata")
cek(any(b["masuk"] >= 1000 for b in ok("kas13")["baris"]), "kas 13 minggu memuat piutang")
s = ok("kas_badai", telat_hari=60, churn_persen=50)
cek(s["kas_terendah_badai"] <= s["kas_terendah_normal"], "skenario badai tidak lebih baik dari normal")
#  komisi: faktur harus lunas dan berada di periode; tanggal faktur = hari ini, jadi periode lalu ditolak
ok("komisi_tingkat", "uang", batas=0, tarif=2)
cek(tolak("komisi_hitung", "uang", sales="andi", periode=periode, faktur=f"SUB-{sid}-{periode}"), "komisi atas faktur belum lunas ditolak")

#  payroll + lembur (satu jalur)
e = v.sql("INSERT INTO employees(name,role,country,salary,ded_employee,cost_employer) VALUES('Siti','staf','MY',260000,0,0) RETURNING id").fetchone()[0]
ok("gaji_tambah", "hr", emp=e, periode=periode, jenis="LEMBUR", jam=8)
erp.payroll(periode, "bos")
cek(G.baca("payslips", "WHERE emp=%s", (e,))[0]["gross"] == 275000, "slip gaji memuat lembur")

#  penurunan nilai
aid = ok("aset_tambah", "uang", nama="Mesin", biaya=1200, umur_bulan=12, tanggal=f"{hari.year - 2}-01-01")["id"]
cek(ok("aset_turun", "uang", id=aid, nilai_terpulihkan=200, alasan="rusak")["rugi"] == 1000.0, "rugi penurunan nilai")
cek(ok("aset_susut")["dibukukan"] == 200.0, "penyusutan berhenti di residu")

#  crypto-shredding dan WORM
ok("pii_simpan", "hr", subjek="emp-1", nama="Siti", identitas="900101-01-1234")
cek(ok("pii_baca", "hr", subjek="emp-1")["identitas"].startswith("900101"), "PII terbaca")
cek("900101" not in v.sql("SELECT isi FROM pii_data").fetchone()[0], "tersimpan terenkripsi")
ok("pii_musnahkan", subjek="emp-1", konfirmasi="emp-1")
cek(tolak("pii_baca", "hr", subjek="emp-1"), "setelah kunci dimusnahkan tidak terbaca")
ok("arsip_catat", "uang", kunci_objek="inv/1.pdf", isi="abc")
for q in ("UPDATE arsip_dokumen SET sha256='x'", "DELETE FROM arsip_dokumen"):
    try:
        v.sql(q)
        cek(False, "WORM bocor")
    except Exception as err:
        cek("arsip" in str(err), "WORM menolak " + q.split()[0])

cek(sum(erp.balances().values()) == 0, "buku seimbang")
html = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "vexra_v31_baru.html"), encoding="utf-8").read()
cek(all(a in html for a in ("sub_tambah", "pajak_aturan", "alur_aturan", "gaji_tambah", "impor_catat")), "formulir web ada")
print("TES OK")

