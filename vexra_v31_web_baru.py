"""Data nyata untuk web baru: satu aksi baca (web_ringkas), khusus owner."""

import json
from datetime import date, timedelta

import vexra_v31_agents as agen
import vexra_v31_base as v
import vexra_v31_erp as erp

TAHAP = ("Proposal", "Proposal", "Negotiation", "Contract")  # tahap peluang 0..3


def _aman(aksi, u):
    out = erp.jalankan(aksi, {}, u)
    return json.loads(json.dumps(out, default=str))


def a_web_ringkas(d, u):
    jurnal = erp.all_("SELECT id,day,memo FROM gl_entries ORDER BY id DESC LIMIT 50")
    buku = []
    for j in jurnal:
        baris = erp.all_("SELECT account,debit,credit FROM gl_lines WHERE entry_id=%s", (j["id"],))
        akun = lambda a: f"{a} {erp.ACCOUNTS.get(a, (a,))[0]}"
        buku.append({
            "d": j["day"], "m": j["memo"],
            "dr": ", ".join(akun(b["account"]) for b in baris if b["debit"]),
            "cr": ", ".join(akun(b["account"]) for b in baris if b["credit"]),
            "amt": sum(int(b["debit"]) for b in baris) / 100,
        })
    omzet = erp.all_("SELECT COALESCE(SUM(credit-debit),0) AS s FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id WHERE l.account='4000' AND COALESCE(e.src,'') NOT LIKE 'tutup_tahun:%'")[0]["s"]
    peluang = _aman("peluang_daftar", u)
    hari_ini = date.fromisoformat(erp.today())
    masuk = {r["day"]: int(r["s"]) / 100 for r in erp.all_(
        "SELECT e.day AS day, SUM(l.credit-l.debit) AS s FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id "
        "WHERE l.account='4000' AND e.day>=%s AND COALESCE(e.src,'') NOT LIKE 'tutup_tahun:%%' GROUP BY e.day", ((hari_ini - timedelta(days=364)).isoformat(),))}
    seri = {}
    for nama, hari, lebar, format_ in (("30D", 30, 5, "%d %b"), ("90D", 90, 15, "%d %b"), ("1Y", 364, 52, "%b")):
        awal = hari_ini - timedelta(days=hari)
        titik = []
        for i in range(0, hari + 1, lebar):
            ujung = awal + timedelta(days=i)
            total = sum(x for t, x in masuk.items() if awal.isoformat() <= t <= ujung.isoformat())
            titik.append([ujung.strftime(format_), total])
        seri[nama] = titik
    return {
        "seri": seri,
        "agen": [{"n": n, "w": a[0], "r": a[2]} for n, a in agen.AGEN.items()],
        "aksi": sorted(a for a in erp.API if a != "web_ringkas"),
        "buku": buku,
        "omzet": int(omzet) / 100,
        "pesanan": len(_aman("daftar_pesanan", u)),
        "pelanggan": int(erp.all_("SELECT COUNT(*) AS n FROM customers WHERE tenant_id=%s", (erp.TENANT,))[0]["n"]),
        "deals": [{"id": p["kode"], "title": p.get("judul") or p["kode"], "val": float(p.get("nilai") or 0) or float(p.get("nilai_penawaran") or 0),
                   "stage": TAHAP[min(max(int(p["tahap"]), 0), 3)]} for p in peluang],
        "tren": _aman("tren", u)["seri"],
    }


def pasang(app):
    erp.daftarkan_aksi({"web_ringkas": ("owner", a_web_ringkas)}, baca={"web_ringkas"})

