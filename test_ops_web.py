"""Regresi pintu web Klaim/Flash/Cuci lewat jalur yang sama dengan server (growth.dispatch_async): peran, pemisahan tugas,
alur klaim penuh, usulan flash, hasil cuci terstruktur, pendaftaran tidak menimpa. Butuh DATABASE_URL dan VEXRA_DEV=1."""

import asyncio
import time

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_growth as g
import vexra_v31_ops_web as W

W.pasang()
W.pasang()  # idempoten


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


U = str(time.time_ns())[-7:]
PW = "kata-sandi-uji-123"
tok = {}
for peran in ("gudang", "finance", "hr", "marketing", "admin_pusat", "owner"):
    erp.user_set(f"{peran}{U}", PW, peran)
    tok[peran] = erp.dispatch("login", {"name": f"{peran}{U}", "password": PW}, "")[1]["token"]


def c(aksi, data, peran):
    return asyncio.run(g.dispatch_async(aksi, data, tok[peran]))


def saldo(akun):
    return v.sql("SELECT COALESCE(SUM(debit),0)-COALESCE(SUM(credit),0) FROM gl_lines WHERE account=%s", (akun,)).fetchone()[0]


def po(pay_now=False):
    pid = erp.po_create("A", 10, 90, "Ali")
    erp.po_receive(pid, pay_now, "uji")
    return pid


cek(all(n in g.ASYNC_API for n in W.AKSI), "semua aksi web terdaftar lewat titik ekstensi")
W._terpasang.clear()
try:
    W.pasang()
    raise AssertionError("harus menolak menimpa aksi yang sudah ada")
except RuntimeError:
    pass
W._terpasang.add(id(v))
cek(True, "pendaftaran ganda ditolak, tidak menimpa")

#  ---------- peran ----------
p1 = po()
code, r = c("klaim_radar", {}, "gudang")
cek(code == 200 and f"PO#{p1}" in r["result"]["teks"], "gudang melihat radar klaim")
cek(c("klaim_radar", {}, "hr")[0] == 403, "HR ditolak dari radar klaim")
cek(c("klaim_buka", {"po": p1, "jenis": "KURANG", "qty": 3}, "finance")[0] == 403, "keuangan tidak membuka klaim (area gudang)")

#  ---------- alur klaim penuh ----------
code, r = c("klaim_buka", {"po": p1, "jenis": "KURANG", "qty": 3, "ket": "dus basah"}, "gudang")
cek(code == 200 and "dibuka" in r["result"], "gudang membuka klaim")
cid = v.sql("SELECT MAX(id) FROM klaim_pemasok").fetchone()[0]
cek(c("klaim_setuju", {"id": cid}, "gudang")[0] == 403, "gudang tidak boleh menyetujui (uang bergerak di area keuangan)")
code, r = c("klaim_radar", {}, "finance")
cek(code == 403, "keuangan tidak punya area gudang untuk radar")
code, r = c("klaim_radar", {}, "admin_pusat")
cek(code == 200 and r["result"]["terbuka"][0]["id"] == cid and r["result"]["terbuka"][0]["nilai_rm"] == "270.00", "radar web memuat klaim terbuka dengan nilai berformat")
b0, ap0 = saldo("1000"), saldo("2000")
cek(c("klaim_setuju", {"id": cid}, "finance")[0] == 200, "keuangan menyetujui klaim gudang")
cek(saldo("2000") - ap0 == 27000, "jurnal hutang berkurang RM270")
cek(c("klaim_setuju", {"id": cid}, "finance")[0] == 400, "persetujuan ganda ditolak")

#  pemisahan tugas: admin_pusat membuka lalu menyetujui sendiri -> ditolak; owner boleh
p2 = po()
c("klaim_buka", {"po": p2, "jenis": "RUSAK", "qty": 1}, "admin_pusat")
cid2 = v.sql("SELECT MAX(id) FROM klaim_pemasok").fetchone()[0]
code, r = c("klaim_setuju", {"id": cid2}, "admin_pusat")
cek(code == 400 and "klaimnya sendiri" in r["error"], "pembuka klaim tidak boleh menyetujui sendiri")
cek(c("klaim_setuju", {"id": cid2}, "owner")[0] == 200, "owner boleh memutuskan klaim siapa pun")
c("klaim_buka", {"po": p2, "jenis": "MUTU", "qty": 2, "potongan": "30"}, "gudang")
cid3 = v.sql("SELECT MAX(id) FROM klaim_pemasok").fetchone()[0]
cek(c("klaim_tolak", {"id": cid3, "alasan": "tidak sah"}, "finance")[0] == 200, "keuangan menolak klaim")
code, r = c("klaim_buka", {"po": p2, "jenis": "MUTU", "qty": 2, "potongan": "9999"}, "gudang")
cek(code == 400 and "MUTU" in r["error"], "pesan galat modul sampai ke web (bukan 'input tidak sah')")

#  PO sudah dibayar: piutang lalu refund lewat web
p3 = po(pay_now=True)
c("klaim_buka", {"po": p3, "jenis": "RUSAK", "qty": 2}, "gudang")
cid4 = v.sql("SELECT MAX(id) FROM klaim_pemasok").fetchone()[0]
c("klaim_setuju", {"id": cid4}, "finance")
cek(saldo("1400") == 18000, "piutang klaim RM180 setelah disetujui")
cek(c("klaim_refund", {"id": cid4}, "finance")[0] == 200 and saldo("1400") == 0, "refund menutup piutang klaim")
cek(c("klaim_periksa", {"po": po()}, "gudang")[0] == 200, "gudang menandai PO sudah diperiksa")

#  ---------- flash ----------
T, now = erp.TENANT, time.time()
gs = list(v.GRADES)
v.sql("INSERT INTO stock(tenant_id,grade,qty) VALUES(%s,%s,30) ON CONFLICT (tenant_id,grade) DO UPDATE SET qty=30", (T, gs[0]))
v.cust(T, "w1", "w1")
v.sql("UPDATE customers SET optin=1, optout=0 WHERE tenant_id=%s AND buyer_id='w1'", (T,))
v.sql(
    "INSERT INTO invoices(tenant_id,order_id,buyer_id,grade,qty,total,quote,promo,expires,status) VALUES(%s,'ORD-w1','w1',%s,1,10,'{}','',%s,'PAID')",
    (T, gs[0], now - 100 * 86400),
)
code, r = c("flash_daftar", {}, "marketing")
fl = next((k for k in r["result"] if k["grade"] == gs[0]), None)
cek(code == 200 and fl and fl["penerima"] == 1 and "modal_rm" in fl and fl["usulan_pct"] > 0, "pemasaran melihat usulan flash dengan penerima sah")
cek(c("flash_buat", {"grade": gs[0]}, "marketing")[0] == 403, "pemasaran tidak bisa mengaktifkan promo (keputusan pemilik)")
code, r = c("flash_buat", {"grade": gs[0]}, "owner")
cek(code == 200 and "aktif" in r["result"] and v.sql("SELECT 1 FROM promos WHERE tenant_id=%s AND code=%s", (T, "FLASH" + gs[0])).fetchone(), "owner mengaktifkan promo flash")
code, r = c("flash_buat", {"grade": gs[0], "pct": 99}, "owner")
cek(code == 400 and "di luar ruang" in r["error"], "pct di atas lantai margin ditolak dengan alasan")

#  ---------- cuci ----------
code, r = c("cuci", {"teks": "A>B 100; B>C 100; C>A 100"}, "finance")
cek(code == 200 and r["result"]["transfer"] == [] and r["result"]["minimum"], "segitiga menghilang: 0 pembayaran")
code, r = c("cuci", {"teks": "Ali>Budi 50; Budi>Cici 30; Ali>Cici 20"}, "finance")
cek(code == 200 and len(r["result"]["transfer"]) == 2 and sum(float(t["rm"]) for t in r["result"]["transfer"]) == 70.0 and r["result"]["minimum"], "hasil cuci terstruktur: 2 pembayaran, total RM70")
code, r = c("cuci", {"teks": "A>A 5"}, "finance")
cek(code == 400 and "sendiri" in r["error"], "input cuci salah memberi pesan jelas")
cek(c("cuci", {"teks": "A>B 1"}, "gudang")[0] == 403, "cuci hanya untuk area keuangan")

tot = v.sql("SELECT COALESCE(SUM(debit),0), COALESCE(SUM(credit),0) FROM gl_lines").fetchone()
cek(tot[0] == tot[1], "buku besar seimbang")
cek(v.audit_verify(), "rantai audit utuh")
print("\nSEMUA TES PINTU WEB LULUS")

