#  test_saksi.py - alur penuh #43. Jalan tanpa PostgreSQL (SQLite sebagai pengganti).
import os
import sqlite3
import types
import vexra_v31_saksi as W

a, b = W.SK.generate(), W.SK.generate()
os.environ.update(
    VEXRA_LOG_SEED="11" * 32,
    VEXRA_SAKSI="bank:%s,auditor:%s" % (W.publik(a).hex(), W.publik(b).hex()),
)
db = sqlite3.connect(":memory:")
db.row_factory = sqlite3.Row
db.execute("CREATE TABLE audit_logs(id INTEGER PRIMARY KEY, hash TEXT)")
tambah = lambda k: [
    db.execute("INSERT INTO audit_logs(hash) VALUES(?)", (os.urandom(32).hex(),)) for _ in range(k)
]
v = types.SimpleNamespace(_db=db, sql=lambda s, p=(): db.execute(s.replace("%s", "?"), p))


class Bad(Exception):
    pass


erp = types.SimpleNamespace(Bad=Bad, API={})
erp.daftarkan_aksi = lambda aksi, baca=(): erp.API.update(aksi)
W.daftar(erp, v)


def api(n, d=None):
    return erp.API[n][1](d or {}, {"name": "A"})


pub_log = W.publik(W.SK.from_private_bytes(bytes.fromhex("11" * 32)))
keadaan = {"bank": None, "auditor": None}


def putaran() -> None:
    for r in api("saksi"):
        sk = a if r["saksi"] == "bank" else b
        baris, keadaan[r["saksi"]] = W.cosign(
            sk, r["saksi"], "vexra.local/audit", pub_log, r["permintaan"], keadaan[r["saksi"]]
        )
        api("saksi_terima", {"baris": baris})


def harus_gagal(f, jenis) -> None:
    try:
        f()
    except jenis:
        return
    raise AssertionError("harus gagal")


for k in (3, 4, 9):
    tambah(k)
    api("saksi_segel")
    assert api("saksi")[0]["status"].startswith("MENUNGGU")
    putaran()
    assert api("saksi")[0]["status"] == "TERSAKSIKAN"
harus_gagal(lambda: api("saksi_terima", {"baris": "\u2014 bank QUJDRA=="}), Bad)
db.execute("UPDATE audit_logs SET hash=? WHERE id=2", ("00" * 32,))
tambah(1)
#  server menolak menyegel log yang diubah
harus_gagal(lambda: api("saksi_segel"), Bad)
daun = [bytes.fromhex(r[0]) for r in db.execute("SELECT hash FROM audit_logs ORDER BY id")]
palsu = "old 16\n%s\n%s" % (
    "".join(W.b64(h) + "\n" for h in W.MK.bukti_konsistensi(daun, 16)),
    W.tanda_log(
        W.SK.from_private_bytes(bytes.fromhex("11" * 32)),
        "vexra.local/audit",
        len(daun),
        W.MK.akar(daun),
    ),
)
#  saksi menolak
harus_gagal(
    lambda: W.cosign(a, "bank", "vexra.local/audit", pub_log, palsu, keadaan["bank"]), ValueError
)
print("LULUS test_saksi")

