"""Impor CSV. Jalankan: python test_impor_data.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp

U = {"name": "ani", "role": "owner"}


def aksi(d):
    return erp.API["impor_csv"][1](d, U)


def cek(c, m):
    if not c:
        raise AssertionError(m)
    print("PASS", m)


def tolak(d, kata):
    try:
        aksi(d)
    except erp.Bad as e:
        cek(kata in str(e), f"ditolak: {kata}")
        return
    raise AssertionError(f"harus ditolak: {kata}")


def n(tabel):
    return v.sql(f"SELECT COUNT(*) FROM {tabel}").fetchone()[0]


k = "name,role,country,salary\nAli,staf,MY,2000\nSiti,kasir,MY,1800\n"
cek(aksi({"jenis": "karyawan", "csv": k})["disimpan"] is False and n("employees") == 0, "periksa saja tidak menyimpan")
aksi({"jenis": "karyawan", "csv": "\ufeff" + k.replace(",", ";"), "jalankan": "ya"})
cek(n("employees") == 2, "BOM dan titik koma (ekspor Excel) diterima")
tolak({"jenis": "karyawan", "csv": k + "Budi,staf,MY,abc\n", "jalankan": "ya"}, "baris 4")
cek(n("employees") == 2, "satu baris salah membatalkan semuanya")
tolak({"jenis": "karyawan", "csv": "name,gaji\nx,1\n"}, "baris judul")
tolak({"jenis": "kontak", "csv": "phone,country,consent\n60123456789,MY,ya\n", "jalankan": "ya"}, "persetujuan")
aksi({"jenis": "kontak", "csv": "phone,country,name\n60123456789,MY,Ali\n", "jalankan": "ya"})
cek(n("contacts") == 1, "kontak masuk")
s = "akun,debit,kredit\n1000,5000,\n3000,,5000\n"
tolak({"jenis": "saldo_awal", "csv": "akun,debit,kredit\n2000,,10\n1000,10,\n"}, "modulnya")
tolak({"jenis": "saldo_awal", "csv": "akun,debit,kredit\n1000,10,\n3000,,9\n"}, "tidak seimbang")
aksi({"jenis": "saldo_awal", "csv": s, "jalankan": "ya"})
cek(erp.balances()["1000"] == 500000, "saldo awal dibukukan")
tolak({"jenis": "saldo_awal", "csv": s, "jalankan": "ya"}, "sudah pernah")

#  Excel .xlsx: aturan sama dengan CSV
import base64
import io
import zipfile


def xlsx(baris):
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rows = "".join(
        f'<row r="{i}">' + "".join(
            f'<c r="{"ABCD"[j]}{i}"><v>{x}</v></c>' if isinstance(x, (int, float))
            else f'<c r="{"ABCD"[j]}{i}" t="inlineStr"><is><t>{x}</t></is></c>'
            for j, x in enumerate(r)) + "</row>"
        for i, r in enumerate(baris, 1))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>{rows}</sheetData></worksheet>')
    return base64.b64encode(b.getvalue()).decode()


g = next(iter(v.GRADES))
awal = v.stock_of(erp.TENANT, g)
x = xlsx([["grade", "qty", "reason"], [g, 5.0, "opname"]])
cek(aksi({"jenis": "stok", "xlsx": x})["disimpan"] is False and v.stock_of(erp.TENANT, g) == awal, "xlsx periksa saja")
aksi({"jenis": "stok", "xlsx": x, "jalankan": "ya"})
cek(v.stock_of(erp.TENANT, g) == awal + 5, "stok massal dari xlsx masuk")
tolak({"jenis": "stok", "xlsx": xlsx([["grade", "qty", "reason"], [g, 1, "a"], [g, -999999, "b"]]), "jalankan": "ya"}, "")
cek(v.stock_of(erp.TENANT, g) == awal + 5, "satu baris salah membatalkan seluruh xlsx")
tolak({"jenis": "stok", "xlsx": "bukan-excel"}, "tidak sah")

print("\nSEMUA TES IMPOR LULUS")

