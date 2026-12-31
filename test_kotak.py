"""Kotak Keputusan: antrean tampil sesuai peran, diputus lewat aksi asli. Butuh DATABASE_URL, VEXRA_DEV=1."""

import vexra_app  # noqa: F401
import vexra_v31_erp as erp


def cek(syarat, apa):
    assert syarat, apa
    print("OK", apa)


erp.mfa_wajib = None


def akun(nama, peran):
    erp.user_set(nama, "Sandi-Uji-" + nama + "-9x", peran, "")
    return erp.dispatch("login", {"name": nama, "password": "Sandi-Uji-" + nama + "-9x"}, "")[1]["token"]


own, gud, hr = akun("bosk", "owner"), akun("gudk", "gudang"), akun("hrk1", "hr")


def jalan(aksi, t, d=None):
    kode, r = erp.dispatch(aksi, d or {}, t)
    assert kode == 200, (aksi, kode, r)
    return r["result"]


cek(jalan("kotak", own) == [], "database bersih: kotak kosong, semua kueri sah")
jalan("produk_simpan", own, dict(kode="KTK", nama="Uji", price=40, cogs=20, stock=5, honesty="baru", pitch="kuat"))
jalan("pr_buat", gud, {"grade": "KTK", "qty": 3, "alasan": "stok tipis"})
isi = jalan("kotak", own)
cek([x["jenis"] for x in isi] == ["Permintaan beli"] and isi[0]["setuju"], "pengajuan gudang muncul di kotak owner")
cek(jalan("kotak", gud) == [] and jalan("kotak", hr) == [], "peran tanpa wewenang tidak melihatnya")
jalan(isi[0]["setuju"]["aksi"], own, isi[0]["setuju"]["data"])
cek(jalan("kotak", own) == [], "diputus lewat aksi asli, hilang dari kotak")
jalan("pr_buat", own, {"grade": "KTK", "qty": 1, "alasan": "uji"})
x = jalan("kotak", own)[0]
cek(x["sendiri"] and x["setuju"] is None and x["tolak"], "buatan sendiri: tombol setuju tidak diberikan")
print("KOTAK LULUS")

