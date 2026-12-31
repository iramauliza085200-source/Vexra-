"""Varian di bot: wajib dipilih, dicadangkan per SKU, dipotong saat lunas."""

import os

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:", BANK_ACCOUNT_NUMBER="1234567890")
os.environ.pop("NVIDIA_API_KEY", None)
import vexra_v31_base as v
import vexra_v31_varian as varian

v.stock_of("t", "C")
v.sql("UPDATE stock SET qty=10 WHERE tenant_id='t' AND grade='C'")
for sku, n in (("KP-M", 2), ("KP-L", 5)):
    v.sql("INSERT INTO ent_varian VALUES('t',%s,'KP','C',%s,%s)", (sku, "saiz " + sku[-1], n))


def pembeli(uid):
    v.cust("t", uid)
    s = v.Sess(buyer_id=uid, tenant_id="t")
    s.is_new_buyer, s.grade, s.qty, s.stage = False, "C", 2, "QUOTE"
    return s


a = pembeli("1")
assert v.issue_invoice(a) is None, "tanpa varian tidak boleh terbit invois"
v.brain(a, "nak bayar", None, None)
assert not v.get_invoice(a)
v.brain(a, "kp-m", None, None)
v.brain(a, "nak bayar", None, None)
inv = v.get_invoice(a)
assert a.sku == "KP-M" and inv["sku"] == "KP-M", (a.sku, inv)
b = pembeli("2")
b.sku = "KP-M"
assert varian.bebas("t", "KP-M", b.order_id) == 0 and v.issue_invoice(b) is None, "cadangan per SKU"
b.sku = "KP-L"
assert v.issue_invoice(b)["sku"] == "KP-L"
assert not varian.gerak("t", "KP-M", -1), "cadangan invois bot tidak boleh dimakan kanal lain"
assert varian.gerak("t", "KP-M", -2, a.order_id) and not varian.gerak("t", "KP-M", -1)
assert varian.gerak("t", "KP-M", 1) and varian.wajib("t", "C", "kp-l") == "KP-L"
for salah in ("", "KP-X"):
    try:
        varian.wajib("t", "C", salah)
        raise AssertionError("sku salah diterima")
    except varian.erp.Bad:
        pass
print("LULUS varian_bot")

