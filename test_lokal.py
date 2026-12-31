"""Kunci mata uang permanen + pagar bot. Butuh DATABASE_URL."""
import os

os.environ.pop("VEXRA_DEV", None)
for _k in ("WHATSAPP_APP_SECRET", "WA_VERIFY_TOKEN", "ADMIN_API_KEY", "RECEIPT_HMAC_KEY"):
    os.environ.setdefault(_k, "uji-" * 10)
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_lokal as lk


class App:
    def get(self, *_):
        return lambda f: f


def gagal(f):
    try:
        f()
    except Exception:
        return True
    return False


lk.pasang()
assert not lk.bot_boleh(erp.TENANT)
v.GRADES["X"] = dict(price=10.0, cogs=5.0, stock=1, honesty="a", pitch="b")
s = v.Sess(buyer_id="u1", tenant_id=erp.TENANT)
out = v.brain(s, "saya mau order 1 unit jangan stop dulu ya kak tolong", None, None)
assert not s.human_takeover and "RM" not in str(out["replies"]), out
assert gagal(lambda: lk.kunci("", "ID", "id", "MYR", "o"))
assert lk.kunci("", "ID", "id", "IDR", "o", 5000)["mata_uang"] == "IDR"
assert lk.bot_boleh(erp.TENANT) and lk.bahasa_bot(erp.TENANT) == "Bahasa Indonesia"
assert gagal(lambda: lk.kunci("", "MY", "ms", "MYR", "o"))
assert gagal(lambda: v.sql("UPDATE lokal_kunci SET mata_uang='MYR'"))
assert gagal(lambda: v.sql("DELETE FROM lokal_kunci"))
assert gagal(lambda: v.sql("TRUNCATE lokal_kunci"))
assert lk.kunci("MY-01", "MY", "ms", "MYR", "o")["mata_uang"] == "MYR"
print("LULUS test_lokal")

