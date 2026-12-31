import sys
import types
from decimal import Decimal
import vexra_v31_ide as I
import vexra_v31_sambung as S

assert not I.g04_rem_uang([(0, 0.1), (0, 0.2)], 1, 0.3)  # tepat di batas: boleh
assert I.g04_rem_uang([(0, 0.1), (0, 0.21)], 1, 0.3)
kirim = []


class Toko:
    def get(self, ns, k, d=None):
        return d

    def put(self, *a) -> None:
        pass

    def items(self, ns):
        return [(i, {"sku": "GRED-A", "qty": q}) for i, q in enumerate((0.1, 0.2))]


class Core:
    Toko = staticmethod(lambda co: Toko())

    def call(self, n, p, *a):
        kirim.append((n, p))
        return {"ok": True, "status": "DIPOSTING" if n == 25 else "TERCATAT"}


class Q:
    def fetchall(self):
        return [{"id": 1, "order_id": "O1", "revenue": 2.675, "cogs": 1.005, "ship_income": 0}]


bot = types.SimpleNamespace(GRADES=["A"], sql=lambda *a: Q(), stock_of=lambda t, g: 0.3)
S.sinkron(Core(), bot, "t")
assert kirim == [], kirim  # tanpa koreksi stok palsu; penjualan tidak disalin ke modul
print("TES UANG OK")

