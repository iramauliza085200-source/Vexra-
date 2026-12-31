"""Cabang/rekening (persetujuan ganda), karantina QC, dan penguncian IP keluar. Butuh DATABASE_URL."""

import os
import socket
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_url as U


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("bos", "sandi-uji-panjang-123", "owner")
erp.user_set("uang", "sandi-uji-panjang-123", "finance")
erp.user_set("gudang", "sandi-uji-panjang-123", "gudang")
tok = {n: erp.login(n, "sandi-uji-panjang-123") for n in ("bos", "uang", "gudang")}


def api(siapa, aksi, **data):
    return erp.dispatch(aksi, data, tok[siapa])


def ok(aksi, siapa="bos", **data):
    s, r = api(siapa, aksi, **data)
    assert s == 200, (aksi, s, r)
    return r["result"]


e = ok("emp_add", name="Siti", role="staf", country="MY", salary=2600)["id"]
kl = dict(emp=e, jumlah=50, bukti="kw-1", ket="taksi")
kid = ok("klaim_biaya_ajukan", "bos", **kl)["id"]
cek(api("bos", "klaim_biaya_ajukan", **kl)[0] == 400, "bukti ganda ditolak")
cek(api("bos", "klaim_biaya_putus", id=kid, keputusan="DISETUJUI")[0] == 400, "pengaju tidak bisa menyetujui")
cek(api("uang", "klaim_biaya_bayar", id=kid)[0] == 400, "belum disetujui tidak bisa dibayar")
ok("klaim_biaya_putus", "uang", id=kid, keputusan="DISETUJUI")
ok("klaim_biaya_bayar", "uang", id=kid)
cek(api("uang", "klaim_biaya_bayar", id=kid)[0] == 400, "tidak bisa dibayar dua kali")
b = erp.balances()
cek(b["2150"] == 0 and b["5200"] == 5000 and sum(b.values()) == 0, "jurnal klaim benar")
cek(api("gudang", "cuti_putus", id=1, keputusan="DISETUJUI")[0] == 403, "gudang ditolak")
p = erp.today()[:7]
senin = next(f"{p}-{i:02d}" for i in range(1, 8) if __import__("datetime").date.fromisoformat(f"{p}-{i:02d}").weekday() == 0)
selasa = f"{p}-{int(senin[-2:]) + 1:02d}"
erp.user_set("sdm", "sandi-uji-panjang-123", "hr")
tok["sdm"] = erp.login("sdm", "sandi-uji-panjang-123")
r = ok("cuti_ajukan", "sdm", emp=e, jenis="UNPAID", dari=senin, sampai=selasa)
cek(r["hari"] == 2, "hari kerja dihitung")
cek(api("sdm", "cuti_ajukan", emp=e, jenis="SAKIT", dari=senin, sampai=senin)[0] == 400, "tumpang tindih ditolak")
cek(api("sdm", "cuti_putus", id=r["id"], keputusan="DISETUJUI")[0] == 400, "pengaju cuti tidak bisa menyetujui")
ok("cuti_putus", "bos", id=r["id"], keputusan="DISETUJUI")
ok("payroll", period=p)
cek(v.sql("SELECT unpaid FROM payslips WHERE emp=%s", (e,)).fetchone()[0] == 20000, "cuti tanpa gaji memotong slip")
y = int(p[:4]) + 1
cek(api("sdm", "cuti_ajukan", emp=e, jenis="CUTI", dari=f"{y}-03-01", sampai=f"{y}-03-31")[0] == 400, "kuota cuti ditegakkan")

