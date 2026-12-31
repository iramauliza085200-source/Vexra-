#!/usr/bin/env python3
"""VEXRA ENTERPRISE: lapisan di atas ERP. Dipasang otomatis oleh vexra_v31_growth.

Isi: multi-entitas + konsolidasi + antar-perusahaan, kurs, tutup buku, jurnal balik, neraca saldo,
persetujuan dua orang (maker-checker), MFA TOTP, logout, daftar sanksi resmi (OFAC, PBB, UK),
penyaringan pemasok, /readyz.
ENV: ERP_BASE_CURRENCY=MYR  ERP_APPROVAL_LIMIT=10000  FEEDS_AUTO=1  FEEDS_HOURS=12
Tes: python vexra_v31_enterprise.py --selftest     Reset MFA: python vexra_v31_enterprise.py --reset-mfa <nama>
Konsolidasi: aset/liabilitas kurs penutup; pendapatan/beban/modal kurs tanggal transaksi; selisih ke OCI.
Anak yang tidak dimiliki penuh, goodwill, dan hilang kendali: vexra_v31_grup. Anak bermata uang hiperinflasi: vexra_v31_ias29.
"""

from __future__ import annotations
from vexra_v31_waktu import hari_ini
import asyncio
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
from vexra_v31_rahasia import buka, sandi
import struct
import sys
import time
import urllib.request
from vexra_v31_url import buka as buka_url
import vexra_v31_grup as grup
import vexra_v31_ias29 as ias29
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as defused_fromstring
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_HALF_UP

g = erp = v = nx = None
BASE = os.getenv("ERP_BASE_CURRENCY", "MYR").upper()

SCHEMA = """
CREATE TABLE IF NOT EXISTS ent_entity(code TEXT PRIMARY KEY, name TEXT, currency TEXT);
CREATE TABLE IF NOT EXISTS ent_fx(day TEXT, currency TEXT, rate TEXT, src TEXT, PRIMARY KEY(day, currency));
CREATE TABLE IF NOT EXISTS ent_tender(id TEXT PRIMARY KEY, tujuan TEXT, buyer TEXT, nilai TEXT, mata_uang TEXT, biaya TEXT, ongkir TEXT, kemasan TEXT, tenggat TEXT, by_name TEXT);
CREATE TABLE IF NOT EXISTS ent_legal(country TEXT PRIMARY KEY, source TEXT, by_name TEXT, day TEXT);
CREATE TABLE IF NOT EXISTS ent_approvals(id BIGSERIAL PRIMARY KEY, action TEXT, data TEXT, maker TEXT, checker TEXT DEFAULT '', status TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS ent_mfa(name TEXT PRIMARY KEY, secret TEXT, active BIGINT DEFAULT 0, last_step BIGINT DEFAULT 0);
CREATE TABLE IF NOT EXISTS ent_feed(source TEXT PRIMARY KEY, as_of TEXT, n BIGINT, names TEXT);
"""


#  MFA TOTP (RFC 6238)
def totp(secret_b32: str, step: int, digits: int = 6) -> str:
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    h = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    o = h[-1] & 15
    return str((struct.unpack(">I", h[o : o + 4])[0] & 0x7FFFFFFF) % 10**digits).zfill(digits)


def _check_otp(name: str, secret: str, otp: str, last: int) -> bool:
    now = int(time.time() // 30)
    for step in (now - 1, now, now + 1):
        if step > last and hmac.compare_digest(
            totp(secret, step).encode(), str(otp).strip().encode()
        ):
            #  klaim atomik: satu kode hanya bisa dipakai sekali
            return (
                v.sql(
                    "UPDATE ent_mfa SET last_step=%s WHERE name=%s AND last_step<%s",
                    (step, name, step),
                ).rowcount
                == 1
            )
    return False


def a_mfa_enroll(d, u):
    if v.sql("SELECT 1 FROM ent_mfa WHERE name=%s AND active=1", (u["name"],)).fetchone():
        raise erp.Bad("MFA sudah aktif; minta owner mereset dulu")
    sec = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    v.sql(
        "INSERT INTO ent_mfa(name,secret) VALUES(%s,%s) ON CONFLICT (name) DO UPDATE SET secret=excluded.secret, active=0, last_step=0",
        (u["name"], sandi(sec)),
    )
    return {"secret": sec, "uri": f"otpauth://totp/Vexra:{u['name']}?secret={sec}&issuer=Vexra"}


def a_mfa_confirm(d, u):
    r = v.sql(
        "SELECT secret,last_step FROM ent_mfa WHERE name=%s AND active=0", (u["name"],)
    ).fetchone()
    if not r or not _check_otp(u["name"], buka(r["secret"]), d.get("otp", ""), r["last_step"]):
        raise erp.Bad("kode salah atau belum daftar")
    v.sql("UPDATE ent_mfa SET active=1 WHERE name=%s", (u["name"],))
    #  sesi yang dibuat tanpa OTP ikut dicabut
    v.sql("DELETE FROM erp_tokens WHERE name=%s", (u["name"],))
    return "MFA aktif; silakan masuk ulang dengan kode OTP berikutnya"


def a_mfa_reset(d, u):
    if (
        u["role"] != "owner"
        and v.sql(
            "SELECT 1 FROM erp_users WHERE name=%s AND role='owner'",
            (erp.text(d.get("name"), 40).lower(),),
        ).fetchone()
    ):
        raise erp.Bad("hanya owner yang boleh mereset MFA owner")
    v.sql("DELETE FROM ent_mfa WHERE name=%s", (erp.text(d.get("name"), 40).lower(),))
    return "MFA direset"


def a_user_hapus(d, u):
    """Cabut akses: akun, sesi, MFA, dan permintaan persetujuan yang masih menunggu."""
    nama = erp.text(d.get("name"), 40).lower()
    with v.tx():
        r = v.sql("SELECT role FROM erp_users WHERE name=%s", (nama,)).fetchone()
        if not r:
            raise erp.Bad("pengguna tidak ada")
        if nama == u["name"]:
            raise erp.Bad("tidak bisa mencabut akun sendiri")
        if r["role"] == "owner" and u["role"] != "owner":
            raise erp.Bad("hanya owner yang dapat mengelola akun owner")
        for tabel in ("erp_users", "erp_tokens", "erp_api_key", "ent_mfa"):
            v.sql(f"DELETE FROM {tabel} WHERE name=%s", (nama,))
        v.sql(
            "UPDATE ent_approvals SET status='REJECTED', checker=%s WHERE maker=%s AND status='PENDING'",
            (u["name"], nama),
        )
    return "akses dicabut"


#  KURS & ENTITAS
def cur_code(x) -> str:
    c = str(x or "").upper()
    if not re.fullmatch(r"[A-Z]{3}", c):
        raise erp.Bad("mata uang: kode 3 huruf")
    return c


def rate_set(day: str, currency: str, rate, src: str) -> None:
    r = D(str(rate))
    if not r.is_finite() or r <= 0:
        raise erp.Bad("kurs harus > 0")
    v.sql(
        "INSERT INTO ent_fx VALUES(%s,%s,%s,%s) ON CONFLICT (day,currency) DO UPDATE SET rate=excluded.rate, src=excluded.src"
        " WHERE substr(ent_fx.src,1,7)<>'manual:' OR substr(excluded.src,1,7)='manual:'",
        (erp.day_of(day), cur_code(currency), str(r), src),
    )


def rate_of(currency: str, day: str, max_age: int = 7) -> D:
    """Nilai 1 unit `currency` dalam mata uang dasar. Tidak pernah menebak."""
    if currency == BASE:
        return D(1)
    r = v.sql(
        "SELECT day,rate FROM ent_fx WHERE currency=%s AND day<=%s ORDER BY day DESC LIMIT 1",
        (currency, day),
    ).fetchone()
    if not r or (date.fromisoformat(day) - date.fromisoformat(r["day"])).days > max_age:
        raise erp.Bad(f"kurs {currency} untuk {day} tidak ada atau lebih tua dari {max_age} hari")
    return D(r["rate"])


def entity(code: str) -> dict:
    r = v.sql("SELECT * FROM ent_entity WHERE code=%s", (str(code).upper(),)).fetchone()
    if not r:
        raise erp.Bad(f"entitas {code} tidak dikenal")
    return dict(r)


def a_entity_add(d, u):
    code = str(d.get("code", "")).upper()
    if not re.fullmatch(r"[A-Z0-9]{2,10}", code):
        raise erp.Bad("kode entitas 2-10 huruf/angka")
    if (
        v.sql(
            "INSERT INTO ent_entity VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
            (code, erp.text(d.get("name")), cur_code(d.get("currency"))),
        ).rowcount
        == 0
    ):
        raise erp.Bad("kode sudah dipakai (mata uang entitas tidak boleh diganti)")
    return "entitas dibuat"


def a_fx_set(d, u):
    rate_set(d.get("day") or erp.today(), d.get("currency"), d.get("rate"), "manual:" + u["name"])
    return "kurs disimpan"


def a_ent_journal(d, u):
    code, amt = entity(d.get("entity"))["code"], erp.sen(d.get("amount"))
    if not amt or d.get("debit") == d.get("credit"):
        raise erp.Bad("jumlah > 0 dan dua akun berbeda")
    if {str(d.get("debit")), str(d.get("credit"))} & {"1300", "2300"}:
        raise erp.Bad("akun antar-entitas hanya lewat aksi intercompany")
    new = erp.post(
        erp.day_of(d.get("day") or erp.today()),
        erp.text(d.get("memo")),
        [(str(d.get("debit")), amt, 0), (str(d.get("credit")), 0, amt)],
        f"ent:{code}:{d.get('key') or secrets.token_hex(8)}",
        u["name"],
        entity=code,
    )
    return "dicatat" if new else "sudah dicatat sebelumnya"


def intercompany(lender: str, borrower: str, amount_base: int, day: str, key: str, by: str) -> bool:
    a, b = entity(lender), entity(borrower)
    if a["code"] == b["code"]:
        raise erp.Bad("dua entitas harus berbeda")
    with v.tx():
        done = False
        for e, lines in ((a, ("1300", "1000")), (b, ("1000", "2300"))):
            local = int(
                (D(amount_base) / rate_of(e["currency"], day)).to_integral_value(ROUND_HALF_UP)
            )
            done = erp.post(
                day,
                f"Antar-entitas {a['code']}>{b['code']}",
                [(lines[0], local, 0), (lines[1], 0, local)],
                f"ic:{key}:{e['code']}",
                by,
                entity=e["code"],
            )
        return done


def a_intercompany(d, u):
    amt = erp.sen(d.get("amount"))
    if not amt:
        raise erp.Bad("jumlah > 0")
    new = intercompany(
        d.get("lender"),
        d.get("borrower"),
        amt,
        erp.day_of(d.get("day") or erp.today()),
        str(d.get("key") or secrets.token_hex(8)),
        u["name"],
    )
    return "dicatat" if new else "sudah dicatat sebelumnya"


def month_end(period: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(period)):
        raise erp.Bad("periode mesti YYYY-MM")
    y, m = map(int, period.split("-"))
    return min((date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).isoformat(), erp.today())


def consolidate(period: str) -> dict:
    """Neraca saldo gabungan s/d akhir periode dalam mata uang dasar, saldo antar-entitas dieliminasi, selisih kursnya tetap tampil."""
    end = month_end(period)
    total = {a: D(erp.balances(to=end)[a]) for a in erp.ACCOUNTS}
    units = [{"entitas": "UTAMA", "mata_uang": BASE, "kurs": "1"}]
    anak, hiper = [], []
    for e in erp.all_("SELECT * FROM ent_entity ORDER BY code"):
        st = ias29.status(e["currency"], end)
        if st:
            m = grup.milik(e["code"])
            if m and end < m["tanggal"]:
                continue  # belum diakuisisi
            lepas = m["lepas_tanggal"] if m and m["lepas_tanggal"] and m["lepas_tanggal"] <= end else None
            tgl = lepas or end
            angka, info = ias29.terjemahkan(e, tgl, st, rate_of, m["tanggal"] if m else None)
            for a, n in angka.items():
                if not lepas or erp.ACCOUNTS[a][1] not in "AL":
                    total[a] += n
            if m:
                anak.append(grup.eliminasi(total, m, grup.posisi_hiper(m, e["currency"], tgl, angka, info), lepas))
            hiper.append({k: x for k, x in info.items() if k not in ("aset_neto", "aset_neto_akuisisi", "faktor_akuisisi")})
            if not lepas:
                units.append({"entitas": e["code"], "mata_uang": e["currency"], "kurs": str(rate_of(e["currency"], end))})
            continue
        milik = grup.terapkan(total, e, end)
        neraca, sesudah, sampai, info = milik or (True, "", end, None)
        if info:
            anak.append(info)
        if not neraca and not info:
            continue  # belum diakuisisi
        r = rate_of(e["currency"], end) if neraca else None
        #  aset & liabilitas: kurs penutup
        for a, n in erp.balances(to=end, entity=e["code"]).items() if neraca else ():
            if erp.ACCOUNTS[a][1] in ("A", "L"):
                total[a] += (D(n) * r).to_integral_value(ROUND_HALF_UP)
        #  IAS 21: pendapatan, beban, dan modal memakai kurs tanggal transaksi
        for x in erp.all_(
            "SELECT e.day d, l.account a, SUM(l.debit-l.credit) n FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id "
            "JOIN gl_entity t ON t.entry_id=e.id WHERE t.entity=%s AND e.day>%s AND e.day<=%s "
            "AND COALESCE(e.src,'') NOT LIKE 'tutup_tahun:%%' GROUP BY e.day,l.account",
            (e["code"], sesudah, sampai),
        ):
            if erp.ACCOUNTS[x["a"]][1] not in ("A", "L"):
                total[x["a"]] += (
                    D(int(x["n"])) * rate_of(e["currency"], x["d"])
                ).to_integral_value(ROUND_HALF_UP)
        if neraca:
            units.append({"entitas": e["code"], "mata_uang": e["currency"], "kurs": str(r)})
    #  piutang (debit +) + hutang (kredit -) harus 0
    ic_gap = total["1300"] + total["2300"]
    total["1300"] = total["2300"] = D(0)
    grup.rapikan(total)
    rounding = -sum(total.values()) - ic_gap
    rows = [[a, erp.ACCOUNTS[a][0], float(n / 100)] for a, n in total.items() if n]
    #  IAS 21 par. 45: selisih kurs pos moneter antar-entitas TIDAK boleh ikut tereliminasi; tanpa baris ini neraca tidak seimbang
    if ic_gap:
        rows.append(["3910", "Selisih kurs antar-entitas (IAS 21.45)", float(ic_gap / 100)])
    if rounding:
        rows.append(["3900", "Selisih translasi kurs (OCI)", float(rounding / 100)])
    return {
        "sampai": end,
        "mata_uang": BASE,
        "unit": units,
        "anak": anak,
        "hiperinflasi": hiper,
        "saldo": rows,
        "selisih_antar_entitas": float(ic_gap / 100),
        "selisih_translasi_oci": float(rounding / 100),
    }


#  TUTUP BUKU, JURNAL BALIK, NERACA SALDO
def close_period(period: str, by: str) -> str:
    month_end(period)
    if period >= v.period():
        raise erp.Bad("hanya bulan yang sudah lewat yang bisa ditutup")
    erp.sync_sales()
    with v.tx():
        for code in [""] + [r["code"] for r in erp.all_("SELECT code FROM ent_entity")]:
            if sum(erp.balances(to=period + "-31", entity=code).values()) != 0:
                raise erp.Bad(f"neraca {code or 'UTAMA'} tidak seimbang; periode tidak ditutup")
        v.sql(
            "INSERT INTO ent_closed VALUES(%s,%s,%s) ON CONFLICT DO NOTHING", (period, by, v.now())
        )
    return f"periode {period} ditutup"


def reverse(entry_id: int, by: str) -> str:
    with v.tx():
        e = v.sql("SELECT * FROM gl_entries WHERE id=%s", (entry_id,)).fetchone()
        if not e:
            raise erp.Bad("jurnal tidak ditemukan")
        if not str(e["src"]).startswith(("manual:", "ent:")):
            raise erp.Bad(
                "hanya jurnal manual yang bisa dibalik; PO, jualan, dan gaji punya alur sendiri"
            )
        ent = v.sql("SELECT entity FROM gl_entity WHERE entry_id=%s", (entry_id,)).fetchone()
        lines = [
            (r["account"], r["credit"], r["debit"], r["akun_ops"], (r["cost_center"], r["profit_center"], r["segment"]))
            for r in erp.all_("SELECT * FROM gl_lines WHERE entry_id=%s", (entry_id,))
        ]
        if not erp.post(
            erp.today(),
            f"Balik jurnal #{entry_id}",
            lines,
            f"rev:{entry_id}",
            by,
            entity=ent[0] if ent else "",
            cabang=e["cabang"],
        ):
            raise erp.Bad("jurnal ini sudah dibalik")
    return "jurnal balik dicatat"


def a_trial_balance(d, u):
    code = entity(d["entity"])["code"] if d.get("entity") else ""
    b = erp.balances(to=month_end(d.get("period") or v.period()), entity=code)
    return [
        [a, erp.ACCOUNTS[a][0], b[a] / 100 if b[a] > 0 else 0, -b[a] / 100 if b[a] < 0 else 0]
        for a in erp.ACCOUNTS
        if b[a]
    ]


def a_journals(d, u):
    return erp.all_(
        "SELECT e.id,e.day,e.memo,e.by_user,COALESCE(t.entity,'') entity,SUM(l.debit)/100.0 jumlah "
        "FROM gl_entries e JOIN gl_lines l ON l.entry_id=e.id LEFT JOIN gl_entity t ON t.entry_id=e.id "
        "GROUP BY e.id,e.day,e.memo,e.by_user,t.entity ORDER BY e.id DESC LIMIT 100"
    )


#  MAKER-CHECKER
def limit_sen() -> int:
    return int(D(os.getenv("ERP_APPROVAL_LIMIT", "10000")) * 100)


def _po_total(pid) -> int:
    p = v.sql("SELECT qty,unit_cost FROM pos WHERE id=%s", (erp.whole(pid),)).fetchone()
    return p["qty"] * p["unit_cost"] if p else 0


def _amount(action: str, d: dict) -> int:
    """Nilai uang yang akan bergerak (sen mata uang dasar). 0 = tidak perlu persetujuan."""
    if action == "journal":
        return erp.sen(d.get("amount"))
    if action in ("ent_journal", "intercompany"):
        amt = erp.sen(d.get("amount"))
        if action == "intercompany":
            return amt
        return int(
            D(amt)
            * rate_of(entity(d.get("entity"))["currency"], erp.day_of(d.get("day") or erp.today()))
        )
    if action in grup.AKSI_UANG:
        return grup.nilai(action, d)
    if action == "po_pay":
        return _po_total(d.get("id"))
    if action == "po_receive" and str(d.get("pay_now", "")).lower() in ("1", "ya", "true"):
        return _po_total(d.get("id"))
    if action == "adjust":
        #  nilai persediaan yang ditambah atau dihapus, pada harga pokok rata-rata
        return round(abs(erp.whole(d.get("qty"), -100000, 100000)) * erp.hpp(erp.grade_of(d.get("grade")), str(d.get("cabang") or "").strip().upper(), str(d.get("lokasi") or "").strip()))
    return 0


GUARDED = ("journal", "ent_journal", "intercompany", "po_pay", "po_receive", "adjust", *grup.AKSI_UANG)
def periksa_batas(action, d, u):
    """Di atas batas per transaksi/harian: antre untuk orang kedua. Nilai dihitung SEBELUM aksi mengubah data."""
    nilai = _amount(action, d)
    if not nilai:
        return None
    if nilai > limit_sen() or erp.lewat_batas_harian(u["name"], nilai):
        if action == "po_receive" and u["role"] not in ("owner", "admin_pusat", "finance"):
            raise erp.Bad("pembayaran hanya boleh diminta owner/finance")
        aid = v.sql(
            "INSERT INTO ent_approvals(action,data,maker,status,created_at) VALUES(%s,%s,%s,'PENDING',%s) RETURNING id",
            (action, json.dumps(d), u["name"], v.now()),
        ).fetchone()[0]
        return erp.Periksa(tahan=f"menunggu persetujuan orang kedua (#{aid})")
    return erp.Periksa(setelah=lambda hasil: erp.catat_nilai(u["name"], nilai))


def a_approvals(d, u):
    return erp.all_(
        "SELECT id,action,data,maker,created_at FROM ent_approvals WHERE status='PENDING' ORDER BY id"
    )


def a_approve(d, u):
    aid, yes = erp.whole(d.get("id")), str(d.get("approve", "1")).lower() in ("1", "ya", "true")
    #  keputusan + eksekusi: dua-duanya jadi atau batal
    with v.tx():
        r = v.sql(
            "SELECT * FROM ent_approvals WHERE id=%s AND status='PENDING' FOR UPDATE", (aid,)
        ).fetchone()
        if not r:
            raise erp.Bad("permintaan tidak ada atau sudah diputuskan")
        if r["maker"] == u["name"] and yes:
            raise erp.Bad("pembuat tidak boleh menyetujui permintaannya sendiri")
        maker = v.sql("SELECT name,role,cabang FROM erp_users WHERE name=%s", (r["maker"],)).fetchone()
        v.sql(
            "UPDATE ent_approvals SET status=%s, checker=%s WHERE id=%s",
            ("APPROVED" if yes else "REJECTED", u["name"], aid),
        )
        if not yes:
            return "ditolak"
        if not maker:
            raise erp.Bad("pembuat sudah tidak ada")
        return _eksekusi(r, maker)


def _eksekusi(r, maker):
    """Batas nilai dan alur sudah terpenuhi; pemisahan tugas dan pemeriksaan lain diulang."""
    return erp.jalankan(r["action"], json.loads(r["data"]), dict(maker), sudah=frozenset({"alur", "batas_nilai"}))


def a_simulasi(d, u):
    """Dampak permintaan yang menunggu bila disetujui sekarang; tidak ada yang tersimpan."""
    r = v.sql("SELECT * FROM ent_approvals WHERE id=%s AND status='PENDING'", (erp.whole(d.get("id")),)).fetchone()
    if not r:
        raise erp.Bad("permintaan tidak ada atau sudah diputuskan")
    maker = v.sql("SELECT name,role,cabang FROM erp_users WHERE name=%s", (r["maker"],)).fetchone()
    if not maker:
        raise erp.Bad("pembuat sudah tidak ada")
    return erp.simulasikan(lambda: _eksekusi(r, maker))


#  INDEKS NAMA SANKSI
class WatchIndex:
    """Menyaring puluhan ribu nama tanpa membandingkan semuanya. Kandidat = berbagi awalan/akhiran 3 huruf per kata."""

    def __init__(self, names, jw, norm) -> None:
        self.jw, self.norm, self.rows, self.keys, self.exact = jw, norm, [], {}, {}
        for raw in names:
            n = norm(raw)
            if not n:
                continue
            i, s = len(self.rows), " ".join(sorted(n.split()))
            self.rows.append((raw, n, s))
            self.exact.setdefault(s, raw)
            for k in self._keys(n):
                self.keys.setdefault(k, []).append(i)

    @staticmethod
    def _keys(n):
        return {k for t in n.split() for k in ("^" + t[:3], t[-3:] + "$")}

    def best(self, name):
        n = self.norm(name)
        if not n:
            return "", 0.0
        s = " ".join(sorted(n.split()))
        if s in self.exact:
            return self.exact[s], 1.0
        lists = sorted((self.keys[k] for k in self._keys(n) if k in self.keys), key=len)
        use = [x for x in lists if len(x) <= 3000] or lists[:1]
        best, bs = "", 0.0
        for i in set().union(*use) if use else ():
            raw, wn, ws = self.rows[i]
            sc = max(self.jw(n, wn), self.jw(s, ws))
            if sc > bs:
                best, bs = raw, sc
        return best, bs


#  DAFTAR SANKSI RESMI
SOURCES = {  # sumber: (url, jumlah nama minimum yang masuk akal)
    "ofac_sdn": (
        "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN.CSV",
        5000,
    ),
    "ofac_alt": (
        "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/ALT.CSV",
        5000,
    ),
    "un": ("https://scsanctions.un.org/resources/xml/en/consolidated.xml", 500),
    "uk": ("https://sanctionslist.fcdo.gov.uk/docs/UK-Sanctions-List.csv", 3000),
}


def _person(name: str) -> str:
    name = name.strip()
    return " ".join(reversed([p.strip() for p in name.split(",", 1)])) if "," in name else name


def parse_ofac(raw: bytes, col: int) -> list:
    rows = csv.reader(io.StringIO(raw.decode("utf-8", "replace")))
    return [_person(r[col]) for r in rows if len(r) > col and r[col].strip() not in ("", "-0-")]


def parse_un(raw: bytes) -> list:
    try:
        akar = defused_fromstring(raw, forbid_dtd=True)
    except DefusedXmlException as e:
        raise ValueError("XML yang memuat DTD atau entitas ditolak") from e
    out = []
    for node in akar.iter():
        if node.tag in ("INDIVIDUAL", "ENTITY"):
            parts = [
                (node.findtext(t) or "").strip()
                for t in ("FIRST_NAME", "SECOND_NAME", "THIRD_NAME", "FOURTH_NAME")
            ]
            out.append(" ".join(p for p in parts if p))
        elif node.tag in ("INDIVIDUAL_ALIAS", "ENTITY_ALIAS"):
            out.append((node.findtext("ALIAS_NAME") or "").strip())
    return [x for x in out if x]


def parse_uk(raw: bytes) -> list:
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", "replace"))))
    head = next((i for i, r in enumerate(rows[:10]) if "Name 6" in r), None)
    if head is None:
        raise ValueError("format daftar UK berubah: kolom 'Name 6' tidak ada")
    idx = [rows[head].index(f"Name {i}") for i in (1, 2, 3, 4, 5, 6) if f"Name {i}" in rows[head]]
    return [
        n
        for r in rows[head + 1 :]
        if (n := " ".join(r[i].strip() for i in idx if i < len(r) and r[i].strip()))
    ]


PARSERS = {
    "ofac_sdn": lambda b: parse_ofac(b, 1),
    "ofac_alt": lambda b: parse_ofac(b, 3),
    "un": parse_un,
    "uk": parse_uk,
}


def http_get(url: str, cap: int = 80_000_000) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "vexra-compliance/26"})
    with buka_url(req, 60) as r:
        data = r.read(cap + 1)
    if len(data) > cap:
        raise ValueError("berkas terlalu besar")
    return data


def feed_load() -> None:
    """Pasang daftar tersimpan ke Nexus. Tanggal daftar = sumber PALING TUA; satu sumber hilang = belum lengkap (CEK)."""
    rows = {r["source"]: r for r in erp.all_("SELECT * FROM ent_feed")}
    names = [n for r in rows.values() for n in json.loads(r["names"])]
    complete = set(SOURCES) <= set(rows)
    as_of = min((rows[s]["as_of"] for s in SOURCES), default=None) if complete else None
    nx.NEXUS.set_feed(WatchIndex(names, nx.jaro_winkler, nx.norm_name) if names else None, as_of)


def feed_sync(fetch=http_get) -> dict:
    report = {}
    for src, (url, minimum) in SOURCES.items():
        try:
            names = sorted(set(PARSERS[src](fetch(url))))
            old = v.sql("SELECT n FROM ent_feed WHERE source=%s", (src,)).fetchone()
            floor = max(minimum, int(old[0] * 0.8) if old else 0)
            #  unduhan terpotong / format berubah: pertahankan yang lama
            if len(names) < floor:
                raise ValueError(f"hanya {len(names)} nama, minimum {floor}")
            v.sql(
                "INSERT INTO ent_feed VALUES(%s,%s,%s,%s) ON CONFLICT (source) DO UPDATE SET as_of=excluded.as_of, n=excluded.n, names=excluded.names",
                (src, hari_ini().isoformat(), len(names), json.dumps(names, ensure_ascii=False)),
            )
            report[src] = f"OK {len(names)}"
        except Exception as e:
            report[src] = f"GAGAL {type(e).__name__}: {str(e)[:120]}"
            v.log.error("feed %s: %s", src, report[src])
    feed_load()
    return report


def fx_sync(fetch=http_get) -> int:
    #  sumber resmi Bank Negara Malaysia lewat Frankfurter v2: 1 MYR = rate unit asing
    if BASE == "MYR":
        #  riwayat untuk volatilitas
        url = f"https://api.frankfurter.dev/v2/rates?base=MYR&from={(hari_ini() - timedelta(days=90)).isoformat()}"
        bnm = json.loads(fetch(url + "&providers=BNM"))
        resmi = {x["quote"] for x in bnm}
        #  satu sumber per mata uang: tidak dicampur
        pakai = [(x, "frankfurter:BNM") for x in bnm]
        pakai += [
            (x, "frankfurter:gabungan") for x in json.loads(fetch(url)) if x["quote"] not in resmi
        ]
        rows = [(x["date"], x["quote"], x["rate"], s) for x, s in pakai if x["quote"] != BASE]
    else:
        data = json.loads(fetch(f"https://api.frankfurter.dev/v1/latest?base={BASE}"))
        rows = [(data["date"], c, x, "frankfurter") for c, x in data["rates"].items()]
    if not rows:
        raise erp.Bad("sumber kurs kosong")
    #  dibalik: nilai 1 unit asing dalam dasar
    for day, c, per_base, src in rows:
        rate_set(erp.day_of(day), c, (D(1) / D(str(per_base))).quantize(D("0.0000000001")), src)
    return len(rows)


def a_feeds(d, u):
    from vexra_global import NEGARA

    ada = {r["currency"] for r in erp.all_("SELECT DISTINCT currency FROM ent_fx")} | {BASE}
    kurang = sorted({x[2] for x in NEGARA.values()} - ada)
    return {
        "kurs_belum_ada": kurang,
        "sanksi": erp.all_("SELECT source,as_of,n FROM ent_feed ORDER BY source"),
        "kurs": erp.all_(
            "SELECT currency,day,rate,src FROM ent_fx ORDER BY day DESC,currency LIMIT 40"
        ),
    }


def a_feed_sync(d, u):
    out = {"sanksi": feed_sync()}
    try:
        out["kurs"] = fx_sync()
    except Exception as e:
        out["kurs"] = f"GAGAL {type(e).__name__}"
    return out


#  RADAR TENDER (vexra_global.saring; status dihitung ulang tiap dibuka)
def _vol(cur: str, day: str):
    from vexra_global import vol_fx

    rows = erp.all_(
        "SELECT rate FROM ent_fx WHERE currency=%s AND day<=%s ORDER BY day DESC LIMIT 61",
        (cur, day),
    )
    return vol_fx([r["rate"] for r in reversed(rows)])


def _nilai_tender(t: dict, day: str, legal: dict) -> dict:
    from vexra_global import saring

    cur = t["mata_uang"]
    status, sebab, f = saring(t, day, BASE, rate_of, {cur: _vol(cur, day)}, legal=legal)
    verdict, why = _screen(t["buyer"])  # satu penyaring sanksi: nexus
    if verdict == "BLOK" or nx.iso2(t["tujuan"]) in {
        nx.iso2(x) for x in nx.NEXUS.policy.lst("sanctioned_countries")
    }:
        status, sebab = "GUGUR", "SANKSI"
    elif verdict == "REVIEW" and status == "LOLOS":
        status, sebab = "TAHAN", "TINJAU_SANKSI: " + str(why)
    return dict(
        t,
        status=status,
        sebab=sebab,
        laba=str(f["laba"].quantize(D("0.01"))) if f else None,
        buffer_kurs=str(f["buf"].quantize(D("0.0001"))) if f else None,
        nilai_basis=str(f["nilai_basis"].quantize(D("0.01"))) if f else None,
    )


def a_tender_add(d, u):
    from vexra_global import NEGARA

    tujuan = str(d.get("tujuan", "")).upper()
    if tujuan not in NEGARA:
        raise erp.Bad("negara tujuan tidak ada di daftar")
    angka = {}
    for k in ("nilai", "biaya", "ongkir", "kemasan"):
        try:
            x = D(str(d.get(k)))
        except ArithmeticError as err:
            raise erp.Bad(k + " harus angka") from err
        if not x.is_finite() or x < 0 or (k == "nilai" and x == 0):
            raise erp.Bad(k + " tidak sah")
        angka[k] = str(x)
    buyer = erp.text(d.get("buyer"), 120)
    if not buyer:
        raise erp.Bad("buyer wajib diisi")
    tenggat = erp.day_of(d.get("tenggat")) if d.get("tenggat") else ""
    key = str(d.get("id") or secrets.token_hex(8))[:64]
    n = v.sql(
        "INSERT INTO ent_tender VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (
            key,
            tujuan,
            buyer,
            angka["nilai"],
            cur_code(d.get("mata_uang")),
            angka["biaya"],
            angka["ongkir"],
            angka["kemasan"],
            tenggat,
            u["name"],
        ),
    ).rowcount
    return "tender dicatat" if n else "sudah ada"


def a_tenders(d, u):
    day = erp.today()
    legal = {r["country"]: True for r in erp.all_("SELECT country FROM ent_legal")}
    hasil = [_nilai_tender(dict(r), day, legal) for r in erp.all_("SELECT * FROM ent_tender")]
    urut = {"LOLOS": 0, "TAHAN": 1, "GUGUR": 2}
    return sorted(hasil, key=lambda x: (urut[x["status"]], -D(x["laba"] or 0)))


def a_legal_set(d, u):
    cc, src = str(d.get("country", "")).upper(), erp.text(d.get("source"), 300)
    if not re.fullmatch(r"[A-Z]{2}", cc) or not src:
        raise erp.Bad("negara (2 huruf) dan sumber aturan impor wajib diisi")
    v.sql(
        "INSERT INTO ent_legal VALUES(%s,%s,%s,%s) ON CONFLICT (country) DO UPDATE SET source=excluded.source, by_name=excluded.by_name, day=excluded.day",
        (cc, src, u["name"], erp.today()),
    )
    return "legalitas impor dicatat"


#  PASANG
def _screen(name: str):
    return nx.screen_party(name, nx.NEXUS.policy, hari_ini())


def attach(growth, nexus) -> None:
    global g, erp, v, nx
    if "enterprise" in growth.TERPASANG:
        return
    g, erp, v, nx = growth, growth.erp, growth.v, nexus
    v._db.executescript(SCHEMA)

    def mfa(name, otp):
        r = v.sql(
            "SELECT secret,last_step FROM ent_mfa WHERE name=%s AND active=1", (name,)
        ).fetchone()
        return not r or _check_otp(name, buka(r["secret"]), otp, r["last_step"])

    erp.mfa_hook.pasang(mfa)
    bawaan = "" if v.E("VEXRA_DEV") == "1" else "owner,finance,admin_pusat"
    peran_wajib = {x.strip() for x in v.E("ERP_WAJIB_MFA", bawaan).split(",") if x.strip()}

    def wajib(name, role):
        return role in peran_wajib and not v.sql(
            "SELECT 1 FROM ent_mfa WHERE name=%s AND active=1", (name,)
        ).fetchone()

    erp.mfa_wajib.pasang(wajib)
    feed_load()

    def saring_pemasok(aksi, d, u):
        verdict, why = _screen(str(d.get("supplier", "")))
        if verdict == "BLOK":
            raise erp.Bad("pemasok diblokir: " + why)
        if verdict == "REVIEW" and u["role"] not in ("owner", "admin_pusat"):
            raise erp.Bad("pemasok perlu ditinjau owner: " + why)
        if verdict != "LOLOS":
            return erp.Periksa(catatan={"kepatuhan": verdict, "catatan": why})

    erp.kait_aksi("periksa", "sanksi", ("po_new",), saring_pemasok)

    erp.daftarkan_aksi(
        {
            "entity_add": ("owner", a_entity_add),
            "entities": ("report", lambda d, u: erp.all_("SELECT * FROM ent_entity ORDER BY code")),
            "fx_set": ("gl", a_fx_set),
            "ent_journal": ("gl", a_ent_journal),
            "intercompany": ("gl", a_intercompany),
            "consolidate": ("report", lambda d, u: consolidate(d.get("period") or v.period())),
            "close_period": ("owner", lambda d, u: close_period(str(d.get("period")), u["name"])),
            "reverse": ("gl", lambda d, u: reverse(erp.whole(d.get("id"), 1, 10**12), u["name"])),
            "trial_balance": ("report", a_trial_balance),
            "journals": ("report", a_journals),
            "approvals": ("gl", a_approvals),
            "approve": ("gl", a_approve),
            "approve_simulasi": ("gl", a_simulasi),
            "mfa_enroll": ("self", a_mfa_enroll),
            "mfa_confirm": ("self", a_mfa_confirm),
            "mfa_reset": ("owner", a_mfa_reset),
            "user_hapus": ("owner", a_user_hapus),
            "feeds": ("mkt", a_feeds),
            "feed_sync": ("owner", a_feed_sync),
            "tender_add": ("mkt", a_tender_add),
            "tenders": ("mkt", a_tenders),
            "legal_set": ("owner", a_legal_set),
        },
        baca={"entities", "consolidate", "trial_balance", "journals", "approvals", "approve_simulasi", "feeds"},
    )
    grup.pasang(erp, v, rate_of, entity)
    ias29.pasang()
    erp.kait_aksi("periksa", "batas_nilai", GUARDED, periksa_batas)
    #  unduhan besar jalan di thread: server tetap melayani
    erp.API.pop("feed_sync")

    async def sync_now(d, u):
        out = await asyncio.to_thread(a_feed_sync, d, u)
        v.audit(v.Sess(buyer_id=u["name"], tenant_id=erp.TENANT), "ERP_FEED_SYNC", out)
        return out

    g.daftarkan_aksi_async("feed_sync", "owner", sync_now)

    @v.daftar("feed_sanksi")
    async def t_feed() -> None:
        if v.E("FEEDS_AUTO", "1") != "1" or v.E("VEXRA_DEV") == "1":
            return
        if time.time() - float(v.kv_get("ent:feeds", "0") or 0) < v.F("FEEDS_HOURS", 12) * 3600:
            return
        v.kv_set("ent:feeds", str(time.time()))
        await asyncio.to_thread(a_feed_sync, {}, {})

    from fastapi.responses import JSONResponse

    @erp.app.get("/readyz")
    def readyz():
        checks = {}
        try:
            checks["database"] = v.sql("SELECT 1").fetchone()[0] == 1
            checks["buku_seimbang"] = (
                v.sql("SELECT COALESCE(SUM(debit-credit),0) FROM gl_lines").fetchone()[0] == 0
            )
        except Exception:
            checks["database"] = False
        checks["nexus"] = "nexus" in g.TERPASANG
        ok = all(checks.values())
        #  informasi: basi = autopilot ditahan, server tetap sehat
        checks["kebijakan_segar"] = nx.NEXUS.policy.fresh()
        return JSONResponse(checks, status_code=200 if ok else 503)

    g.TERPASANG.add("enterprise")


#  SELF-TEST
def _selftest() -> None:
    import vexra_v31_growth as growth
    import vexra_v31_nexus as nexus

    #  modul yang benar-benar dipasang (bukan salinan __main__)
    import vexra_v31_enterprise as me

    me._tests(growth, nexus)


def _tests(growth, nexus) -> None:
    def ok(c, name) -> None:
        assert c, name
        print("PASS", name)

    ok(
        {"nexus", "enterprise"} <= growth.TERPASANG,
        "Nexus dan Enterprise tersambung otomatis",
    )
    for name, pw, role in (
        ("boss", "kata-sandi-boss-1", "owner"),
        ("fin", "kata-sandi-fin-01", "finance"),
        ("wh", "kata-sandi-gudang1", "gudang"),
    ):
        erp.user_set(name, pw, role)

    def login(name, pw, otp=""):
        return erp.dispatch("login", {"name": name, "password": pw, "otp": otp}, "")

    T = login("boss", "kata-sandi-boss-1")[1]["token"]
    F = login("fin", "kata-sandi-fin-01")[1]["token"]
    W = login("wh", "kata-sandi-gudang1")[1]["token"]

    def call(a, d=None, t=None):
        c, b = erp.dispatch(a, d or {}, t or T)
        return c, b.get("result", b.get("error"))

    #  RFC 6238 vektor SHA1 (T=59 -> 94287082)
    ok(
        totp(base64.b32encode(b"12345678901234567890").decode(), 59 // 30, 8) == "94287082",
        "TOTP sesuai vektor RFC 6238",
    )
    sec = call("mfa_enroll", t=F)[1]["secret"]
    code = totp(sec, int(time.time() // 30))
    ok(call("mfa_confirm", {"otp": code}, F)[0] == 200, "MFA aktif")
    ok(
        login("fin", "kata-sandi-fin-01")[0] == 401
        and login("fin", "kata-sandi-fin-01", code)[0] == 401,
        "tanpa OTP / OTP ulang ditolak",
    )
    ok(call("approvals", t=F)[0] == 401, "sesi tanpa OTP dicabut saat MFA aktif")
    kode, isi = login("fin", "kata-sandi-fin-01", totp(sec, int(time.time() // 30) + 1))
    ok(kode == 200, "OTP baru diterima")
    F = isi["token"]

    erp.opening_stock()
    big = {"amount": "50000", "debit": "1000", "credit": "3000", "memo": "modal besar"}
    c, msg = call("journal", big)
    ok(c == 200 and "menunggu" in msg and erp.balances()["1000"] == 0, "jurnal besar ditahan")
    aid = call("approvals")[1][0]["id"]
    ok(call("approve", {"id": aid})[0] == 400, "pembuat tidak bisa menyetujui sendiri")
    ok(
        call("approve", {"id": aid}, F)[0] == 200 and erp.balances()["1000"] == 5_000_000,
        "orang kedua menyetujui",
    )
    ok(
        call("approve", {"id": aid}, F)[0] == 400 and erp.balances()["1000"] == 5_000_000,
        "tidak bisa dieksekusi dua kali",
    )
    j = {"amount": "10", "debit": "5200", "credit": "1000", "memo": "x", "key": "abc"}
    call("journal", j)
    ok(
        call("journal", j)[1] == "sudah dicatat sebelumnya" and erp.balances()["5200"] == 1000,
        "jurnal idempoten",
    )

    pid = call("po_new", {"grade": "A", "qty": 5, "unit_cost": 10, "supplier": "Ali Supply"})[1][
        "id"
    ]
    ok(call("po_receive", {"id": pid, "pay_now": 1}, W)[0] == 400, "gudang tidak bisa membayar")
    ok(call("po_receive", {"id": pid}, W)[0] == 200, "gudang tetap bisa menerima barang")

    last = hari_ini().replace(day=1) - timedelta(days=1)
    ok(
        call("journal", dict(j, key="old", day=last.isoformat()))[0] == 200,
        "jurnal bulan lalu sebelum ditutup",
    )
    ok(call("close_period", {"period": last.strftime("%Y-%m")})[0] == 200, "tutup buku")
    ok(
        call("journal", dict(j, key="old2", day=last.isoformat()))[0] == 400,
        "periode tertutup menolak jurnal",
    )
    jid = [r for r in call("journals")[1] if r["memo"] == "x"][0]["id"]
    ok(
        call("reverse", {"id": jid})[0] == 200 and call("reverse", {"id": jid})[0] == 400,
        "jurnal balik sekali saja",
    )

    ok(
        call("entity_add", {"code": "ID01", "name": "PT Contoh", "currency": "IDR"})[0] == 200,
        "entitas baru",
    )
    ic = {"lender": "ID01", "borrower": "ID01", "amount": "100"}
    ok(call("intercompany", ic)[0] == 400, "antar-entitas butuh dua entitas")
    call("entity_add", {"code": "SG01", "name": "SG Pte", "currency": "SGD"})
    ok(call("consolidate")[0] == 400, "konsolidasi tanpa kurs ditolak, tidak menebak")
    call("fx_set", {"currency": "IDR", "rate": "0.00027"})
    call("fx_set", {"currency": "SGD", "rate": "3.3"})
    before = erp.balances()["1000"]
    ok(
        call("intercompany", {"lender": "ID01", "borrower": "SG01", "amount": "330", "key": "k1"})[
            0
        ]
        == 200,
        "pinjaman antar-entitas",
    )
    con = call("consolidate")[1]
    ok(
        abs(con["selisih_antar_entitas"]) < 0.02
        and not any(r[0] in ("1300", "2300") for r in con["saldo"]),
        "eliminasi antar-entitas",
    )
    ok(abs(sum(r[2] for r in con["saldo"])) < 0.001, "konsolidasi seimbang")
    ok(
        erp.balances()["1000"] == before and erp.report(v.period())["seimbang"],
        "buku utama tidak tercampur entitas lain",
    )

    #  daftar sanksi dari data buatan, format meniru berkas resmi
    saved = dict(SOURCES)
    for k, (u_, _) in saved.items():
        SOURCES[k] = (u_, 1)
    fake = {
        "SDN.CSV": b'1,"PETROVSKI, Dragan Fiktif","individual","X","-0- "\n2,"BLACK HARBOR SHIPPING FIKTIF","-0- ","X"\n',
        "ALT.CSV": b'1,1,"aka","DRAGAN THE FICTIONAL","-0- "\n',
        "consolidated.xml": b"<CONSOLIDATED_LIST><ENTITIES><ENTITY><FIRST_NAME>Zentrum Fiktif Group</FIRST_NAME></ENTITY></ENTITIES></CONSOLIDATED_LIST>",
        "UK-Sanctions-List.csv": b"Report Date: x\nUnique ID,Name 6,Name 1,Name 2\nA1,Orlov,Pavel,Fiktif\n",
    }
    try:
        rep = feed_sync(lambda url: fake[url.rsplit("/", 1)[1]])
        ok(all(x.startswith("OK") for x in rep.values()), "empat sumber diurai")
        nexus.NEXUS.set_policy({"as_of": hari_ini().isoformat()})
        ok(
            _screen("Dragan Fiktif Petrovski")[0] == "BLOK" and _screen("Ali Supply")[0] == "LOLOS",
            "penyaringan memakai daftar",
        )
        ok(
            call(
                "po_new",
                {
                    "grade": "A",
                    "qty": 1,
                    "unit_cost": 1,
                    "supplier": "Black Harbor Shipping Fiktif Ltd",
                },
            )[0]
            == 400,
            "PO ke pihak tersanksi ditolak",
        )
        bad = feed_sync(lambda url: b"<html>error</html>")
        ok(
            all(x.startswith("GAGAL") for x in bad.values())
            and _screen("Dragan Fiktif Petrovski")[0] == "BLOK",
            "unduhan rusak tidak menghapus daftar lama",
        )
    finally:
        SOURCES.update(saved)
    ok(
        fx_sync(
            lambda url: json.dumps(
                [{"date": hari_ini().isoformat(), "base": "MYR", "quote": "USD", "rate": 0.25}]
                if BASE == "MYR"
                else {"date": hari_ini().isoformat(), "rates": {"USD": 0.25}}
            ).encode()
        )
        == 1
        and rate_of("USD", erp.today()) == D(4),
        "kurs dibalik dengan benar",
    )
    ok(call("logout", t=W)[0] == 200 and call("stock", t=W)[0] == 401, "logout mencabut token")
    ok(v.audit_verify(), "rantai audit utuh")
    print("\nVEXRA ENTERPRISE LULUS")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        _selftest()
    elif "--reset-mfa" in sys.argv and len(sys.argv) > sys.argv.index("--reset-mfa") + 1:
        import vexra_v31_growth as growth

        growth.v.sql(
            "DELETE FROM ent_mfa WHERE name=%s",
            (sys.argv[sys.argv.index("--reset-mfa") + 1].lower(),),
        )
        print("MFA direset")
    else:
        print(__doc__)

