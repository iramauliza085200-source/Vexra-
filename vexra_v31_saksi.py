"""#43 Saksi Eksternal (witness cosigning) untuk log audit: bank/auditor ikut menandatangani titik periksa.
Format: C2SP signed-note, tlog-checkpoint, tlog-cosignature (cosignature/v1, Ed25519 RFC 8032); badan permintaan seperti
tlog-witness `add-checkpoint`; bukti konsistensi RFC 6962 dari vexra_v31_merkle.py.
BATAS: pertukaran lewat salin-tempel berkas (bukan endpoint HTTP tlog-witness); belum ada gossip antarsaksi.
Saksi : python vexra_v31_saksi.py kunci BERKAS NAMA | tandatangani BERKAS NAMA ASAL PUBLIK_LOG PERMINTAAN.txt
Server: ENV VEXRA_LOG_SEED (64 hex rahasia), VEXRA_LOG_ASAL, VEXRA_SAKSI="nama:publikhex,...", VEXRA_SAKSI_KUORUM (bawaan 2)."""

import base64
import hashlib
import json
import os
import struct
import sys
import time
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization as S
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey as SK,
    Ed25519PublicKey as PK,
)
import vexra_v31_merkle as MK

SKEMA = """CREATE TABLE IF NOT EXISTS saksi_cp(n BIGINT PRIMARY KEY, note TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS saksi_ttd(n BIGINT, nama TEXT, baris TEXT, PRIMARY KEY(n, nama));"""


def b64(b):
    return base64.b64encode(b).decode()


def publik(sk):
    return sk.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw)


def key_id(nama, jenis, pub):
    return hashlib.sha256(nama.encode() + b"\n" + bytes([jenis]) + pub).digest()[:4]


def badan(asal, n, akar):
    return "%s\n%d\n%s\n" % (asal, n, b64(akar))


def urai(note):
    """note -> (badan, asal, n, akar, baris_tanda_tangan)."""
    teks, sep, ttd = note.partition("\n\n")
    asal, n, akar = teks.split("\n")[:3]
    if not sep:
        raise ValueError("note tanpa tanda tangan")
    return teks + "\n", asal, int(n), base64.b64decode(akar, validate=True), ttd.splitlines()


def buka_baris(baris, nama, jenis, pub):
    """Kembalikan isi tanda tangan bila baris milik (nama, kunci) ini, selain itu None."""
    awal = "\u2014 %s " % nama
    if not baris.startswith(awal):
        return None
    mentah = base64.b64decode(baris[len(awal) :], validate=True)
    return mentah[4:] if mentah[:4] == key_id(nama, jenis, pub) else None


def tanda_log(sk, asal, n, akar):
    t = badan(asal, n, akar)
    return t + "\n\u2014 %s %s\n" % (asal, b64(key_id(asal, 1, publik(sk)) + sk.sign(t.encode())))


def verifikasi_saksi(teks, baris, nama, pub):
    isi = buka_baris(baris, nama, 4, pub)
    if isi is None or len(isi) != 72:
        return False
    t = struct.unpack(">Q", isi[:8])[0]
    try:
        PK.from_public_bytes(pub).verify(
            isi[8:], ("cosignature/v1\ntime %d\n%s" % (t, teks)).encode()
        )
    except InvalidSignature:
        return False
    return True


def cosign(sk, nama, asal, pub_log, permintaan, keadaan):
    """Inti saksi: tolak bila tanda log salah atau sejarah tidak hanya-bertambah. Kembalikan (baris, keadaan_baru)."""
    kepala, sep, note = permintaan.partition("\n\n")
    if not sep:
        raise ValueError("permintaan tidak lengkap")
    baris = kepala.split("\n")
    lama = int(baris[0].split()[1])
    bukti = [base64.b64decode(x, validate=True) for x in baris[1:]]
    teks, a, n, akar, ttd = urai(note)
    sah = [x for x in (buka_baris(t, asal, 1, pub_log) for t in ttd) if x]
    if a != asal or not sah:
        raise ValueError("asal atau kunci log tidak cocok")
    PK.from_public_bytes(pub_log).verify(sah[0], teks.encode())
    n0, r0 = (keadaan["n"], bytes.fromhex(keadaan["akar"])) if keadaan else (0, b"")
    if lama != n0 or n < n0:
        raise ValueError("ukuran lama %d, saksi menyimpan %d" % (lama, n0))
    if n == n0 and akar != r0:
        raise ValueError("DUA SEJARAH: akar berbeda pada ukuran yang sama")
    if n0 and n > n0 and not MK.verifikasi_konsistensi(n0, n, r0, akar, bukti):
        raise ValueError("bukti konsistensi GAGAL: sejarah diubah")
    t = int(time.time())
    sig = sk.sign(("cosignature/v1\ntime %d\n%s" % (t, teks)).encode())
    hasil = "\u2014 %s %s" % (nama, b64(key_id(nama, 4, publik(sk)) + struct.pack(">Q", t) + sig))
    return hasil, {"n": n, "akar": akar.hex()}


def daftar(erp, v) -> None:
    """Pasang tabel dan aksi web. Dipanggil sekali dari komando.attach()."""
    v._db.executescript(SKEMA)
    asal = os.getenv("VEXRA_LOG_ASAL", "vexra.local/audit")
    kuorum = int(os.getenv("VEXRA_SAKSI_KUORUM", "2"))
    saksi = {
        n: bytes.fromhex(k)
        for n, _, k in (x.strip().partition(":") for x in os.getenv("VEXRA_SAKSI", "").split(","))
        if k
    }

    def kunci_log():
        try:
            return SK.from_private_bytes(bytes.fromhex(os.getenv("VEXRA_LOG_SEED", "")))
        except ValueError as err:
            raise erp.Bad("VEXRA_LOG_SEED belum diisi (64 hex)") from err

    def daun():
        return [
            bytes.fromhex(r["hash"])
            for r in v.sql("SELECT hash FROM audit_logs WHERE hash!='' ORDER BY id").fetchall()
        ]

    def terakhir():
        r = v.sql("SELECT note FROM saksi_cp ORDER BY n DESC LIMIT 1").fetchone()
        return urai(r["note"]) + (r["note"],) if r else None

    def segel(d, u):
        sk, data, cp = kunci_log(), daun(), terakhir()
        if not data:
            raise erp.Bad("log audit masih kosong")
        if cp and (len(data) < cp[2] or MK.akar(data[: cp[2]]) != cp[3]):
            raise erp.Bad("LOG RUSAK: awalan log berubah sejak titik periksa terakhir")
        v.sql(
            "INSERT INTO saksi_cp VALUES(%s,%s) ON CONFLICT DO NOTHING",
            (len(data), tanda_log(sk, asal, len(data), MK.akar(data))),
        )
        return "titik periksa disegel pada ukuran %d" % len(data)

    def terima(d, u):
        cp, baris = terakhir(), str(d.get("baris") or "").strip()
        if not cp:
            raise erp.Bad("belum ada titik periksa")
        for nama, pub in saksi.items():
            if verifikasi_saksi(cp[0], baris, nama, pub):
                v.sql(
                    "INSERT INTO saksi_ttd VALUES(%s,%s,%s) ON CONFLICT (n,nama) DO UPDATE SET baris=excluded.baris",
                    (cp[2], nama, baris),
                )
                return "tanda tangan %s sah" % nama
        raise erp.Bad("tanda tangan tidak sah atau saksi tidak terdaftar")

    def lihat(d, u):
        cp = terakhir()
        if not cp:
            return []
        data, out = daun(), []
        ada = [
            r["nama"]
            for r in v.sql("SELECT nama FROM saksi_ttd WHERE n=%s", (cp[2],)).fetchall()
            if r["nama"] in saksi
        ]
        for nama in saksi:
            r = v.sql("SELECT MAX(n) AS n FROM saksi_ttd WHERE nama=%s", (nama,)).fetchone()
            lama = r["n"] or 0
            bukti = MK.bukti_konsistensi(data[: cp[2]], lama) if 0 < lama < cp[2] else []
            out.append(
                {
                    "saksi": nama,
                    "ukuran": cp[2],
                    "sudah": nama in ada,
                    "status": "TERSAKSIKAN"
                    if len(ada) >= kuorum
                    else "MENUNGGU %d/%d" % (len(ada), kuorum),
                    "permintaan": "old %d\n%s\n%s"
                    % (lama, "".join(b64(h) + "\n" for h in bukti), cp[5]),
                }
            )
        return out

    erp.daftarkan_aksi(
        {"saksi": ("report", lihat), "saksi_segel": ("gl", segel), "saksi_terima": ("gl", terima)},
        baca={"saksi"},
    )


def _klien(a) -> None:
    if a[:1] == ["kunci"] and len(a) == 3:
        sk = SK.generate()
        with os.fdopen(os.open(a[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(sk.private_bytes(S.Encoding.Raw, S.PrivateFormat.Raw, S.NoEncryption()).hex())
        print("%s:%s" % (a[2], publik(sk).hex()))
    elif a[:1] == ["tandatangani"] and len(a) == 6:
        berkas, nama, asal, pub_log, req = a[1:]
        simpan = berkas + ".keadaan.json"
        #  satu proses saksi pada satu waktu
        os.close(os.open(simpan + ".kunci", os.O_CREAT | os.O_EXCL))
        try:
            keadaan = json.load(open(simpan)) if os.path.exists(simpan) else None
            sk = SK.from_private_bytes(bytes.fromhex(open(berkas).read().strip()))
            baris, baru = cosign(
                sk, nama, asal, bytes.fromhex(pub_log), open(req, encoding="utf-8").read(), keadaan
            )
            with open(simpan + ".baru", "w") as f:
                json.dump(baru, f)
            #  simpan dulu, baru keluarkan tanda tangan
            os.replace(simpan + ".baru", simpan)
            print(baris)
        finally:
            os.remove(simpan + ".kunci")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    _klien(sys.argv[1:])

