"""IAS 29: saji ulang buku entitas anak bermata uang hiperinflasi, dipakai langsung oleh consolidate().

Acuan (IFRS Foundation): IAS 29 par. 3 (indikator; inflasi kumulatif tiga tahun mendekati 100%), 8 dan 11-12 (pos moneter
tidak disaji ulang), 14-15 (non-moneter dari tanggal perolehan), 24 (ekuitas), 26 (pendapatan dan beban), 27-28 (laba rugi
posisi moneter neto ke laba rugi), 37 (indeks harga umum), 38 (berhenti hiperinflasi); IAS 21 par. 42-43 (saji ulang dulu,
lalu seluruh angka pada kurs penutup). Mata uang penyajian tidak hiperinflasi: pembanding tidak disaji ulang (IAS 21.42b).

Data: indeks harga dan penetapan hiperinflasi HANYA dari isian berizin beserta sumbernya; tidak ada angka bawaan.
Persediaan dan aset tetap: lapisan FIFO dari debit buku besar. Akumulasi penyusutan mengikuti rasio saji ulang aset.
Anak ber-NCI/goodwill: angka pasca-akuisisi di sini, eliminasinya di vexra_v31_grup.
Uji nilai terpulihkan (par. 19): penurunan nilai dijurnal lewat ent_journal bertanggal bulan laporan (faktor 1).
"""

import re
from datetime import date, timedelta
from decimal import Decimal as D, InvalidOperation, ROUND_HALF_UP

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS ent_indeks(currency TEXT, bulan TEXT, nilai TEXT, sumber TEXT, oleh TEXT, PRIMARY KEY(currency, bulan));
CREATE TABLE IF NOT EXISTS ent_hiper(currency TEXT PRIMARY KEY, mulai TEXT, akhir TEXT DEFAULT '', dasar TEXT, oleh TEXT);
"""
PERSEDIAAN = ("1200", "1210", "1290")
ASET = ("1600", "1610")
AKUMULASI = ("1590", "1595")
NONMONETER = (*PERSEDIAAN, *ASET, *AKUMULASI, "1700", "1720", "2400", "2420", "2430")
UNTUNG, RUGI = "4960", "5975"


def _bulat(x: D) -> D:
    return x.to_integral_value(ROUND_HALF_UP)


def _bulan(x) -> str:
    b = str(x or "")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", b) or b > erp.today()[:7]:
        raise erp.Bad("bulan harus YYYY-MM dan tidak di masa depan")
    return b


def _mata_uang(x) -> str:
    c = str(x or "").upper()
    if not re.fullmatch(r"[A-Z]{3}", c):
        raise erp.Bad("mata uang harus kode ISO 4217 tiga huruf")
    return c


def indeks(currency: str) -> dict:
    return {r["bulan"]: D(r["nilai"]) for r in erp.all_("SELECT bulan,nilai FROM ent_indeks WHERE currency=%s", (currency,))}


def status(currency: str, akhir: str) -> dict | None:
    """Penetapan yang memengaruhi laporan per `akhir` (YYYY-MM-DD), atau None."""
    r = v.sql("SELECT * FROM ent_hiper WHERE currency=%s", (currency,)).fetchone()
    return dict(r) if r and r["mulai"] <= akhir[:7] else None


def saji_ulang(baris: list, ix: dict, ref: str) -> tuple:
    """baris = [(hari, akun, debit-kredit dalam sen)] urut tanggal; ref = bulan unit pengukuran.

    Mengembalikan (saldo saji ulang per akun, hasil posisi moneter; positif = rugi). Baris sesudah `ref` tidak diubah.
    """

    def faktor(bulan: str) -> D:
        m = min(bulan, ref)
        if m not in ix or ref not in ix:
            raise erp.Bad(f"indeks harga {m if m not in ix else ref} belum diisi; saji ulang tidak menebak")
        return ix[ref] / ix[m]

    saldo, asal, lapis = {}, {}, {}
    for hari, akun, n in baris:
        f = faktor(hari[:7]) if erp.ACCOUNTS[akun][1] not in "AL" or akun in NONMONETER else D(1)
        saldo[akun] = saldo.get(akun, D(0)) + D(n) * f
        asal[akun] = asal.get(akun, 0) + n
        if n > 0:
            lapis.setdefault(akun, []).append((n, f))

    def geser(akun: str, baru: D, lawan: str) -> None:
        saldo[lawan] = saldo.get(lawan, D(0)) + saldo[akun] - baru
        saldo[akun] = baru

    for akun in (*PERSEDIAAN, *ASET):
        sisa = asal.get(akun, 0)
        if sisa <= 0:
            continue
        nilai = D(0)
        for n, f in reversed(lapis[akun]):
            ambil = min(n, sisa)
            nilai, sisa = nilai + D(ambil) * f, sisa - ambil
            if not sisa:
                break
        geser(akun, nilai, "5000" if akun in PERSEDIAAN else "5950")
    harga = sum(asal.get(a, 0) for a in ASET)
    if harga > 0:
        rasio = sum(saldo.get(a, D(0)) for a in ASET) / harga
        for akun in AKUMULASI:
            if asal.get(akun):
                geser(akun, D(asal[akun]) * rasio, "5600")
    hasil = {a: _bulat(n) for a, n in saldo.items()}
    return hasil, -sum(hasil.values(), D(0))


def _baris(entitas: str, sampai: str) -> list:
    return [
        (r["d"], r["a"], int(r["n"]))
        for r in erp.all_(
            "SELECT e.day d, l.account a, l.debit-l.credit n FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id "
            "JOIN gl_entity t ON t.entry_id=e.id WHERE t.entity=%s AND e.day<=%s "
            "AND COALESCE(e.src,'') NOT LIKE 'tutup_tahun:%%' ORDER BY e.day,e.id",
            (entitas, sampai),
        )
    ]


def _pasca(baris: list, ix: dict, ref: str, sejak: str | None) -> tuple:
    """Saldo saji ulang sesudah `sejak` (None = semua), hasil moneter, aset neto, dan aset neto saat `sejak`."""
    saldo, moneter = saji_ulang(baris, ix, ref)
    neto = sum((n for a, n in saldo.items() if erp.ACCOUNTS[a][1] in "AL"), D(0))
    if not sejak:
        return saldo, moneter, neto, D(0)
    pra = [b for b in baris if b[0] <= sejak]
    awal = saji_ulang(pra, ix, ref)[0]
    neto0 = sum((n for a, n in awal.items() if erp.ACCOUNTS[a][1] in "AL"), D(0))
    if sejak[:7] <= ref:  # IAS 29.24: aset neto saat akuisisi disaji ulang sebagai ekuitas sejak tanggal itu
        neto0 = _bulat(sum(n for _, a, n in pra if erp.ACCOUNTS[a][1] in "AL") * ix[ref] / ix[sejak[:7]])
    for a in list(saldo):
        if erp.ACCOUNTS[a][1] not in "AL":
            saldo[a] -= awal.get(a, D(0))
    moneter = -(neto - neto0) - sum((n for a, n in saldo.items() if erp.ACCOUNTS[a][1] not in "AL"), D(0))
    return saldo, moneter, neto, neto0


def terjemahkan(unit: dict, akhir: str, st: dict, kurs, sejak: str | None = None) -> tuple:
    """(angka per akun dalam sen mata uang dasar, ringkasan) untuk satu entitas hiperinflasi.

    sejak = tanggal akuisisi: laba rugi dan ekuitas sebelum itu tidak ikut.
    """
    mu, ix = unit["currency"], indeks(unit["currency"])
    ref = min(akhir[:7], st["akhir"] or akhir[:7])
    baris = _baris(unit["code"], akhir)
    saldo, moneter, neto, neto0 = _pasca(baris, ix, ref, sejak)
    lalu = f"{int(ref[:4]) - 1}-12"
    sebelum = [b for b in baris if b[0][:7] <= lalu]
    awal = D(0)
    if sebelum and (not sejak or sejak[:7] <= lalu):
        awal = _bulat(_pasca(sebelum, ix, lalu, sejak)[1] * ix[ref] / ix[lalu])
    akun_moneter = RUGI if moneter > 0 else UNTUNG
    saldo[akun_moneter] = saldo.get(akun_moneter, D(0)) + moneter
    r = kurs(mu, akhir)
    #  sesudah hiperinflasi berakhir (par. 38): transaksi baru kembali ke IAS 21 biasa
    baru = [b for b in baris if b[0][:7] > ref and b[0] > (sejak or "") and erp.ACCOUNTS[b[1]][1] not in "AL"]
    lama = dict(saldo)
    for _, a, n in baru:
        lama[a] -= n
    r_lama = kurs(mu, _akhir_bulan(ref)) if ref < akhir[:7] else r
    out = {a: _bulat(n * (r if erp.ACCOUNTS[a][1] in "AL" else r_lama)) for a, n in lama.items()}
    for d, a, n in baru:
        out[a] += _bulat(D(n) * kurs(mu, d))
    faktor = ix[ref] / ix[min(sejak[:7], ref)] if sejak else D(1)
    return out, {
        "entitas": unit["code"], "mata_uang": mu, "unit_pengukuran": ref,
        "hasil_moneter_neto": float(-moneter / 100), "hasil_moneter_tahun_berjalan": float((awal - moneter) / 100),
        "catatan": "positif = laba, dalam mata uang entitas",
        "aset_neto": neto, "aset_neto_akuisisi": neto0, "faktor_akuisisi": faktor,
    }


def _akhir_bulan(b: str) -> str:
    y, m = map(int, b.split("-"))
    return (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).isoformat()


def a_indeks_set(d, u):
    mu, bulan = _mata_uang(d.get("currency")), _bulan(d.get("bulan"))
    sumber = str(d.get("sumber") or "").strip()[:300]
    try:
        nilai = D(str(d.get("nilai")))
    except InvalidOperation:
        raise erp.Bad("nilai indeks harus angka") from None
    if not nilai.is_finite() or nilai <= 0:
        raise erp.Bad("nilai indeks harus lebih dari 0")
    if len(sumber) < 10:
        raise erp.Bad("sumber resmi wajib (nama lembaga statistik dan tautan atau nomor publikasi)")
    with v.tx():
        lama = indeks(mu).get(bulan)
        if lama is not None and lama != nilai and v.periode_ditutup(bulan + "-01"):
            raise erp.Bad("periode sudah ditutup; indeks bulan itu tidak boleh diubah")
        v.sql(
            "INSERT INTO ent_indeks VALUES(%s,%s,%s,%s,%s) ON CONFLICT (currency,bulan) "
            "DO UPDATE SET nilai=excluded.nilai, sumber=excluded.sumber, oleh=excluded.oleh",
            (mu, bulan, str(nilai), sumber, u["name"]),
        )
    return f"indeks {mu} {bulan} tersimpan"


def a_tetapkan(d, u):
    mu, mulai = _mata_uang(d.get("currency")), _bulan(d.get("mulai"))
    akhir = _bulan(d.get("akhir")) if d.get("akhir") else ""
    dasar = str(d.get("dasar") or "").strip()[:500]
    if len(dasar) < 20:
        raise erp.Bad("dasar pertimbangan IAS 29.3 wajib diisi (min. 20 huruf)")
    if akhir and akhir < mulai:
        raise erp.Bad("bulan berakhir tidak boleh sebelum bulan mulai")
    v.sql(
        "INSERT INTO ent_hiper VALUES(%s,%s,%s,%s,%s) ON CONFLICT (currency) "
        "DO UPDATE SET mulai=excluded.mulai, akhir=excluded.akhir, dasar=excluded.dasar, oleh=excluded.oleh",
        (mu, mulai, akhir, dasar, u["name"]),
    )
    return f"{mu} ditetapkan hiperinflasi sejak {mulai}"


def a_daftar(d, u):
    out = []
    tetap = {r["currency"]: r for r in erp.all_("SELECT * FROM ent_hiper")}
    for mu in sorted({r["currency"] for r in erp.all_("SELECT DISTINCT currency FROM ent_indeks")} | set(tetap)):
        ix = indeks(mu)
        akhir = max(ix, default="")
        dulu = f"{int(akhir[:4]) - 3}{akhir[4:]}" if akhir else ""
        t = tetap.get(mu)
        out.append({
            "currency": mu, "indeks_terakhir": akhir,
            "inflasi_3_tahun_persen": round(float((ix[akhir] / ix[dulu] - 1) * 100), 2) if dulu in ix else None,
            "hiperinflasi_sejak": t["mulai"] if t else "", "berakhir": t["akhir"] if t else "",
            "dasar": t["dasar"] if t else "",
        })
    return out


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {"indeks_set": ("gl", a_indeks_set), "hiper_tetapkan": ("owner", a_tetapkan), "hiper_daftar": ("report", a_daftar)},
        baca={"hiper_daftar"},
    )

