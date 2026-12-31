"""Regresi invois. Jalankan dengan DATABASE_URL (UTF8): python test_invois.py"""

import os

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:", BANK_ACCOUNT_NUMBER="1234567890")
os.environ.pop("NVIDIA_API_KEY", None)
import vexra_v31_base as v


def uji(uid, pesan, kunci) -> None:
    v.LLM_KEY = kunci
    s = v.Sess(buyer_id=uid, tenant_id="t")
    v.cust("t", uid)
    s.is_new_buyer = False
    s.grade, s.qty, s.stage = "C", 2, "QUOTE"
    v.brain(s, pesan, None, None)
    v.save(s)
    assert v.get_invoice(s), (uid, pesan, "invois tidak terbit")
    print("LULUS", pesan, "| AI", "ON" if kunci else "OFF")


uji("1", "nak bayar", "")
uji("2", "nak bayar", "kunci-palsu")
uji("3", "ya", "kunci-palsu")

