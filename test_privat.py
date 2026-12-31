#  test_privat.py - alur penuh #45. Jalan tanpa PostgreSQL (SQLite sebagai pengganti).
import json
import sqlite3
import types
import numpy as np
from cryptography.hazmat.primitives import serialization as S
import vexra_v31_privat as P

db = sqlite3.connect(":memory:")
db.row_factory = sqlite3.Row
v = types.SimpleNamespace(_db=db, sql=lambda s, p=(): db.execute(s.replace("%s", "?"), p))


class Bad(Exception):
    pass


erp = types.SimpleNamespace(Bad=Bad, text=lambda x, n: str(x or "")[:n], API={})
erp.daftarkan_aksi = lambda aksi, baca=(): erp.API.update(aksi)
P.daftar(erp, v)


def api(a, d, n):
    return erp.API[a][1](d, {"name": n})


def tolak(a, d, n) -> None:
    try:
        api(a, d, n)
    except Bad:
        return
    raise AssertionError("harus ditolak: " + a)


kunci = {}
for i in range(5):
    sk = P.SK.generate()
    n = "PT%d" % i
    kunci[n] = sk.private_bytes(S.Encoding.Raw, S.PrivateFormat.Raw, S.NoEncryption()).hex()
    if i == 4:
        tolak("privat_buka", {"metrik": "ongkir", "batas": 1000, "eps": 1}, "A")
    api(
        "privat_kunci",
        {"publik": sk.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw).hex()},
        n,
    )
for _ in range(3):
    api("privat_buka", {"metrik": "ongkir", "batas": 1000, "eps": 1}, "A")
tolak("privat_buka", {"metrik": "ongkir", "batas": 1000, "eps": 1}, "A")  # anggaran habis
r = json.loads(api("privat", {}, "A")[0]["klien"])
for i, n in enumerate(kunci):
    tolak("privat_terbit", {"rid": r["rid"]}, "B")  # belum lengkap
    y = P.samarkan(kunci[n], r, 100 * (i + 1))
    #  satu setoran tampak acak
    assert abs(P.jumlahkan([y])) > 10**9
    api("privat_setor", {"rid": r["rid"], "nilai": y}, n)
    tolak("privat_setor", {"rid": r["rid"], "nilai": y}, n)
tolak("privat_terbit", {"rid": r["rid"]}, "A")
api("privat_terbit", {"rid": r["rid"]}, "B")
h = api("privat", {}, "A")[0]
assert h["akar"] and 0 <= h["rata"] <= 1000
#  statistik derau: varians jumlah n bagian = 2a/(1-a)^2
g = np.random.default_rng(1)
eps, B, a = 1.0, 100, np.exp(-0.01)
s = np.array([sum(P.derau(5, eps, B, g) for _ in range(5)) for _ in range(6000)])
assert abs(s.var() / (2 * a / (1 - a) ** 2) - 1) < 0.15 and abs(s.mean()) < 8
print("LULUS test_privat")

