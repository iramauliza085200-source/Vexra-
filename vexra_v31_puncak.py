"""vexra_v31_puncak.py - 30 ide: 10 marketing, 10 negosiasi, 10 closing. Murni fungsi (tanpa DB/jaringan/LLM), tes: test_puncak.py
Semua keluaran berupa ARAHAN perilaku atau angka yang dihitung mesin; LLM tetap hanya boleh memakai fakta dari DATA.
Dasar data: Mason, Lee, Wiley & Ames 2013 (JESP 49:759): tawaran presisi menjadi jangkar lebih kuat; Loschelder dkk. 2016
(Psychological Science): presisi berlebih berbalik pada pembeli ahli -> presisi sedang untuk pembeli bale yang berpengalaman.
Faratin, Sierra & Jennings 1998: konsesi makin kecil dan berbasis perilaku lawan. Ireland & Henderson 2014: cermin awal, lalu fokus tugas.
Marketing: M1 sudut_pesan M2 kelangkaan_jujur M3 kebutuhan M4 hitung_balik_modal M5 beri_nilai_dulu M6 jadwal_sentuh M7 waktu_referral
 M8 nilai_tier M9 faktor_loyal M10 pilih_sudut
Negosiasi: N1 zopa N2 angka_presisi N3 tukar_isu N4 label_emosi N5 tanya_terkalibrasi N6 langkah_konsesi N7 balas_tanpa_belah_dua
 N8 nibble N9 batas_waktu_nyata N10 pesaing
Closing: C1-C10 PENUTUP + pilih_penutup (asumtif, pilihan_ganda, ringkas, uji_suhu, isolasi_keberatan, batas_waktu, langkah_kecil,
 balikkan_risiko, mudahkan_bayar, jaga_sesudah)"""

import math
import random
import re


#  ---------------- MARKETING ----------------
def sudut_pesan(segmen):  # M1
    return {"juara": "apresiasi dan akses awal stok baru", "setia": "hargai pesanan ulang, tunjukkan tier berikutnya",
            "berisiko": "tanya kendala dulu, bukan diskon", "baru": "bangun kepercayaan: kondisi jujur gred dan cara kerja",
            "tidur": "kabar stok yang relevan, satu kalimat"}.get(segmen, "bangun kepercayaan")


def kelangkaan_jujur(stok, rata_harian):  # M2: kelangkaan hanya bila benar (tanpa kelangkaan palsu)
    if stok <= 0 or rata_harian <= 0:
        return ""
    hari = stok / rata_harian
    return f"boleh sebut: stok {stok} unit, kira-kira {hari:.0f} hari pada laju jual sekarang" if hari <= 14 else ""


KEB = {"modal_kecil": r"modal (kecil|sikit|terbatas)|budget (rendah|kecil)|duit (sikit|terhad)|modal \d+ (je|jer|saja|aja)",
       "uji_pasar": r"uji pasar|test market|cuba dulu|coba dulu|baru mula|baru mulai",
       "reseller": r"jual semula|jual balik|reseller|dropship|kedai|lapak|stall|runcit",
       "cepat": r"cepat|segera|urgent|hari ini|esok|besok", "kualiti": r"kualiti|kualitas|bagus|elok|bersih|gred a",
       "harga": r"murah|mahal|diskaun|diskon|harga"}


def kebutuhan(text):  # M3
    return sorted(k for k, rx in KEB.items() if re.search(rx, (text or "").lower()))


def hitung_balik_modal(harga_beli_unit, harga_eceran_unit, qty):  # M4: hanya bila PELANGGAN yang menyebut harga eceran
    if harga_eceran_unit <= harga_beli_unit or qty < 1:
        return {}
    modal = harga_beli_unit * qty
    return {"modal_total": round(modal, 2), "laba_kotor_per_unit": round(harga_eceran_unit - harga_beli_unit, 2),
            "unit_terjual_untuk_balik_modal": math.ceil(modal / harga_eceran_unit)}


def beri_nilai_dulu(tahap):  # M5: timbal balik, bantu sebelum meminta
    return "" if tahap in ("PAY_PENDING", "PAID") else "beri satu informasi berguna yang benar (cara cek kondisi bale, cara hitung modal) sebelum meminta komitmen"


def jadwal_sentuh(n_tanpa_balas):  # M6: maksimal 3 sentuhan lalu berhenti (hormati pelanggan)
    return [24, 72, 168][n_tanpa_balas] if 0 <= n_tanpa_balas < 3 else None


def waktu_referral(hari_sejak_terima, puas):  # M7: puncak kepuasan setelah barang diterima
    return bool(puas) and 2 <= hari_sejak_terima <= 7


def nilai_tier(qty, harga, tiers):  # M8: hemat nyata ke tier berikutnya, tanpa janji tersembunyi
    def pct(q):
        return next((p for n, p in sorted(tiers, reverse=True) if q >= n), 0.0)

    nxt = next(((n, p) for n, p in sorted(tiers) if n > qty), None)
    if not nxt:
        return {}
    n, p = nxt
    skrg, nanti = harga * qty * (1 - pct(qty)), harga * n * (1 - p)
    return {"tambah_unit": n - qty, "tier": f"{n} unit {round(p * 100)}%", "biaya_tambahan": round(nanti - skrg, 2),
            "harga_per_unit_baru": round(harga * (1 - p), 2)}


def faktor_loyal(n_pesanan):  # M9: pelanggan ulang boleh dapat sedikit lebih banyak ruang, dibatasi 25%
    return round(1 + min(0.25, 0.05 * max(0, n_pesanan)), 2)


def pilih_sudut(stat, rng=None):  # M10: Thompson sampling antar sudut pesan {sudut: (menang, kalah)}
    r = rng or random
    return max(stat, key=lambda k: r.betavariate(stat[k][0] + 1, stat[k][1] + 1))


#  ---------------- NEGOSIASI ----------------
def zopa(bajet, lantai_unit, harga_unit, qty=1):  # N1
    atas = min(harga_unit, bajet / max(qty, 1))
    return {"ada_zona": atas >= lantai_unit, "bawah": round(lantai_unit, 2), "atas": round(atas, 2)}


def angka_presisi(x, ahli=False):  # N2: pembeli ahli: bulat ke RM1; pemula: presisi 0,5 (jangkar lebih kuat)
    return float(round(x)) if ahli else math.floor(x * 2) / 2


def tukar_isu(ruang_harga):  # N3: logrolling, urut dari paling murah bagi penjual
    isu = ["jumlah lebih besar", "bayar hari ini", "ambil sendiri (walk-in)", "uang muka"]
    return isu if ruang_harga > 0 else isu[:2]


def label_emosi(emosi):  # N4
    return {"ragu": "beri nama perasaannya ('kedengaran awak masih risau soal ...'), lalu diam sebentar",
            "marah": "akui kekecewaan tanpa membela diri", "bergegas": "akui waktunya terbatas, ringkas"}.get(emosi, "")


def tanya_terkalibrasi(isu="harga"):  # N5
    return f"ajukan satu pertanyaan terbuka tentang {isu} (apa/bagaimana), bukan ya/tidak"


def langkah_konsesi(ronde, ruang):  # N6: 50/30/15/5% dari ruang, makin kecil = sinyal mendekati batas
    return round(ruang * [0.50, 0.30, 0.15, 0.05][min(max(ronde, 1), 4) - 1], 2)


def balas_tanpa_belah_dua(tawar_pelanggan, tawar_kita, lantai):  # N7: bergerak 25% dari selisih, tidak pernah di bawah lantai
    return round(max(lantai, tawar_kita - 0.25 * max(0.0, tawar_kita - tawar_pelanggan)), 2)


def nibble(text):  # N8: permintaan kecil susulan setelah sepakat
    return bool(re.search(r"\b(free|percuma|gratis|bonus|tambah sikit|boleh (free|percuma)|sekalian)\b", (text or "").lower()))


def batas_waktu_nyata(jam_tahan):  # N9: hanya tenggat yang benar-benar dijalankan sistem
    return f"boleh sebut: stok ditahan {int(jam_tahan)} jam setelah invois; tidak ada tenggat lain"


def pesaing(text):  # N10
    return bool(re.search(r"kedai lain|tempat lain|supplier lain|pembekal lain|toko lain|di sana murah|sebelah", (text or "").lower()))


#  ---------------- CLOSING ----------------
PENUTUP = {
    "asumtif": "anggap setuju dan tanya detail praktis (alamat/cara hantar), bukan 'jadi ambil atau tidak'",
    "pilihan_ganda": "tawarkan dua opsi nyata dari DATA, keduanya berujung beli",
    "ringkas": "ulangi kesepakatan: gred, unit, total; lalu minta satu 'ya'",
    "uji_suhu": "tanya ringan seberapa cocok tawaran ini, tanpa menekan",
    "isolasi_keberatan": "tanya: kalau harga ini cocok, adakah hal lain yang menahan?",
    "batas_waktu": "sebut tenggat nyata penahanan stok, tanpa menekan",
    "langkah_kecil": "minta satu langkah terkecil berikutnya (jumlah unit)",
    "balikkan_risiko": "tunjukkan kondisi jujur gred dan kebijakan klaim yang tertulis; jangan menjanjikan hasil",
    "mudahkan_bayar": "berikan nominal tepat dan akun resmi (sistem menempel), satu langkah bayar",
    "jaga_sesudah": "setelah bayar: konfirmasi, kabari proses, jangan jual lagi hari itu",
}


def pilih_penutup(sinyal, tahap, emosi="netral", ronde=0, keberatan_harga=False):  # C1-C10
    if tahap == "PAID":
        return "jaga_sesudah"
    if tahap == "PAY_PENDING" or sinyal >= 4:
        return "mudahkan_bayar"
    if emosi == "ragu" and keberatan_harga:
        return "isolasi_keberatan"
    if emosi == "ragu":
        return "balikkan_risiko"
    if sinyal >= 3:
        return "asumtif"
    if ronde >= 2:
        return "ringkas"
    if sinyal == 2 or tahap == "QUOTE":
        return "pilihan_ganda"
    return "uji_suhu" if sinyal == 0 and tahap == "" else "langkah_kecil"


def arahan(text, emosi, tahap, ronde, sinyal, stok=0, laju_harian=0.0, n_pesanan=0, jam_tahan=12, ahli=True):
    """Kamus arahan untuk STRATEGI. Setiap kunci adalah perilaku, bukan angka yang boleh dikarang."""
    k = pilih_penutup(sinyal, tahap, emosi, ronde, keberatan_harga="harga" in kebutuhan(text))
    p = {"penutup": {"teknik": k, "cara": PENUTUP[k]}, "kebutuhan_terbaca": kebutuhan(text),
         "kelangkaan": kelangkaan_jujur(stok, laju_harian) or "dilarang menyebut kelangkaan", "nilai_dulu": beri_nilai_dulu(tahap),
         "faktor_pelanggan_ulang": faktor_loyal(n_pesanan), "tenggat": batas_waktu_nyata(jam_tahan),
         "konsesi_makin_kecil": "tiap konsesi lebih kecil dari sebelumnya dan ditukar komitmen (N3, N6)",
         "presisi_angka": "bulatkan ke RM1" if ahli else "boleh pakai kelipatan RM0,50"}
    if label_emosi(emosi):
        p["label"] = label_emosi(emosi)
    if pesaing(text):
        p["pesaing"] = "jangan menjelekkan; tanya apa yang dibandingkan (gred, kondisi, stok), lalu bandingkan nilai bukan harga saja"
    if nibble(text) and tahap in ("QUOTE", "NEGOTIATE", "PAY_PENDING"):
        p["nibble"] = "permintaan tambahan setelah sepakat: jawab 'bisa kalau ...' dan tukar dengan komitmen, jangan beri cuma-cuma"
    if ronde >= 1:
        p["tanya_terkalibrasi"] = tanya_terkalibrasi("harga")
    return p

