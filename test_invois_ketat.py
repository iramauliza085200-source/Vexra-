"""Regresi invois: total tidak digeser sen, rujukan ISO 11649 unik per invois, kredit tidak dobel. Butuh DATABASE_URL (UTF8)."""

import os
import json

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")
import vexra_v31_base as v


def buat(b, **k):
    s = v.Sess(buyer_id=b, tenant_id="ketat")
    v.cust("ketat", b)
    s.grade, s.qty = "C", 2
    s.__dict__.update(k)
    return s


inv3 = [v.issue_invoice(buat(f"z{i}", min_net_floor=66)) for i in range(3)]
tot = [i["total"] for i in inv3]
assert len(set(tot)) == 1, tot
assert len({i["pay_ref"] for i in inv3}) == 3 and all(v.rujukan.rf_sah(i["pay_ref"]) for i in inv3)
a, b = buat("k", credit=20, seq=1), buat("k", credit=20, seq=2)
pakai = sum(json.loads(v.issue_invoice(s)["quote"])["credit_used"] for s in (a, b))
assert pakai <= 20.001, pakai
import vexra_v31_blueprint

vexra_v31_blueprint.pasang()
print("LULUS invois ketat", tot, pakai)

