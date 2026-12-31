"""Retur ke pemasok: pemisahan tugas, stok, jurnal, bayar bersih, PPN, refund, dan batas bersama klaim.
Jalankan: python test_retur_beli.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import vexra_app  # noqa: F401  (merakit semua lapisan)
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_segel as segel
import vexra_v31_tagihan as tagihan

A, B = {"name": "ani", "role": "owner"}, {"name": "budi", "role": "owner"}


def aksi(nama, d, u=A):
    return erp.API[nama][1](d, u)


def cek(c, m):
    if not c:
        raise AssertionError(m)
    print("PASS", m)


def tolak(fn, kata):
    try:
        fn()
    except erp.Bad as e:
        cek(kata in str(e), f"ditolak: {kata}")
        return
    raise AssertionError(f"harus ditolak: {kata}")


def saldo(akun):
    return erp.balances()[akun]


def stok():
    return v.stock_of(erp.TENANT, "A")


def po(bayar=False):
    pid = erp.po_create("A", 10, 90, "Ali")
    erp.po_receive(pid, bayar, "uji")
    return pid


#  belum dibayar: hutang berkurang dan po_pay membayar nilai bersih
p = po()
s0, h0 = stok(), saldo("2000")
r = aksi("retur_beli_ajukan", {"po": p, "qty": 3, "alasan": "salah ukuran"})
cek(stok() == s0 and saldo("2000") == h0, "pengajuan belum mengubah stok dan buku")
tolak(lambda: erp.po_pay(p, "uji"), "retur yang belum diputuskan")
tolak(lambda: aksi("retur_beli_putus", {"id": r["id"], "keputusan": "DISETUJUI"}), "sendiri")
cek(any(x["jenis"] == "Retur ke pemasok" for x in aksi("kotak", {}, B)), "muncul di kotak persetujuan")
nd = aksi("retur_beli_putus", {"id": r["id"], "keputusan": "DISETUJUI"}, B)["nota_debit"]
cek(nd.startswith("ND-") and stok() == s0 - 3 and saldo("2000") - h0 == 27000, "stok keluar 3, hutang turun 270")
tolak(lambda: aksi("retur_beli_putus", {"id": r["id"], "keputusan": "DISETUJUI"}, B), "sudah diputuskan")
tolak(lambda: aksi("retur_beli_ajukan", {"po": p, "qty": 8, "alasan": "x"}), "tinggal 7")
tolak(lambda: aksi("klaim_buka", {"po": p, "jenis": "KURANG", "qty": 8}), "tinggal 7") if "klaim_buka" in erp.API else None
cek("cocok" in segel.audit().split("\n")[1], "audit hutang 2000 tetap cocok")
k0 = saldo("1000")
erp.po_pay(p, "uji")
cek(saldo("1000") - k0 == -63000 and saldo("2000") == 0, "bayar bersih 630, hutang nol")

#  sudah dibayar: piutang lalu refund
p = po(bayar=True)
r = aksi("retur_beli_ajukan", {"po": p, "qty": 2, "alasan": "rusak di rak"})
aksi("retur_beli_putus", {"id": r["id"], "keputusan": "DISETUJUI"}, B)
cek(saldo("1400") == 18000, "piutang pemasok 180")
k0 = saldo("1000")
aksi("retur_beli_dana", {"id": r["id"]})
cek(saldo("1400") == 0 and saldo("1000") - k0 == 18000, "refund diterima")
tolak(lambda: aksi("retur_beli_dana", {"id": r["id"]}), "tidak ada pengembalian")

#  dengan tagihan ber-PPN
p = po()
tagihan.catat(p, "INV-PPN-1", 10, 9000, "uji", ppn="99")
r = aksi("retur_beli_ajukan", {"po": p, "qty": 5, "alasan": "x"})
aksi("retur_beli_putus", {"id": r["id"], "keputusan": "DISETUJUI"}, B)
k0 = saldo("1000")
erp.po_pay(p, "uji")
cek(saldo("2000") == 0, "hutang nol setelah bayar tagihan ber-PPN")
cek(k0 - saldo("1000") == 45000 + saldo("1500"), "PPN masukan sebanding dengan yang dibayar")

#  ditolak: membebaskan kuota
p = po()
r = aksi("retur_beli_ajukan", {"po": p, "qty": 10, "alasan": "x"})
aksi("retur_beli_putus", {"id": r["id"], "keputusan": "DITOLAK"}, B)
cek(aksi("retur_beli_ajukan", {"po": p, "qty": 10, "alasan": "y"})["status"] == "DIAJUKAN", "kuota kembali setelah ditolak")
#  retur dari karantina recall: stok tidak dipotong dua kali, 1210 habis, selisih harga ke 5900
def recall(lot, seri_unit):
    aksi("seri_daftarkan", {"grade": "A", "lot": lot, "serial": seri_unit})
    aksi("seri_tarik", {"grade": "A", "lot": lot, "alasan": "cacat"})
    k = aksi("karantina_daftar", {})[0]
    return dict(k, nilai=round(k["nilai"] * 100))  # sen, sama dengan buku


p = po()  # PO 90 per unit, belum dibayar
k = recall("KR1", "R1,R2,R3")
s0, h0, a0, b0 = stok(), saldo("2000"), saldo("1210"), saldo("5900")
r1 = aksi("retur_beli_ajukan", {"po": p, "qty": 2, "alasan": "recall", "karantina": k["id"], "serial": "R1,R2"})
tolak(lambda: aksi("retur_beli_ajukan", {"po": p, "qty": 2, "alasan": "x", "karantina": k["id"]}), "tinggal 1")
tolak(lambda: aksi("karantina_musnahkan", {"id": k["id"], "bukti": "x"}), "belum diputuskan")
aksi("retur_beli_putus", {"id": r1["id"], "keputusan": "DISETUJUI"}, B)
dua = round(k["nilai"] * 2 / 3)
cek(stok() == s0 and saldo("2000") - h0 == 18000, "stok tidak dipotong lagi, hutang turun 180")
cek(a0 - saldo("1210") == dua and saldo("5900") - b0 == dua - 18000, "1210 keluar pada nilai buku, selisih ke 5900")
cek("cocok" in segel.audit().split("\n")[1], "audit hutang tetap cocok")
r2 = aksi("retur_beli_ajukan", {"po": p, "qty": 1, "alasan": "recall", "karantina": k["id"]})
aksi("retur_beli_putus", {"id": r2["id"], "keputusan": "DISETUJUI"}, B)
x = next(y for y in aksi("karantina_daftar", {}) if y["id"] == k["id"])
cek(x["status"] == "DIRETUR" and x["qty"] == 0 and x["nilai"] == 0 and a0 - saldo("1210") == k["nilai"], "karantina habis tanpa sisa sen")
tolak(lambda: aksi("karantina_musnahkan", {"id": k["id"], "bukti": "x"}), "sudah diputus")

#  retur sebagian lalu sisanya dimusnahkan
p = po(True)
k = recall("KR2", "R4,R5")
a0, h0 = saldo("1210"), saldo("1400")
r = aksi("retur_beli_ajukan", {"po": p, "qty": 1, "alasan": "recall", "karantina": k["id"], "serial": "R4"})
aksi("retur_beli_putus", {"id": r["id"], "keputusan": "DISETUJUI"}, B)
cek(saldo("1400") - h0 == 9000, "PO lunas: menjadi piutang pemasok")
cek(aksi("karantina_musnahkan", {"id": k["id"], "bukti": "ba"})["dimusnahkan"] == 1 and a0 - saldo("1210") == k["nilai"],
    "sisa dimusnahkan")

#  recall lama tanpa jurnal
erp.move("A", -2, "Recall lot LAMA", "uji")
a0, s0 = saldo("1210"), stok()
lihat = aksi("karantina_susulan", {})
cek(lihat["baris"][0]["qty"] == 2 and not lihat["dibukukan"] and saldo("1210") == a0, "pratinjau tidak membukukan")
aksi("karantina_susulan", {"jalankan": "ya", "harga": 90})
cek(saldo("1210") - a0 == 18000 and stok() == s0 and aksi("karantina_susulan", {})["baris"] == [], "koreksi sekali saja")

debit, kredit = v.sql("SELECT SUM(debit),SUM(credit) FROM gl_lines").fetchone()
cek(debit == kredit, "buku besar seimbang")
print("\nSEMUA TES RETUR PEMASOK LULUS")

