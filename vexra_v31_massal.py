"""Pembayaran pemasok massal dengan persetujuan orang kedua.

Tiap PO dibayar lewat aksi po_pay yang terdaftar, sehingga three-way matching, klaim, batas persetujuan, dan pemisahan
tugas tetap berlaku. Satu PO tertahan membatalkan seluruh run. CSV adalah daftar bayar, bukan format berkas bank.
"""

import csv
import functools
import io

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS massal_run(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, po TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('DRAF','DIBAYAR','BATAL')), dibuat_oleh TEXT NOT NULL, disetujui TEXT, hari TEXT NOT NULL);
"""


def _run(d):
    r = v.sql("SELECT * FROM massal_run WHERE id=%s AND tenant_id=%s FOR UPDATE",
              (erp.whole(d.get("id"), 1, 2_000_000_000), erp.TENANT)).fetchone()
    if not r:
        raise erp.Bad("run tidak ditemukan")
    return r


def a_buat(d, u):
    ids = [erp.whole(x.strip(), 1, 2_000_000_000) for x in erp.text(d.get("po"), 1000).split(",") if x.strip()]
    if not 0 < len(ids) <= 100 or len(set(ids)) != len(ids):
        raise erp.Bad("1-100 nomor PO tanpa pengulangan")
    with v.tx():
        dipakai = {int(x) for r in erp.all_("SELECT po FROM massal_run WHERE tenant_id=%s AND status='DRAF'", (erp.TENANT,))
                   for x in r["po"].split(",")}
        for i in ids:
            if i in dipakai or not v.sql("SELECT 1 FROM pos WHERE id=%s AND status='RECEIVED'", (i,)).fetchone():
                raise erp.Bad(f"PO#{i} tidak punya utang terbuka atau sudah ada di run lain")
        rid = v.sql("INSERT INTO massal_run(tenant_id,po,status,dibuat_oleh,hari) VALUES(%s,%s,'DRAF',%s,%s) RETURNING id",
                    (erp.TENANT, ",".join(map(str, ids)), u["name"], erp.today())).fetchone()[0]
    return {"id": rid}


def a_setuju(d, u):
    with v.tx():
        r = _run(d)
        if r["status"] != "DRAF" or r["dibuat_oleh"] == u["name"]:
            raise erp.Bad("run bukan DRAF, atau pembuat mencoba menyetujui sendiri")
        bayar = functools.partial(erp.jalankan, "po_pay")
        for i in r["po"].split(","):
            hasil = bayar({"id": i}, u)
            if hasil != "dibayar":
                raise erp.Bad(f"PO#{i} butuh persetujuan tersendiri; bayar lewat po_pay")
        v.sql("UPDATE massal_run SET status='DIBAYAR', disetujui=%s WHERE id=%s", (u["name"], r["id"]))
    return "dibayar"


def a_batal(d, u):
    with v.tx():
        r = _run(d)
        if r["status"] != "DRAF":
            raise erp.Bad("hanya DRAF yang bisa dibatalkan")
        v.sql("UPDATE massal_run SET status='BATAL' WHERE id=%s", (r["id"],))
    return "dibatalkan"


def _aman(x) -> str:
    s = str(x)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def a_csv(d, u):
    with v.tx():
        r = _run(d)
        if r["status"] != "DIBAYAR":
            raise erp.Bad("CSV hanya untuk run yang sudah dibayar")
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["po", "pemasok", "dibayar"])
        for i in r["po"].split(","):
            p = v.sql("SELECT supplier FROM pos WHERE id=%s", (int(i),)).fetchone()
            n = v.sql("SELECT COALESCE(SUM(l.credit),0) FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id "
                      "WHERE e.src=%s AND l.account='1000'", (f"popay:{i}",)).fetchone()[0]
            w.writerow([i, _aman(p["supplier"]), f"{erp.rm(int(n)):.2f}"])
    return out.getvalue()


def a_daftar(d, u):
    return erp.all_("SELECT id,po,status,dibuat_oleh,disetujui,hari FROM massal_run WHERE tenant_id=%s ORDER BY id DESC LIMIT 100",
                    (erp.TENANT,))


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"massal_buat": ("gl", a_buat), "massal_setuju": ("gl", a_setuju), "massal_batal": ("gl", a_batal),
                        "massal_csv": ("gl", a_csv), "massal_daftar": ("gl", a_daftar)}, baca={"massal_csv", "massal_daftar"})

