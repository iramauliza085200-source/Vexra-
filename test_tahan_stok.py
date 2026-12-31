"""Regresi: bukti palsu tidak boleh mengunci stok selamanya; satu pembeli tidak boleh menyalakan mode panik."""

import os
import time

os.environ.update(VEXRA_DEV="1", BANK_ACCOUNT_NUMBER="1234567890")
import vexra_v31_base as v

T = f"tahan{time.time_ns()}"
G = list(v.GRADES)[0]


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


def pesan(b, n):
    s = v.Sess(buyer_id=b, tenant_id=T, seq=1)
    s.grade, s.qty = G, n
    return s, v.issue_invoice(s)


v.stock_of(T, G)
v.sql("UPDATE stock SET qty=10 WHERE tenant_id=%s AND grade=%s", (T, G))
s, inv = pesan("iseng", 10)
v.take_payment(s, "bukan resit", "sha1" + T, [], [])
batas = v.get_invoice(s)["expires"]
cek(
    v.available(T, G) == 0 and batas <= time.time() + v.REVIEW_HOURS * 3600,
    "selagi disemak stok dipegang, dengan batas waktu",
)
v.take_payment(s, "bukan resit lagi", "sha2" + T, [], [])
cek(v.get_invoice(s)["expires"] == batas, "bukti susulan tidak memperpanjang batas")
v.sql("UPDATE invoices SET expires=0 WHERE tenant_id=%s", (T,))
cek(
    v.available(T, G) == 10 and v.get_invoice(s)["status"] == "HELD",
    "lewat batas: stok dilepas, bukti tetap bisa disemak",
)
s2, i2 = pesan("asli", 8)
cek(bool(i2), "pembeli lain bisa memesan")
q = __import__("json").loads(v.get_invoice(s)["quote"])
cek(
    not v.finalize_payment(
        s, "sha3" + T, q, dict(risk=0, claimed=q["total"], ref="", tpl=""), [], []
    ),
    "invois basi tidak mengambil stok pesanan orang lain",
)
cek(v.stock_of(T, G) == 10, "stok fisik tidak berubah")
for i in range(12):
    v.record_proof(s, f"p{i}{T}", "HELD", dict(risk=1, claimed=0, ref="", tpl=""))
v.dead_man(T)


def lonjakan():
    return "lonjakan bukti mencurigakan" in v.dead_man(T)


cek(not lonjakan(), "12 bukti dari satu pembeli tidak memicu lonjakan")
for i in range(10):
    v.record_proof(
        v.Sess(buyer_id=f"b{i}", tenant_id=T, seq=1),
        f"q{i}{T}",
        "HELD",
        dict(risk=1, claimed=0, ref="", tpl=""),
    )
cek(lonjakan(), "10 pembeli berbeda tetap memicu")

print("LULUS tahan stok")

