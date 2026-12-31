"""Rujukan pembayaran unik (ISO 11649) dan pencocokan mutasi bank. Butuh DATABASE_URL. python test_rujukan.py"""

import asyncio
import csv
import os
import random
import tempfile

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:")
import vexra_v31_plus as plus
import vexra_v31_rujukan as rj

v = plus.v

#  ---- murni: vektor baku dan sifat deteksi galat
assert rj.rf_buat("539007547034") == "RF18539007547034"
assert rj.rf_buat("000000000539007547034") == "RF18000000000539007547034"
assert rj.rf_sah("RF18 5390 0754 7034") and rj.rf_sah("rf18539007547034")
assert not rj.rf_sah("RF19539007547034") and not rj.rf_sah("RF18") and not rj.rf_sah("XX18539007547034")
assert rj.tampil("RF18539007547034") == "RF18 5390 0754 7034"
r = random.Random(5)
lolos = salah_total = 0
for _ in range(3000):
    ref = rj.rujukan_baru(r)
    assert len(ref) == 14 and rj.rf_sah(ref), ref
    i = r.randrange(2, 14)  # satu karakter salah ketik
    salah = r.choice([c for c in rj.ALFABET if c != ref[i]])
    salah_total += 1
    lolos += rj.rf_sah(ref[:i] + salah + ref[i + 1 :])
#  MOD 97-10 menjamin deteksi galat satu DIGIT; untuk huruf (dua digit hasil konversi) tingkat lolos teoretis ~1/97
assert lolos / salah_total < 0.02, lolos / salah_total
ang = "".join(r.choice("23456789") for _ in range(10))
d0 = rj.rf_buat(ang)
for i in range(10):  # galat satu digit pada badan angka: SELALU terdeteksi
    for dg in "0123456789":
        if dg != ang[i]:
            assert not rj.rf_sah(rj.rf_buat(ang)[:4] + ang[:i] + dg + ang[i + 1 :])
ref = rj.rujukan_baru(r)
assert rj.cari_rujukan(f"BYR {rj.tampil(ref).lower()} ABC", [ref, "RF00ZZZZ"]) == [ref]
assert rj.cari_rujukan("tiada apa-apa", [ref]) == []

#  ---- camt.053: hanya kredit, DTD ditolak, txid stabil
XML = """<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>
<Ntry><NtryRef>N1</NtryRef><Amt Ccy="MYR">150.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><BookgDt><Dt>2026-12-18</Dt></BookgDt>
<NtryDtls><TxDtls><Refs><EndToEndId>E2E1</EndToEndId></Refs><RmtInf><Strd><CdtrRefInf><Ref>{ref}</Ref></CdtrRefInf></Strd></RmtInf></TxDtls></NtryDtls></Ntry>
<Ntry><Amt Ccy="MYR">9.00</Amt><CdtDbtInd>DBIT</CdtDbtInd></Ntry>
<Ntry><Amt Ccy="MYR">20.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><BookgDt><Dt>2026-12-19</Dt></BookgDt><NtryDtls><TxDtls><RmtInf><Ustrd>bayaran</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>
</Stmt></BkToCstmrStmt></Document>"""
e = rj.camt053(XML.format(ref=ref))
assert [x["amount"] for x in e] == [rj.Decimal("150.00"), rj.Decimal("20.00")], e
assert e[0]["txid"] == "N1" and ref in e[0]["catatan"] and e[1]["txid"].startswith("C053-")
assert e[1]["txid"] == rj.camt053(XML.format(ref=ref))[1]["txid"]
try:
    rj.camt053('<!DOCTYPE x [<!ENTITY a "b">]><Document/>')
    raise SystemExit("DTD harus ditolak")
except ValueError:
    pass

#  ---- basis data: total sama, rujukan beda; pencocokan lewat rujukan
T = v.TENANT


def invoice(buyer):
    s = v.Sess(buyer_id=buyer, tenant_id=T)
    v.cust(T, buyer)
    s.is_new_buyer = False
    s.grade, s.qty = "C", 2
    v.brain(s, "nak bayar", None, None)
    v.save(s)
    return v.get_invoice(s), s


a, sa = invoice("60111111111")
b, sb = invoice("60122222222")
c, sc = invoice("60133333333")
assert a["total"] == b["total"] == c["total"], "total tidak lagi digeser sen"
refs = {a["pay_ref"], b["pay_ref"], c["pay_ref"]}
assert len(refs) == 3 and all(rj.rf_sah(x) for x in refs)
assert v.issue_invoice(sa)["pay_ref"] == a["pay_ref"], "rujukan stabil saat invois dibaca ulang"
tot = float(a["total"])


async def bank() -> None:
    #  tanpa rujukan, tiga invois sama nominal: tidak boleh menebak
    st = await plus.bank_mutation(T, tot, "TX-buta"); assert st == "UNMATCHED", st
    #  rujukan invois B (dipotong spasi/huruf kecil oleh bank) -> B lunas, bukan A
    note = "TRF " + rj.tampil(b["pay_ref"]).lower() + " ABC"
    assert await plus.bank_mutation(T, tot, "TX-B", note) == "SETTLED"
    row = v.sql("SELECT order_id,status FROM bank_mutations WHERE tenant_id=%s AND txid='TX-B'", (T,)).fetchone()
    assert row[0] == sb.order_id and row[1] == "SETTLED", tuple(row)
    assert v.sql("SELECT status FROM invoices WHERE tenant_id=%s AND order_id=%s", (T, sa.order_id)).fetchone()[0] == "OPEN"
    #  dua rujukan dalam satu berita: manual
    assert await plus.bank_mutation(T, tot, "TX-2", f"{a['pay_ref']} {c['pay_ref']}") == "UNMATCHED"
    #  lebih bayar: manual, invois tetap terbuka
    assert await plus.bank_mutation(T, tot + 5, "TX-lebih", a["pay_ref"]) == "UNMATCHED"
    assert v.sql("SELECT status FROM invoices WHERE tenant_id=%s AND order_id=%s", (T, sa.order_id)).fetchone()[0] == "OPEN"
    #  kurang bayar dengan rujukan benar: bayaran sebagian dicatat, invois tetap ada
    st = await plus.bank_mutation(T, tot - 10, "TX-kurang", c["pay_ref"])
    assert st == "PARTIAL", st
    assert v.sisa_invois(v.sql("SELECT * FROM invoices WHERE tenant_id=%s AND order_id=%s", (T, sc.order_id)).fetchone()) == 1000
    #  mutasi yang sama tidak melunasi dua kali
    assert await plus.bank_mutation(T, tot, "TX-B", note) == "DUPLICATE"


asyncio.run(bank())

#  ---- /csvmatch: rujukan lebih kuat daripada nominal
d = tempfile.mkdtemp()
os.chdir(d)
with open("m.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["tanggal", "keterangan", "nominal"])
    w.writerow(["01/01", "tiada", "7.77"])
    w.writerow(["02/01", f"bayar {a['pay_ref']}", f"{tot + 3:.2f}"])
    w.writerow(["03/01", f"bayar {a['pay_ref']}", f"{tot:.2f}"])
    w.writerow(["04/01", f"bayar lagi {a['pay_ref']}", f"{tot:.2f}"])
out = v.f_csvmatch(T, ["/csvmatch", "m.csv"])
assert "baris 3" in out and "LEBIH BAYAR" in out, out
assert "baris 4" in out and "(rujukan) -> /approve " + sa.buyer_id in out, out
assert "baris 5" in out and "muncul lagi" in out, out
assert out.count("-> /approve") == 1 and "1 baris tanpa invois" in out, out
print("TES RUJUKAN LULUS")

