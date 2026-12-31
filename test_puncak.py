"""python test_puncak.py (tanpa internet/DB): 30 ide marketing, negosiasi, closing."""
import random
import vexra_v31_puncak as P

TIERS = ((50, 0.09), (25, 0.06), (10, 0.03))
#  marketing
assert "kepercayaan" in P.sudut_pesan("baru") and P.sudut_pesan("???")
assert P.kelangkaan_jujur(14, 1) and P.kelangkaan_jujur(100, 1) == "" and P.kelangkaan_jujur(0, 1) == ""
assert P.kebutuhan("modal 200 je, nak uji pasar") == ["modal_kecil", "uji_pasar"]
assert P.hitung_balik_modal(345, 600, 2) == {"modal_total": 690.0, "laba_kotor_per_unit": 255.0, "unit_terjual_untuk_balik_modal": 2} and P.hitung_balik_modal(345, 300, 2) == {}
assert P.jadwal_sentuh(0) == 24 and P.jadwal_sentuh(3) is None
assert P.waktu_referral(3, True) and not P.waktu_referral(10, True) and not P.waktu_referral(3, False)
t = P.nilai_tier(8, 345.0, TIERS)
assert t["tambah_unit"] == 2 and t["tier"] == "10 unit 3%" and t["biaya_tambahan"] == round(345 * 10 * 0.97 - 345 * 8, 2) and P.nilai_tier(60, 345, TIERS) == {}
assert P.faktor_loyal(0) == 1.0 and P.faktor_loyal(2) == 1.1 and P.faktor_loyal(99) == 1.25
assert P.pilih_sudut({"a": (50, 1), "b": (1, 50)}, random.Random(1)) == "a"
#  negosiasi
assert P.zopa(200, 307, 345)["ada_zona"] is False and P.zopa(340, 307, 345)["ada_zona"] is True
assert P.angka_presisi(337.8, True) == 338.0 and P.angka_presisi(337.8) == 337.5
assert P.tukar_isu(10)[0] == "jumlah lebih besar" and len(P.tukar_isu(0)) == 2
assert [P.langkah_konsesi(r, 100) for r in (1, 2, 3, 4)] == [50.0, 30.0, 15.0, 5.0]
assert P.balas_tanpa_belah_dua(300, 345, 307) == 333.75 and P.balas_tanpa_belah_dua(100, 345, 307) == 307.0
assert P.nibble("boleh free ongkir sekalian?") and not P.nibble("berapa harga") and P.pesaing("kedai lain lagi murah")
assert "12 jam" in P.batas_waktu_nyata(12)
#  closing
assert P.pilih_penutup(0, "PAID") == "jaga_sesudah" and P.pilih_penutup(0, "PAY_PENDING") == "mudahkan_bayar"
assert P.pilih_penutup(1, "QUOTE", "ragu", 1, True) == "isolasi_keberatan" and P.pilih_penutup(1, "QUOTE", "ragu") == "balikkan_risiko"
assert P.pilih_penutup(3, "QUOTE") == "asumtif" and P.pilih_penutup(1, "NEGOTIATE", ronde=2) == "ringkas" and P.pilih_penutup(0, "") == "uji_suhu"
assert set(P.PENUTUP) == {"asumtif", "pilihan_ganda", "ringkas", "uji_suhu", "isolasi_keberatan", "batas_waktu", "langkah_kecil", "balikkan_risiko", "mudahkan_bayar", "jaga_sesudah"}
a = P.arahan("kedai lain murah, boleh free ongkir?", "ragu", "NEGOTIATE", 1, 1, stok=10, laju_harian=2)
assert a["penutup"]["teknik"] == "isolasi_keberatan" and "pesaing" in a and "nibble" in a and "5 hari" in a["kelangkaan"] and "label" in a
print("PASS puncak: 30 ide (10 marketing, 10 negosiasi, 10 closing)")

