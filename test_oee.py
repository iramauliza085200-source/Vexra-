"""OEE/MTBF/MTTR ujung ke ujung. Butuh DATABASE_URL."""
import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_erp as erp
import vexra_v31_oee as O


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


h = O.hitung(480, 40, 20, 2, 360 * 60000, 342 * 60000)
cek(abs(h["oee"] - 342 / 480) < 1e-12 and h["mtbf"] == 210 and h["mttr"] == 20, "rumus hitung tangan")
cek(sum(h["hilang"].values()) == 480 - 342, "kerugian + produktif = rencana")
erp.user_set("bos", "sandi-uji-panjang-123", "owner")
tok = erp.login("bos", "sandi-uji-panjang-123")


def api(aksi, **data):
    return erp.dispatch(aksi, data, tok)


api("pusat_simpan", kode="cnc", menit_hari=960, tarif_jam=60)
data = dict(pusat="CNC", hari=str(erp.today()), shift=1, rencana=480, rusak=40, setup=20, gagal=2,
            siklus_ms=60000, total=360, baik=342)
s, r = api("oee_catat", **data)
cek(s == 200, f"catat shift {r}")
cek(api("oee_catat", **data)[0] != 200, "shift ganda ditolak")
cek(api("oee_catat", **{**data, "shift": 2, "total": 900, "baik": 900})[0] != 200, "performance >100% ditolak")
cek(api("oee_catat", **{**data, "shift": 2, "gagal": 0})[0] != 200, "rusak tanpa gangguan ditolak")
x = api("oee_ringkas")[1]["result"][0]
cek(x["oee_pct"] == 71.2 and x["rugi_total"] == 138.0 and x["serang_dulu"] == "henti", f"ringkas {x}")
cek(x["peluang_gangguan_shift_depan_pct"] is None, "data sedikit: tidak meramal")

#  batas hari: 18.00 UTC sudah hari berikutnya di Malaysia
import vexra_v31_base as v

cek(v.tanggal_lokal("2026-12-24T18:00:00+00:00").isoformat() == "2026-12-25", "UTC ke tanggal MYT")
cek(v.tanggal_lokal("2026-12-24").isoformat() == "2026-12-24", "tanggal polos tidak digeser")

