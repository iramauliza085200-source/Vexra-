#  test_hakim.py - Hakim Margin dan pembaca nominal. Jalan tanpa PostgreSQL.
from vexra_v31_hakim import hakim, num, amounts

assert num("1,200.50") == num("1.200,50") == 1200.5 and num("1.200") == 1200 and num("x") is None
assert amounts("form 12, harga RM85 dan Rp 1.500.000") == [85, 1500000]
ok = lambda **k: hakim(
    **dict(dict(balasan=["Total RM170.00"], sah=[170], floor=150, ditawarkan=170), **k)
)
assert ok() == []
assert ok(ditawarkan=150) == [] and "floor" in ok(ditawarkan=149.99)[0]
assert "tidak dihitung" in ok(balasan=["Boleh RM120 saja"])[0]
assert "rekening" in ok(balasan=["Transfer ke 5555 6666 7777"])[0]
assert ok(balasan=["Transfer ke 5555 6666 7777"], rekening_resmi=["5555-6666-7777"]) == []
for rusak in (float("nan"), "abc", None):
    assert ok(floor=rusak) == ["data harga rusak"]
print("LULUS hakim")

