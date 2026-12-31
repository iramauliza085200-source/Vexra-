"""Portal: hak akses, kategori dari web, arahan manusia/AI, neraca."""

import os

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:", VEXRA_V26_DB=":memory:", VEXRA_CABANG="KL,JB")
import vexra_v31_base as v
import vexra_v31_portal as P
import vexra_v31_erp  # noqa: F401
import vexra_v31_cabang  # noqa: F401  (tabel ent_branches)

BOS, KL = ("OWNER", "bos", "*"), ("ADMIN", "ani", "KL")


def tolak(f):
    try:
        f()
    except (PermissionError, ValueError):
        return True
    return False


baju = dict(
    kode="sweater",
    nama="Sweater",
    price=40,
    cogs=20,
    stock=5,
    honesty="bekas, ada noda ringan",
    pitch="laku musim hujan",
)
assert tolak(lambda: P.simpan_kategori(KL, baju)) and tolak(
    lambda: P.simpan_kategori(BOS, baju | {"price": 10})
)
P.simpan_kategori(BOS, baju, v)
assert (
    v.GRADES["SWEATER"]["price"] == 40
    and v.GRADE_RE.findall("nak sweater 3 unit")[0].upper() == "SWEATER"
)
assert "cogs" not in P.daftar_kategori(KL)[0]
P.simpan_kategori(BOS, baju | {"aktif": False}, v)
assert "SWEATER" not in v.GRADES
for kode in ("KL", "JB"):
    v.sql(
        "INSERT INTO ent_branches VALUES(%s,%s,%s,'MYR','Asia/Kuala_Lumpur','','','','','tes','2026-12-25') ON CONFLICT DO NOTHING",
        (v.TENANT, kode, kode),
    )
a = P.buat_arahan(BOS, {"tujuan": "JB", "teks": "cek stok"})
b = P.usul_ai(BOS, {"teks": "apa prioritas?"}, lambda s, u: "Utamakan kategori yang stoknya banyak")
assert (
    P.arahan(KL) == []
    and P.arahan_ai() == ""
    and tolak(lambda: P.baca(KL, {"id": a["id"]}))
    and tolak(lambda: P.putuskan(KL, {"id": b["id"], "status": "AKTIF"}))
)
P.putuskan(BOS, {"id": b["id"], "status": "AKTIF", "untuk_ai": True})
assert [x["id"] for x in P.arahan(KL)] == [b["id"]] and "stoknya banyak" in P.arahan_ai()
assert v.neraca_saldo("t") == {}
v.GRADES.clear()
s = v.Sess(buyer_id="9", tenant_id="t")
v.cust("t", "9")
v.brain(s, "berapa harga", None, None)
assert s.human_takeover
print("LULUS portal")

