"""Akun tanpa bentrok + reklas, camt.053 untuk rekonsiliasi, pendapatan metode biaya, rebate. Butuh DATABASE_URL."""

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
import vexra_v31_rujukan as rj


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
erp.user_set("dua", "sandi-uji-panjang-456", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")
tok2 = erp.login("dua", "sandi-uji-panjang-456")


def api(aksi, t=None, **data):
    return erp.dispatch(aksi, data, t or tok)


def ok(aksi, t=None, **data):
    s, r = api(aksi, t, **data)
    cek(s == 200, f"{aksi} {'' if s == 200 else r}")
    return r["result"]


hari = date.fromisoformat(erp.today())
h = lambda n: (hari - timedelta(days=n)).isoformat()

#  reklas data lama: jurnal aset dulu memakai akun PPN masukan
with v.tx():
    erp.post(h(1), "lama", [("1500", 9000, 0), ("1000", 0, 9000)], "fa:x:1", "uji")
    erp.post(h(1), "ppn", [("1500", 700, 0), ("2000", 0, 700)], "ppnm:1", "uji")
for _ in range(2):
    erp.reklas("1500", "1600", ("fa:", "fadisp:"))
b = erp.balances()
cek(b["1600"] == 9000 and b["1500"] == 700, "reklas memindah aset saja, sekali")

#  camt.053: PDNG tidak dihitung
bal = lambda kode, n, t: f"<Bal><Tp><CdOrPrtry><Cd>{kode}</Cd></CdOrPrtry></Tp><Amt Ccy='{ent.BASE}'>{n}</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>{t}</Dt></Dt></Bal>"
ntry = lambda n, sisi, sts, t: f"<Ntry><Amt Ccy='{ent.BASE}'>{n}</Amt><CdtDbtInd>{sisi}</CdtDbtInd><Sts>{sts}</Sts><BookgDt><Dt>{t}</Dt></BookgDt></Ntry>"
awal = erp.balances(to=h(5))["1000"]
xml = (
    "<Document><BkToCstmrStmt><Stmt><Id>S1</Id><Acct><Id><Othr><Id>123</Id></Othr></Id></Acct>"
    + bal("OPBD", "0.00", h(5)) + bal("CLBD", "40.00", h(1))
    + ntry("50.00", "CRDT", "BOOK", h(2)) + ntry("10.00", "DBIT", "<Cd>BOOK</Cd>", h(2)) + ntry("999.00", "CRDT", "PDNG", h(2))
    + "</Stmt></BkToCstmrStmt></Document>"
)
cek([x["amount"] for x in rj.camt053(xml)] == [rj.Decimal("50.00")], "entri tertunda tidak dianggap uang masuk")
r = ok("rek_impor", isi=xml)
cek(r["mutasi"] == 2, "camt.053 diimpor: 2 entri terbukukan")
cek(api("rek_impor", isi="<rusak")[0] != 200, "XML rusak ditolak")

#  metode biaya
ok("pendapatan_baru", ref="P-1", pelanggan="X", total=1000, kewajiban=[dict(nama="bangun", ssp=1000, mulai=h(3), akhir=erp.today(), metode="BIAYA")])
kid = ok("pendapatan_daftar")[0]["id"]
bulan = erp.today()[:7]
cek(ok("pendapatan_akui", periode=bulan)["diakui"] == 0, "tanpa biaya belum ada pendapatan")
ok("pendapatan_biaya", id=kid, biaya=300, estimasi=600)
cek(ok("pendapatan_akui", periode=bulan)["diakui"] == 500, "50% diakui")
cek(ok("pendapatan_akui", periode=bulan)["diakui"] == 0, "diulang aman")
cek(ok("pendapatan_biaya", id=kid, biaya=300, estimasi=1200)["kontrak_merugi"], "kontrak merugi ditandai")
cek(ok("pendapatan_akui", periode=bulan)["diakui"] == -250, "estimasi naik: catch-up negatif")
ok("pendapatan_biaya", id=kid, biaya=600, estimasi=600)
cek(ok("pendapatan_akui", periode=bulan)["diakui"] == 750, "selesai 100%")

#  rebate hanya dari yang lunas, tanpa PPN dan nota kredit
ok("piutang_plafon", pelanggan="R", batas=100000)
ok("piutang_faktur", nomor="R-1", pelanggan="R", jumlah=1000, mata_uang=ent.BASE, tanggal=erp.today(), tempo=erp.today(), ppn="11")
cek(ok("rebate_akui", pelanggan="R", tarif="2")["rebate"] == 0, "belum lunas tidak dapat rebate")
ok("piutang_nota_kredit", nomor="R-1", ref="NK", jumlah=111, alasan="potong")
ok("piutang_bayar", nomor="R-1", ref="B", jumlah=999)
cek(ok("rebate_akui", pelanggan="R", tarif="2")["rebate"] == 18, "2% x 900")
cek(ok("rebate_akui", pelanggan="R", tarif="2")["rebate"] == 0, "faktur tidak direbate dua kali")
cek(ok("rebate_bayar", pelanggan="R")["dibayar"] == 0, "pembuat tidak membayar sendiri")
cek(ok("rebate_bayar", t=tok2, pelanggan="R")["dibayar"] == 18, "dibayar orang kedua")
cek(A.periksa()["sehat"], "buku sehat")

