"""python test_manusiawi.py (tanpa internet/DB). Bug nyata dari tangkapan layar Telegram 20 Des 2026 dijadikan kasus uji."""
import calendar
import vexra_v31_manusiawi as W

TIERS = ((50, 0.09), (25, 0.06), (10, 0.03))
KAT = {"A": {"price": 350.0, "stok": 30}, "B": {"price": 180.0, "stok": 40}, "C": {"price": 90.0, "stok": 100}}
#  1. bug: modal 200 dan Gred A 350 -> bot lama bilang "boleh beli 1 unit"
assert W.parse_budget("Modal saya 200 je Ade bale ape je bos") == 200.0
assert W.parse_budget("budget rm1.5k") == 1500.0 and W.parse_budget("harga berapa?") is None and W.parse_budget("ada 5 bale?") is None
m = W.mampu_beli(200, KAT, TIERS)
assert m["A"]["maks_unit"] == 0 and m["A"]["kurang_untuk_1"] == 150.0 and m["B"]["maks_unit"] == 1 and m["C"]["maks_unit"] == 2
assert "salah" in W.periksa_klaim("Modal 200 RM. Kalau gred A harga 350/unit, jadi boleh beli 1 unit sahaja.", TIERS, m)
assert W.periksa_klaim("Gred C boleh beli 2 unit dengan modal awak.", TIERS, m) == ""
#  2. bug: pasangan diskon tergeser (5 unit 3%, 10 unit 6%, 25 unit 9%) lolos pemeriksa himpunan angka
bohong = "Kalau beli 5 unit, dapat 3% diskon. Kalau 10 unit, dapat 6% diskon. Kalau 25 unit, dapat 9% diskon."
assert "pasangan" in W.periksa_klaim(bohong, TIERS)
assert W.periksa_klaim("Kalau 10 unit dapat 3% diskaun, 25 unit 6%, 50 unit 9%.", TIERS) == ""
#  3. gaya: formal dibalas formal, santai dibalas santai, slang berat terdeteksi
f = W.gaya_dna(["Selamat petang. Saya ingin bertanya harga bale, terima kasih."])
s = W.gaya_dna(["Modal saya 200 je Ade bale ape je bos", "gred a boleh kurang lagi ke bos"])
assert f["registri"] == "formal" and f["diri"] == "saya" and s["registri"] in ("santai", "slang_berat") and s["sapaan"] == "bos"
assert W.selaraskan("Anda boleh tak hendak sahaja", {"registri": "santai"}) == "Awak boleh tak nak je"
assert W.selaraskan("Awak nak ambil je? Tak apa.", {"registri": "formal"}) == "Anda hendak ambil sahaja? Tidak apa."
assert W.selaraskan("Harga RM350, 10 unit 3%", {"registri": "formal"}) == "Harga RM350, 10 unit 3%"
assert W.kekuatan_cermin(2) == 1.0 and W.kekuatan_cermin(9) == 0.75
#  4. ide lain
assert W.norm_slang("ape harga mcm ni") == "apa harga macam ni"
assert W.opsi_sesuai_bajet(m, 200)[0]["produk"] == "B" and W.tukar_konsesi(1) != W.tukar_konsesi(3)
assert W.sinyal_beli("ok saya nak bayar, bagi akaun") >= 2 and W.sinyal_beli("hmm") == 0
assert "dilarang" in W.bukti_sosial(2) and "12" in W.bukti_sosial(12)
assert W.terlalu_mirip("Harga satu bale RM350 ya", ["Harga satu bale RM350 ya."]) and not W.terlalu_mirip("Boleh, saya hitung dulu", ["Harga RM350"])
assert all(len(x.split()) <= 12 for x in W.pecah_gelembung("Satu dua tiga empat lima. Enam tujuh delapan sembilan sepuluh. Sebelas dua belas.", 8))
assert W.jeda_mengetik("a " * 100) == 3.5 and W.jeda_mengetik("ok", {"registri": "santai"}) < 1.0
assert W.ingat_fakta("modal 200 nak 3 bale gred b esok") == {"bajet": 200.0, "qty": 3, "gred": "B", "tenggat": "dekat"}
t = calendar.timegm((2026, 12, 20, 3, 0, 0)) - 8 * 3600  # 03:00 MYT
assert W.mode_malam(t) and not W.mode_malam(t + 8 * 3600) and W.jam_aktif([t, t + 60, t + 120]) == 3
assert "lantai" in W.selamatkan_deal(200, 350) and W.selamatkan_deal(400, 350) == ""
a = W.arahan("Modal saya 200 je bos", [], m, 200.0, "", 0, t, 3, "ragu")
assert a["bajet_gred_tak_cukup"] == ["A"] and a["opsi_sesuai_bajet"][0]["produk"] == "B" and "dilarang" in a["bukti_sosial"] and "malam" in a
print("PASS manusiawi: 20 ide + bug uang/diskon/gaya")

