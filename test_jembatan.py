import json
import os
import tempfile

import vexra_v31_jembatan as J

assert J.jalankan("flag_fitur", {"nama": "a", "tenant": "b", "persen": 100}) == (200, True)
assert J.jalankan("tidak_ada", {})[0] == 404
assert J.jalankan("bobot_roc", {"salah": 1})[0] == 422
assert J.jalankan("bobot_roc", {"n": 3})[0] == 200
assert J.jalankan("dedupe_judul", {"judul": ["x"] * 5000})[0] == 422
with tempfile.TemporaryDirectory() as d:
    f = os.path.join(d, "p.json")
    with open("policy.example.json") as s, open(f, "w") as o:
        o.write(s.read())
    os.environ["VEXRA_POLICY_FILE"] = f
    b = {"co": "HQ", "sku": "SKU-1", "buyer": "PT Contoh", "price": 100, "qty": 10}
    st, isi = J.evaluasi_deal(b, lambda k: {"putusan": "REKOMENDASI_LANJUT"})
    assert st == 200 and isi["status"] in ("MENUNGGU_PERSETUJUAN", "HOLD_24H", "ESKALASI"), isi
    json.dumps(isi)
    assert J.evaluasi_deal(b | {"buyer": "?"}, None)[0] == 422
print("LULUS test_jembatan")

assert J.jalankan("pratinjau_migrasi", {"basis": "MYR'"})[0] == 422
assert "ALTER TABLE" in J.jalankan("pratinjau_migrasi", {"basis": "MYR"})[1]
baris = [{"currency": "USD", "amount": 10, "due": "2027-01-01", "tipe": "piutang"}]
assert J.jalankan("eksposur_kurs", {"rows": baris, "basis": "MYR", "day": "x", "kurs": {"USD": 4}})[0] == 200

