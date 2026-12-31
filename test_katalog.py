"""Katalog menu /app harus sama dengan izin gerbang API, dan isiannya akurat. Tes: python test_katalog.py"""

import os

os.environ.setdefault("VEXRA_DEV", "1")
import vexra_app  # noqa: F401  (merakit semua lapisan)
import vexra_v31_erp as erp
import vexra_v31_growth as growth
import vexra_v31_katalog as K

semua = {**erp.API, **growth.ASYNC_API}
for peran in ["owner", "cabang", *erp.ROLES]:
    tampil = {a["aksi"] for a in K.a_katalog({}, {"role": peran})}
    boleh = {n for n, (area, _) in semua.items() if erp.diizinkan(peran, n, area)}
    assert tampil == boleh - K.MESIN, peran
isi = {a["aksi"]: a["isian"] for a in K.a_katalog({}, {"role": "owner"})}
assert "nomor" in isi["pr_banding"] and "proyek" in isi["jalur_kritis"]  # tidak dipanggil kosong otomatis
assert isi["produk_list"] == [] and isi["arahan_daftar"] == []  # pembantu peran bukan isian
assert "karantina" in isi["retur_beli_ajukan"] and {"jalankan", "harga"} <= set(isi["karantina_susulan"])
assert "katalog" in erp.READS
print("LULUS katalog:", len(semua), "aksi")

