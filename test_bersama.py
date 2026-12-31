"""Tes state bersama lintas proses. Perlu Redis: REDIS_URL=redis://localhost:6379/15 python test_bersama.py"""
import os
import subprocess
import sys
import time

if not os.getenv("REDIS_URL"):
    print("DILEWATI: REDIS_URL kosong")
    sys.exit(0)

os.environ.setdefault("VEXRA_DEV", "1")
import vexra_v31_bersama as B
import vexra_v31 as V

B.klien().flushdb()


def anak(kode: str) -> str:
    return subprocess.run([sys.executable, "-c", "import vexra_v31_bersama as B\n" + kode],
                          capture_output=True, text=True, check=True).stdout.strip()


def serentak(kode: str, n: int = 8) -> list:
    p = [subprocess.Popen([sys.executable, "-c", "import vexra_v31_bersama as B\n" + kode],
                          stdout=subprocess.PIPE, text=True) for _ in range(n)]
    return [x.communicate()[0].strip() for x in p]


assert sum(int(x) for x in serentak("print(sum(B.ember('e', 0, 10) for _ in range(5)))")) == 10, "ember bersama"
assert serentak("print(int(B.jatah('j', 5)))").count("1") == 1, "tepat satu dapat jatah"
assert sorted(map(int, serentak("print(B.hitung('h', 60))"))) == list(range(1, 9)), "hitung atomik"
B.tunda("sirkuit:llm", 30)
assert float(anak("print(B.sisa('sirkuit:llm'))")) > 25, "pemutus terlihat di worker lain"
serentak("B.blokir_gagal('9.9.9.9', 4, 60, 30)", 4)
assert V.Perisai().terkunci("9.9.9.9"), "blokir IP gabungan dari 4 proses"
a, b = V.Bucket(0, 3, "x"), V.Bucket(0, 3, "x")
assert [a.allow("ip"), b.allow("ip"), a.allow("ip"), b.allow("ip")] == [True, True, True, False]

#  Redis mati: tetap membatasi di memori, tidak lolos tanpa batas
B._klien.clear()
os.environ["REDIS_URL"] = "redis://127.0.0.1:1/0"
m = V.Bucket(0, 2, "y")
t = time.time()
assert [m.allow("ip") for _ in range(3)] == [True, True, False]
assert B.jatah("k", 5) and not B.jatah("k", 5)
assert time.time() - t < 3, "Redis mati tidak boleh memperlambat tiap permintaan"
print("BERSAMA LULUS")

