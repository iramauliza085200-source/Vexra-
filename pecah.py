#  Simpan hasil SALIN SEMUA sebagai bundle.txt, lalu: python pecah.py
#  Spasi tambahan di akhir baris (sering muncul setelah salin-tempel di iPhone) dibuang otomatis.
import re
import pathlib

teks = pathlib.Path("bundle.txt").read_text(encoding="utf-8-sig")
teks = "\n".join(baris.rstrip() for baris in teks.splitlines()) + "\n"
p = re.split(r"^===== FILE: (.+?) =====\n", teks, flags=re.M)
for n, b in zip(p[1::2], p[2::2]):
    f = pathlib.Path("vexra_v31_baru") / n
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(b, encoding="utf-8")
print(len(p) // 2, "berkas di folder vexra_v31_baru")

