"""VEXRA v31: dimensi controlling (cost center, profit center, segment) di buku besar tunggal.

Pola SAP: cost center menginduk ke profit center, segment milik profit center; dimensi diturunkan otomatis oleh
penulis tunggal jurnal_post saat jurnal dibuat, hanya pada baris laba rugi. Alokasi memindahkan biaya antar cost
center lewat jurnal berimbang pada akun yang sama, sehingga total buku besar tidak berubah.
Radar Biaya Yatim: baris laba rugi tanpa dimensi dikelompokkan supaya aturan yang kurang terlihat.
Acuan: IFRS 8 (segmen operasi); SAP S/4HANA profit center, segment, dan universal allocation.
Batas: neraca tidak dipecah per dimensi (belum ada document splitting). Tes: python test_dimensi.py
"""

import json
import re
from calendar import monthrange
from decimal import Decimal

import vexra_v31_base as v
import vexra_v31_erp as erp

KOLOM = {"cost_center": "l.cost_center", "profit_center": "l.profit_center", "segment": "l.segment", "cabang": "e.cabang"}
PL = tuple(a for a, (_, k) in v.ACCOUNTS.items() if k in "RX")

SKEMA = (
    "CREATE TABLE IF NOT EXISTS co_siklus(kode TEXT PRIMARY KEY, asal TEXT NOT NULL, penerima TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS ix_gl_cc ON gl_lines(cost_center) WHERE cost_center<>''",
)


def _kode(x) -> str:
    k = str(x or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{1,16}", k):
        raise erp.Bad("kode: 1-16 huruf, angka, _ atau -")
    return k


def _bulan(x) -> str:
    b = str(x or erp.today()[:7])
    erp.day_of(b + "-01")
    return b


def a_pusat(d, u):
    """Buat/ubah pusat biaya atau laba. jenis CC|PC; induk = profit center (untuk CC); segment (untuk PC)."""
    kode, jenis = _kode(d.get("kode")), str(d.get("jenis", "")).upper()
    if jenis not in ("CC", "PC"):
        raise erp.Bad("jenis: CC atau PC")
    lama = v.sql("SELECT jenis FROM co_pusat WHERE kode=%s", (kode,)).fetchone()
    if lama and lama[0] != jenis:
        raise erp.Bad("kode sudah dipakai jenis lain")
    induk = erp.pusat_sah("", d.get("induk"))[1] if jenis == "CC" else ""
    segment = str(d.get("segment") or "").strip()[:40] if jenis == "PC" else ""
    aktif = 0 if str(d.get("aktif", "")).lower() == "tidak" else 1
    v.sql("INSERT INTO co_pusat VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(kode) DO UPDATE SET nama=excluded.nama, "
          "segment=excluded.segment, induk=excluded.induk, aktif=excluded.aktif",
          (kode, jenis, erp.text(d.get("nama"), 80), segment, induk, aktif))
    return "disimpan"


def a_aturan(d, u):
    """Aturan penurunan: akun / awalan sumber (sale:, produk:A, po:, ops:HQ/KL) / lingkup modul -> CC dan/atau PC."""
    akun, sumber = str(d.get("akun") or "").strip(), str(d.get("sumber") or "").strip()[:60]
    lingkup = str(d.get("lingkup") or "").strip().upper()[:40]
    if akun and akun not in PL:
        raise erp.Bad("akun harus akun laba rugi")
    cc, pc = erp.pusat_sah(d.get("cost_center"), d.get("profit_center"))
    if not (cc or pc):
        v.sql("DELETE FROM co_aturan WHERE akun=%s AND sumber=%s AND lingkup=%s", (akun, sumber, lingkup))
        return "aturan dihapus"
    v.sql("INSERT INTO co_aturan(akun,sumber,lingkup,cost_center,profit_center) VALUES(%s,%s,%s,%s,%s) "
          "ON CONFLICT(akun,sumber,lingkup) DO UPDATE SET cost_center=excluded.cost_center, "
          "profit_center=excluded.profit_center", (akun, sumber, lingkup, cc, pc))
    return "aturan disimpan"


def a_daftar(d, u):
    """Daftar pusat, aturan, dan siklus alokasi."""
    return {"pusat": erp.all_("SELECT * FROM co_pusat ORDER BY jenis,kode"),
            "aturan": erp.all_("SELECT * FROM co_aturan ORDER BY id"),
            "siklus": erp.all_("SELECT * FROM co_siklus ORDER BY kode")}


def laba_rugi(dimensi: str, bulan: str, entity: str = "") -> dict:
    """{kode_dimensi: {pendapatan, beban, laba}} dalam sen; kode "" = belum berdimensi. Jumlah semua baris
    sama dengan laba rugi buku besar bulan itu."""
    if dimensi not in KOLOM:
        raise erp.Bad("dimensi: cost_center, profit_center, segment, atau cabang")
    hasil: dict = {}
    for kode, akun, n in v.sql(
        f"SELECT {KOLOM[dimensi]}, l.account, SUM(l.debit-l.credit) FROM gl_lines l "  # nosec B608 - kolom dari daftar tetap
        "JOIN gl_entries e ON e.id=l.entry_id LEFT JOIN gl_entity t ON t.entry_id=e.id "
        "WHERE e.day>=%s AND e.day<=%s AND e.src NOT LIKE 'tutup_tahun:%%' AND COALESCE(t.entity,'')=%s "
        "AND l.account = ANY(%s) GROUP BY 1,2", (bulan + "-01", bulan + "-31", entity, list(PL))).fetchall():
        x = hasil.setdefault(kode, {"pendapatan": 0, "beban": 0, "laba": 0})
        n = int(n)
        if v.ACCOUNTS[akun][1] == "R":
            x["pendapatan"] -= n
        else:
            x["beban"] += n
        x["laba"] -= n
    return hasil


def a_laba(d, u):
    """Laba rugi per dimensi: cost_center, profit_center, segment, atau cabang; bulan YYYY-MM."""
    erp.sync_sales()
    s = laba_rugi(str(d.get("dimensi") or "profit_center"), _bulan(d.get("bulan")), str(d.get("entity") or ""))
    return [{"kode": k or "(belum berdimensi)", **{n: erp.rm(x) for n, x in s[k].items()}} for k in sorted(s)]


def _bagi(total: int, persen: list) -> list:
    """Bagi sen bulat menurut persen; sisa pembulatan diberikan ke pecahan terbesar. Jumlahnya selalu = total."""
    tepat = [Decimal(abs(total)) * p / 100 for p in persen]
    hasil = [int(x) for x in tepat]
    for i in sorted(range(len(tepat)), key=lambda i: hasil[i] - tepat[i])[: abs(total) - sum(hasil)]:
        hasil[i] += 1
    return [x if total >= 0 else -x for x in hasil]


def a_siklus(d, u):
    """Siklus alokasi: cost center asal dan penerima "IT=60,HR=40" (total 100). penerima kosong = hapus."""
    kode = _kode(d.get("kode"))
    if not d.get("penerima"):
        v.sql("DELETE FROM co_siklus WHERE kode=%s", (kode,))
        return "siklus dihapus"
    asal = erp.pusat_sah(d.get("asal"), "")[0]
    try:
        bagian = [(erp.pusat_sah(a, "")[0], Decimal(b.strip()))
                  for a, b in (x.split("=", 1) for x in str(d["penerima"]).split(","))]
        sah = (all(a and b > 0 for a, b in bagian) and sum(b for _, b in bagian) == 100
               and len({a for a, _ in bagian}) == len(bagian) and asal not in {a for a, _ in bagian})
    except (ValueError, ArithmeticError):
        sah = False
    if not asal or not sah:
        raise erp.Bad("asal wajib; penerima unik selain asal, persen positif, total 100")
    v.sql("INSERT INTO co_siklus VALUES(%s,%s,%s) ON CONFLICT(kode) DO UPDATE SET asal=excluded.asal, "
          "penerima=excluded.penerima", (kode, asal, json.dumps([[a, str(b)] for a, b in bagian])))
    return "siklus disimpan"


def susun_alokasi(kode: str, bulan: str) -> list:
    """Baris jurnal alokasi untuk saldo cost center asal yang BELUM dialokasikan pada bulan itu."""
    s = v.sql("SELECT asal,penerima FROM co_siklus WHERE kode=%s", (kode,)).fetchone()
    if not s:
        raise erp.Bad("siklus tidak ditemukan")
    asal, bagian = s[0], json.loads(s[1])
    baris: list = []
    for akun, pc, seg, n in v.sql(
        "SELECT l.account,l.profit_center,l.segment,SUM(l.debit-l.credit) FROM gl_lines l "
        "JOIN gl_entries e ON e.id=l.entry_id LEFT JOIN gl_entity t ON t.entry_id=e.id "
        "WHERE l.cost_center=%s AND e.day>=%s AND e.day<=%s AND e.src NOT LIKE 'tutup_tahun:%%' "
        "AND t.entry_id IS NULL AND l.account = ANY(%s) GROUP BY 1,2,3 HAVING SUM(l.debit-l.credit)<>0 ORDER BY 1,2,3",
        (asal, bulan + "-01", bulan + "-31", list(PL))).fetchall():
        n = int(n)
        baris.append((akun, max(-n, 0), max(n, 0), None, (asal, pc, seg)))
        for (cc, _), x in zip(bagian, _bagi(n, [Decimal(p) for _, p in bagian])):
            induk = v.sql("SELECT c.induk, COALESCE(p.segment,'') FROM co_pusat c LEFT JOIN co_pusat p ON p.kode=c.induk "
                          "WHERE c.kode=%s", (cc,)).fetchone()
            tujuan = (cc, induk[0], induk[1]) if induk and induk[0] else (cc, pc, seg)
            baris.append((akun, max(x, 0), max(-x, 0), None, tujuan))
    return [b for b in baris if b[1] or b[2]]


def a_alokasi(d, u):
    """Jalankan alokasi satu siklus untuk bulan YYYY-MM. jalankan=ya membukukan; selain itu hanya pratinjau.
    Aman diulang: hanya saldo yang belum dialokasikan yang diproses."""
    kode, bulan = _kode(d.get("kode")), _bulan(d.get("bulan"))
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", ("vexra:alokasi:" + kode,))
        baris = susun_alokasi(kode, bulan)
        if str(d.get("jalankan", "")).lower() != "ya":
            return [{"akun": a, "debit": erp.rm(x), "credit": erp.rm(c), "cost_center": dim[0]}
                    for a, x, c, _, dim in baris]
        if not baris:
            return "tidak ada saldo yang perlu dialokasikan"
        n = v.sql("SELECT COUNT(*) FROM gl_entries WHERE src LIKE %s", (f"alokasi:{kode}:{bulan}:%",)).fetchone()[0]
        akhir = f"{bulan}-{monthrange(int(bulan[:4]), int(bulan[5:]))[1]}"
        erp.post(min(akhir, erp.today()), f"Alokasi {kode} {bulan}", baris, f"alokasi:{kode}:{bulan}:{n + 1}", u["name"])
    return "alokasi dibukukan"


def a_yatim(d, u):
    """Radar Biaya Yatim: baris laba rugi tanpa dimensi pada bulan itu, dikelompokkan per akun dan asal."""
    b = _bulan(d.get("bulan"))
    return [{"akun": r[0], "nama": v.ACCOUNTS[r[0]][0], "sumber": r[1] + ":", "baris": r[2], "nilai": erp.rm(int(r[3]))}
            for r in v.sql(
                "SELECT l.account, split_part(e.src,':',1), COUNT(*), SUM(ABS(l.debit-l.credit)) FROM gl_lines l "
                "JOIN gl_entries e ON e.id=l.entry_id WHERE e.day>=%s AND e.day<=%s AND e.src NOT LIKE 'tutup_tahun:%%' "
                "AND l.cost_center='' AND l.profit_center='' AND l.account = ANY(%s) GROUP BY 1,2 ORDER BY 4 DESC LIMIT 30",
                (b + "-01", b + "-31", list(PL))).fetchall()]


def a_isi_lama(d, u):
    """Terapkan aturan ke baris bulan YYYY-MM yang masih kosong (periode terbuka saja). Nilai tidak berubah."""
    b = _bulan(d.get("bulan"))
    if erp.closed(b + "-01"):
        raise erp.Bad("periode sudah ditutup")
    n = 0
    with v.tx():
        for eid, src, tanda, lingkup, akun in v.sql(
            "SELECT e.id,e.src,e.tanda,e.lingkup,l.account FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id "
            "WHERE e.day>=%s AND e.day<=%s AND l.cost_center='' AND l.profit_center='' AND l.account = ANY(%s) "
            "GROUP BY 1,2,3,4,5", (b + "-01", b + "-31", list(PL))).fetchall():
            cc, pc, seg = v.turunkan_dimensi(akun, src, tanda, lingkup)
            if cc or pc:
                n += v.sql("UPDATE gl_lines SET cost_center=%s, profit_center=%s, segment=%s WHERE entry_id=%s "
                           "AND account=%s AND cost_center='' AND profit_center=''", (cc, pc, seg, eid, akun)).rowcount
    return f"{n} baris diisi"


AKSI = {
    "dimensi_pusat": ("owner", a_pusat), "dimensi_aturan": ("owner", a_aturan), "dimensi_daftar": ("report", a_daftar),
    "laba_dimensi": ("report", a_laba), "alokasi_siklus": ("owner", a_siklus), "alokasi_jalankan": ("gl", a_alokasi),
    "biaya_yatim": ("report", a_yatim), "dimensi_isi_lama": ("owner", a_isi_lama),
}


def pasang() -> None:
    for q in SKEMA:
        v.sql(q)
    erp.daftarkan_aksi(AKSI, baca={"dimensi_daftar", "laba_dimensi", "biaya_yatim"})

