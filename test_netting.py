"""Regresi Cuci Utang Segitiga: parser, invarian (posisi bersih terjaga, jumlah nol), jumlah transfer = MINIMUM menurut
pencacah brute-force independen, jalur serakah di atas batas, perintah /cuci lewat admin_cmd.
Jalankan: python test_netting.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import asyncio
import random
from functools import lru_cache

import vexra_v31_base as v
import vexra_v31_netting as N

N.pasang()
N.pasang()  # idempoten


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


#  ---------- parser ----------
cek(N.baca_utang("A>B 100; B>C RM80.50") == [("A", "B", 10000), ("B", "C", 8050)], "parser membaca jumlah seperti /kas")
for salah in ("", "A>A 10", "A>B", "A>B 0", "A>B 12.505", "A B 10", "A>B abc", ";".join(["A>B 1"] * 101)):
    try:
        N.baca_utang(salah)
        raise AssertionError(f"harus ditolak: {salah[:30]!r}")
    except ValueError:
        pass
cek(True, "baris cacat/dirinya sendiri/terlalu banyak ditolak")

#  ---------- contoh klasik ----------
r = N.rencana(N.baca_utang("A>B 100; B>C 100; C>A 100"))
cek(r["net"] == {} and r["transfer"] == [], "segitiga sempurna saling menghapus: 0 pembayaran")
r = N.rencana(N.baca_utang("A>B 50; B>C 30; A>C 20"))
cek(sorted(r["transfer"]) == [("A", "C", 7000)] or len(r["transfer"]) <= 2, "rantai 3 pihak: paling banyak 2 pembayaran")
cek(r["net"] == {"A": -7000, "B": 2000, "C": 5000}, "posisi bersih benar")


#  ---------- oracle brute-force independen ----------
def minimum_oracle(vals):
    n = len(vals)

    @lru_cache(maxsize=None)
    def terbanyak(mask):
        if mask == 0:
            return 0
        low = mask & -mask
        rest = mask ^ low
        s, hasil = rest, 0
        while True:
            cand = s | low
            if sum(vals[i] for i in range(n) if cand >> i & 1) == 0:
                hasil = max(hasil, 1 + terbanyak(mask ^ cand))
            if s == 0:
                break
            s = (s - 1) & rest
        return hasil

    return n - terbanyak((1 << n) - 1)


def terapkan(net, transfer):
    sisa = dict(net)
    for a, b, s in transfer:
        assert s > 0 and a != b
        sisa[a] = sisa.get(a, 0) + s
        sisa[b] = sisa.get(b, 0) - s
    return {k: x for k, x in sisa.items() if x}


rng = random.Random(20261221)
for ronde in range(400):
    pihak = [f"P{i}" for i in range(rng.randint(2, 8))]
    utang = []
    for _ in range(rng.randint(1, 14)):
        a, b = rng.sample(pihak, 2)
        utang.append((a, b, rng.randint(1, 50) * 100))
    r = N.rencana(utang)
    assert sum(r["net"].values()) == 0, "jumlah posisi harus 0"
    assert terapkan(r["net"], r["transfer"]) == {}, ("transfer tidak melunasi posisi bersih", utang)
    assert len(r["transfer"]) == minimum_oracle(list(r["net"].values())) if r["net"] else not r["transfer"], ("tidak minimum", utang)
cek(True, "400 skenario acak: posisi terjaga dan jumlah transfer = minimum brute-force")

#  ---------- kasus besar: serakah ----------
besar = [(f"P{i}", f"P{(i * 7 + 3) % 23}", (i + 1) * 100) for i in range(23) if i != (i * 7 + 3) % 23]
rb = N.rencana(besar)
cek(len(rb["net"]) > N.MAKS_EXACT and not rb["minimum"] and terapkan(rb["net"], rb["transfer"]) == {}, "di atas batas: serakah tetap melunasi semua")
cek(len(rb["transfer"]) <= len(rb["net"]) - 1, "serakah paling banyak n-1 transfer")

#  ---------- perintah admin ----------
t = v.TENANT
out = asyncio.run(v.admin_cmd(t, "/cuci A>B 100; B>C 100; C>A 100"))
cek("0 pembayaran" in " ".join(out), "/cuci segitiga -> 0 pembayaran")
out = " ".join(asyncio.run(v.admin_cmd(t, "/cuci Ali>Budi RM100; Budi>Cici 40; Ali>Cici 10")))
cek("USULAN" in out and "Ali bayar" in out and "Tidak ada yang dibukukan" in out, "/cuci memberi usulan, tidak membukukan")
out = " ".join(asyncio.run(v.admin_cmd(t, "/cuci A>A 5")))
cek("sendiri" in out, "/cuci menolak utang ke diri sendiri dengan pesan jelas")
print("\nSEMUA TES CUCI UTANG LULUS")

