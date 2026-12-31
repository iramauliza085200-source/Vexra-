"""Payroll dengan FIELD_KEY: angka tidak tersimpan polos dan hasilnya sama dengan hitungan polos."""
import base64
import os

os.environ["FIELD_KEY"] = base64.b64encode(b"k" * 32).decode()

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_gaji_sandi as G


def cek(syarat, apa):
    assert syarat, apa
    print("OK", apa)


erp.mfa_wajib = None
erp.user_set("bosg", "Sandi-Uji-bosg-9x", "owner", "")
tok = erp.dispatch("login", {"name": "bosg", "password": "Sandi-Uji-bosg-9x"}, "")[1]["token"]


def aksi(nama, **isi):
    kode, b = erp.dispatch(nama, isi, tok)
    assert kode == 200, (nama, b)
    return b["result"]


e = aksi("emp_add", name="Siti", role="staf", country="MY", salary=5500)["id"]
aksi("gaji_profil", emp=e, lahir="1990-01-01")
bulan = v.period()
aksi("gaji_tambah", emp=e, periode=bulan, jenis="BONUS", jumlah=1234, ket="bonus uji")
aksi("payroll", period=bulan)


def polos(t):
    return [r for r in v.sql(f"SELECT * FROM {t}").fetchall()
            if any(dict(r)[k] is not None for k in G.TABEL[t][1]) or not dict(r)["rahasia"]]


cek(not any(polos(t) for t in G.TABEL), "lima tabel: tidak ada angka polos")
slip = G.baca("payslips")[0]
cek(slip["gross"] == 673400 and slip["net"] == slip["gross"] - slip["ded"] and slip["ded"] > 0, "slip gaji benar")
cek(aksi("statutori_rincian", periode=bulan)[0]["name"] == "Siti", "rincian statutori terbaca")
jejak = str([tuple(r) for r in v.sql("SELECT * FROM audit_logs").fetchall()])
cek("5500" not in jejak and "1990-01-01" not in jejak, "jejak audit tanpa gaji dan tanggal lahir")

n = G.buka_semua()
cek(n == 5 and G.baca("employees")[0]["salary"] == 550000 and v.sql("SELECT salary FROM employees").fetchone()[0] == 550000, "rollback ke polos")
cek(G.segel_lama() == 5 and G.segel_lama() == 0, "baris lama disandikan sekali")
cek(G.baca("payslips")[0]["net"] == slip["net"], "nilai utuh sesudah bolak-balik")

v.sql("UPDATE payslips SET rahasia=(SELECT rahasia FROM employees LIMIT 1)")
try:
    G.baca("payslips")
    raise SystemExit("teks sandi pindahan diterima")
except ValueError:
    print("OK teks sandi dari baris lain ditolak")
print("GAJI SANDI LULUS")

