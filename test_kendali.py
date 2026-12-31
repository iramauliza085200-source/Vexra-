"""Vexra Kendali dari ujung ke ujung: mandat, henti, kembar antrean, bukti. Butuh DATABASE_URL dan VEXRA_DEV=1."""

import json
import os

os.environ.update(VEXRA_DEV="1", VEXRA_LOG_SEED="11" * 32)

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
from vexra_v31_verifikasi_bukti import periksa


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


for n, r in (("bos", "owner"), ("uang", "finance")):
    erp.user_set(n, "sandi-uji-panjang-123", r)
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang")}


def jalan(_a, siapa="bos", **data):
    return erp.dispatch(_a, data, tok[siapa])


def ok(_a, siapa="bos", **data):
    s, r = jalan(_a, siapa, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


G = next(iter(v.GRADES))


def po(qty, harga="10", siapa="robot"):
    return ok("agen_ajukan", siapa, aksi="po_new", data={"grade": G, "qty": qty, "unit_cost": harga, "supplier": "Pemasok Uji"})


erp.post(erp.today(), "modal", [("1000", 100_000_00, 0), ("3000", 0, 100_000_00)], "modal:uji", "bos")
tok["robot"] = ok("agen_daftarkan", agen="robot", kas_minimum="90000")["kunci"]
cek(jalan("agen_daftarkan", agen="bos")[0] == 400, "akun manusia tidak bisa dijadikan agen")
cek(po(1)["status"] == "DITOLAK", "tanpa mandat ditolak")
ok("agen_mandat", agen="robot", aksi="po_new", otomatis="5000", maksimum="20000", harian="30000")
cek(jalan("agen_mandat", agen="robot", aksi="decide", otomatis="1", maksimum="1", harian="1")[0] == 400, "decide tidak bisa dimandatkan")
for aksi in ("po_new", "alur_putus", "report"):
    cek(jalan(aksi, "robot")[0] == 403, f"agen tidak bisa memanggil {aksi} langsung")
cek(po(100)["status"] == "DIJALANKAN" and v.sql("SELECT COUNT(*) FROM pos").fetchone()[0] == 1, "di bawah batas langsung jalan")
r = po(600)
cek(r["status"] == "MENUNGGU" and r["alasan"] == "di atas batas otomatis", "di atas batas otomatis menunggu manusia")
cek(po(2500)["status"] == "DITOLAK", "di atas batas keras ditolak")
r2 = po(450)
cek(r2["status"] == "DIJALANKAN", "4500 masih otomatis")
r3 = po(480)
cek(r3["status"] == "MENUNGGU" and "lantai" in r3["alasan"], "kas tersedia (dikurangi komitmen PO) di bawah lantai")
cek(v.sql("SELECT COUNT(*) FROM pos").fetchone()[0] == 2, "simulasi tidak meninggalkan PO")

#  kembar: seluruh antrean sekaligus, tanpa bekas
k = ok("kembar_antrean")
cek(len(k["baris"]) == 2 and all(b["bisa"] for b in k["baris"]), "dua pengajuan bisa dijalankan berurutan")
cek(v.sql("SELECT COUNT(*) FROM pos").fetchone()[0] == 2, "kembar tidak menyimpan apa pun")
ok("agen_mandat", agen="robot", aksi="po_new", otomatis="5000", maksimum="12000", harian="12000")
k = ok("kembar_antrean")
cek([b["bisa"] for b in k["baris"]] == [True, False] and "anggaran" in k["baris"][1]["alasan"],
    "kembar menunjukkan pengajuan kedua gagal setelah yang pertama")

#  tombol henti berlaku juga bagi pengajuan yang sudah menunggu
ok("agen_henti", agen="*")
cek(po(1)["status"] == "DITOLAK", "henti semua: permintaan baru ditolak")
s, galat = jalan("alur_putus", id=r["pengajuan"], keputusan="DISETUJUI")
cek(s == 400 and "dihentikan" in galat["error"], "henti semua: persetujuan lama tidak bisa dijalankan")
ok("agen_henti", agen="*", aktif="ya")
cek(ok("alur_putus", id=r["pengajuan"], keputusan="DISETUJUI")["status"] == "DIJALANKAN", "hidup lagi: disetujui lalu jalan")
panel = ok("agen_panel")
cek([p["terpakai"] for p in panel if p["agen"] == "robot"] == [11500.0], "anggaran harian mencatat 1000 + 4500 + 6000")

#  bukti
cek(jalan("kendali_bukti", nomor=1)[0] == 400, "belum disegel")
kunci = ok("kendali_segel")["kunci_publik"]
po(1)
ok("kendali_segel")
paket = json.loads(ok("kendali_bukti", nomor=2)["teks"])
cek(periksa(paket, kunci) and "note_lama" in paket, "bukti sah di luar server, termasuk konsistensi dua segel")
cek(not periksa(dict(paket, catatan=paket["catatan"].replace('"DIJALANKAN"', '"DITOLAK"').replace('"status"', '"Status"')), kunci),
    "catatan diubah: tidak sah")
cek(not periksa(paket, "22" * 32), "kunci lain: tidak sah")
v.sql("UPDATE kdl_keputusan SET catatan=catatan||' ' WHERE n=1")
s, galat = jalan("kendali_segel")
cek(s == 400 and "RUSAK" in galat["error"], "catatan lama diubah di database: segel ditolak")
cek(v.audit_verify(), "rantai audit tetap utuh")
print("\nSEMUA TES KENDALI LULUS")

