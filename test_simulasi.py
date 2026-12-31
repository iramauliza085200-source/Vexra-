"""Simulasi sebelum setuju: dampak sama dengan persetujuan sungguhan dan tidak menyimpan apa pun. Butuh DATABASE_URL."""

import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  ERP_APPROVAL_LIMIT="100", ERP_DAILY_LIMIT="1000000")

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_lokal


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


SANDI = "sandi-uji-panjang-123"
vexra_v31_lokal.pasang()
tok = {}
for nama, peran in (("bos", "owner"), ("bos2", "owner")):
    erp.user_set(nama, SANDI, peran)
    tok[nama] = erp.login(nama, SANDI)


def api(siapa, nama_aksi, **data):
    return erp.dispatch(nama_aksi, data, tok[siapa])


def ok(siapa, nama_aksi, **data):
    s, r = api(siapa, nama_aksi, **data)
    assert s == 200, (siapa, nama_aksi, s, r)
    return r["result"]


def jumlah(tabel):
    return v.sql(f"SELECT COUNT(*) FROM {tabel}").fetchone()[0]


def potret():
    return (jumlah("gl_entries"), jumlah("gl_lines"), jumlah("audit_logs"), erp.balances(), erp._potret())


g = next(iter(v.GRADES))
ok("bos", "alur_aturan", aksi="journal", peran="finance", minimum="1")
r = ok("bos", "journal", amount="50", debit="1000", credit="3000", memo="uji simulasi", date=erp.today())
aid = r["menunggu_persetujuan"]
sebelum = potret()
s = ok("bos2", "alur_simulasi", id=aid)
cek(s["bisa_dijalankan"] and s["jurnal"], f"dampak jurnal terlihat: {s}")
cek(potret() == sebelum, "simulasi tidak menyimpan apa pun")
cek(ok("bos2", "alur_simulasi", id=aid) == s, "simulasi bisa diulang dengan hasil sama")
ok("bos2", "alur_putus", id=aid, keputusan="DISETUJUI")
cek(jumlah("gl_lines") - sebelum[1] == len(s["jurnal"]), "persetujuan sungguhan menghasilkan baris jurnal yang sama banyak")
saldo = erp.balances()
for b in s["jurnal"]:
    cek(b["akun"] in saldo, f"akun {b['akun']} tercatat")
cek(api("bos2", "alur_simulasi", id=aid)[0] == 400, "pengajuan yang sudah diputus tidak disimulasikan")
cek(api("bos2", "approve_simulasi", id=999999)[0] == 400, "permintaan batas nilai yang tidak ada ditolak")

#  antrean batas nilai: terima sekaligus bayar menyentuh stok, HPP, dan jurnal
po = ok("bos", "po_new", grade=g, qty=10, unit_cost="50", supplier="PT Uji")["id"]
antre = ok("bos", "po_receive", id=po, pay_now="ya")
cek("menunggu persetujuan" in str(antre), f"masuk antrean batas nilai: {antre}")
pid = v.sql("SELECT MAX(id) FROM ent_approvals").fetchone()[0]
sebelum = potret()
meja = ok("bos2", "meja_keputusan")
cek(meja[0]["id"] == pid and meja[0]["kas_keluar"] == 500 and potret() == sebelum, f"meja keputusan: {meja}")
s = ok("bos2", "approve_simulasi", id=pid)
cek(s["bisa_dijalankan"] and s["stok"] and s["hpp"] and s["jurnal"], f"stok, HPP, jurnal terlihat: {s}")
cek(potret() == sebelum, "stok, HPP, jurnal, dan audit tidak berubah")
cek(v.sql("SELECT status FROM ent_approvals WHERE id=%s", (pid,)).fetchone()[0] == "PENDING", "tetap menunggu")
ok("bos2", "approve", id=pid)
cek(erp._potret()[0][g] == s["stok"][0]["sesudah"], "stok nyata sama dengan hasil simulasi")
cek(erp.rm(erp._potret()[1][g, s["hpp"][0]["cabang"]]) == s["hpp"][0]["sesudah"], "HPP nyata sama dengan hasil simulasi")
print("LULUS simulasi")

