"""Tes pengerasan: blokir bertingkat, host, hash kata sandi."""
import os
import vexra_v31 as V
import vexra_v31_erp as erp

p = V.Perisai(batas=3, jendela=60, dasar=10)
for _ in range(3):
    p.gagal("a", 0)
assert p.terkunci("a", 9) and not p.terkunci("a", 11) and not p.terkunci("b", 0)
for _ in range(3):
    p.gagal("a", 20)
assert p.terkunci("a", 39)
os.environ["ALLOWED_HOSTS"] = "toko.example"
assert V.host_sah("toko.example:443") and not V.host_sah("jahat.example")
erp.user_set("uji", "kata-sandi-panjang-9x", "owner")
erp.v.sql("UPDATE erp_users SET pw=%s WHERE name='uji'", (erp._pbkdf2("kata-sandi-panjang-9x", erp.v.sql("SELECT salt FROM erp_users WHERE name='uji'").fetchone()[0]),))
assert erp.login("uji", "kata-sandi-panjang-9x")
assert erp.v.sql("SELECT pw FROM erp_users WHERE name='uji'").fetchone()[0].startswith("s1$")
print("PERISAI LULUS")

