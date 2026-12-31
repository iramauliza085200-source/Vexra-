"""Bot berjualan dalam mata uang client. Butuh DATABASE_URL."""
import asyncio
import os

os.environ["VEXRA_DEV"] = "1"
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_lokal as lk

M = lk.masuk
assert M("Rp150.000", "IDR") == "rm 150000"
assert M("150rb boleh?", "IDR") == "rm 150000 boleh?"
assert M("1,5 juta", "IDR") == "rm 1500000"
assert M("IDR 150,000.00", "IDR") == "rm 150000"
assert M("Rp 150.000,50", "IDR") == "rm 150000.50"
assert M(M("Rp150.000", "IDR"), "IDR") == "rm 150000"
assert M("tgl 01.12.2026 diskon 7,5% rek 1234-5678", "IDR") == "tgl 01.12.2026 diskon 7,5% rek 1234-5678"
assert M("$1,200.50", "USD") == "rm 1200.50"
assert M("500 baht", "THB") == "rm 500"
assert M("150.000\u0111", "VND") == "rm 150000"
assert lk.keluar("Total RM300000.00, ok", "IDR") == "Total Rp300.000, ok"
assert lk.keluar("Total (RM) RM12.50", "SGD") == "Total (SGD) SGD 12.50"
assert lk.keluar("RM12.50", "MYR") == "RM12.50"

lk.kunci("", "ID", "id", "IDR", "o", 20000)
assert lk.mata_uang(erp.TENANT) == "IDR" and lk.bot_boleh(erp.TENANT)
v.GRADES.clear()
v.GRADES["KOPI"] = dict(nama="Kopi", price=150000.0, cogs=90000.0, stock=30, honesty="Sangrai baru.", pitch="Enak.")
s = v.Sess(buyer_id="628111", tenant_id=erp.TENANT)
assert s.min_net_floor == 20000
out = v.brain(s, "mau order 2 unit, ambil sendiri", None, None)
q = v.quote(s)
assert q["total"] == 300000 and q["net"] >= 20000, q
v.brain(s, "7% ya", None, None)
assert v.quote(s)["total"] == int(v.quote(s)["total"]), v.quote(s)
kirim = lk.keluar_pesan({"to": "628111", "type": "text", "text": {"body": "Total RM300000.00"}})
assert kirim["text"]["body"] == "Total Rp300.000" and kirim["to"] == "628111"


async def palsu(sys, isi, n=0):
    return '{"bubbles": ["Total RM1.00"]}'


v.llm = palsu
assert asyncio.run(lk.terjemah(["Total RM300000.00"], erp.TENANT)) == ["Total RM300000.00"]  # angka berubah: ditolak


async def sah(sys, isi, n=0):
    return '{"bubbles": ["Total RM300000.00 ya"]}'


v.llm = sah
assert asyncio.run(lk.terjemah(["Total RM300000.00"], erp.TENANT)) == ["Total RM300000.00 ya"]  # angka utuh: diterima
v.llm = palsu
o = v.brain(s, "nak bayar", None, None)
teks = lk.keluar(" ".join(o["replies"] + o["locked"]), "IDR")
#  kode rujukan acak boleh memuat "RM"; yang dilarang hanya RM sebagai mata uang
assert v.get_invoice(s) and "Rp" in teks and not lk.re.search(r"(?<![A-Za-z0-9])RM ?\d", lk._RUJUKAN.sub("", teks)), (teks, s.stage)
for ref in ("RF84 GTRM CVA2 XE", "RF12 RM45 RM7A RM", "RF09RM12ABCD"):
    assert lk.keluar(f"Bayar RM12.50 rujukan {ref} (RM)", "IDR") == f"Bayar Rp12,50 rujukan {ref} (IDR)", lk.keluar(ref, "IDR")
total = int(v.get_invoice(s)["total"])
v.BANK_ACCT = "1234567890"
o = v.brain(s, "", f"Transfer berhasil Rp {total:,} ke 1234567890 Ref: AB123456".replace(",", "."), "sha-idr")
assert not s.paid_verified and s.stage == "HELD", (s.stage, o)  # selain MYR: dicek manusia
print("LULUS test_multi_uang")

