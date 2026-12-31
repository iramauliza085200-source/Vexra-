import os
import tempfile

os.environ["BELAJAR_FILE"] = tempfile.mktemp()
import vexra_v31_modul as V
import vexra_v31_belajar as B
import vexra_v31_cd as CD

c = V.Konteks(V.Memori(), "OWNER", "t", 1.8e9)
B.simpan("T1", [{"agen": "x", "mentah": 0.6}])
p = {"hasil": [{"id": "T1", "hasil": "LOST_SHIPPING", "untung": False}]}
a = V.jalankan(3, p, c)
b = V.jalankan(3, p, c)
assert b["status"] == "SUDAH_DIHITUNG" and a["bobot_baru"] == b["bobot_baru"]
assert B.muat()["agen"]["x"]["n"] == 1
os.environ["MATA_UANG"] = "JPY"
assert CD.hitung_tagihan({"items": [{"nama": "a", "qty": 3, "harga": "33.5"}]})["total"] == "101"
os.environ["MATA_UANG"] = "KWD"
assert (
    CD.hitung_tagihan({"items": [{"nama": "a", "qty": 1, "harga": "1.2345"}]})["total"] == "1.235"
)
print("TES AUDIT OK")

