"""VEXRA v31: jurnal 88 modul di buku besar tunggal, plus Radar Peristiwa Dobel.

Jurnal modul (dulu dokumen JSON terpisah) kini disimpan langsung di gl_entries/gl_lines. Modul tetap memakai
antarmuka Toko yang sama (get/put/items "jurnal"); hanya tempat simpannya yang berubah.
  - lingkup  = perusahaan/cabang modul ("HQ", "HQ/KL"), dimensi analitik di kepala jurnal.
  - akun_ops = nama akun asli modul; account = kode bagan akun resmi (PETA).
  - Piutang/persediaan/utang modul memakai akun kontrol sendiri agar rekonsiliasi buku pembantu ERP tetap cocok.
  - Penjualan bot TIDAK disalin: modul membacanya dari jurnal 'sale:' yang sudah ada.
  - Tulisan memakai koneksi core (nama tabel berschema), jadi ikut transaksi modul dan batal bersama.

Radar Peristiwa Dobel: satu kejadian nyata yang dibukukan lewat dua pintu (ERP dan modul) dengan nilai dan pola
debit/kredit sama dalam 7 hari ditampilkan lewat /dobel. Pemilik memutuskan: batal (jurnal balik) atau sah.
Acuan: SAP Universal Journal; pemeriksaan faktur ganda SAP (nilai dan tanggal). Tes: python test_jurnal.py
"""

import json
import os
import time
from datetime import date, datetime
from decimal import Decimal

import db as pg
import vexra_v31_base as v

PETA = {
    "Bank": "1000", "Kas": "1060", "SetaraKas": "1070", "Piutang": "1190", "Persediaan": "1290", "Utang": "2090",
    "UtangKomisi": "2190", "UtangPajak": "2210", "Pendapatan": "4000", "Pendapatan:ongkir": "4100",
    "Pendapatan:ongkir_kemasan": "4100", "HPP": "5000", "Ongkir": "5100", "Kemasan": "5220", "Penyusutan": "5600",
    "AkumulasiPenyusutan": "1595", "Modal": "3000", "Beban": "5200", "Aset": "1610", "Komisi": "5350", "Gaji": "5300",
}
SEMENTARA = "1990"
#  akun penjualan ERP -> nama akun modul (untuk dibaca modul, tidak disimpan ulang)
JUAL = {"1000": "Bank", "4000": "Pendapatan", "4100": "Pendapatan:ongkir", "5000": "HPP", "1200": "Persediaan",
        "2200": "UtangPajak", "5100": "Ongkir", "5200": "Beban", "2110": "Utang"}
SETARA = {"1060": "1000", "1070": "1000", "1050": "1000", "1190": "1100", "1290": "1200", "2090": "2000"}


def kode_akun(nama: str) -> str:
    """Kode resmi untuk nama akun modul. ENV PETA_AKUN="Sewa=5200,Listrik=5200" untuk akun tambahan.
    Yang belum dipetakan masuk 1990 (akun sementara) supaya kelihatan di neraca, bukan hilang."""
    tambahan = dict(x.split("=", 1) for x in os.getenv("PETA_AKUN", "").split(",") if "=" in x)
    akar = nama.split(":")[0]
    for k in (tambahan.get(nama), tambahan.get(akar), PETA.get(nama), PETA.get(akar)):
        if k and k.strip() in v.ACCOUNTS:
            return k.strip()
    return SEMENTARA


def ke_sen(x) -> int:
    n = Decimal(str(x)) * 100
    if n != n.to_integral_value():
        raise v.Bad("buku besar menyimpan 2 desimal; nilai ini lebih teliti: %s" % x)
    return int(n)


class Buku:
    def __init__(self, core) -> None:
        self.db = core.DB
        self.skema = pg.ident(v.sql("SELECT current_schema()").fetchone()[0])

    def _q(self, sql, a=()):
        return self.db.execute(sql.replace("{s}", self.skema), a).fetchall()

    def _baca(self, co, ref=None) -> dict:
        from vexra_v31_dasar import UM

        hasil: dict = {}
        syarat, a = ("e.lingkup=%s AND e.src LIKE 'ops:%%'", [co])
        if ref is not None:
            syarat, a = "e.src=%s", [f"ops:{co}:{ref}"]
        else:  # yang sudah dibatalkan tidak ikut saldo modul
            syarat += " AND NOT EXISTS (SELECT 1 FROM {s}.gl_entries b WHERE b.src='batal:'||e.id)"
        for src, deal, rute, ts, akun, d, c in self._q(
            "SELECT e.src,e.deal,e.rute,e.ts,l.akun_ops,l.debit,l.credit FROM {s}.gl_entries e "
            "JOIN {s}.gl_lines l ON l.entry_id=e.id WHERE " + syarat + " ORDER BY e.id, l.ctid", a):
            j = hasil.setdefault(src[len(f"ops:{co}:"):], {
                "baris": [], "deal": json.loads(deal or "null"), "rute": json.loads(rute or "null"), "ts": ts})
            j["baris"].append([akun, "D" if d else "K", UM(Decimal(d or c) / 100)])
        if co == "HQ":
            awalan = f"WA-{v.TENANT}-"
            syarat, a = "e.src LIKE 'sale:%%'", []
            if ref is not None:
                if not str(ref).startswith(awalan):
                    return hasil
                syarat, a = "e.src=%s", ["sale:" + str(ref)[len(awalan):]]
            for src, day, akun, d, c in self._q(
                "SELECT e.src,e.day,l.account,l.debit,l.credit FROM {s}.gl_entries e "
                "JOIN {s}.gl_lines l ON l.entry_id=e.id WHERE " + syarat + " ORDER BY e.id, l.ctid", a):
                order = src[5:]
                j = hasil.setdefault(awalan + order, {
                    "baris": [], "deal": order, "rute": None,
                    "ts": datetime.fromisoformat(day).replace(tzinfo=v.MYT).timestamp()})
                if akun in JUAL:
                    j["baris"].append([JUAL[akun], "D" if d else "K", UM(Decimal(d or c) / 100)])
        return hasil

    def get(self, co, ref):
        return self._baca(co, ref).get(str(ref))

    def items(self, co):
        return sorted(self._baca(co).items())

    def put(self, co, ref, j) -> None:
        lama = self.get(co, ref)
        if lama:
            if lama["baris"] != j["baris"]:
                raise ValueError("ref jurnal sudah dipakai untuk isi lain: %s" % ref)
            return
        ts = j.get("ts") or time.time()
        hari = datetime.fromtimestamp(ts, v.MYT).date().isoformat()
        if v.periode_ditutup(hari, self.db, self.skema + "."):
            hari = datetime.now(v.MYT).date().isoformat()
        baris = [(kode_akun(a), ke_sen(x) if s == "D" else 0, ke_sen(x) if s == "K" else 0, a)
                 for a, s, x in j["baris"]]
        v.jurnal_post(hari, f"Modul {co} {ref}", baris, f"ops:{co}:{ref}", "modul", db=self.db,
                      skema=self.skema, lingkup=co, deal=json.dumps(j.get("deal")),
                      rute=json.dumps(j.get("rute")), ts=ts)

    def pindah_lama(self) -> int:
        """Sekali saja: jurnal JSON lama (tabel ent) masuk buku besar; asli diganti nama ke jurnal_arsip.
        Salinan penjualan bot (WA-<tenant>-) tidak disalin karena sudah ada sebagai jurnal 'sale:'."""
        n = 0
        with self.db.tx():
            rows = self.db.execute(
                "SELECT company,key,data FROM ent WHERE module=-1 AND key LIKE %s", ("jurnal\x1f%",)).fetchall()
            for co, kunci, data in rows:
                ref = kunci.split("\x1f", 1)[1]
                if not (co == "HQ" and ref.startswith(f"WA-{v.TENANT}-")):
                    self.put(co, ref, json.loads(data))
                    n += 1
                self.db.execute("UPDATE ent SET key=%s WHERE company=%s AND module=-1 AND key=%s",
                                ("jurnal_arsip\x1f" + ref, co, kunci))
        return n


#  ---------- Radar Peristiwa Dobel ----------
def dugaan_dobel(hari: int = 7, mundur: int = 90) -> list:
    """[(id_modul, id_erp, sen, hari_modul, hari_erp)] yang belum dibatalkan atau dinyatakan sah."""
    sejak = date.fromordinal(datetime.now(v.MYT).date().toordinal() - mundur).isoformat()
    jurnal: dict = {}
    for eid, day, src, akun, d, c in v.sql(
        "SELECT e.id,e.day,e.src,l.account,l.debit,l.credit FROM gl_entries e JOIN gl_lines l ON l.entry_id=e.id "
        "WHERE e.day>=%s AND e.src NOT LIKE 'sale:%%' AND e.src NOT LIKE 'batal:%%' "
        "AND NOT EXISTS (SELECT 1 FROM gl_entries b WHERE b.src='batal:'||e.id)", (sejak,)).fetchall():
        x = jurnal.setdefault(eid, [date.fromisoformat(day), src.startswith("ops:"), 0, set()])
        x[2] += d
        x[3].add((SETARA.get(akun, akun), "D" if d else "K"))
    sah = {(r[0], r[1]) for r in v.sql("SELECT modul,erp FROM gl_dobel_sah").fetchall()}
    erp: dict = {}
    for eid, (day, modul, total, pola) in jurnal.items():
        if not modul:
            erp.setdefault((total, frozenset(pola)), []).append((eid, day))
    return [(m, e, total, day.isoformat(), d2.isoformat())
            for m, (day, modul, total, pola) in sorted(jurnal.items()) if modul
            for e, d2 in erp.get((total, frozenset(pola)), [])
            if abs((day - d2).days) <= hari and (m, e) not in sah]


def batalkan(mid: int) -> None:
    """Jurnal balik untuk jurnal modul yang dobel (jurnal asli tidak dihapus)."""
    with v.tx():
        if not any(x[0] == mid for x in dugaan_dobel()):
            raise v.Bad("bukan dugaan dobel")
        baris = [(r[0], r[2], r[1], r[3], (r[4], r[5], r[6])) for r in v.sql(
            "SELECT account,debit,credit,akun_ops,cost_center,profit_center,segment FROM gl_lines WHERE entry_id=%s",
            (mid,)).fetchall()]
        cabang = v.sql("SELECT cabang FROM gl_entries WHERE id=%s", (mid,)).fetchone()[0]
        v.jurnal_post(datetime.now(v.MYT).date().isoformat(), f"Batal dobel #{mid}", baris, f"batal:{mid}", cabang=cabang)


def f_dobel(t, p):
    """Perintah administrator ``/dobel``: daftar, ``/dobel batal <id>``, ``/dobel sah <id_modul> <id_erp>``."""
    if t != v.TENANT:
        return "Buku besar hanya milik tenant instalasi ini."
    try:
        if len(p) == 3 and p[1] == "batal":
            batalkan(int(p[2]))
            return f"Jurnal modul #{p[2]} dibalik."
        if len(p) == 4 and p[1] == "sah":
            v.sql("INSERT INTO gl_dobel_sah VALUES(%s,%s) ON CONFLICT DO NOTHING", (int(p[2]), int(p[3])))
            return "Dicatat sah (bukan dobel)."
    except (ValueError, v.Bad) as e:
        return f"Ditolak: {e}."
    d = dugaan_dobel()
    if not d:
        return "Tidak ada dugaan dobel."
    return "\n".join(f"modul #{m} ({h}) = ERP #{e} ({h2}) RM{s / 100:.2f}" for m, e, s, h, h2 in d[:20]) + (
        "\n/dobel batal <id_modul> atau /dobel sah <id_modul> <id_erp>")


def pasang(core) -> None:
    """Dipanggil vexra_app.susun sebelum lapisan modul bekerja. Idempoten."""
    if core.Toko.buku:
        return
    v.sql("CREATE TABLE IF NOT EXISTS gl_dobel_sah(modul BIGINT, erp BIGINT, PRIMARY KEY(modul,erp))")
    buku = Buku(core)
    buku.pindah_lama()
    core.Toko.buku = buku
    v.cmd("/dobel")(f_dobel)

