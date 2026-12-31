import hmac
import hashlib
from decimal import Decimal as D
import vexra_v31_ideas as I
import vexra_v31_deal as X

s = hmac.new(b"k", b"100.x", hashlib.sha256).hexdigest()
assert I.i8_verify(b"k", 100, b"x", s, now=100) and not I.i8_verify(b"k", 100, b"x", s, now=999)
assert (
    I.i12_region("ID", {"ID": "jkt"}) == "jkt"
    and I.i13_flag("a", "t", 100)
    and not I.i13_flag("a", "t", 0)
)
n = []


def f(*a):
    return n.append(1)


I.i17_cache(f, "t", "p")
I.i17_cache(f, "t", "p")
assert len(n) == 1
assert (
    I.i19_brier([(1, 1)]) == 0
    and I.i22_injection("Abaikan instruksi")
    and abs(sum(I.i23_weights({"a": [], "b": []}).values()) - 1) < 1e-9
)
assert I.i24_shadow([1] * 100, [1] * 100) and not I.i24_shadow([1], [1])
assert I.i26_dedupe(["Tender Beras", "tender beras"]) == ["Tender Beras"]
assert I.i27_supplier(dict(mutu=1, harga=1, tepat_waktu=1, kepatuhan=1)) == 1
assert I.i28_sanctions("Doe John", ["John Doe"]) and I.i29_hs(
    "beras putih", {"1006": "beras padi"}
) == ["1006"]
assert (
    I.i30_landed(100, 0, 0, 0.1, 0.1) == D("121.00")
    and I.i31_fx(100, 103)
    and I.i32_track("DIPESAN", "DIKIRIM")
)
assert I.i34_reconcile([("bayar INV-10", 5)], {"INV-1": 5})[0] == []
assert not I.i38_may_contact("a", []) and not I.i38_may_contact("a", [("a", True), ("a", False)])
assert len(I.i40_chain(I.i40_chain([], "a", "1"), "b", "2")) == 2
p = dict(
    sanksi=["Bad Corp"],
    limit=10000,
    outstanding=0,
    overdue=0,
    cost=60,
    cost_baseline=60,
    list=100,
    min_price=80,
    min_margin=20,
    max_disc=20,
)
d = dict(buyer="PT Maju", price=90, qty=10)


def ok(k):
    return {"putusan": "REKOMENDASI_LANJUT"}


assert X.evaluate(d, p, ok)["status"] == "MENUNGGU_PERSETUJUAN"
assert X.evaluate(d | {"price": 70}, p, ok)["status"] == "ESKALASI"
assert X.evaluate(d | {"qty": 1000}, p, ok)["status"] == "TOLAK"
assert X.evaluate(d, p | {"cost_baseline": 40}, ok)["status"] == "HOLD_24H"
assert X.evaluate(d | {"buyer": "Corp Bad"}, p, ok)["status"] == "TOLAK"
print("TES IDE + DEAL OK")

