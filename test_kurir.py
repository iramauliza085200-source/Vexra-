"""Surat jalan -> AWB -> webhook -> setoran COD -> buku besar. Butuh DATABASE_URL."""
import json
import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  KURIR_SIM_SECRET="rahasia-sim", KURIR_NV_SECRET="rahasia-nv")

from fastapi.testclient import TestClient

import vexra_app
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_kurir as kurir


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def panggil(_a, **data):
    return erp.dispatch(_a, data, tok)


def ok(_a, **data):
    s, r = panggil(_a, **data)
    assert s == 200, (_a, s, r)
    return r["result"]


def tolak(pesan, _a, **data):
    s, r = panggil(_a, **data)
    cek(s != 200, f"{pesan}: {r}")


erp.opening_stock()
g = sorted(v.GRADES)[0]
c = TestClient(vexra_app.susun())


def jual(pelanggan="Toko Uji"):
    so = ok("so_buat", pelanggan=pelanggan, barang=f"{g}:1:100.00")["nomor"]
    kurir.piutang.plafon(pelanggan, 10_000_000, "bos")
    ok("so_konfirmasi", nomor=so)
    return ok("so_kirim", nomor=so, grade=g, qty=1, ref="uji:" + so)


def sisa(faktur):
    return v.sql("SELECT sisa_asing FROM ar_faktur WHERE tenant_id=%s AND nomor=%s", (erp.TENANT, faktur)).fetchone()[0]


def saldo(akun):
    return v.sql("SELECT COALESCE(SUM(debit-credit),0) FROM gl_lines WHERE account=%s", (akun,)).fetchone()[0]


a = jual()
r = ok("awb_buat", surat_jalan=a["surat_jalan"], kurir="SIMULATOR", cod="ya")
cek(r["cod"] * 100 == sisa(a["faktur"]), "COD = sisa faktur")
cek(ok("awb_buat", surat_jalan=a["surat_jalan"], kurir="SIMULATOR", cod="ya")["awb"] == r["awb"], "awb_buat idempoten")
tolak("setoran sebelum terkirim ditolak", "cod_setor", kurir="SIMULATOR", ref="X", bank=str(r["cod"] - 5),
      baris=f"{r['awb']},{r['cod']},5")

badan = json.dumps({"tracking_id": r["awb"], "event": "Delivered, Received by Customer"}).encode()
kepala = {"x-ninjavan-hmac-sha256": "salah"}
cek(c.post("/kurir/SIMULATOR", content=badan, headers=kepala).status_code == 401, "tanda tangan salah ditolak")
ok("kurir_sim_maju", surat_jalan=a["surat_jalan"], peristiwa="On Vehicle for Delivery")
tolak("paket bergerak tidak bisa dibatalkan", "awb_batal", surat_jalan=a["surat_jalan"])
kepala = {"x-ninjavan-hmac-sha256": kurir.tanda("SIMULATOR", badan)}
for _ in range(2):
    cek(c.post("/kurir/SIMULATOR", content=badan, headers=kepala).status_code == 200, "webhook sah diterima")
st = ok("kurir_sim_maju", surat_jalan=a["surat_jalan"], peristiwa="On Vehicle for Delivery")["status"]
cek(st == "TERKIRIM", "status akhir tidak mundur")
cek(ok("cod_belum")[0]["awb"] == r["awb"], "COD belum disetor terlihat")

tolak("selisih bank ditolak", "cod_setor", kurir="SIMULATOR", ref="S1", bank=str(r["cod"]), baris=f"{r['awb']},{r['cod']},5")
bank0, beban0 = saldo("1000"), saldo("5100")
data = dict(kurir="SIMULATOR", ref="S1", bank=str(r["cod"] - 5), baris=f"{r['awb']},{r['cod']},5")
ok("cod_setor", **data)
cek(sisa(a["faktur"]) == 0, "faktur lunas")
cek(saldo("1000") - bank0 == round(r["cod"] * 100) - 500, "bank bertambah bersih")
cek(saldo("5100") - beban0 == 500, "biaya kurir dibukukan")
cek(ok("cod_setor", **data)["ulang"] is True and saldo("5100") - beban0 == 500, "setoran ulang tidak membukukan lagi")
tolak("ref sama isi beda ditolak", "cod_setor", **{**data, "tanggal": "2020-01-01"})

#  webhook mendahului penyimpanan AWB (kurir manual dipakai untuk meniru nomor yang sudah diketahui)
b = jual("Toko Dua")
kurir._catat("MANUAL", "JT123", "TERKIRIM", 2_000_000_000, "awal")
ok("awb_buat", surat_jalan=b["surat_jalan"], kurir="MANUAL", ekspedisi="J&T", awb="jt123")
cek(ok("awb_daftar")[0]["status"] == "TERKIRIM", "peristiwa dini diterapkan")

e = jual("Toko Tiga")
ok("awb_buat", surat_jalan=e["surat_jalan"], kurir="SIMULATOR", cod="ya")
ok("kurir_sim_maju", surat_jalan=e["surat_jalan"], peristiwa="Delivery Exception, Return to Sender Initiated")
cek(ok("kurir_sim_maju", surat_jalan=e["surat_jalan"], peristiwa="Delivered, Received by Customer")["status"]
    == "RETUR_JALAN", "paket retur tidak berubah jadi terkirim")
ok("kurir_sim_maju", surat_jalan=e["surat_jalan"], peristiwa="Returned to Sender")
cek(sisa(e["faktur"]) > 0, "retur tidak melunasi faktur")

f = jual("Toko Empat")
ok("awb_buat", surat_jalan=f["surat_jalan"], kurir="SIMULATOR")
v.sql("UPDATE kurir_kiriman SET dibuat=0 WHERE surat_jalan=%s", (f["surat_jalan"],))
cek(kurir.periksa_macet() == 1, "paket macet terdeteksi")
ok("awb_batal", surat_jalan=f["surat_jalan"])
cek(ok("awb_buat", surat_jalan=f["surat_jalan"], kurir="SIMULATOR")["status"] == "DIBUAT", "pesan ulang sesudah batal")

cek(0 < kurir.wilson_bawah(1, 1) < 0.25 and kurir.wilson_bawah(0, 0) == 0, "Wilson: 1 dari 1 tidak dianggap sempurna")
rapor = {(x["kurir"], x["jenis"]): x for x in ok("kurir_rapor")}
cek(rapor[("SIMULATOR", "COD")]["selesai"] == 2 and rapor[("SIMULATOR", "COD")]["retur"] == 1, "rapor per jenis")

#  Ninja Van: pemesanan lewat adaptor dengan jaringan tiruan, tanda tangan webhook sesuai dokumen
os.environ["KURIR_NV_PENGIRIM"] = json.dumps({"name": "Gudang"})
terkirim = []
kurir._nv = lambda m, j, b=None: terkirim.append((m, j, b)) or {"tracking_number": "NVMY1"}
h = jual("Toko Lima")
ok("awb_buat", surat_jalan=h["surat_jalan"], kurir="NINJAVAN", cod="ya", nama="Ali", telp="0123", alamat="Jalan 1",
   kota="KL", poskod="50000", berat_kg="1.5")
m, j, muatan = terkirim[0]
cek((m, j) == ("POST", "/4.2/orders") and muatan["parcel_job"]["cash_on_delivery"] == 100.0, "muatan Ninja Van")
badan = json.dumps({"tracking_id": "NVMY1", "status": "Picked Up, In Transit to Origin Hub"}).encode()
cek(kurir.terima("NINJAVAN", {"x-ninjavan-hmac-sha256": kurir.tanda("NINJAVAN", badan)}, badan) == 200, "webhook NV")
cek(ok("awb_daftar")[0]["status"] == "DIJEMPUT", "status NV dipetakan")
#  picking wave: batal mengembalikan wave, ongkir sekali, COD ditolak
v.sql("INSERT INTO wms_picking_waves(tenant_id,lokasi,kode,qty,status) VALUES(%s,'R1',%s,1,'DIAMBIL')", (erp.TENANT, g))
w = v.sql("SELECT MAX(id) FROM wms_picking_waves").fetchone()[0]


def status_wave():
    return v.sql("SELECT status FROM wms_picking_waves WHERE id=%s", (w,)).fetchone()[0]


tolak("wave tanpa faktur tidak bisa COD", "awb_buat", wave=w, kurir="SIMULATOR", cod="ya")
ok("awb_buat", wave=w, kurir="SIMULATOR")
cek(status_wave() == "DIKIRIM", "wave ditandai dikirim")
ok("awb_batal", wave=w)
cek(status_wave() == "DIAMBIL", "batal mengembalikan wave")
tolak("COD terkirim tidak bisa dibayar ongkir terpisah", "ongkir_bayar", surat_jalan=a["surat_jalan"])
tolak("ongkir retur nol ditolak", "ongkir_bayar", surat_jalan=e["surat_jalan"])
b0 = saldo("5100")
ok("ongkir_bayar", surat_jalan=e["surat_jalan"], jumlah="7")
tolak("ongkir tidak dua kali", "ongkir_bayar", surat_jalan=e["surat_jalan"], jumlah="7")
cek(saldo("5100") - b0 == 700, "ongkir retur masuk 5100 sekali")

#  pindah data TMS lama, termasuk resi kembar
v._db.executescript("CREATE TABLE tms_shipments(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, wave BIGINT NOT NULL, "
                    "kurir TEXT NOT NULL, resi TEXT NOT NULL, ongkir BIGINT NOT NULL, status TEXT NOT NULL);")
for wv, st in ((901, "TIBA"), (902, "JALAN")):
    v.sql("INSERT INTO tms_shipments(tenant_id,wave,kurir,resi,ongkir,status) VALUES(%s,%s,'Pos','lama1',500,%s)",
          (erp.TENANT, wv, st))
cek(kurir.pindah_tms() == 2 and kurir.pindah_tms() == 0, "TMS lama dipindah sekali")
pindah = {x["surat_jalan"]: x for x in ok("awb_daftar")}
cek(pindah["WAVE-901"]["status"] == "TERKIRIM" and pindah["WAVE-901"]["ongkir_ref"].startswith("tms:"), "yang tiba tetap lunas")
cek(pindah["WAVE-902"]["status"] == "JALAN" and pindah["WAVE-902"]["awb"] != pindah["WAVE-901"]["awb"], "resi kembar dipisah")
tolak("ongkir lama tidak dibukukan ulang", "ongkir_bayar", wave=901)
print("SEMUA LULUS")

