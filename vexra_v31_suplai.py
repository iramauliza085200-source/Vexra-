"""Pemasok data untuk registri 50 komponen.

Tiap entri SUPLAI menyusun argumen dari tabel perusahaan lalu memanggil komponen lewat
``vexra_v31.jalankan``; tidak ada rumus yang ditulis ulang di sini. Data yang tidak cukup
ditolak dengan menyebut kekurangannya. Komponen tanpa entri membutuhkan model atau parameter
dari Owner dan hanya dijalankan dengan masukan eksplisit.

Aksi: ``mesin_status`` (daftar dan kesiapan), ``mesin_jalan`` (jalankan satu komponen).
"""

import inspect
from collections import Counter
from datetime import date, timedelta

import numpy as np

import vexra_v31
import vexra_v31_jembatan as jembatan

HARI_KURS = 1100
HARI_JUAL = 180
BASEL_HARI = 250  # MAR32: backtest VaR 99% satu hari atas 250 pengamatan


class Kurang(Exception):
    """Data perusahaan belum memenuhi syarat minimum komponen."""


def _minimum(ada, perlu, apa):
    if ada < perlu:
        raise Kurang(f"{apa}: tersedia {ada}, minimum {perlu}")


class Data:
    """Pembacaan tabel; satu objek per permintaan."""

    def __init__(self, erp, v):
        self.erp, self.v = erp, v

    def kurs(self):
        awal = (date.fromisoformat(self.erp.today()) - timedelta(days=HARI_KURS)).isoformat()
        seri: dict = {}
        for r in self.erp.all_(
            "SELECT currency,day,rate FROM ent_fx WHERE day>=%s ORDER BY currency,day", (awal,)
        ):
            seri.setdefault(r["currency"], {})[r["day"]] = float(r["rate"])
        return seri

    def kurs_terpanjang(self, perlu):
        seri = self.kurs()
        mata_uang = max(seri, key=lambda m: len(seri[m]), default=None)
        _minimum(len(seri[mata_uang]) if mata_uang else 0, perlu, "hari kurs di ent_fx")
        return mata_uang, np.array(list(seri[mata_uang].values()))

    def matriks_kurs(self, perlu):
        seri = {m: s for m, s in self.kurs().items() if len(s) > perlu}
        _minimum(len(seri), 2, "mata uang dengan riwayat cukup")
        hari = sorted(set.intersection(*(set(s) for s in seri.values())))
        _minimum(len(hari), perlu + 1, "hari kurs yang sama antar mata uang")
        harga = np.array([[seri[m][d] for m in seri] for d in hari])
        return list(seri), np.diff(np.log(harga), axis=0)

    def jualan(self):
        return self.v.sql(
            "SELECT created_at,qty,revenue FROM ledger WHERE tenant_id=%s ORDER BY created_at",
            (self.erp.TENANT,),
        ).fetchall()

    def harian(self, perlu):
        """Unit terjual per hari penuh; hari tanpa penjualan bernilai nol, hari ini tidak dihitung."""
        unit: Counter = Counter()
        for r in self.jualan():
            unit[self.v.tanggal_lokal(r["created_at"]).isoformat()] += int(r["qty"] or 0)
        _minimum(len(unit), 1, "hari dengan penjualan")
        kemarin = date.fromisoformat(self.erp.today()) - timedelta(days=1)
        mulai = max(date.fromisoformat(min(unit)), kemarin - timedelta(days=HARI_JUAL - 1))
        seri = [
            unit[(mulai + timedelta(days=i)).isoformat()] for i in range((kemarin - mulai).days + 1)
        ]
        _minimum(len(seri), perlu, "hari riwayat penjualan")
        _minimum(sum(1 for x in seri if x), perlu // 4, "hari yang ada penjualan")
        return [float(x) for x in seri]

    def status_invois(self):
        return {
            r["status"]: int(r["n"])
            for r in self.v.sql(
                "SELECT status,COUNT(*) n FROM invoices WHERE tenant_id=%s GROUP BY status",
                (self.erp.TENANT,),
            ).fetchall()
        }


#  Tiap penyusun mengembalikan (nama fungsi, kwargs, keterangan asal data).
def _hawkes(d):
    from datetime import datetime

    waktu = [datetime.fromisoformat(r["created_at"]).timestamp() for r in d.jualan()]
    _minimum(len(waktu), 50, "transaksi")
    hari = [(t - waktu[0]) / 86400 for t in waktu[-2000:]]
    t = [x - hari[0] for x in hari]
    return "hawkes_fit", {"t": t}, f"waktu {len(t)} transaksi ledger (satuan hari)"


def _wasserstein(d):
    nilai = [float(r["revenue"] or 0) for r in d.jualan()][-400:]
    _minimum(len(nilai), 60, "transaksi")
    n = len(nilai) // 2
    return (
        "wasserstein",
        {"x": nilai[-n:], "y": nilai[-2 * n : -n]},
        f"nilai order: {n} terbaru terhadap {n} sebelumnya (mendeteksi pergeseran)",
    )


def _lompatan(d):
    mata_uang, harga = d.kurs_terpanjang(100)
    return "kalibrasi_merton", {"harga": harga.tolist()}, f"{len(harga)} kurs {mata_uang} (ent_fx)"


def _koopman(d):
    seri = d.harian(60)
    return "koopman", {"x": seri, "derajat": 2, "langkah": 7}, f"unit terjual {len(seri)} hari"


def _mp(d):
    nama, r = d.matriks_kurs(60)
    return (
        "marchenko_pastur",
        {"returns": r.tolist()},
        f"imbal hasil log {', '.join(nama)}, {len(r)} hari",
    )


def _wavelet(d):
    seri = d.harian(64)
    return "wavelet", {"x": seri[-(len(seri) // 8 * 8) :]}, "unit terjual harian, derau diredam"


def _conformal(d):
    """CQR (Romano, Patterson, Candes 2019): pita kuantil 28 hari dikalibrasi pada 60 hari terakhir."""
    seri = d.harian(90)
    lo, hi = [], []
    for i in range(28, len(seri)):
        a, b = np.quantile(seri[i - 28 : i], [0.05, 0.95])
        lo.append(float(a))
        hi.append(float(b))
    return (
        "conformal",
        {"cal_lo": lo[-60:], "cal_hi": hi[-60:], "cal_y": seri[-60:], "alpha": 0.1},
        f"kalibrasi interval unit harian atas {len(lo[-60:])} hari",
    )


def _ccc(d):
    awal = (date.fromisoformat(d.erp.today()) - timedelta(days=364)).isoformat()
    arus = d.erp.balances(awal)
    saldo = d.erp.balances()
    hpp, jual = arus["5000"], -(arus["4000"] + arus["4100"])
    if hpp <= 0 or jual <= 0:
        raise Kurang("buku besar 12 bulan belum memuat penjualan dan harga pokok")
    pertama = d.erp.all_("SELECT MIN(day) h FROM gl_entries WHERE day>=%s", (awal,))[0]["h"]
    hari = (date.fromisoformat(d.erp.today()) - date.fromisoformat(pertama)).days + 1
    _minimum(hari, 30, "hari pembukuan")
    return (
        "ccc",
        {
            "inventory": saldo["1200"],
            "cogs": hpp,
            "receivable": 0,
            "sales": jual,
            "payable": -saldo["2000"],
            "days": hari,
        },
        f"buku besar {hari} hari; piutang 0 karena penjualan dibukukan setelah lunas",
    )


def _es(d):
    mata_uang, harga = d.kurs_terpanjang(BASEL_HARI + 1)
    r = np.diff(np.log(harga))[-BASEL_HARI:]
    return (
        "es",
        {"returns": r.tolist(), "alpha": 0.025},
        f"posisi terima {mata_uang}: {len(r)} imbal hasil harian, ES 97,5% (Basel MAR33)",
    )


def _zona(d):
    mata_uang, harga = d.kurs_terpanjang(2 * BASEL_HARI + 1)
    r = np.diff(np.log(harga))
    lewat = sum(
        r[i] < np.quantile(r[i - BASEL_HARI : i], 0.01) for i in range(len(r) - BASEL_HARI, len(r))
    )
    return (
        "zona_basel",
        {"pelanggaran": int(lewat)},
        f"backtest VaR 99% {mata_uang}: {int(lewat)} pelanggaran dari {BASEL_HARI} hari",
    )


def _pd(d):
    s = d.status_invois()
    lunas, gagal = s.get("PAID", 0), s.get("EXPIRED", 0)
    _minimum(lunas + gagal, 20, "invois selesai (lunas atau tempo habis)")
    return (
        "pd_dari_riwayat",
        {"lunas": lunas, "gagal": gagal},
        f"invois: {lunas} lunas, {gagal} tempo habis (peluang tidak dibayar, bukan gagal kredit)",
    )


def _paritas(d):
    nama, r = d.matriks_kurs(60)
    return (
        "m1_risk_parity",
        {"kovarians": np.cov(r, rowvar=False).tolist()},
        f"kovarians harian {', '.join(nama)}, {len(r)} hari; urutan bobot mengikuti daftar ini",
    )


#  nomor komponen -> daftar penyusun
SUPLAI = {
    4: [_hawkes],
    19: [_wasserstein],
    24: [_lompatan],
    27: [_koopman],
    28: [_mp],
    30: [_wavelet],
    36: [_conformal],
    41: [_ccc],
    43: [_es, _zona],
    47: [_pd],
    49: [_paritas],
}


def jalankan_dari_data(n, data):
    """Hasil tiap penyusun komponen n; yang datanya kurang dilaporkan, tidak diisi tebakan."""
    fungsi = next(fs for nomor, _, fs in vexra_v31.REG if nomor == n)
    hasil = []
    for susun in SUPLAI[n]:
        try:
            nama, kwargs, asal = susun(data)
        except Kurang as e:
            hasil.append({"status": "DATA_KURANG", "sebab": str(e)})
            continue
        kode, isi = vexra_v31.jalankan(n, {"fungsi_ke": fungsi.index(nama), "kwargs": kwargs})
        hasil.append(
            {"status": "OK", "fungsi": nama, "data": asal, "hasil": isi}
            if kode == 200
            else {"status": "DITOLAK", "fungsi": nama, "sebab": isi}
        )
    return hasil


def _tanda_tangan(f):
    return str(inspect.signature(f))


def status():
    komponen = []
    for baris in vexra_v31.registry():
        komponen.append(
            {
                "n": baris["n"],
                "nama": baris["nama"],
                "sumber": "data perusahaan" if baris["n"] in SUPLAI else "masukan Owner",
                "status": baris["status"],
                "fungsi": [
                    {"nama": f, "argumen": _tanda_tangan(vexra_v31._FN[f][1])}
                    for f in baris["fungsi"]
                    if f in vexra_v31._FN
                ],
            }
        )
    analitik = [{"nama": k, "argumen": _tanda_tangan(f)} for k, f in jembatan.FUNGSI.items()]
    return {"komponen": komponen, "analitik": analitik}


def daftar(erp, v) -> None:
    def a_status(d, u):
        return status()

    def a_jalan(d, u):
        manual = d.get("kwargs")
        if manual is None:
            n = int(d.get("n", 0))
            if n not in SUPLAI:
                raise erp.Bad("komponen ini memerlukan masukan Owner")
            return jalankan_dari_data(n, Data(erp, v))
        if u["role"] != "owner":
            raise erp.Bad("masukan manual hanya untuk owner")
        if not isinstance(manual, dict) or jembatan._ukur(manual) > jembatan.MAKS_ANGKA:
            raise erp.Bad("kwargs harus objek dan tidak melebihi batas ukuran")
        if d.get("n"):
            kode, isi = vexra_v31.jalankan(
                int(d["n"]), {"fungsi_ke": int(d.get("fungsi_ke", 0)), "kwargs": manual}
            )
        else:
            kode, isi = jembatan.jalankan(str(d.get("fungsi", "")), manual)
        if kode != 200:
            raise erp.Bad(str(isi))
        return isi

    erp.daftarkan_aksi(
        {"mesin_status": ("report", a_status), "mesin_jalan": ("report", a_jalan)},
        baca={"mesin_status", "mesin_jalan"},
    )

