"""Tiap peran staf bisa masuk /app: server mengirim izin yang PERSIS sama dengan yang ditegakkan gerbang. Butuh DATABASE_URL, VEXRA_DEV=1."""

from pathlib import Path

import vexra_app  # noqa: F401
import vexra_v31_erp as erp
import vexra_v31_growth as g


def cek(syarat, apa):
    assert syarat, apa
    print("OK", apa)


erp.mfa_wajib = None
semua = {**erp.API, **g.ASYNC_API}
for peran in erp.ROLES:
    u = {"name": "u", "role": peran, "cabang": "KL-01" if peran == "cabang" else ""}
    erp.who = lambda t, u=u: u
    boleh = set(erp.dispatch("saya", {}, "t")[1]["result"]["boleh"])
    nyata = {a for a, e in semua.items() if erp.gerbang(a, e, "t")[0]}
    cek(boleh == nyata, "izin layar = izin server untuk " + peran)
    cek(("web_ringkas" in boleh) == (peran in ("owner", "admin_pusat")), "ringkasan pemilik dibatasi: " + peran)
    katalog = {x["aksi"] for x in erp.dispatch("katalog", {}, "t")[1].get("result", [])}
    cek(katalog <= nyata, "katalog tidak menawarkan aksi terlarang: " + peran)
html = Path("vexra_v31_baru.html").read_text(encoding="utf-8")
cek("portalStaf(me)" in html and "portalCabang" not in html, "satu layar staf, fungsi lama dibuang")
print("PERAN LAYAR LULUS")

