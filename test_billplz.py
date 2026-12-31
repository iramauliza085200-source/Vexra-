"""python test_billplz.py   (tanpa jaringan dan database)"""

import os
import asyncio
import tempfile
from urllib.parse import urlencode
import vexra_v31_billplz as B

#  contoh resmi Billplz (X Signature Redirect URL)
assert (
    B.tanda(
        {
            "billplzid": "zq0tm2wc",
            "billplzpaid": "true",
            "billplzpaid_at": "2018-09-27 15:15:09 +0800",
        },
        "S-s7b4yWpp9h7rrkNM1i3Z_g",
    )
    == "4aab095fe5a39b1d534500988f9a0cb085cd1b6d5bbb55dd4e02ea6fa102b47b"
)
c = {
    "xsig": "kunci-uji",
    "koleksi": "kol1",
    "sandbox": True,
    "uji": {"60111111111"},
    "publik": "https://x.example",
    "email": "",
}
d = {
    "id": "b1",
    "collection_id": "kol1",
    "paid": "true",
    "state": "paid",
    "amount": "12005",
    "mobile": "",
}
d["x_signature"] = B.tanda(d, c["xsig"])
assert B.baca_callback(urlencode(d).encode(), c) == d
assert B.baca_callback(urlencode(d | {"amount": "1"}).encode(), c) is None
assert B.baca_callback(urlencode(d).encode(), c | {"koleksi": "lain"}) is None
masuk = []


async def lunasi(*a):
    masuk.append(a)
    return "SETTLED"


jalan = lambda data, pembeli: asyncio.run(
    B.proses(c, data, lambda i: ("T-1", 12005, pembeli), lunasi)
)
assert jalan(d, "60111111111") == "SETTLED" and masuk == [(120.05, "BP-b1", "T-1")]
assert jalan(d, "60199999999") == "SANDBOX_BUKAN_NOMOR_UJI"
assert jalan(d | {"amount": "100"}, "60111111111") == "NOMINAL_BEDA"
n_awal = len(masuk)
assert jalan(d | {"paid_amount": "5000"}, "60111111111") == "NOMINAL_BEDA" and len(masuk) == n_awal  # dana kurang tidak melunasi
assert jalan(d | {"paid_amount": d["amount"]}, "60111111111") == "SETTLED"  # sama dengan tagihan: lolos
masuk.pop()  # kembalikan keadaan untuk pernyataan sesudahnya
assert (
    jalan(d | {"paid": "false", "state": "due"}, "60111111111") == "BELUM_DIBAYAR"
    and len(masuk) == 1
)
assert (
    B.isi_bill(c | {"koleksi": "kol1"}, "011-1111 1111", "T-1", 12005)["mobile"] == "+601111111111"
)
f = tempfile.mktemp()
open(f, "w", encoding="utf-8-sig").write("PAY_UJI_BACA=1\nPGPASS_UJI=2\n")
B.muat_env(f)
assert os.environ.get("PAY_UJI_BACA") == "1" and "PGPASS_UJI" not in os.environ
print("LULUS billplz")

