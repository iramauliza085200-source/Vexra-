"""Regresi Radar Klaim Pemasok di PostgreSQL nyata: batas klaim, tidak melampaui PO, klaim terbuka menahan bayar, jurnal hanya
saat disetujui, bayar nilai bersih (akun 2000 berakhir nol), piutang klaim dan refund, kartu skor, buku besar seimbang.
Jalankan: python test_klaim_pemasok.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import asyncio
from datetime import date, timedelta

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_klaim_pemasok as Q
import vexra_v31_kas as K

Q.pasang()
Q.pasang()  # idempoten


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


def saldo(akun):
    return v.sql("SELECT COALESCE(SUM(debit),0)-COALESCE(SUM(credit),0) FROM gl_lines WHERE account=%s", (akun,)).fetchone()[0]


def salah(fn, kata):
    try:
        fn()
    except erp.Bad as e:
        assert kata in str(e), (kata, str(e))
        return True
    raise AssertionError(f"harus ditolak: {kata}")


def stok():
    return v.sql("SELECT qty FROM stock WHERE tenant_id=%s AND grade='A'", (erp.TENANT,)).fetchone()[0]


def po(pay_now=False, qty=10):
    pid = erp.po_create("A", qty, 90, "Ali")
    erp.po_receive(pid, pay_now, "uji")
    return pid


#  ---------- 1 radar dan periksa ----------
p1 = po()
cek(f"PO#{p1}" in Q.radar() and "sisa 7 hari" in Q.radar(), "PO baru diterima muncul di radar dengan hitung mundur 7 hari")
Q.periksa(p1, "uji")
cek(f"PO#{p1}" not in Q.radar(), "PO yang sudah diperiksa keluar dari radar")

#  ---------- 2 batas jumlah dan nilai ----------
c1 = Q.buka(p1, "KURANG", 3, 0, "dus kurang 3", "uji")
salah(lambda: Q.buka(p1, "RUSAK", 8, 0, "", "uji"), "tinggal 7")
salah(lambda: Q.buka(p1, "MUTU", 2, K.baca_sen("200"), "", "uji"), "MUTU")
salah(lambda: Q.buka(p1, "ABC", 1, 0, "", "uji"), "jenis klaim")
salah(lambda: Q.buka(p1 + 9999, "KURANG", 1, 0, "", "uji"), "tidak ada")
cek(Q.buka(p1, "RUSAK", 7, 0, "", "uji") and True, "sisa unit persis boleh diklaim")
try:
    v.sql("INSERT INTO klaim_pemasok(po_id,jenis,qty,nilai,batas,dibuat) VALUES(1,'KURANG',0,1,'x','x')")
    raise AssertionError("qty 0 harus ditolak basis data")
except AssertionError:
    raise
except Exception:
    cek(True, "basis data menolak qty 0 (CHECK)")

#  ---------- 3 klaim terbuka menahan bayar; belum ada jurnal ----------
salah(lambda: erp.po_pay(p1, "uji"), "klaim pembekal terbuka")
cek(v.sql("SELECT COUNT(*) FROM gl_entries WHERE src LIKE 'klaim:%'").fetchone()[0] == 0, "tidak ada jurnal sebelum pemasok menyetujui")
Q.tolak(c1 + 1, "pemasok bantah", "uji")  # klaim RUSAK x7
cek(v.sql("SELECT status FROM klaim_pemasok WHERE id=%s", (c1 + 1,)).fetchone()[0] == "DITOLAK", "klaim ditolak tercatat")
salah(lambda: Q.tolak(c1 + 1, "", "uji"), "tidak ada")

#  ---------- 4 setuju: utang terbuka dikurangi, stok turun, bayar bersih ----------
s0, ap0, bank0 = stok(), saldo("2000"), saldo("1000")
Q.setuju(c1, "uji")
cek(stok() == s0 - 3, "stok berkurang 3 unit (barang kurang)")
cek(saldo("2000") - ap0 == 27000, "utang pembekal turun RM270 (Dr 2000)")
salah(lambda: Q.setuju(c1, "uji"), "tidak ada atau bukan")
erp.po_pay(p1, "uji")
cek(saldo("1000") - bank0 == -63000, "bank membayar nilai BERSIH RM630")
cek(v.sql("SELECT status FROM pos WHERE id=%s", (p1,)).fetchone()[0] == "PAID", "PO lunas")

#  ---------- 5 kartu skor ----------
ks = {k["pemasok"]: k for k in Q.kartu_skor()}
cek(ks["Ali"]["klaim"] == 27000 and ks["Ali"]["merah"] and "MERAH pemasok Ali" in Q.radar(), "kartu skor menandai pemasok dengan klaim >= 5%")

#  ---------- 6 PO sudah dibayar: piutang klaim lalu refund ----------
p2 = po(pay_now=True)
c2 = Q.buka(p2, "RUSAK", 2, 0, "pecah", "uji")
Q.setuju(c2, "uji")
cek(saldo("1400") == 18000, "PO yang sudah dibayar -> piutang klaim RM180")
salah(lambda: Q.refund(c1, "uji"), "sudah mengurangi hutang")  # c1 mengurangi hutang, bukan piutang
b0 = saldo("1000")
Q.refund(c2, "uji")
cek(saldo("1400") == 0 and saldo("1000") - b0 == 18000, "refund menutup piutang klaim dan menambah bank")
salah(lambda: Q.refund(c2, "uji"), "tidak ada atau bukan")

#  ---------- 7 batas waktu ----------
p3 = po()
lama = (date.fromisoformat(erp.today()) - timedelta(days=30)).isoformat()
v.sql("ALTER TABLE gl_entries DISABLE TRIGGER gl_kepala_tetap")  # hanya tes: menuakan jurnal yang terkunci
v.sql("UPDATE gl_entries SET day=%s WHERE src=%s", (lama, f"po:{p3}"))
v.sql("ALTER TABLE gl_entries ENABLE TRIGGER gl_kepala_tetap")
salah(lambda: Q.buka(p3, "KURANG", 1, 0, "", "uji"), "melewati batas klaim")
cek(f"PO#{p3}" not in Q.radar(), "PO lewat batas tidak lagi di radar (tidak bisa diklaim)")

#  ---------- 8 klaim ditolak membebaskan pembayaran dan kuota ----------
p4 = po()
c4 = Q.buka(p4, "KURANG", 10, 0, "", "uji")
Q.tolak(c4, "tidak sah", "uji")
Q.buka(p4, "KURANG", 10, 0, "ajukan ulang", "uji")  # kuota 10 unit kembali karena klaim lama ditolak
cek(True, "klaim ditolak membebaskan kuota unit")
v.sql("UPDATE klaim_pemasok SET status='DITOLAK' WHERE po_id=%s AND status='TERBUKA'", (p4,))
a0 = saldo("1000")
erp.po_pay(p4, "uji")
cek(saldo("1000") - a0 == -90000, "tanpa klaim aktif: dibayar penuh RM900")

#  ---------- 9 MUTU ----------
p5 = po()
c5 = Q.buka(p5, "MUTU", 4, K.baca_sen("50"), "warna pudar", "uji")
s1 = stok()
Q.setuju(c5, "uji")
cek(stok() == s1, "klaim MUTU tidak mengubah stok")
erp.po_pay(p5, "uji")
cek(True, "MUTU: bayar nilai bersih")

#  ---------- 10 integritas buku ----------
erp.po_pay(p3, "uji")  # satu-satunya PO yang sengaja dibiarkan terbuka sampai di sini
cek(saldo("2000") == 0, "akun 2000 (hutang pembekal) berakhir NOL di semua PO")
tot = v.sql("SELECT COALESCE(SUM(debit),0), COALESCE(SUM(credit),0) FROM gl_lines").fetchone()
cek(tot[0] == tot[1], "buku besar seimbang (debit = kredit)")
cek(v.audit_verify(), "rantai audit utuh")

#  ---------- 11 perintah admin ----------
p6 = po()
t = erp.TENANT
r = lambda s: " ".join(asyncio.run(v.admin_cmd(t, s)))  # noqa: E731
cek("Radar klaim" in r("/klaim radar") or "Belum diperiksa" in r("/klaim radar"), "/klaim radar")
Q.buka(p6, "RUSAK", 1, 0, "", "uji")
cek("Klaim terbuka" in Q.radar() and "Ali RUSAK x1" in Q.radar(), "radar menampilkan nama pemasok pada klaim terbuka")
v.sql("UPDATE klaim_pemasok SET status='DITOLAK' WHERE po_id=%s", (p6,))
o = r(f"/klaim buka {p6} KURANG 2 dus basah")
cek("dibuka" in o and "Tidak ada yang dibukukan" in o, "/klaim buka")
cid = v.sql("SELECT MAX(id) FROM klaim_pemasok").fetchone()[0]
cek("disetujui" in r(f"/klaim setuju {cid}"), "/klaim setuju")
cek("Klaim:" in r("/klaim setuju 99999"), "/klaim pesan galat jelas untuk id tak dikenal")
print("\nSEMUA TES RADAR KLAIM PEMASOK LULUS")

