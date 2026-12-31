"""Formulir modul: isian dibaca sampai ke fungsi pembantu. Butuh DATABASE_URL, VEXRA_DEV=1."""

import vexra_app  # noqa: F401
import vexra_v31_erp as erp
import vexra_v31_growth as g
import vexra_v31_katalog as k


def cek(syarat, apa):
    assert syarat, apa
    print("OK", apa)


semua = {**erp.API, **g.ASYNC_API}
harap = {
    "biaya_diskon": {"diskon", "hari"},
    "klaim_periksa": {"po"},
    "klaim_refund": {"id"},
    "nilai_kini": {"jumlah", "hari", "pd", "lgd", "bunga"},
    "massal_setuju": {"id"},
    "produk_simpan": {"kode", "nama", "price", "cogs"},
}
for aksi, isi in harap.items():
    ada = set(k.isian(semua[aksi][1]))
    cek(isi <= ada, f"{aksi}: {sorted(ada)}")
daftar = k.a_katalog({}, {"role": "owner", "name": "o"})
cek({x["aksi"] for x in daftar} == set(semua) - k.MESIN, "semua aksi non-sesi ada di katalog")
print("FORMULIR LULUS")

