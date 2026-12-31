"""Dimensi controlling. Jalankan: python test_dimensi.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp

U = {"name": "ani", "role": "owner"}
B = erp.today()[:7]


def aksi(n, **d):
    return erp.API[n][1](d, U)


def cek(c, m):
    if not c:
        raise AssertionError(m)
    print("PASS", m)


def tolak(n, **d):
    try:
        aksi(n, **d)
    except erp.Bad:
        print("PASS ditolak", n, d)
        return
    raise AssertionError(f"harus ditolak {n} {d}")


def total():
    s = aksi("laba_dimensi", dimensi="profit_center", bulan=B)
    return round(sum(float(x["laba"]) for x in s), 2)


aksi("dimensi_pusat", kode="RITEL", jenis="PC", nama="Ritel", segment="Dagang")
aksi("dimensi_pusat", kode="JASA", jenis="PC", nama="Jasa", segment="Layanan")
aksi("dimensi_pusat", kode="IT", jenis="CC", nama="TI")
aksi("dimensi_pusat", kode="TOKO", jenis="CC", nama="Toko", induk="RITEL")
aksi("dimensi_pusat", kode="LAYAN", jenis="CC", nama="Layanan", induk="JASA")
tolak("dimensi_pusat", kode="IT", jenis="PC", nama="x")
tolak("dimensi_pusat", kode="Z", jenis="CC", nama="x", induk="TIDAKADA")
tolak("journal", amount="1", debit="5200", credit="1000", memo="m", cost_center="RITEL")

#  jurnal manual dengan dimensi; segment diturunkan lewat induk
aksi("journal", amount="100.01", debit="5200", credit="1000", memo="server", cost_center="IT", key="a")
aksi("journal", amount="50", debit="5200", credit="1000", memo="sewa", cost_center="toko", key="b")
r = v.sql("SELECT l.cost_center,l.profit_center,l.segment FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id "
          "WHERE e.src='manual:b' ORDER BY l.account").fetchall()
cek([tuple(x) for x in r] == [("", "", ""), ("TOKO", "RITEL", "Dagang")], "hanya baris laba rugi berdimensi")

#  aturan per produk menang atas aturan umum
aksi("dimensi_aturan", sumber="sale:", profit_center="JASA")
aksi("dimensi_aturan", sumber="produk:A", profit_center="RITEL")
erp.post(erp.today(), "jual", [("1000", 9000, 0), ("4000", 0, 9000)], "sale:D1", tanda="produk:A")
erp.post(erp.today(), "jual", [("1000", 700, 0), ("4000", 0, 700)], "sale:D2", tanda="produk:B")
s = {x["kode"]: x for x in aksi("laba_dimensi", dimensi="profit_center", bulan=B)}
cek(float(s["RITEL"]["pendapatan"]) == 90 and float(s["JASA"]["pendapatan"]) == 7, "aturan paling khusus")
asli = total()
m = erp.balances(B + "-01", B + "-31")
cek(asli == round(-sum(m[a] for a, (_, k) in v.ACCOUNTS.items() if k in "RX") / 100, 2), "cocok dengan buku besar")

#  alokasi
tolak("alokasi_siklus", kode="S1", asal="IT", penerima="TOKO=60,LAYAN=30")
tolak("alokasi_siklus", kode="S1", asal="IT", penerima="IT=100")
aksi("alokasi_siklus", kode="S1", asal="IT", penerima="TOKO=50,LAYAN=50")
pra = aksi("alokasi_jalankan", kode="S1", bulan=B)
cek(len(pra) == 3 and not v.sql("SELECT 1 FROM gl_entries WHERE src LIKE 'alokasi:%%'").fetchone(), "pratinjau tanpa jurnal")
cek(aksi("alokasi_jalankan", kode="S1", bulan=B, jalankan="ya") == "alokasi dibukukan", "dibukukan")
cc = {x["kode"]: float(x["beban"]) for x in aksi("laba_dimensi", dimensi="cost_center", bulan=B)}
cek(cc.get("IT", 0) == 0 and round(cc["TOKO"] - 50 + cc["LAYAN"], 2) == 100.01, "sen tidak hilang")
cek(total() == asli and erp.balances(B + "-01", B + "-31")["5200"] == 15001, "total buku besar tetap")
cek("tidak ada" in aksi("alokasi_jalankan", kode="S1", bulan=B, jalankan="ya"), "ulang aman")
aksi("journal", amount="10", debit="5200", credit="1000", memo="susulan", cost_center="IT", key="c")
aksi("alokasi_jalankan", kode="S1", bulan=B, jalankan="ya")
cek({x["kode"]: float(x["beban"]) for x in aksi("laba_dimensi", dimensi="cost_center", bulan=B)}.get("IT", 0) == 0,
    "hanya susulan yang dialokasikan")

#  jurnal balik mempertahankan dimensi
eid = v.sql("SELECT id FROM gl_entries WHERE src='manual:b'").fetchone()[0]
sebelum = {x["kode"]: float(x["beban"]) for x in aksi("laba_dimensi", dimensi="cost_center", bulan=B)}["TOKO"]
ent.reverse(eid, "ani")
sesudah = {x["kode"]: float(x["beban"]) for x in aksi("laba_dimensi", dimensi="cost_center", bulan=B)}["TOKO"]
cek(round(sebelum - sesudah, 2) == 50, "jurnal balik mengurangi pusat yang sama")

#  yatim lalu isi lama
erp.post(erp.today(), "kirim", [("5100", 500, 0), ("1000", 0, 500)], "po:9")
y = aksi("biaya_yatim", bulan=B)
cek(any(x["akun"] == "5100" and x["sumber"] == "po:" for x in y), "biaya yatim terlihat")
aksi("dimensi_aturan", akun="5100", sumber="po:", cost_center="TOKO")
cek(aksi("dimensi_isi_lama", bulan=B) == "1 baris diisi", "isi dimensi lama")
cek(not any(x["akun"] == "5100" for x in aksi("biaya_yatim", bulan=B)), "tidak yatim lagi")
cek(sum(erp.balances().values()) == 0, "buku seimbang")
print("LULUS dimensi")

