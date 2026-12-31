"""Customer 360: identitas dari empat sumber, saran duplikat, gabung, pisah, linimasa, penyamaran. Butuh DATABASE_URL."""
import os, tempfile, time

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


vexra_app.susun()
tok = {}
for n, r in (("bos", "owner"), ("jual", "marketing")):
    erp.user_set(n, "sandi-uji-panjang-123", r)
    tok[n] = erp.login(n, "sandi-uji-panjang-123")


def panggil(_a, siapa="bos", **data):
    return erp.dispatch(_a, data, tok[siapa])


def ok(_a, siapa="bos", **data):
    s, r = panggil(_a, siapa, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


t = erp.TENANT
v.sql("INSERT INTO customers(tenant_id,buyer_id,optout) VALUES(%s,'60123456789',1)", (t,))
v.sql("INSERT INTO loy_anggota VALUES(%s,'0123456789','Ali','ya')", (t,))
v.sql("INSERT INTO kanal_pembeli VALUES(%s,'TOKO','1','TOKO:77','+60 12-345 6789')", (t,))
v.sql("INSERT INTO ar_faktur(tenant_id,nomor,pelanggan,mata_uang,asing,kurs,sisa_asing,sisa,tanggal,tempo) "
      "VALUES(%s,'INV-U','Ali Trading','MYR',5000,'1',5000,5000,'2026-12-01','2026-12-31')", (t,))
v.sql("INSERT INTO crm_msgs(tenant_id,channel,buyer_id,dir,kind,text,ts) VALUES(%s,'wa','60123456789','in','text','halo',%s)", (t, time.time()))

semua = ok("pelanggan_cari")
cek(len(semua) == 4, "empat identitas, empat profil, tanpa penggabungan otomatis")
dup = ok("pelanggan_duplikat")
cek(len(dup) == 1 and len(dup[0]["profil"].split(",")) == 3, "nomor sama (format beda) disarankan sebagai duplikat")
p = {x["identitas"].split()[0]: x["profil"] for x in semua}
g1 = ok("pelanggan_gabung", ke=p["chat"], dari=p["member"], alasan="nomor sama")["gabung_id"]
g2 = ok("pelanggan_gabung", ke=p["chat"], dari=p["so"], alasan="pemilik usaha")["gabung_id"]
prof = ok("pelanggan_profil", profil=p["chat"])
cek(len(prof["identitas"]) == 3 and prof["piutang_terbuka"] == 50.0, "profil menyatukan identitas dan piutang")
cek({x["jenis"] for x in prof["linimasa"]} == {"pesan", "faktur"}, "linimasa lintas sumber")
cek(prof["izin"] == [{"identitas": "60123456789", "pemasaran": "DITOLAK"}], "status penolakan pemasaran tampil")
samar = ok("pelanggan_profil", "jual", profil=p["chat"])
cek("60123456789" not in str(samar["identitas"]) + str(samar["izin"]), "nomor disamarkan untuk selain owner")
cek(panggil("pelanggan_pisah", "jual", gabung_id=g1)[0] == 403 and panggil("pelanggan_ekspor", "jual", profil=p["chat"])[0] == 403,
    "pisah dan ekspor khusus owner")
ok("pelanggan_pisah", gabung_id=g1)
cek(len(ok("pelanggan_profil", profil=p["member"])["identitas"]) == 1 and len(ok("pelanggan_profil", profil=p["chat"])["identitas"]) == 2,
    "pisah mengembalikan tepat identitas yang dipindah, gabungan lain tetap")
cek(panggil("pelanggan_pisah", gabung_id=g1)[0] == 400, "pisah dua kali ditolak")
g3 = ok("pelanggan_gabung", ke=p["toko"], dari=p["chat"], alasan="uji")["gabung_id"]
cek(panggil("pelanggan_pisah", gabung_id=g2)[0] == 400, "penggabungan lama tidak dibatalkan sebelum yang lebih baru")
ok("pelanggan_pisah", gabung_id=g3)
ok("pelanggan_pisah", gabung_id=g2)
cek(len(ok("pelanggan_cari")) == 4 and ok("pelanggan_ekspor", profil=p["so"])["piutang_terbuka"] == 50.0, "semua kembali utuh")
print("LULUS c360")

