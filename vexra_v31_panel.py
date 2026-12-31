"""Data panel penjualan (keyakinan AI per pembeli) dan lab rumus, sebagai aksi ERP di layar tunggal /app."""

import json

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_nego as o
from vexra_v31_rumus import RUMUS


def a_panel_chat(d, u):
    out = []
    pola = (erp.TENANT + ":%",)
    for r in v.sql("SELECT data FROM sessions WHERE k LIKE %s", pola).fetchall()[-100:]:
        s = v.load(erp.TENANT, json.loads(r["data"])["buyer_id"])
        q = v.quote(s)
        yakin = max(zip(o.st_get(s)["b"], o.TIPE))
        out.append({
            "buyer": s.buyer_id, "tahap": s.stage, "lead": s.lead,
            "pesanan": f"{s.qty} x {s.grade} = {q['total']}", "margin": q["net"],
            "keyakinan": f"{yakin[1]} {round(yakin[0] * 100)}%",
            "pemegang": "staf" if s.human_takeover else "AI",
        })
    return sorted(out, key=lambda x: -x["lead"])


def a_rumus_daftar(d, u):
    return [{"rumus": n} for n in sorted(RUMUS)]


def a_rumus_hitung(d, u):
    nama = str(d.get("nama", ""))
    if nama not in RUMUS:
        raise erp.Bad("rumus tidak dikenal")
    argumen = json.loads(d.get("argumen") or "{}")
    if not isinstance(argumen, dict):
        raise erp.Bad("argumen harus objek JSON")
    return [{"rumus": nama, "hasil": RUMUS[nama](**argumen)}]


def pasang() -> None:
    erp.daftarkan_aksi(
        {"panel_chat": ("mkt", a_panel_chat), "rumus_daftar": ("report", a_rumus_daftar), "rumus_hitung": ("report", a_rumus_hitung)},
        baca={"panel_chat", "rumus_daftar", "rumus_hitung"},
    )

