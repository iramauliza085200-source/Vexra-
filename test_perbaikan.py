"""Tes regresi untuk bug yang ditemukan audit. Jalankan: python test_perbaikan.py (butuh DATABASE_URL)."""

import asyncio
import random
import time
import os
from datetime import date, timedelta
import vexra_v31_growth as g
import vexra_v31_nexus as nx
import vexra_v31_enterprise as ent
import vexra_v31_plus as plus

v, erp = g.v, g.erp
today = date.today()
base = dict(
    as_of=today.isoformat(),
    sanctioned_countries=["RU"],
    watchlist=["Nama Fiktif Sekali"],
    import_checked_countries=["MY"],
)
case = lambda pol, **c: nx.compliance_decide(
    dict(dict(party="Toko Biasa", country="MY", goods="begun shipment of shirts"), **c),
    nx.PolicyBook(pol),
    today,
)["checks"]

#  1-4 Nexus tidak boleh gagal-terbuka
assert case(dict(base, watchlist=[]))["pihak"]["verdict"] == "CEK", "daftar kosong"
assert case({"as_of": today.isoformat()})["negara"]["verdict"] == "CEK", "negara belum diisi"
assert not nx.PolicyBook({"as_of": "2099-01-01"}).fresh(today), "tanggal masa depan"
for bad in (
    nx.POLICY_EXAMPLE,
    dict(base, as_of=(today + timedelta(days=30)).isoformat()),
    dict(base, max_age_days=9999),
):
    try:
        nx.validate_policy(bad)
        raise AssertionError("kebijakan buruk diterima")
    except ValueError:
        pass
#  5 kata utuh
assert case(dict(base, import_bans={"MY": ["gun"]}))["barang"]["verdict"] == "LOLOS"
assert (
    case(dict(base, import_bans={"MY": ["gun"]}), goods="hunting guns")["barang"]["verdict"]
    == "BLOK"
)
#  6 kode 3 huruf
assert case(base, country="RUS")["negara"]["verdict"] == "BLOK"
assert case(base, country="QQQ")["negara"]["verdict"] == "CEK"

#  7 transaksi bersarang tidak COMMIT lebih awal
try:
    with v.tx():
        with v.tx():
            v.kv_set("uji:nest", "1")
        raise RuntimeError
except RuntimeError:
    pass
assert v.kv_get("uji:nest", "") == "", "rollback luar harus membatalkan isi dalam"

#  8 persetujuan atas pembayaran PO (jalur yang bertransaksi bersarang)
os.environ["ERP_APPROVAL_LIMIT"] = "100"
erp.opening_stock()
erp.user_set("a1", "kata-sandi-panjang-1", "owner")
erp.user_set("a2", "kata-sandi-panjang-2", "finance")
T1, T2 = (
    erp.dispatch("login", {"name": n, "password": f"kata-sandi-panjang-{n[1]}"}, "")[1]["token"]
    for n in ("a1", "a2")
)
pid = erp.dispatch("po_new", {"grade": "A", "qty": 10, "unit_cost": 90, "supplier": "Ali"}, T1)[1][
    "result"
]["id"]
assert "menunggu" in erp.dispatch("po_receive", {"id": pid, "pay_now": 1}, T1)[1]["result"]
aid = erp.dispatch("approvals", {}, T2)[1]["result"][0]["id"]
assert erp.dispatch("approve", {"id": aid}, T2)[0] == 200 and erp.balances()["1000"] == -90000

#  9 mutasi bank: UNMATCHED boleh dicoba lagi; berita menyebut pesanan lain tidak boleh ditebak
T = erp.TENANT


def invoice(buyer, qty=2):
    s = v.Sess(buyer_id=buyer, tenant_id=T)
    v.cust(T, buyer)
    s.is_new_buyer = False
    s.grade, s.qty = "C", qty
    v.brain(s, "nak bayar", None, None)
    v.save(s)
    return v.get_invoice(s), s


inv_total = None


async def bank() -> None:
    assert await plus.bank_mutation(T, 12345.0, "TX-awal") == "UNMATCHED"
    assert await plus.bank_mutation(T, 12345.0, "TX-awal") == "UNMATCHED", (
        "dulu: DUPLICATE selamanya"
    )
    a, sa = invoice("60111111111")
    #  total berbeda: sejak pencocokan memakai rujukan ISO 11649, dua invois bernominal sama memang
    #  boleh cocok ke pesanan yang disebut berita. Skenario "jangan menebak" butuh nominal yang hanya cocok ke a.
    b, sb = invoice("60122222222", qty=3)
    assert a["total"] != b["total"], (a["total"], b["total"])
    st = await plus.bank_mutation(T, float(a["total"]), "TX-silang", note=sb.order_id)
    assert st == "UNMATCHED", st
    st = await plus.bank_mutation(T, float(a["total"]), "TX-silang", note=sa.order_id)
    assert st == "SETTLED", st
    assert (
        await plus.bank_mutation(T, float(a["total"]), "TX-silang", note=sa.order_id) == "DUPLICATE"
    )


asyncio.run(bank())

#  10 indeks sanksi: kecepatan dan ketepatan dibanding membandingkan semuanya (nama buatan)
r = random.Random(7)
syl = "ka ro mi ten vol dra sha bel ur an ski ov ich far nu ze qi lo ha mer".split()


def word():
    return "".join(r.choices(syl, k=r.randint(2, 4)))


names = [f"{word()} {word()}" for _ in range(40000)]
t0 = time.time()
idx = ent.WatchIndex(names, nx.jaro_winkler, nx.norm_name)
build = time.time() - t0
queries = []
for n in r.sample(names, 40):
    i = r.randrange(1, len(n) - 1)
    queries.append(n[:i] + n[i + 1 :])  # satu huruf hilang
t0 = time.time()
found = sum(idx.best(q)[1] >= 0.88 for q in queries)
fast = (time.time() - t0) / len(queries)
t0 = time.time()
brute = sum(nx.screen_name(q, names)["verdict"] != "LOLOS" for q in queries[:5])
slow = (time.time() - t0) / 5
print(
    f"indeks: bangun {build:.1f}s, {fast * 1000:.0f} ms/nama vs {slow * 1000:.0f} ms tanpa indeks; tertangkap {found}/40"
)
assert found >= 39 and fast * 3 < slow
print("TES PERBAIKAN OK")

