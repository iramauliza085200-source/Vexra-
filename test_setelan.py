"""python test_setelan.py (tanpa DB/jaringan): validasi setelan web dan penerapannya ke konfigurasi bot."""
from types import SimpleNamespace as N
import vexra_v31_setelan as S

assert S.urai_tier("10:3, 25:6, 50:9") == ((50, 0.09), (25, 0.06), (10, 0.03))
for salah in ("10:3,25:2", "1:3", "10:40", "abc", "10:3,10:4"):
    try:
        S.urai_tier(salah)
        raise SystemExit("harus gagal: " + salah)
    except ValueError:
        pass
s = S.bersih({"nama_perusahaan": "Kedai Maju", "alamat_kedai": "No 5, Jalan Mawar, KL", "bank_rekening": "1234-5678 90", "bank_nama": "Maybank",
              "wa_admin": "60123456789, 60111222333", "tg_admin": "111", "tg_token": "123456:" + "A" * 30, "tg_secret": "r" * 20,
              "kurir_aktif": "walk_in,jnt", "ongkir_jnt": "15,5", "ongkir_walkin": "0", "tier": "5:2,20:5", "lantai_pct": "8", "xyz": "diabaikan"})
assert s["bank_rekening"] == "1234567890" and s["ongkir_jnt"] == 15.5 and s["kurir_aktif"] == ["jnt", "walk_in"] and s["lantai_pct"] == 0.08 and "xyz" not in s
assert S.bersih({"nama_perusahaan": ""}, s)["nama_perusahaan"] == "Kedai Maju"          # kosong = pertahankan
assert "nama_perusahaan" not in S.bersih({"nama_perusahaan": "HAPUS"}, s)               # HAPUS = kembali ke env
for salah in ({"bank_rekening": "12"}, {"tg_token": "x"}, {"kurir_aktif": "kapal"}, {"ongkir_jnt": "-1"}, {"wa_admin": "abc"}, {"tg_secret": "pendek"}):
    try:
        S.bersih(salah)
        raise SystemExit("harus gagal: " + str(salah))
    except ValueError:
        pass
t = S.topeng(s)
assert t["tg_token"] == "tersimpan (..." + "A" * 4 + ")" and t["wa_token"] == "belum diisi" and "A" * 30 not in str(t) and t["tier"] == "5:2,20:5"
v = N(ADMINS={"60100"}, TIERS=((50, .09), (25, .06), (10, .03)), COMPANY="Toko Anda", AGENT="Asisten", WALKIN="", BANK_ACCT="", BANK_NAME="Bank",
      BANK_HOLDER="Toko Anda", WA_PHONE="", WA_TOKEN="", TG=N(AWALAN="tg_", OVERRIDE={}))
PETA = dict(company="COMPANY", agent="AGENT", walkin="WALKIN", bank_acct="BANK_ACCT", bank_name="BANK_NAME", bank_holder="BANK_HOLDER",
            wa_phone="WA_PHONE", wa_token="WA_TOKEN", tiers="TIERS", kurir_ongkir="KURIR_ONGKIR", kurir_nonaktif="KURIR_NONAKTIF")
v.pasang_setelan = lambda **k: v.__dict__.update({PETA[a]: b for a, b in k.items()})  # pengganti base.pasang_setelan
S.terapkan(v, {})
assert v.COMPANY == "Toko Anda" and v.TIERS[0][0] == 50 and v.KURIR_ONGKIR == {} and v.KURIR_NONAKTIF == set()
S.terapkan(v, s)
assert v.COMPANY == "Kedai Maju" and v.WALKIN.startswith("No 5") and v.BANK_ACCT == "1234567890" and v.BANK_HOLDER == "Kedai Maju"
assert v.ADMINS == {"60100", "60123456789", "60111222333", "tg_111"} and v.TIERS == ((20, 0.05), (5, 0.02))
assert v.KURIR_ONGKIR == {"WALK_IN": 0.0, "LONG_HAUL_JNT": 15.5} and v.KURIR_NONAKTIF == {"SHORT_LALAMOVE"} and v.TG.OVERRIDE["rahasia"] == "r" * 20
S.terapkan(v, {})  # hapus semua -> kembali ke nilai awal env
assert v.COMPANY == "Toko Anda" and v.ADMINS == {"60100"} and v.TG.OVERRIDE == {} and v.WALKIN == ""
#  penulis asli: base memegang nilainya, dan setelan tidak menulis atribut modul lain
import vexra_v31_base as B
B.pasang_setelan(company="X", agent="Y", walkin="W", bank_acct="1", bank_name="N", bank_holder="H", wa_phone="p", wa_token="t",
                 tiers=[(10, 0.03)], kurir_ongkir={"WALK_IN": 1.0}, kurir_nonaktif={"JNT"})
assert B.COMPANY == "X" and B.TIERS == ((10, 0.03),) and B.KURIR_ONGKIR == {"WALK_IN": 1.0} and B.KURIR_NONAKTIF == {"JNT"}
print("PASS setelan: validasi, topeng rahasia, penerapan, kembali ke env")

