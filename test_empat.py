"""Bayar massal, paraf, basis pengetahuan, pembagian lead. Butuh DATABASE_URL."""
import base64
import os

os.environ.setdefault("VEXRA_DEV", "1")
os.environ["FIELD_KEY"] = base64.b64encode(os.urandom(32)).decode()

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


tok = {}
for nama in ("bos", "bos2"):
    erp.user_set(nama, "sandi-uji-panjang-123", "owner")
    tok[nama] = erp.login(nama, "sandi-uji-panjang-123")


def api(_a, siapa="bos", **data):
    return erp.dispatch(_a, data, tok[siapa])


def ok(_a, siapa="bos", **data):
    s, r = api(_a, siapa, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


erp.opening_stock()
g = sorted(v.GRADES)[0]
ids = []
for nama in ("=Ali", "Budi"):
    r = ok("po_new", grade=g, qty=1, unit_cost=10, supplier=nama)
    ids.append(erp.all_("SELECT MAX(id) AS i FROM pos")[0]["i"])
    ok("po_receive", id=ids[-1])
daftar = ",".join(map(str, ids))
rid = ok("massal_buat", po=daftar)["id"]
cek(api("massal_buat", po=daftar)[0] == 400, "PO tidak masuk dua run")
cek(api("massal_setuju", id=rid)[0] == 400, "pembuat tidak menyetujui sendiri")
ok("massal_setuju", "bos2", id=rid)
cek({r["status"] for r in erp.all_("SELECT status FROM pos")} == {"PAID"}, "semua PO lunas")
csv = ok("massal_csv", id=rid)
cek("'=Ali" in csv and "10.00" in csv, "CSV aman dari rumus")
cek(sum(erp.balances().values()) == 0, "buku seimbang")

sidik = ok("paraf_tanda", jenis="po", dokumen=str(ids[0]))["sidik"]
cek(len(sidik) == 64 and ok("paraf_periksa", jenis="po", dokumen=str(ids[0]))[0]["masih_sama"], "paraf cocok")
v.sql("UPDATE pos SET qty=2 WHERE id=%s", (ids[0],))
cek(not ok("paraf_periksa", jenis="po", dokumen=str(ids[0]))[0]["masih_sama"], "perubahan isi terdeteksi")

ok("kb_simpan", judul="Retur", isi="Barang bisa diretur 7 hari")
cek(ok("kb_cari", q="7 hari")[0]["judul"] == "Retur" and not ok("kb_cari", q="%"), "cari artikel")
erp.user_set("sales1", "sandi-uji-panjang-123", "marketing")
erp.user_set("sales2", "sandi-uji-panjang-123", "marketing")
for i in range(3):
    v.sql("INSERT INTO leads VALUES(%s,%s,%s,%s,%s,%s,%s)", (erp.TENANT, f"b{i}", 50 + i, "QUOTE", "", "", str(v.now())))
cek(ok("lead_bagi")["dibagi"] == 3 and ok("lead_bagi")["dibagi"] == 0, "lead dibagi sekali")
cek(sorted(sum(r["petugas"] == n for r in ok("lead_daftar")) for n in ("sales1", "sales2")) == [1, 2], "beban seimbang")
ok("paraf_daftar")
ok("massal_daftar")
print("TES OK")

