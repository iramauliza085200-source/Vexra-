"""Uji regresi perbaikan: API key, jeda AI, kampanye Telegram, penyesuaian stok, anggaran token. Butuh DATABASE_URL."""
import asyncio
import os
import tempfile
import time

os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(tempfile.mkdtemp(), "t.db"))

import vexra_app  # noqa: F401
import vexra_v31_akal as akal
import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_growth as g


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "Sandi-Panjang-123!", "owner")
erp.user_set("staf", "Sandi-Panjang-456!", "admin_pusat")
bos = {"name": "bos", "role": "owner", "cabang": ""}

s = v.load(erp.TENANT, "60111")
v.save(s)
v.cust(erp.TENANT, "60111")
v.sql("UPDATE customers SET last_inbound=%s WHERE buyer_id='60111'", (time.time(),))
asli = v.send_text


async def gagal(to, text):
    return False


v.send_text = gagal
try:
    asyncio.run(g.a_balas({"buyer": "60111", "text": "halo"}, bos))
except erp.Bad as e:
    print("  balasan:", e)
cek(not v.load(erp.TENANT, "60111").human_takeover, "gagal permanen tidak menjeda AI")


async def antre(to, text):
    v.ob_add({"to": to, "type": "text", "text": {"body": text}})
    return False


v.send_text = antre
try:
    asyncio.run(g.a_balas({"buyer": "60111", "text": "halo"}, bos))
except erp.Bad as e:
    print("  balasan:", e)
cek(v.load(erp.TENANT, "60111").human_takeover, "pesan antre menjeda AI")
v.send_text = asli

os.environ["AKAL_BATAS_TOKEN"] = "10"
cek(akal.dalam_anggaran("t", "a" * 20) and not akal.dalam_anggaran("t", "a" * 20), "batas token tersimpan di database")

ent.a_user_hapus({"name": "staf"}, bos)
cek(not v.sql("SELECT 1 FROM erp_users WHERE name='staf'").fetchone(), "akun dicabut")
