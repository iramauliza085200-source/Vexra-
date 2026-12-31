import vexra_v31_modul as V

c = V.Konteks(V.Memori(), "OWNER", "t", 1.8e9)


def j(n, **p):
    return V.jalankan(n, V.MODUL[n]["contoh"] | p, c)


f = j(11)["harga_terendah_aman"]
assert f == "90.00" or j(11, harga=float(f))["status"] == "AMAN"
a = j(11, harga_min=1, daftar=90, harga=80)["harga_terendah_aman"]
assert j(11, harga_min=1, daftar=90, harga=float(a))["status"] == "AMAN", a
assert j(17, catatan=["selama ini tidak mahal"])["kategori"] == []
assert j(64, teks_llm="bisa RM 5 saja", harga=100)["status"] == "DIBLOKIR"
j(33)
r = j(51, pajak_persen=10)
assert r["status"] == "DIBUAT", r
assert (
    float(j(25, ref="Z", baris=[["Beban", "D", 1], ["Modal", "K", 1]])["saldo"]["UtangPajak"]) < 0
)
assert (
    j(
        84,
        order=V.MODUL[51]["contoh"]["order"],
        klaim="K9",
        keputusan="potong",
        harga=10**9,
        hari_sejak_terima=1,
    )["status"]
    == "MELEBIHI_TAGIHAN"
)
print("TES AUDIT 88 OK")

