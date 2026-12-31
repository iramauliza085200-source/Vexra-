"""File CP39 dari payroll nyata; posisi kolom menurut Exhibit 5 LHDN. Butuh DATABASE_URL."""

import base64
import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"),
                  FIELD_KEY=base64.b64encode(os.urandom(32)).decode())

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


U = {"name": "bos", "role": "owner"}


def aksi(nama, **x):
    return erp.jalankan(nama, x, U)


def tolak(nama, kata, **x):
    try:
        aksi(nama, **x)
    except erp.Bad as e:
        return cek(kata in str(e), f"ditolak: {e}")
    raise AssertionError(f"harus ditolak: {kata}")


emp = aksi("emp_add", name="Ali bin Abu", role="staf", country="MY", salary="30000")["id"]
aksi("gaji_profil", emp=emp, lahir="1990-01-01")
erp.payroll("2026-11", "bos")
kirim = dict(periode="2026-11", majikan_hq="8909151", majikan="8909151")
tolak("pcb_cp39", "identitas", **kirim)
tolak("gaji_id_pajak", "minimal satu", emp=emp)
aksi("gaji_id_pajak", emp=emp, no_cukai="53136708", ic_baru="530706015641", no_pekerja="AB012283")
cek(v.sql("SELECT ic_baru FROM hr_id_pajak").fetchone()[0] is None, "identitas tersimpan tersandi")
r = aksi("pcb_cp39", **kirim)
h, b = r["teks"].split("\r\n")[:2]
pcb = int(round(r["total_pcb"] * 100))
cek(pcb > 0 and aksi("statutori_rincian", periode="2026-11")[0]["pcb"] == r["total_pcb"], "angka sama dengan payroll")
cek(len(h) == 57 and len(b) == 136, f"panjang rekaman {len(h)} {len(b)}")
cek(r["nama"] == "000890915111_2026.txt", r["nama"])
cek(h == "H00089091510008909151202611" + str(pcb).zfill(10) + "00001" + "0" * 15, "header")
cek(b[1:12] == "00531367080" and b[12:72].rstrip() == "ALI BIN ABU" and b[84:96] == "530706015641", "identitas pada posisinya")
cek(b[110:118] == str(pcb).zfill(8) and b[118:126] == "0" * 8 and b[126:] == "AB012283  ", "jumlah dan nomor pekerja")
tolak("pcb_cp39", "tidak ada PCB", **{**kirim, "periode": "2026-10"})

#  EA: angka setahun sama dengan slip dan CP39; kode formulir sengaja kosong
import vexra_v31_statutori as st

e = aksi("gaji_ea", tahun=2026, majikan="8909151")
k = e["karyawan"][0]
slip = erp.gaji.baca("payslips", "WHERE period=%s", ("2026-11",))[0]
cek(e["draf"] and not any(st.KODE_EA.values()) and "BUKAN C.P.8A" in e["teks"], "ditandai draf selama kode kosong")
cek(k["jumlah_kasar"] == erp.rm(int(slip["gross"])) and k["pcb"] == r["total_pcb"], "sama dengan slip gaji dan CP39")
cek(k["no_cukai"] == "53136708" and k["cp38"] == "" and not k["perlu_diperiksa"], str(k))
tolak("gaji_ea", "tidak ada slip", tahun=2025, majikan="8909151")
print("LULUS cp39")

