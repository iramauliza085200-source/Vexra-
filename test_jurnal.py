"""Jurnal modul di buku besar tunggal. Jalankan: python test_jurnal.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_core as core
import vexra_v31_erp as erp
import vexra_v31_jurnal as J
from vexra_v31_dasar import Konteks, posting, saldo


def cek(c, m):
    if not c:
        raise AssertionError(m)
    print("PASS", m)


S = core.Toko("HQ")
k = Konteks(S)
B = lambda d, c, n: [[d, "D", n], [c, "K", n]]  # noqa: E731
lama = erp.balances()
cek(posting(k, "G1", B("Persediaan", "Utang", "100.50"), "D1") == "DIPOSTING", "modul membukukan")
cek(posting(k, "G1", B("Persediaan", "Utang", "100.50"), "D1") == "DUPLIKAT_DIABAIKAN", "ulangan diabaikan")
cek(posting(k, "G1", B("Persediaan", "Utang", "1"), "D1") == "REF_BENTROK", "ref bentrok")
b = erp.balances()
cek(b["1290"] - lama["1290"] == 10050 and b["2090"] - lama["2090"] == -10050, "masuk akun kontrol modul")
cek(b["2000"] == lama["2000"] and b["1200"] == lama["1200"], "akun kontrol ERP tidak tersentuh")
cek(S.items("jurnal") == [("G1", S.get("jurnal", "G1"))] and S.get("jurnal", "G1")["deal"] == "D1", "baca kembali")
cek(saldo(k) == {"Persediaan": "100.50", "Utang": "-100.50"}, "saldo modul dari buku besar")
cek(not core.DB.execute("SELECT 1 FROM ent WHERE key LIKE %s", ("jurnal\x1f%",)).fetchone(), "tidak ada salinan JSON")
cek(not core.Toko("HQ/KL").items("jurnal"), "cabang terpisah")

try:  # transaksi modul batal => jurnal ikut batal
    with core.DB.tx():
        posting(k, "BATAL", B("Beban", "Bank", "5"))
        raise KeyError
except KeyError:
    pass
cek(S.get("jurnal", "BATAL") is None, "rollback modul membatalkan jurnal")

cek(J.kode_akun("Beban:sewa") == "5200" and J.kode_akun("Entah") == "1990", "peta akun")

#  penjualan: satu catatan, terbaca oleh modul
v.sql("INSERT INTO ledger(period,tenant_id,order_id,buyer_id,grade,track,revenue,cogs,ship_income,ship_cost,expense,"
      "created_at,qty,discount) VALUES('2026-12',%s,'O9','b','A','t',150,90,10,8,0,%s,1,0)", (v.TENANT, v.now()))
erp.sync_sales()
j = S.get("jurnal", f"WA-{v.TENANT}-O9")
cek(j and ["Pendapatan", "K", "150.00"] in j["baris"] and j["deal"] == "O9", "modul melihat penjualan")
cek(v.sql("SELECT COUNT(*) FROM gl_entries WHERE src LIKE %s", ("%O9",)).fetchone()[0] == 1, "penjualan satu kali")

#  radar dobel
erp.post(erp.today(), "PO manual", [("1200", 10050, 0), ("2000", 0, 10050)], "manual:po1")
d = J.dugaan_dobel()
cek(len(d) == 1 and d[0][2] == 10050, "dua pintu terdeteksi")
cek("batal" in J.f_dobel(v.TENANT, ["/dobel"]), "daftar dobel")
cek("dibalik" in J.f_dobel(v.TENANT, ["/dobel", "batal", str(d[0][0])]), "dibatalkan")
cek(not J.dugaan_dobel() and not S.items("jurnal")[0][0] == "G1", "hilang dari saldo modul")
cek(erp.balances()["1290"] == lama["1290"], "jurnal balik menolkan")
cek("Ditolak" in J.f_dobel(v.TENANT, ["/dobel", "batal", str(d[0][0])]), "batal dua kali ditolak")

#  pindahan data lama
core.put("HQ", -1, "jurnal\x1fLAMA", "DATA", {"baris": B("Kas", "Modal", "20.00"), "deal": None, "rute": None, "ts": k.now})
core.put("HQ", -1, f"jurnal\x1fWA-{v.TENANT}-O9", "DATA", {"baris": B("Bank", "Pendapatan", "150")})
cek(core.Toko.buku.pindah_lama() == 1 and core.Toko.buku.pindah_lama() == 0, "pindah sekali, salinan jual dilewati")
cek(erp.balances()["1060"] == 2000 and S.get("jurnal", "LAMA")["baris"][0] == ["Kas", "D", "20.00"], "data lama utuh")
b = erp.balances()
cek(sum(b.values()) == 0, "buku besar seimbang")
r = erp.report(erp.today()[:7])
cek(r["seimbang"], "neraca seimbang")
print("LULUS jurnal tunggal")

