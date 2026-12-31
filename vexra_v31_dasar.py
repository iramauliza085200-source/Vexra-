"""Fondasi 88 modul: registri, penyimpanan, uang Decimal, jurnal, stok."""

import json
import time
import hashlib
import hmac
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

VIEWER, STAFF, ADMIN, MANAGER, OWNER = 1, 3, 5, 7, 9
LEVEL = {"VIEWER": VIEWER, "STAFF_OPS": STAFF, "ADMIN": ADMIN, "MANAGER": MANAGER, "OWNER": OWNER}
MODUL = {}  # n -> dict(fn, level, tulis, contoh). Satu fungsi per nomor, tanpa penimpaan.


def m(n, level, tulis, contoh):
    def pasang(fn):
        assert n not in MODUL, n
        MODUL[n] = dict(fn=fn, level=level, tulis=tulis, contoh=contoh)
        return fn

    return pasang


import os


def D(x):
    if isinstance(x, bool):
        raise ValueError("angka tidak boleh true/false")
    v = Decimal(str(x))
    if not v.is_finite():
        raise ValueError("angka tidak valid")
    return v


def positif(x):
    v = D(x)
    if v <= 0:
        raise ValueError("harus lebih dari 0")
    return v


def tak_negatif(x):
    v = D(x)
    if v < 0:
        raise ValueError("tidak boleh negatif")
    return v


def U(x):
    return str(D(x).quantize(Decimal("0.01"), ROUND_HALF_UP))


def UM(x):
    import os

    mu = os.getenv("MATA_UANG", "MYR").upper()
    n = (
        0
        if mu in ("JPY", "KRW", "VND", "CLP", "ISK")
        else 3
        if mu in ("KWD", "BHD", "OMR", "JOD", "TND")
        else 2
    )
    return str(D(x).quantize(Decimal(1).scaleb(-n), ROUND_HALF_UP))


def sidik(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()


def hari(s):
    return date.fromisoformat(s)


class Memori:
    """Penyimpanan di memori (untuk tes). Server memakai tabel PostgreSQL dengan antarmuka yang sama."""

    def __init__(self) -> None:
        self.d = {}

    def get(self, ns, k, kosong=None):
        v = self.d.get((ns, str(k)))
        return json.loads(v) if v is not None else kosong

    def put(self, ns, k, v) -> None:
        self.d[(ns, str(k))] = json.dumps(v)

    def items(self, ns):
        return sorted((k, json.loads(v)) for (n, k), v in self.d.items() if n == ns)


class Konteks:
    def __init__(
        self,
        store,
        role="OWNER",
        actor="sys",
        now=None,
        ask=None,
        jadwal=None,
        rantai=None,
        kunci=b"",
    ) -> None:
        self.s, self.role, self.actor, self.ask, self.kunci = store, role, actor, ask, kunci
        self.now = time.time() if now is None else now
        self.jadwal = jadwal or (lambda n, key, saat: None)
        self.rantai = rantai or (lambda: True)

    @property
    def tanggal(self):
        return datetime.fromtimestamp(self.now, timezone.utc).date()


#  jurnal ganda khusus 88 modul (per perusahaan; terpisah dari GL ERP)
#  daftar akun resmi (IAS 7.6: kas = uang tunai + giro; setara kas = investasi sangat likuid)
KAS_BAKU = {"Bank": "bank", "Kas": "tunai", "SetaraKas": "setara"}
AKUN_BAKU = frozenset(
    "Piutang Persediaan Utang UtangKomisi UtangPajak Pendapatan HPP Ongkir Kemasan Penyusutan AkumulasiPenyusutan Modal Beban Aset".split()
)


def _env_akun(nama):
    return {x.strip() for x in os.getenv(nama, "").split(",") if x.strip()}


def jenis_akun(a):
    """'bank' / 'tunai' / 'setara' untuk akun kas, None untuk akun lain. Akun tak terdaftar DITOLAK.
    ENV AKUN_KAS: sub-rekening resmi, mis. "Bank:BCA,Kas:Toko". ENV AKUN_TAMBAHAN: akun non-kas baru."""
    if not isinstance(a, str):
        raise ValueError("nama akun harus teks")
    if a in KAS_BAKU:
        return KAS_BAKU[a]
    akar, pisah, anak = a.partition(":")
    if akar in KAS_BAKU:
        if a in _env_akun("AKUN_KAS"):
            return KAS_BAKU[akar]
        raise ValueError("sub-rekening kas belum terdaftar di AKUN_KAS: %r" % a)
    terlarang = {k.lower() for k in KAS_BAKU}
    if (
        akar in AKUN_BAKU | _env_akun("AKUN_TAMBAHAN")
        and akar.lower() not in terlarang
        and (not pisah or anak.strip())
    ):
        return None
    raise ValueError("akun tidak dikenal: %r (daftarkan di AKUN_TAMBAHAN)" % a)


def posting(c, ref, baris, deal=None, rute=None):
    if not baris or any(s not in ("D", "K") or positif(x) <= 0 for _, s, x in baris):
        raise ValueError("baris jurnal tidak valid")
    for a, _, _ in baris:
        jenis_akun(a)  # satu pintu: semua modul penulis jurnal lewat sini
    d = sum(D(UM(x)) for _, s, x in baris if s == "D")
    k = sum(D(UM(x)) for _, s, x in baris if s == "K")
    if d != k:
        return "TIDAK_SEIMBANG"
    isi = [[a, s, UM(x)] for a, s, x in baris]
    lama = c.s.get("jurnal", ref)
    if lama:
        return "DUPLIKAT_DIABAIKAN" if lama["baris"] == isi else "REF_BENTROK"
    c.s.put("jurnal", ref, {"baris": isi, "deal": deal, "rute": rute, "ts": c.now})
    return "DIPOSTING"


def saldo(c):
    hasil = {}
    for _, j in c.s.items("jurnal"):
        for a, s, x in j["baris"]:
            hasil[a] = hasil.get(a, Decimal(0)) + (D(x) if s == "D" else -D(x))
    return {a: U(v) for a, v in hasil.items()}


#  stok: saldo dari mutasi, dikurangi reservasi aktif
def onhand(c, sku):
    return sum((D(v["qty"]) for _, v in c.s.items("mutasi") if v["sku"] == sku), Decimal(0))


def tertahan(c, sku):
    return sum(
        (
            D(v["qty"])
            for _, v in c.s.items("reservasi")
            if v["sku"] == sku and v["aktif"] and v["exp"] > c.now
        ),
        Decimal(0),
    )


def tersedia(c, sku):
    return onhand(c, sku) - tertahan(c, sku)

