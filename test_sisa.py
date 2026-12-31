"""Statutori Malaysia, valas moneter, multi-GAAP, netting, SoD, satuan BOM, Peppol, Object Lock. Butuh DATABASE_URL."""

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
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_simpan as simpan
import vexra_v31_statutori as st


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


for n, r in (("bos", "owner"), ("uang", "finance"), ("hr", "hr"), ("pusat", "admin_pusat"), ("pusat2", "admin_pusat")):
    erp.user_set(n, "sandi-uji-panjang-123", r)
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang", "hr", "pusat", "pusat2")}


def api(siapa, _a, **data):
    return erp.dispatch(_a, data, tok[siapa])


def ok(_a, siapa="bos", **data):
    s, r = api(siapa, _a, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


def tolak(_a, siapa="bos", **data):
    return api(siapa, _a, **data)[0] in (400, 403)


hari = date.fromisoformat(erp.today())
grade = sorted(v.GRADES)[0]

#  contoh resmi LHDN (spesifikasi PCB): kawin, istri bekerja, 3 anak, RM5,500, KWSP RM605, Januari -> RM110.00
p3 = {"residen": 1, "kategori": 3, "anak": 3, "difabel": 0, "pasangan_difabel": 0}
cek(st.pcb(1, 550000, 0, 60500, 0, 0, 0, 0, 0, 0, p3, 2026) == 11000, "PCB sama dengan contoh LHDN")
cek(st.pcb(1, 250000, 0, 27500, 0, 0, 0, 0, 0, 0, p3, 2026) == 0, "di bawah RM10 tidak dipotong")
cek(st.pcb(1, 550000, 1000000, 60500, 110000, 0, 0, 0, 0, 0, p3, 2026) > 11000, "bonus menambah PCB")
cek(st.epf(300000, 30, "WARGA") == (33000, 39000), "KWSP RM3,000")
cek(st.epf(600000, 30, "WARGA") == (66000, 72000), "KWSP di atas RM5,000: majikan 12%")
cek(st.epf(300100, 30, "WARGA") == (33300, 39300), "KWSP memakai batas atas band")
cek(st.epf(300000, 61, "WARGA") == (0, 12000), "KWSP warga 60+")
s = st.perkeso(300000, 30, "WARGA", True, "2026-07")
cek((s["socso_majikan"], s["socso_pekerja"], s["eis_pekerja"]) == (5165, 1475, 590), "PERKESO band RM2,900-3,000")
s = st.perkeso(900000, 30, "WARGA", True, "2026-07")
cek((s["socso_majikan"], s["socso_pekerja"], s["eis_pekerja"], s["skbbk"]) == (10415, 2975, 1190, 4465), "plafon RM6,000")
cek(st.perkeso(300000, 30, "WARGA", True, "2026-05")["skbbk"] == 0, "SKBBK mulai Juni 2026")

#  payroll satu jalur dengan statutori
e = v.sql("INSERT INTO employees(name,role,country,salary,ded_employee,cost_employer) VALUES('Siti','staf','MY',550000,0,0) RETURNING id").fetchone()[0]
ok("gaji_profil", "hr", emp=e, lahir="1990-05-01", kategori=3, anak=3, residen="", skbbk="", zakat="")
import vexra_v31_gaji_sandi as G

cek(G.baca("hr_profil_pajak", "WHERE emp=%s", (e,))[0]["residen"] == 1, "isian kosong = residen")
lalu = hari.replace(day=1) - timedelta(days=1)
periode = lalu.isoformat()[:7]
if lalu.year == 2026:
    erp.payroll(periode, "bos")
    r = ok("statutori_rincian", "hr", periode=periode)[0]
    baris = G.baca("payslips", "WHERE emp=%s", (e,))[0]
    slip = (baris["gross"], baris["ded"], baris["net"])
    wajib = sum(r[k] for k in ("epf_pekerja", "socso_pekerja", "eis_pekerja", "skbbk", "pcb"))
    cek(round(wajib * 100) == slip[1] and slip[0] - slip[1] == slip[2], "slip = rincian statutori")

#  valas: kurs dikendalikan
awal, t1 = (hari - timedelta(days=10)).isoformat(), (hari - timedelta(days=2)).isoformat()
ent.rate_set(awal, "USD", "4", "uji")
ent.rate_set(t1, "USD", "4.5", "uji")
ent.rate_set(hari.isoformat(), "USD", "4.2", "uji")
ok("valas_buka", "uang", jenis="HUTANG", ref="H1", mata_uang="USD", jumlah=100, tanggal=awal)
ok("valas_buka", "uang", jenis="KAS", ref="K1", mata_uang="USD", jumlah=100, tanggal=awal)
cek(ok("valas_reval", "uang", tanggal=t1)["selisih_belum_terealisasi"] == 0.0, "hutang rugi 50, kas laba 50")
cek(erp.balances(to=t1)["1010"] == 45000 and erp.balances(to=t1)["2050"] == -45000, "saldo pada tanggal revaluasi")
cek(erp.balances()["1010"] == 40000, "revaluasi dibalik besoknya")
cek(ok("valas_lunas", "uang", ref="H1", bukti="B1", jumlah=100)["selisih_kurs"] == 20.0, "selisih terealisasi")
cek(erp.balances()["2050"] == 0, "hutang valas lunas")

#  multi-GAAP dan soft close
ok("buku_adj", "uang", buku="TAX", debit="5200", credit="2000", amount=10, memo="uji")
cek(erp.balances()["2000"] == 0, "buku utama tidak berubah")
cek(any(x["akun"] == "2000" and x["saldo"] == -10.0 for x in ok("buku_neraca", buku="TAX")), "buku pajak memuat penyesuaian")
ok("soft_tutup", periode=erp.today()[:7])
cek(tolak("journal", "uang", debit="5200", credit="1000", amount=1, memo="x"), "soft close menahan finance")
ok("journal", debit="5200", credit="1000", amount=1, memo="owner")
ok("soft_tutup", periode=erp.today()[:7], buka="ya")

#  pajak tangguhan
aid = ok("aset_tambah", "uang", nama="Mesin", biaya=1000, umur_bulan=10, tanggal=erp.today())["id"]
ok("aset_pajak", "uang", id=aid, awal=20, tahunan=14)
x = ok("pajak_tangguhan", tarif=24)
cek((x["baris"][0]["nilai_pajak"], x["liabilitas_bersih"]) == (660.0, 81.6), "liabilitas pajak tangguhan")

#  netting antar-entitas
for kode in ("AAA", "BBB"):
    ok("entity_add", code=kode, name=kode, currency=ent.BASE, country="MY")
ok("intercompany", lender="AAA", borrower="BBB", amount=100, key="i1")
ok("intercompany", lender="BBB", borrower="AAA", amount=30, key="i2")
cek(sorted(b["kas"] for b in ok("netting_antar_entitas", "uang")["baris"]) == [-70.0, 70.0], "posisi bersih")
ok("netting_antar_entitas", "uang", jalankan="ya", kunci="N1")
cek(all(erp.balances(entity=k)[a] == 0 for k in ("AAA", "BBB") for a in ("1300", "2300")), "saldo antar-entitas nol")

#  SoD
ok("sod_aturan", aksi_a="po_new", aksi_b="po_pay")
po = ok("po_new", "pusat", grade=grade, qty=1, unit_cost=10, supplier="Ali")["id"]
ok("po_receive", "pusat", id=po)
cek(tolak("po_pay", "pusat", id=po), "pembuat PO tidak boleh membayar")
ok("po_pay", "pusat2", id=po)

#  BOM bersatuan
g2 = sorted(v.GRADES)[1]
ok("uom_set", grade=g2, satuan="lusin", faktor="12")
bom = ok("bom_buat", hasil=grade, komponen=f"{g2}:2:lusin")["id"]
cek(v.sql("SELECT qty FROM mfg_bom_lines WHERE bom=%s", (bom,)).fetchone()[0] == 24, "BOM dalam satuan dasar")

#  approval atas usulan otomatis
ok("alur_aturan", aksi="decide", minimum=1, peran="owner")
pid = v.sql("INSERT INTO proposals(kind,title,payload,status) VALUES('po','uji',%s,'OPEN') RETURNING id",
            (f'{{"grade":"{grade}","qty":1,"unit_cost":50,"supplier":"Ali"}}',)).fetchone()[0]
n = v.sql("SELECT COUNT(*) FROM pos").fetchone()[0]
a = ok("decide", "pusat", id=pid, approve="ya")
cek("menunggu_persetujuan" in a and v.sql("SELECT COUNT(*) FROM pos").fetchone()[0] == n, "usulan PO ditahan")
ok("alur_putus", id=a["menunggu_persetujuan"], keputusan="DISETUJUI")
cek(v.sql("SELECT COUNT(*) FROM pos").fetchone()[0] == n + 1, "PO dibuat setelah disetujui")

#  analitik, Peppol tanpa konfigurasi, Object Lock
cek(ok("analitik_kubus", jenis="buku"), "kubus buku")
os.environ["ANALYTICS_DATABASE_URL"] = os.environ["DATABASE_URL"]
cek(ok("analitik_kubus", jenis="buku"), "kubus lewat koneksi baca terpisah")
import httpx

lihat = []
klien = httpx.Client(transport=httpx.MockTransport(lambda r: lihat.append(r) or httpx.Response(200)))
os.environ.update(S3_ENDPOINT="https://s3.uji", S3_BUCKET="b", S3_KEY="k", S3_SECRET="s")
simpan.taruh("a", b"isi", "text/plain", klien, kunci_sampai="2033-01-01")
h = lihat[0].headers
cek(h["x-amz-object-lock-mode"] == "GOVERNANCE" and h["content-md5"] and "x-amz-object-lock-mode" in h["authorization"], "header Object Lock ditandatangani")

import vexra_v31_luar as luar
import vexra_v31_url as U

os.environ.update(PEPPOL_AP_URL="https://ap.uji/send", PEPPOL_AP_TOKEN="t")


class Jawab:
    status = 202

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


U.buka = lambda req, **kw: (lihat.append(req), Jawab())[1]
cek(luar.kirim_peppol("<Invoice/>") == 202 and lihat[-1].get_header("Authorization") == "Bearer t", "kirim ke access point tiruan")

cek(sum(erp.balances().values()) == 0, "buku seimbang")
print("TES OK")

