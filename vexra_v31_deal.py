"""Alur deal: aturan Owner dulu, AI sesudahnya, manusia memutuskan. policy berasal dari server."""

import json
import vexra_v31_aura as A
import vexra_v31_ideas as I


def evaluate(d, policy, panel):
    if I.i22_injection(json.dumps(d)):
        return {"status": "ESKALASI", "alasan": ["teks mencurigakan"]}
    if I.i28_sanctions(d["buyer"], policy["sanksi"]):
        return {"status": "TOLAK", "alasan": ["mirip daftar sanksi"]}
    if float(d["qty"]) != int(float(d["qty"])):
        return {"status": "TOLAK", "alasan": ["qty harus bulat"]}
    total = A.q(float(d["price"])) * int(d["qty"])
    if not (total > 0 and int(d["qty"]) > 0):
        return {"status": "TOLAK", "alasan": ["nilai tidak valid"]}
    kredit = A.credit_gate(policy["limit"], policy["outstanding"], total, policy["overdue"])
    if kredit != "BOLEH":
        return {"status": "TOLAK", "alasan": [kredit]}
    m, why, margin = A.margin_guard(
        d["price"],
        policy["cost"],
        policy["list"],
        policy["min_price"],
        policy["min_margin"],
        policy["max_disc"],
    )
    hold = A.hold24(policy["cost_baseline"], policy["cost"])[0]
    hasil = {
        "total": str(total),
        "margin": str(margin),
        "persetujuan": A.approval_level(total),
        "alasan": why,
    }
    if hold == "HOLD_24H":
        return hasil | {"status": "HOLD_24H"}
    if m != "AMAN":
        return hasil | {"status": "ESKALASI"}
    #  fraud/compliance hanya dari policy server, bukan dari klien
    if policy.get("compliance", 1) == 0 or policy.get("fraud", 0) > 0.7:
        return hasil | {"status": "TOLAK", "alasan": ["tanda server: patuh/penipuan"]}
    #  data agen hanya dari policy server; klien cuma menentukan harga dan jumlah
    ai = panel(policy | {"price": d["price"], "qty": d["qty"], "sanctioned": False})
    status = {
        "TOLAK": "TOLAK",
        "REKOMENDASI_LANJUT": "MENUNGGU_PERSETUJUAN",
        "ESKALASI_MANUSIA": "ESKALASI",
    }.get(ai["putusan"], ai["putusan"])
    return hasil | {"status": status, "ai": ai}

