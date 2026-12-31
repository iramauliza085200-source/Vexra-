"""HPP rata-rata tertimbang: PO harga beda -> jual -> saldo Inventori = sisa stok x rata-rata."""
import os

os.environ.setdefault("VEXRA_DEV", "1")
import vexra_v31_erp as erp
import vexra_v31_base as v

g = next(iter(v.GRADES))
erp.opening_stock()
awal, std = v.stock_of(erp.TENANT, g), erp.sen(v.GRADES[g]["cogs"])
erp.po_receive(erp.po_create(g, 100, (std * 2) / 100, "uji"), True, "t")
rata = (awal * std + 100 * std * 2) / (awal + 100)
assert abs(float(erp.hpp(g)) - rata) < 0.001
dasar = erp.balances()["1200"]
r = dict(id=0, order_id="UJI-1", grade=g, qty=10, revenue=9999, ship_income=0, cogs=1,
         ship_cost=0, expense=0, created_at=v.now())
with v.tx():
    assert erp.jurnal_jual(r)
    assert not erp.jurnal_jual(r)  # tidak dobel
assert dasar - erp.balances()["1200"] == round(10 * erp.hpp(g))
assert erp.report(v.period())["seimbang"]
assert abs(v.modal_unit(erp.TENANT, g) - float(erp.hpp(g)) / 100) < 1e-6  # harga lantai ikut pembelian
sisa, lama = v.stock_of(erp.TENANT, g), float(erp.hpp(g))
with v.tx():
    erp.koreksi_hpp(g, 5, 5 * std * 2)
assert abs(float(erp.hpp(g)) - (sisa * lama - 5 * std * 2) / (sisa - 5)) < 0.001
print("LULUS HPP rata-rata tertimbang")

