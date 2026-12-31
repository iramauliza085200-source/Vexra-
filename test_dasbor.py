"""Dasbor, server, dan dokumen harus sepakat. Tanpa database."""

import re
import glob
import json
import vexra_v31_agents as A


def baca(f):
    return open(f, encoding="utf-8").read()


inti, ui = baca("vexra_v31_core.py"), baca("vexra_v31_baru.html")

#  contoh dari server harus lengkap: semua agen bisa menghitung, tidak ada DATA_KURANG
r = A.panel(A.skema()["contoh"], lambda *a: ("tiruan", json.dumps({"score": 0.8, "reason": "ok"})))
assert r["putusan"] != "DATA_KURANG" and len(r["agen"]) == len(A.AGEN), r

#  dasbor tidak boleh punya salinan agen sendiri
assert not [
    n
    for n in A.AGEN
    if " " in n and n in re.sub(r'<script id="reg".*?</script>', "", ui, flags=re.S)
]

#  setiap rute yang dipanggil dasbor atau disebut dokumen harus ada di server
ada = ("ui", "live", "health", "modules", "api", "ai/skema", "ai", "rekening", "akun")
#  rute rem uang keluar dipasang di lapisan pengaman
inti += baca("vexra_v31_pengaman.py")
for f in ["README.md", "DEPLOY.md", "vexra_v31_baru.html"]:
    for rute in re.findall(r"/v26/(ai/skema|[a-z]+)", baca(f)):
        assert rute in ada and "/v26/" + rute in inti, (f, rute)
    assert not re.search(r"/v(?!26/|31/healthz)\d+/", baca(f)), f

#  layanan app di compose wajib punya DATABASE_URL dan V26_KEYS
core = re.search(r"^  app:\n(.*?)(?=^\S)", baca("docker-compose.v30.yml"), re.S | re.M).group(1)
assert "DATABASE_URL" in core and "V26_KEYS" in core
print("TES DASBOR OK")

