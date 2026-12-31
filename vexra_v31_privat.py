"""#45 Benchmark Privat: secure aggregation + differential privacy terdistribusi. Server hanya pernah melihat JUMLAH.
Dasar: Bonawitz dkk. CCS 2017 (masker berpasangan, di sini tanpa pemulihan peserta gugur: semua wajib setor);
Goryczka & Xiong, IEEE TDSC (derau geometrik terdistribusi); NIST SP 800-226 (2025); RFC 7748 (X25519), RFC 5869 (HKDF).
BATAS: model semi-jujur (server tidak menukar kunci publik; periksa `sidik` lewat saluran lain); peserta yang bersekongkol
mengurangi derau; sampler derau memakai floating point; belum diaudit pihak ketiga.
Klien: python vexra_v31_privat.py kunci BERKAS | setor BERKAS ronde.json NILAI"""

import hashlib
import json
import math
import os
import secrets
import sys
import time
import numpy as np
from cryptography.hazmat.primitives import hashes, serialization as S
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey as SK,
    X25519PublicKey as PK,
)
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
import vexra_v31_merkle as MK

MOD, K_MIN, B_MAKS = 1 << 64, 5, 10_000_000
#  total epsilon per peserta per metrik (komposisi berurutan)
ANGGARAN = float(os.getenv("VEXRA_EPSILON_MAKS", "3"))
SKEMA = """CREATE TABLE IF NOT EXISTS privat_kunci(nama TEXT PRIMARY KEY, publik TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS privat_ronde(rid TEXT PRIMARY KEY, metrik TEXT, batas BIGINT, eps DOUBLE PRECISION, peserta TEXT, pembuka TEXT, hasil TEXT, akar TEXT);
CREATE TABLE IF NOT EXISTS privat_setor(rid TEXT, nama TEXT, nilai TEXT, PRIMARY KEY(rid, nama));"""


def sidik(peserta):
    return hashlib.sha256(json.dumps(peserta, sort_keys=True).encode()).hexdigest()


def derau(n, eps, batas, rng=None):
    """Bagian derau satu peserta; jumlah n bagian = Laplace diskret dengan alfa=exp(-eps/batas)."""
    rng = rng or np.random.Generator(np.random.PCG64(secrets.randbits(128)))
    p = -math.expm1(-eps / batas)
    a, b = rng.negative_binomial(1 / n, p, 2)
    return int(a) - int(b)


def samarkan(rahasia_hex, ronde, nilai, rng=None):
    sk = SK.from_private_bytes(bytes.fromhex(rahasia_hex))
    aku = sk.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw).hex()
    ps, batas = ronde["peserta"], int(ronde["batas"])
    if aku not in ps.values() or len(ps) < K_MIN or sidik(ps) != ronde["sidik"]:
        raise ValueError("daftar peserta tidak sah untuk kunci ini")
    y = min(max(int(nilai), 0), batas) + derau(len(ps), float(ronde["eps"]), batas, rng)
    info = (
        "vexra45|%s|%s|%d|%r|%s"
        % (ronde["rid"], ronde["metrik"], batas, float(ronde["eps"]), ronde["sidik"])
    ).encode()
    for lain in ps.values():
        if lain != aku:
            bersama = sk.exchange(PK.from_public_bytes(bytes.fromhex(lain)))
            m = int.from_bytes(HKDF(hashes.SHA256(), 8, None, info).derive(bersama), "big")
            y += m if aku < lain else -m
    return str(y % MOD)


def jumlahkan(setoran):
    s = sum(int(x) for x in setoran) % MOD
    return s - MOD if s >= MOD // 2 else s


def daftar(erp, v) -> None:
    """Pasang tabel dan aksi web. Dipanggil sekali dari komando.attach()."""
    v._db.executescript(SKEMA)

    def q(s, p=()):
        return v.sql(s, p)

    def kunci(d, u):
        k = erp.text(d.get("publik"), 64).lower()
        try:
            PK.from_public_bytes(bytes.fromhex(k))
        except ValueError as err:
            raise erp.Bad("kunci publik X25519 harus 64 hex") from err
        for r in q("SELECT peserta FROM privat_ronde WHERE hasil IS NULL").fetchall():
            if u["name"] in json.loads(r["peserta"]):
                raise erp.Bad("kunci tidak boleh diganti saat ronde terbuka")
        q(
            "INSERT INTO privat_kunci VALUES(%s,%s) ON CONFLICT (nama) DO UPDATE SET publik=excluded.publik",
            (u["name"], k),
        )
        return "kunci publik terdaftar"

    def terpakai(nama, metrik):
        return sum(
            r["eps"]
            for r in q("SELECT eps,peserta FROM privat_ronde WHERE metrik=%s", (metrik,)).fetchall()
            if nama in json.loads(r["peserta"])
        )

    def buka(d, u):
        metrik = erp.text(d.get("metrik"), 64)
        try:
            batas, eps = int(d.get("batas")), float(d.get("eps"))
        except (TypeError, ValueError) as err:
            raise erp.Bad("batas dan epsilon harus angka") from err
        if not metrik or not 0 < batas <= B_MAKS or not 0 < eps <= 1:
            raise erp.Bad("metrik wajib; batas 1..%d; epsilon 0..1" % B_MAKS)
        ps = {r["nama"]: r["publik"] for r in q("SELECT nama,publik FROM privat_kunci").fetchall()}
        if len(ps) < K_MIN or len(set(ps.values())) != len(ps):
            raise erp.Bad("minimal %d peserta dengan kunci berbeda" % K_MIN)
        habis = [n for n in ps if terpakai(n, metrik) + eps > ANGGARAN + 1e-9]
        if habis:
            raise erp.Bad("anggaran privasi habis: " + ", ".join(sorted(habis)))
        rid = secrets.token_hex(8)
        q(
            "INSERT INTO privat_ronde VALUES(%s,%s,%s,%s,%s,%s,NULL,NULL)",
            (rid, metrik, batas, eps, json.dumps(ps), u["name"]),
        )
        return "ronde %s dibuka untuk %d peserta" % (rid, len(ps))

    def ambil(rid):
        r = q("SELECT * FROM privat_ronde WHERE rid=%s", (erp.text(rid, 16),)).fetchone()
        if not r:
            raise erp.Bad("ronde tidak ditemukan")
        return dict(r, peserta=json.loads(r["peserta"]))

    def setor(d, u):
        r, y = ambil(d.get("rid")), str(d.get("nilai") or "").strip()
        if r["hasil"] or u["name"] not in r["peserta"]:
            raise erp.Bad("ronde tertutup atau anda bukan peserta")
        if not (y.isdigit() and len(y) <= 20 and int(y) < MOD):
            raise erp.Bad("setoran harus keluaran perintah klien")
        if not q(
            "INSERT INTO privat_setor VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
            (r["rid"], u["name"], y),
        ).rowcount:
            raise erp.Bad("sudah setor; setoran tidak bisa diganti")
        return "setoran tersamar diterima"

    def terbit(d, u):
        r = ambil(d.get("rid"))
        if r["pembuka"] == u["name"]:
            raise erp.Bad("penerbit harus berbeda dari pembuka ronde (dua orang)")
        ys = [
            x["nilai"]
            for x in q("SELECT nilai FROM privat_setor WHERE rid=%s", (r["rid"],)).fetchall()
        ]
        n = len(r["peserta"])
        if r["hasil"] or len(ys) != n:
            raise erp.Bad("ronde sudah terbit atau setoran belum lengkap (%d/%d)" % (len(ys), n))
        a = math.exp(-r["eps"] / r["batas"])
        total = jumlahkan(ys)
        h = {
            "rid": r["rid"],
            "metrik": r["metrik"],
            "n": n,
            "eps": r["eps"],
            "rata": min(max(total / n, 0), r["batas"]),
            "simpangan_derau_rata": math.sqrt(2 * a) / -math.expm1(-r["eps"] / r["batas"]) / n,
            "waktu": int(time.time()),
            "penerbit": u["name"],
        }
        teks = json.dumps(h, sort_keys=True)
        lama = [
            x["hasil"]
            for x in q("SELECT hasil FROM privat_ronde WHERE hasil IS NOT NULL").fetchall()
        ]
        lama.sort(key=lambda t: (json.loads(t)["waktu"], t))
        akar = MK.akar([t.encode() for t in lama + [teks]]).hex()
        if not q(
            "UPDATE privat_ronde SET hasil=%s, akar=%s WHERE rid=%s AND hasil IS NULL",
            (teks, akar, r["rid"]),
        ).rowcount:
            raise erp.Bad("ronde sudah terbit")
        return "terbit; akar Merkle " + akar

    def lihat(d, u):
        out = []
        for r in q("SELECT * FROM privat_ronde").fetchall():
            ps = json.loads(r["peserta"])
            n = q("SELECT COUNT(*) AS n FROM privat_setor WHERE rid=%s", (r["rid"],)).fetchone()[
                "n"
            ]
            h = json.loads(r["hasil"]) if r["hasil"] else {}
            out.append(
                {
                    "rid": r["rid"],
                    "metrik": r["metrik"],
                    "setor": "%d/%d" % (n, len(ps)),
                    "rata": h.get("rata"),
                    "derau_sd": h.get("simpangan_derau_rata"),
                    "akar": r["akar"],
                    "klien": json.dumps(
                        {
                            "rid": r["rid"],
                            "metrik": r["metrik"],
                            "batas": r["batas"],
                            "eps": r["eps"],
                            "peserta": ps,
                            "sidik": sidik(ps),
                        }
                    ),
                }
            )
        return out

    erp.daftarkan_aksi(
        {
            "privat": ("report", lihat),
            "privat_kunci": ("gl", kunci),
            "privat_setor": ("gl", setor),
            "privat_buka": ("gl", buka),
            "privat_terbit": ("gl", terbit),
        },
        baca={"privat"},
    )


def _klien(a) -> None:
    if a[:1] == ["kunci"] and len(a) == 2:
        sk = SK.generate()
        with os.fdopen(os.open(a[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(sk.private_bytes(S.Encoding.Raw, S.PrivateFormat.Raw, S.NoEncryption()).hex())
        print(
            "kunci publik:", sk.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw).hex()
        )
    elif a[:1] == ["setor"] and len(a) == 4:
        ronde = json.load(open(a[2], encoding="utf-8"))
        #  satu ronde, satu setoran
        os.close(os.open("%s.%s.terpakai" % (a[1], ronde["rid"]), os.O_CREAT | os.O_EXCL))
        print("sidik:", ronde["sidik"])
        print("setoran:", samarkan(open(a[1]).read().strip(), ronde, a[3]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    _klien(sys.argv[1:])

