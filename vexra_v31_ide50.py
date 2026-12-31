"""Ide hidup: 18 emosi, 19 kepercayaan, 43 rem margin, 44 restock, 46 canary, 48 antrian manusia."""

import hashlib
import math
import os
import re
import statistics
import time
import vexra_v31_base as v


def sinyal(s, st, low):
    n = len(re.findall(r"marah|kecewa|bodoh|lambat|tipu|teruk|kesal|parah", low))
    p = len(re.findall(r"terima kasih|makasih|bagus|mantap|ok|best|suka", low))
    skor = max(-1, min(1, p - n))
    st["emosi"] = round(0.6 * st.get("emosi", 0) + 0.4 * skor, 3)  # 18: EWMA
    rows = v.sql(
        "SELECT status FROM bill_checks WHERE tenant_id=%s AND buyer_id=%s",
        (s.tenant_id, s.buyer_id),
    ).fetchall()
    baik = sum(r["status"] == "VERIFIED" for r in rows)
    #  19: Beta
    return {"emosi": st["emosi"], "kepercayaan": round((baik + 1) / (len(rows) + 2), 2)}


#  43: margin 5 order < rata-rata - 3 sigma/akar(5)
def rem(t):
    r = v.sql(
        "SELECT revenue+ship_income-cogs-ship_cost-expense FROM ledger WHERE tenant_id=%s ORDER BY id",
        (t,),
    ).fetchall()
    x = [float(a[0]) for a in r]
    if len(x) < 25:
        return False
    dasar = x[:-5]
    return statistics.mean(x[-5:]) < statistics.mean(dasar) - 3 * statistics.pstdev(
        dasar
    ) / math.sqrt(5)


def peringatan(s):
    out, t = [], s.tenant_id
    d = (
        float(
            v.sql(
                "SELECT COALESCE(SUM(qty),0) FROM invoices WHERE tenant_id=%s AND grade=%s AND expires>%s",
                (t, s.grade, time.time() - 30 * 86400),
            ).fetchone()[0]
        )
        / 30
    )
    rop = d * v.LEAD_DAYS + 1.65 * math.sqrt(max(d, 0) * v.LEAD_DAYS)  # 44: Poisson, z=1.65
    k = f"akal:rop:{t}:{s.grade}:{int(time.time() // 86400)}"
    if d and v.stock_left(s) <= rop and not v.kv_get(k):
        v.kv_set(k, "1")
        out.append(f"RESTOCK {s.grade}: sisa {v.stock_left(s)}, titik pesan {rop:.0f}")
    #  48: nilai x peluang macet
    nilai = v.quote(s)["total"] * (1 - s.lead / 100)
    if s.bargain_round >= 3 and nilai >= float(os.getenv("ANTRIAN_MIN", "300")):
        out.append(f"PRIORITAS {s.buyer_id}: nilai berisiko {nilai:.0f}")
    return out


#  46: AKAL_PERSEN pembeli dilayani AI
def kanari(pembeli):
    return int(hashlib.sha256(pembeli.encode()).hexdigest(), 16) % 100 < int(
        os.getenv("AKAL_PERSEN", "100")
    )

