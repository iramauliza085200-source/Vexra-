"""Poin (IFRS 15), voucher, dan bayar non-tunai lewat kasir; angka dihitung tangan."""

import os
import uuid

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def api(_a, **data):
    return erp.dispatch(_a, data, tok)


def ok(_a, **data):
    s, r = api(_a, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


def akun(a):
    return erp.balances()[a]


def jual(qty, **ekstra):
    return dict(id=str(uuid.uuid4()), hari=erp.today(), baris=[{"kode": "A", "qty": qty, "harga": 10000}], **ekstra)


ok("adjust", kode="A", grade="A", qty=20, reason="awal")
ok("harga_set", grade="A", harga="100")
v.sql("INSERT INTO erp_hpp VALUES('A',1000) ON CONFLICT(grade,cabang) DO UPDATE SET rata=excluded.rata")
ok("pos_atur", pelanggan="TUNAI", batas="100000", ppn="0")
ok("poin_atur", belanja_per_poin="1", nilai_poin="0.10", tebus_persen=80, umur_hari=365, dasar="Data uji rekaan")
cek(api("anggota_daftar", telp="0123456789", nama="Uji")[0] == 400, "tanpa persetujuan ditolak")
ok("anggota_daftar", telp="012-345 6789", nama="Uji", persetujuan="ya")

p0 = akun("4000")
r = ok("pos_jual", **jual(1, telp="0123456789"))
#  100 poin; SSP 100 x 0,10 x 80% = 8; tangguh 100 x 8/108 = 7,41
cek(r["poin_didapat"] == 100 and akun("2420") == -741 and akun("4000") - p0 == -(10000 - 741), "pendapatan poin ditangguhkan")

kas0 = akun("1050")
q = ok("pos_hitung", baris=jual(1)["baris"], telp="0123456789", poin=40)
cek(q["bayar"] == 9600, "kutipan potongan poin")
n = jual(1, telp="0123456789", poin=40, metode="QR")
r = ok("pos_jual", **n)
#  40 dari 80 poin yang diharapkan ditebus: akui 741 x 0,5 = 371; poin baru 96
cek(r["total"] == 9600 and r["poin_didapat"] == 96 and akun("1020") == 9600 and akun("1050") == kas0, "tebus poin, bayar QR ke kliring")
tangguh2 = int(v.sql("SELECT tangguh FROM loy_lot WHERE nota=%s", (n["id"],)).fetchone()[0])
cek(akun("2420") == -(741 - 371 + tangguh2), "pendapatan poin diakui sebanding penebusan")
s = akun("2420")
cek(ok("pos_jual", **n)["ulang"] and akun("2420") == s and ok("poin_cek", telp="0123456789")["poin"] == 156, "kirim ulang tidak dobel")
cek(api("pos_jual", **jual(1, telp="0123456789", poin=999))[0] == 400, "poin kurang ditolak")

vc = ok("voucher_terbit", nilai="150", kedaluwarsa="2099-01-01")
cek(akun("2430") == -15000 and akun("1050") == kas0 + 15000, "voucher jadi liabilitas, bukan pendapatan")
r = ok("pos_jual", **jual(2, voucher=vc["kode"]))
cek(r["voucher"] == 15000 and akun("2430") == 0 and akun("1050") == kas0 + 20000, "voucher plus sisa tunai")
cek(api("pos_jual", **jual(1, voucher=vc["kode"]))[0] == 400, "voucher habis ditolak")

vc2 = ok("voucher_terbit", nilai="50", kedaluwarsa="2099-01-01")
v.sql("UPDATE loy_voucher SET kedaluwarsa='2000-01-01' WHERE sisa>0")
v.sql("UPDATE loy_lot SET kedaluwarsa='2000-01-01'")
h = ok("loyalti_hangus")
cek(akun("2420") == 0 and akun("2430") == 0 and akun("4400") == -5000 and h["voucher"] == 50, "kedaluwarsa diakui")
cek(ok("loyalti_hangus") == {"poin": 0, "voucher": 0}, "hangus aman diulang")
cek(api("pos_setor", jumlah="96", biaya="96", ref="S1")[0] == 400, "biaya tidak boleh menghabiskan setoran")
ok("pos_setor", jumlah="96", biaya="1", ref="S1")
cek(akun("1020") == 0 and akun("5230") == 100 and sum(erp.balances().values()) == 0, "setoran dan buku seimbang")
print("LULUS loyalti")

