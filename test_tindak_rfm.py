"""RFM -> tugas staf: urut nilai, hormati optout, tidak dobel, ada jeda setelah selesai."""
import os
import time

os.environ.setdefault("VEXRA_DEV", "1")
import vexra_v31_base as v

t, lama = "uji-rfm", time.time() - 200 * 86400
for b, ltv, out, ts in (("besar", 900, 0, lama), ("kecil", 100, 0, lama), ("tolak", 999, 1, lama), ("aktif", 800, 0, time.time())):
    v.sql(
        "INSERT INTO customers(tenant_id,buyer_id,orders,ltv,last_order_ts,avg_gap,optout) VALUES(%s,%s,3,%s,%s,10,%s)",
        (t, b, ltv, ts, out),
    )
assert v.tugas_tindak_lanjut(t, maks=1) == 1
assert [x["buyer_id"] for x in v.crm_tugas(t)] == ["besar"]
assert v.tugas_tindak_lanjut(t) == 1 and v.tugas_tindak_lanjut(t) == 0
for x in v.crm_tugas(t):
    assert v.tugas_selesai(t, x["id"], "uji")
assert v.tugas_tindak_lanjut(t) == 0 and "tindak_rfm" in v.TUGAS
print("LULUS tindak lanjut RFM")

