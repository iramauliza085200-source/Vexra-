import vexra_v31_legal as L

for nama in L.HALAMAN:
    h = L.halaman(nama)
    assert L.EMAIL in h and "/privacy" in h and "/terms" in h, nama
assert "USD 49" in L.halaman("pricing") and "14 days" in L.halaman("refund")
print("LULUS legal")

