"""VEXRA v31: KAS LACI. Uang receh keluar dari laci dicatat 1 sen, prive bos dinilai sebelum diambil.

Masalah yang diselesaikan (umum di distributor/trader kecil): uang laci keluar tanpa catatan, prive bos bercampur
dengan biaya usaha sehingga laba tampak palsu, dan selisih kas akhir shift "dimaklumi" karena receh.

Perintah (admin WhatsApp atau Telegram, satu jalur dengan perintah lain lewat @v.cmd):
  /kas modal <RM>              isi laci dari kas/bank (dana tetap/imprest)
  /kas ambil <RM> <ket>        biaya usaha dari laci; kategori ditebak dari kata kunci, akun 5210 Biaya dari laci
  /kas prive <RM> [ket]        pengambilan pribadi bos; dinilai HIJAU/MERAH sebelum dibukukan ke 3200 Prive pemilik
  /kas setor <RM>              laci kelebihan uang, dikembalikan ke kas/bank
  /kas tutup <RM fisik>        hitung fisik laci; selisih sekecil 1 sen dibukukan ke 5910 Selisih kas dan dilaporkan
  /kas plafon <RM>             plafon prive per bulan (kalender zona usaha)
  /kas saldo                   saldo laci menurut buku, prive bulan ini, selisih bulan ini
  /kas catat <kalimat bebas>   "ambil rm 12 kas laci buat lakban" atau "bos ambil rm 200" (BM/Indo/Inggris)

Aturan yang dijaga (semua di satu fungsi murni, diuji tanpa database):
  - Angka hanya desimal teks maksimal 2 digit; tidak lewat float. Sen bulat ke jurnal_post (satu-satunya penulis buku besar).
  - Prive MERAH bila melebihi plafon bulan ini atau melebihi uang di laci menurut buku. MERAH ditolak kecuali
    kalimat diakhiri "TETAP AMBIL"; pengambilan paksa tercatat di rantai audit (hash) selamanya.
  - Biaya adalah fakta yang sudah terjadi: tetap dibukukan walau saldo laci tercatat kurang, disertai peringatan
    (tanda uang masuk laci belum dicatat).
  - Satu transaksi basis data per gerakan: baris kas_gerak + jurnal + audit atomik; serial dengan tx() bawaan.

Acuan: akuntansi dana kas kecil sistem imprest (fungsi akun "Cash Over and Short" untuk selisih) dan pemisahan
prive dari beban usaha (prive adalah pengurang ekuitas, bukan biaya).
Pemasangan: vexra_v31_kas.pasang() oleh vexra_app.susun (tabel + perintah /kas + penafsir kalimat bebas).
Tes: python test_kas.py
"""

import re
import time
from datetime import datetime
from decimal import Decimal

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi

PAKSA = "TETAP AMBIL"
#  kode akun buku besar tunggal (vexra_v31_base.ACCOUNTS)
BANK, LACI, BIAYA, PRIVE, SELISIH = "1000", "1050", "5210", "3200", "5910"

#  kata kunci -> kategori; urutan = prioritas (kata kerja perbaikan mengalahkan kata benda: "servis lori" = PERBAIKAN).
#  Hanya kata utuh, supaya "pending" tidak terbaca "pen".
KATEGORI = (
    ("PERBAIKAN", {"servis", "service", "repair", "baiki", "perbaikan", "bateri", "battery"}),
    ("PERLENGKAPAN", {"lakban", "plastik", "kertas", "tali", "pen", "label", "kardus", "box", "tape", "staples"}),
    ("TRANSPORT", {"parkir", "tol", "toll", "minyak", "petrol", "bensin", "grab", "gojek", "ongkos", "lori"}),
    ("KONSUMSI", {"makan", "minum", "kopi", "teh", "snack", "lunch", "nasi", "air"}),
    ("KEBERSIHAN", {"sabun", "pel", "sapu", "sampah", "cuci"}),
)

SQL_TABEL = (
    "CREATE TABLE IF NOT EXISTS kas_gerak(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, jenis TEXT NOT NULL, "
    "sen BIGINT NOT NULL CHECK(sen>0), ket TEXT NOT NULL DEFAULT '', kategori TEXT NOT NULL DEFAULT '', "
    "paksa SMALLINT NOT NULL DEFAULT 0 CHECK(paksa IN (0,1)), dibuat DOUBLE PRECISION NOT NULL)",
    "CREATE INDEX IF NOT EXISTS kas_gerak_t ON kas_gerak(tenant_id, jenis, dibuat)",
    "CREATE TABLE IF NOT EXISTS kas_tutup(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, diharapkan BIGINT NOT NULL, "
    "fisik BIGINT NOT NULL, selisih BIGINT NOT NULL, dibuat DOUBLE PRECISION NOT NULL)",
)


#  ---------- fungsi murni ----------
def baca_sen(teks) -> int:
    """'12', 'RM12.50', '12,50' -> sen. Menolak lebih dari 2 desimal, nol, negatif, dan di atas MAKS_NILAI."""
    t = str(teks).strip().lower().removeprefix("rm").strip()
    if "," in t and "." not in t:
        t = t.replace(",", ".")  # 12,50 gaya Indonesia/Malaysia
    elif "," in t:
        t = t.replace(",", "")  # 1,250.50 pemisah ribuan gaya Inggris
    if not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", t):
        raise ValueError("nominal harus angka dengan paling banyak 2 desimal")
    d = Decimal(t)
    if d <= 0:
        raise ValueError("nominal harus lebih dari nol")
    v.money(str(d))  # satu batas maksimum yang sama dengan seluruh perintah lain (MAKS_NILAI)
    return int(d * 100)


def rm(sen: int) -> str:
    return f"{Decimal(sen) / 100:,.2f}"


def kategori(ket: str) -> str:
    kata = set(re.findall(r"[a-z]+", str(ket).lower()))
    for nama, kunci in KATEGORI:
        if kata & kunci:
            return nama
    return "LAIN"


def jurnal(jenis: str, sen: int):
    akun = {
        "modal": (LACI, BANK),
        "ambil": (BIAYA, LACI),
        "prive": (PRIVE, LACI),
        "setor": (BANK, LACI),
    }[jenis]
    return [(akun[0], sen, 0), (akun[1], 0, sen)]


def jurnal_selisih(diharapkan: int, fisik: int):
    """Kurang -> beban SELISIH_KAS; lebih -> pendapatan SELISIH_KAS. Kosong bila pas."""
    s = fisik - diharapkan
    if s < 0:
        return [(SELISIH, -s, 0), (LACI, 0, -s)]
    if s > 0:
        return [(LACI, s, 0), (SELISIH, 0, s)]
    return []


def vonis_prive(prive_bulan: int, baru: int, plafon: int | None, saldo_laci: int):
    """('HIJAU'|'MERAH', alasan[]). Plafon None = belum ditetapkan: hanya batas uang di laci yang berlaku."""
    alasan = []
    if baru > saldo_laci:
        alasan.append(f"laci menurut buku hanya RM{rm(saldo_laci)}, diminta RM{rm(baru)}")
    if plafon is not None and prive_bulan + baru > plafon:
        alasan.append(
            f"prive bulan ini jadi RM{rm(prive_bulan + baru)} melewati plafon RM{rm(plafon)} (lebih RM{rm(prive_bulan + baru - plafon)})"
        )
    return ("MERAH" if alasan else "HIJAU"), alasan


_AMBIL = re.compile(r"\b(?:ambil|keluar|guna|pakai|beli|bayar)\b", re.I)
_LACI = re.compile(r"\b(?:kas\s+laci|laci|petty\s*cash)\b", re.I)
_NOMINAL = re.compile(r"\b(?:rm|rp|myr)\s*(\d[\d.,]*)", re.I)


def tafsir_bebas(kalimat: str):
    """Kalimat bebas -> (jenis, sen, ket) atau None. Sengaja ketat: butuh nominal bertanda RM dan
    kata 'laci' (biaya) atau 'bos/prive' (pribadi); kalimat samar tidak pernah membukukan uang."""
    import vexra_v31_lokal as lk

    kalimat = lk.masuk(kalimat, lk.mata_uang())
    m = _NOMINAL.findall(kalimat)
    if len(m) != 1 or not _AMBIL.search(kalimat) and "prive" not in kalimat.lower():
        return None
    try:
        sen = baca_sen(m[0].rstrip(".,"))
    except ValueError:
        return None
    ket = _NOMINAL.sub(" ", kalimat)
    pribadi = bool(re.search(r"\b(?:bos|boss|owner|prive)\b", kalimat, re.I)) and not _LACI.search(kalimat)
    if pribadi:
        return "prive", sen, re.sub(r"\s+", " ", ket).strip()
    if _LACI.search(kalimat):
        return "ambil", sen, re.sub(r"\s+", " ", ket).strip()
    return None


#  ---------- basis data ----------
def saldo_laci(t: str, cabang: str | None = None) -> int:
    """cabang None = seluruh perusahaan; "" = laci pusat."""
    if t != v.TENANT:
        raise ValueError("kas laci hanya untuk tenant instalasi ini")
    q, a = "SELECT COALESCE(SUM(l.debit)-SUM(l.credit),0) FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id WHERE l.account=%s", [LACI]
    if cabang is not None:
        q, a = q + " AND e.cabang=%s", a + [cabang]
    r = v.sql(q, tuple(a)).fetchone()
    return int(r[0])


def bukukan(memo: str, baris, src: str, waktu: float | None = None, cabang: str = "") -> None:
    """Jurnal kas ke buku besar tunggal. Ref ganda membatalkan seluruh transaksi pemanggil."""
    hari = datetime.fromtimestamp(waktu or time.time(), v.MYT).date().isoformat()
    if v.periode_ditutup(hari):
        hari = datetime.now(v.MYT).date().isoformat()
    if not v.jurnal_post(hari, memo, baris, src, cabang=cabang):
        raise v.pg.IntegrityError("ref jurnal sudah dibukukan: " + src)


def pindah_buku_lama() -> int:
    """Sekali saja: gerakan kas dari tabel ledger_lines lama dipindahkan ke buku besar tunggal, lalu tabel lama
    diarsipkan. Baris 'sale:' tidak disalin (sudah/akan dibukukan jurnal penjualan ERP), 'biaya:' tidak disalin
    (di buku utama biaya penjualan lama sudah dianggap terbayar, menyalinnya berarti mencatat dua kali)."""
    peta = {"KAS": BANK, "KAS_LACI": LACI, "BIAYA_OPS": BIAYA, "PRIVE": PRIVE, "SELISIH_KAS": SELISIH}
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext('vexra:pindah_ledger_lines'))")
        if not v.sql("SELECT to_regclass('ledger_lines') IS NOT NULL").fetchone()[0]:
            return 0
        jurnal_lama: dict = {}
        for ref, akun, d, c in v.sql(
            "SELECT ref,akun,debit,kredit FROM ledger_lines WHERE tenant_id=%s AND ref LIKE 'kas:%%'", (v.TENANT,)
        ).fetchall():
            jurnal_lama.setdefault(ref, []).append((peta[akun], int(d), int(c)))
        for ref, baris in sorted(jurnal_lama.items()):
            bagian = ref.split(":")
            tabel = "kas_tutup" if bagian[1] == "tutup" else "kas_gerak"
            r = v.sql(f"SELECT dibuat FROM {tabel} WHERE id=%s", (int(bagian[-1]),)).fetchone()  # nosec B608
            bukukan("Pindahan " + ref, baris, ref, r[0] if r else None)
        v.sql("ALTER TABLE ledger_lines RENAME TO ledger_lines_arsip")
        return len(jurnal_lama)


def awal_bulan() -> float:
    d = datetime.now(v.MYT)
    return datetime(d.year, d.month, 1, tzinfo=v.MYT).timestamp()


def jumlah_bulan(t: str, jenis: str) -> int:
    r = v.sql(
        "SELECT COALESCE(SUM(sen),0) FROM kas_gerak WHERE tenant_id=%s AND jenis=%s AND dibuat>=%s",
        (t, jenis, awal_bulan()),
    ).fetchone()
    return int(r[0])


def plafon(t: str) -> int | None:
    x = v.kv_get(f"kas:plafon:{t}", "")
    return int(x) if x else None


def _sesi(t: str):
    return v.Sess(buyer_id="KAS", tenant_id=t)


def gerak(t: str, jenis: str, sen: int, ket: str = "", paksa: bool = False, cabang: str | None = None) -> dict:
    """Satu gerakan kas laci, atomik. Mengembalikan {'status': 'OK'|'MERAH', ...}."""
    with v.tx():
        saldo = saldo_laci(t, cabang)
        peringatan = []
        if jenis == "prive":
            warna, alasan = vonis_prive(jumlah_bulan(t, "prive"), sen, plafon(t), saldo)
            if warna == "MERAH" and not paksa:
                return {"status": "MERAH", "alasan": alasan, "saldo": saldo}
            if warna == "MERAH":
                peringatan = alasan
        elif jenis in ("setor",) and sen > saldo:
            return {"status": "DITOLAK", "alasan": [f"laci menurut buku hanya RM{rm(saldo)}"], "saldo": saldo}
        elif jenis == "ambil" and sen > saldo:
            peringatan = [f"saldo laci menurut buku RM{rm(saldo)} kurang dari biaya; ada uang masuk laci yang belum dicatat?"]
        kat = kategori(ket) if jenis == "ambil" else ""
        gid = v.sql(
            "INSERT INTO kas_gerak(tenant_id,jenis,sen,ket,kategori,paksa,dibuat,cabang) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (t, jenis, sen, ket[:200], kat, int(bool(peringatan and jenis == "prive")), time.time(), cabang or ""),
        ).fetchone()[0]
        bukukan(f"Kas {jenis} #{gid}", jurnal(jenis, sen), f"kas:{gid}", cabang=cabang or "")
        v.audit(_sesi(t), "KAS_" + jenis.upper() + ("_PAKSA" if peringatan and jenis == "prive" else ""),
                {"id": gid, "sen": sen, "ket": ket[:200], "kategori": kat, "peringatan": peringatan})
        return {"status": "OK", "id": gid, "saldo": saldo_laci(t, cabang), "kategori": kat, "peringatan": peringatan}


def tutup(t: str, fisik: int, cabang: str | None = None) -> dict:
    """Hitung fisik. fisik boleh 0 (laci kosong), makanya parameter sen bulat >= 0, bukan baca_sen."""
    with v.tx():
        harap = saldo_laci(t, cabang)
        selisih = fisik - harap
        bar = jurnal_selisih(harap, fisik)
        tid = v.sql(
            "INSERT INTO kas_tutup(tenant_id,diharapkan,fisik,selisih,dibuat,cabang) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id",
            (t, harap, fisik, selisih, time.time(), cabang or ""),
        ).fetchone()[0]
        if bar:
            bukukan(f"Tutup kas #{tid}", bar, f"kas:tutup:{tid}", cabang=cabang or "")
        v.audit(_sesi(t), "KAS_TUTUP", {"id": tid, "diharapkan": harap, "fisik": fisik, "selisih": selisih})
        return {"id": tid, "diharapkan": harap, "fisik": fisik, "selisih": selisih}


def laporan(t: str) -> str:
    awal = awal_bulan()
    per_kat = v.sql(
        "SELECT kategori, SUM(sen) FROM kas_gerak WHERE tenant_id=%s AND jenis='ambil' AND dibuat>=%s GROUP BY kategori ORDER BY 2 DESC",
        (t, awal),
    ).fetchall()
    selisih = v.sql(
        "SELECT COALESCE(SUM(selisih),0), COUNT(*) FILTER (WHERE selisih<>0) FROM kas_tutup WHERE tenant_id=%s AND dibuat>=%s",
        (t, awal),
    ).fetchone()
    pr, pl = jumlah_bulan(t, "prive"), plafon(t)
    baris = [f"Laci menurut buku: RM{rm(saldo_laci(t))}"]
    baris.append(f"Prive bulan ini: RM{rm(pr)}" + (f" dari plafon RM{rm(pl)} ({'MERAH' if pr > pl else 'HIJAU'})" if pl is not None else " (plafon belum ditetapkan: /kas plafon <RM>)"))
    total_biaya = sum(int(x[1]) for x in per_kat)
    baris.append(f"Biaya dari laci: RM{rm(total_biaya)}" + "".join(f"\n  {x[0] or 'LAIN'}: RM{rm(int(x[1]))}" for x in per_kat))
    baris.append(f"Selisih tutup shift bulan ini: RM{rm(abs(int(selisih[0])))} {'kurang' if int(selisih[0]) < 0 else 'lebih' if int(selisih[0]) > 0 else '(pas)'} dalam {int(selisih[1])} kali tutup tidak pas")
    return "\n".join(baris)


#  ---------- perintah ----------
def jawab(t: str, p: list) -> str:
    """p = token setelah '/kas'. Fungsi tunggal untuk perintah slash dan kalimat bebas."""
    if not p:
        return "Pakai: /kas modal|ambil|prive|setor|tutup|plafon|saldo|catat. Contoh: /kas ambil 12 lakban"
    sub, arg = p[0].lower(), p[1:]
    if sub == "saldo":
        return laporan(t)
    if sub == "catat":
        h = tafsir_bebas(" ".join(arg))
        if not h:
            return "Kalimat kurang jelas. Contoh: 'ambil rm 12 kas laci buat lakban' atau 'bos ambil rm 200'."
        return jawab(t, [h[0], f"{Decimal(h[1]) / 100:.2f}", *h[2].split()])
    if sub == "plafon":
        s = baca_sen(arg[0])
        v.kv_set(f"kas:plafon:{t}", str(s))
        return f"Plafon prive per bulan: RM{rm(s)}."
    if sub == "tutup":
        if not arg:
            raise ValueError("fisik wajib")
        x = arg[0].lower().removeprefix("rm")
        r = tutup(t, 0 if x in ("0", "0.00", "0,00") else baca_sen(x))
        if r["selisih"] == 0:
            return f"Laci pas RM{rm(r['fisik'])}. Tutup shift #{r['id']} tercatat."
        arah = "KURANG" if r["selisih"] < 0 else "LEBIH"
        return (f"SELISIH {arah} RM{rm(abs(r['selisih']))}: buku RM{rm(r['diharapkan'])}, fisik RM{rm(r['fisik'])}. "
                f"Dibukukan ke akun Selisih kas (tutup #{r['id']}). Telusuri struk shift ini.")
    if sub not in ("modal", "ambil", "prive", "setor"):
        return "Sub-perintah tidak dikenal. Ketik /kas untuk daftar."
    if not arg:
        raise ValueError("nominal wajib")
    ket = " ".join(arg[1:])
    paksa = ket.upper().endswith(PAKSA)
    if paksa:
        ket = ket[: -len(PAKSA)].strip()
    sen = baca_sen(arg[0])
    r = gerak(t, sub, sen, ket, paksa and sub == "prive")
    if r["status"] == "MERAH":
        return ("VONIS MERAH: " + "; ".join(r["alasan"]) +
                f". Tetap mau ambil? Ulangi: /kas prive {arg[0]} {ket} {PAKSA} (tercatat permanen).")
    if r["status"] == "DITOLAK":
        return "Ditolak: " + "; ".join(r["alasan"])
    kata = {"modal": "Laci diisi", "ambil": f"Biaya {r['kategori']} dibukukan", "prive": "Prive dibukukan", "setor": "Disetor ke kas"}[sub]
    out = f"{kata} RM{rm(sen)} (#{r['id']}). Saldo laci RM{rm(r['saldo'])}."
    if sub == "prive":
        out = ("VONIS HIJAU. " if not r["peringatan"] else "DIPAKSA MERAH. ") + out
    return out + "".join("\nPeringatan: " + x for x in r["peringatan"])


def f_kas(t, p):
    return jawab(t, p[1:])


def _kalimat_bebas(t, teks):
    """Admin cukup mengetik 'bos ambil rm 200' atau 'ambil rm 12 kas laci buat lakban' (tanpa garis miring)."""
    h = tafsir_bebas(teks)
    if h is None:
        return None  # bukan urusan kas: lanjut ke jalur biasa
    try:
        return jawab(t, ["catat", teks])
    except ValueError as e:
        return f"Kas: {e}"


_terpasang: set = set()


def pasang() -> None:
    """Dipanggil perakit aplikasi (vexra_app.susun). Idempoten: dua kali tidak mendaftar dua kali."""
    if id(v) in _terpasang:
        return
    for q in SQL_TABEL:
        v.sql(q)
    migrasi.naik(v._db, "035_kas_cabang")
    pindah_buku_lama()
    v.cmd("/kas")(f_kas)
    v.admin_bebas(_kalimat_bebas)
    _terpasang.add(id(v))

