"""Uji pemasok data di PostgreSQL asli: data kosong ditolak, data cukup menghasilkan angka."""

import json
import math
import random
from datetime import date, timedelta

import vexra_app  # noqa: F401  merakit seluruh lapisan
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_suplai as S

assert {"mesin_status", "mesin_jalan"} <= set(erp.API)
status = S.status()
assert len(status["komponen"]) == 50 and all(k["status"] == "ok" for k in status["komponen"])
v.sql("DELETE FROM ledger WHERE tenant_id=%s", (erp.TENANT,))
v.sql("DELETE FROM invoices WHERE tenant_id=%s", (erp.TENANT,))
v.sql("DELETE FROM ent_fx")
for n in S.SUPLAI:
    if n == 41:
        continue  # buku besar dapat berisi dari uji lain
    hasil = S.jalankan_dari_data(n, S.Data(erp, v))
    assert all(h["status"] == "DATA_KURANG" for h in hasil), (n, hasil)

#  data sintetis khusus pengujian
acak = random.Random(7)
hari_ini = date.fromisoformat(erp.today())
kurs = {"USD": 4.4, "SGD": 3.3, "EUR": 4.8}
for i in range(700, 0, -1):
    for m in kurs:
        kurs[m] *= math.exp(acak.gauss(0, 0.004))
        v.sql(
            "INSERT INTO ent_fx VALUES(%s,%s,%s,%s)",
            ((hari_ini - timedelta(days=i)).isoformat(), m, str(kurs[m]), "uji"),
        )
for i in range(400):
    hari = hari_ini - timedelta(days=120 - i * 120 // 400)
    v.sql(
        "INSERT INTO ledger(period,tenant_id,order_id,buyer_id,grade,revenue,cogs,ship_income,ship_cost,expense,created_at,qty)"
        " VALUES(%s,%s,%s,%s,'A',%s,50,0,0,0,%s,%s)",
        (
            str(hari)[:7],
            erp.TENANT,
            f"S{i}",
            "b",
            acak.randint(80, 200),
            f"{hari}T{acak.randint(0, 23):02d}:{acak.randint(0, 59):02d}:00.000000+00:00",
            acak.randint(1, 9),
        ),
    )
for i in range(40):
    v.sql(
        "INSERT INTO invoices(tenant_id,order_id,buyer_id,grade,qty,total,status) VALUES(%s,%s,'b','A',1,10,%s)",
        (erp.TENANT, f"I{i}", "PAID" if i % 8 else "EXPIRED"),
    )
for n in S.SUPLAI:
    hasil = S.jalankan_dari_data(n, S.Data(erp, v))
    json.dumps(hasil, allow_nan=False)
    buruk = [h for h in hasil if h["status"] == "DITOLAK" or (n != 41 and h["status"] != "OK")]
    assert not buruk, (n, buruk)
print("LULUS suplai:", len(S.SUPLAI), "komponen dari data")

