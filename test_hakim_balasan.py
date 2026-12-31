import ast
import os
import re
import types
from pathlib import Path

from vexra_v31_hakim import amounts, hakim

pohon = ast.parse(Path(__file__).with_name("vexra_v31_akal.py").read_text(encoding="utf-8"))
fn = [n for n in pohon.body if getattr(n, "name", "") == "periksa_hakim"]
nums = lambda t: {float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)}
ruang = {"v": types.SimpleNamespace(nums=nums), "os": os, "amounts": amounts, "hakim": hakim}
exec(compile(ast.Module(fn, []), "akal", "exec"), ruang)
cek = ruang["periksa_hakim"]
os.environ["BANK_ACCOUNT_NUMBER"] = "111122223333"
assert cek("Total RM1,500.00 ya", '{"total": 1500.0}') == ""
assert cek("Total RM 90 ya", '{"total": 1500.0}')
assert cek("Transfer ke 9999-8888-77", "{}")
print("LULUS test_hakim_balasan")

