#  vexra_v31_erp.py - VEXRA v31: HR + Akuntansi + Inventory + Marketing global + Otak Usulan, dikendalikan lewat web
#  Tes: python vexra_v31_erp.py --selftest      ENV: ERP_OWNER_PASSWORD (min 10 huruf; membuat user "owner" saat pertama jalan)
from __future__ import annotations
import importlib
import asyncio
import base64
import contextlib
import contextvars
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sys
import time
from collections.abc import Callable
from typing import NamedTuple
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from psycopg.errors import RaiseException

import vexra_v31_plus as plus
import db as pg
import vexra_v31_base as v
import vexra_v31_migrasi as migrasi
import vexra_v31_gaji_sandi as gaji
from vexra_v31_titik import Kait, Titik
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, Response

app = v.app
TENANT = v.TENANT

v._db.executescript("""
CREATE TABLE IF NOT EXISTS erp_users(name TEXT PRIMARY KEY, salt TEXT, pw TEXT, role TEXT);
CREATE TABLE IF NOT EXISTS erp_tokens(h TEXT PRIMARY KEY, name TEXT, expires DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS erp_api_key(h TEXT PRIMARY KEY, name TEXT NOT NULL, label TEXT NOT NULL, tulis BIGINT NOT NULL,
 aksi TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS erp_nilai(name TEXT, t DOUBLE PRECISION, sen BIGINT);
CREATE TABLE IF NOT EXISTS hr_gaji_tambahan(id BIGSERIAL PRIMARY KEY, emp BIGINT NOT NULL, period TEXT NOT NULL, jenis TEXT NOT NULL, sen BIGINT NOT NULL CHECK(sen>0), ket TEXT NOT NULL, oleh TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ent_soft(period TEXT PRIMARY KEY, by_user TEXT);
CREATE TABLE IF NOT EXISTS klaim_pemasok(id BIGSERIAL PRIMARY KEY, po_id BIGINT NOT NULL, jenis TEXT NOT NULL CHECK(jenis IN ('KURANG','RUSAK','MUTU')), qty BIGINT NOT NULL CHECK(qty>0), nilai BIGINT NOT NULL CHECK(nilai>0), status TEXT NOT NULL DEFAULT 'TERBUKA' CHECK(status IN ('TERBUKA','DISETUJUI','DITOLAK','DITERIMA')), piutang SMALLINT NOT NULL DEFAULT 0 CHECK(piutang IN (0,1)), batas TEXT NOT NULL, ket TEXT NOT NULL DEFAULT '', dibuat TEXT NOT NULL, selesai TEXT, oleh TEXT);
CREATE INDEX IF NOT EXISTS ix_klaim_po ON klaim_pemasok(po_id, status);
CREATE TABLE IF NOT EXISTS retur_beli(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, po_id BIGINT NOT NULL, qty BIGINT NOT NULL CHECK(qty>0), nilai BIGINT NOT NULL CHECK(nilai>0), ppn BIGINT NOT NULL DEFAULT 0 CHECK(ppn>=0), alasan TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'DIAJUKAN' CHECK(status IN ('DIAJUKAN','DISETUJUI','DITOLAK')), nota TEXT, piutang SMALLINT NOT NULL DEFAULT 0 CHECK(piutang IN (0,1)), diterima TEXT, oleh TEXT NOT NULL, disetujui TEXT, dibuat TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_retur_po ON retur_beli(po_id, status);
CREATE TABLE IF NOT EXISTS epm_budgets(tenant_id TEXT NOT NULL, period TEXT NOT NULL, sen BIGINT NOT NULL CHECK(sen>=0), PRIMARY KEY(tenant_id, period));
CREATE TABLE IF NOT EXISTS epm_commitments(po_id BIGINT PRIMARY KEY, tenant_id TEXT NOT NULL, period TEXT NOT NULL, sen BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS tagihan_pemasok(id BIGSERIAL PRIMARY KEY, po_id BIGINT NOT NULL, pemasok TEXT NOT NULL, nomor TEXT NOT NULL, nomor_baku TEXT NOT NULL, qty BIGINT NOT NULL CHECK(qty>0), harga BIGINT NOT NULL CHECK(harga>0), status TEXT NOT NULL DEFAULT 'AKTIF' CHECK(status IN ('AKTIF','DILEPAS','DIBATALKAN')), alasan TEXT NOT NULL DEFAULT '', oleh TEXT NOT NULL, dilepas_oleh TEXT, dibuat TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tagihan_po ON tagihan_pemasok(po_id) WHERE status<>'DIBATALKAN';
CREATE UNIQUE INDEX IF NOT EXISTS ux_tagihan_nomor ON tagihan_pemasok(pemasok, nomor_baku) WHERE status<>'DIBATALKAN';
CREATE TABLE IF NOT EXISTS klaim_periksa(po_id BIGINT PRIMARY KEY, oleh TEXT NOT NULL, waktu TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stock_moves(id BIGSERIAL PRIMARY KEY, tenant_id TEXT, grade TEXT, qty BIGINT, reason TEXT, by_user TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS pos(id BIGSERIAL PRIMARY KEY, grade TEXT, qty BIGINT, unit_cost BIGINT, supplier TEXT, status TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS employees(id BIGSERIAL PRIMARY KEY, name TEXT, role TEXT, country TEXT, salary BIGINT, ded_employee BIGINT, cost_employer BIGINT, active BIGINT DEFAULT 1);
CREATE TABLE IF NOT EXISTS attendance(emp BIGINT, day TEXT, status TEXT, PRIMARY KEY(emp, day));
CREATE TABLE IF NOT EXISTS payslips(period TEXT, emp BIGINT, gross BIGINT, unpaid BIGINT, ded BIGINT, net BIGINT, employer BIGINT, PRIMARY KEY(period, emp));
CREATE TABLE IF NOT EXISTS contacts(phone TEXT PRIMARY KEY, name TEXT, country TEXT, lang TEXT, utc_offset DOUBLE PRECISION, consent BIGINT, consent_note TEXT);
CREATE TABLE IF NOT EXISTS gcamps(id BIGSERIAL PRIMARY KEY, name TEXT, texts TEXT, countries TEXT, channel TEXT, status TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS gsends(camp BIGINT, phone TEXT, status TEXT, sent_at DOUBLE PRECISION, PRIMARY KEY(camp, phone));
CREATE TABLE IF NOT EXISTS gcamp_targets(camp BIGINT, phone TEXT, PRIMARY KEY(camp, phone));
CREATE TABLE IF NOT EXISTS proposals(id BIGSERIAL PRIMARY KEY, key TEXT UNIQUE, kind TEXT, title TEXT, why TEXT, payload TEXT, status TEXT, created_at TEXT);
""")
migrasi.naik(v._db, "014_erp_cabang_sandi")
migrasi.naik(v._db, "021_po_cabang")
migrasi.naik(v._db, "025_hpp_cabang")
migrasi.naik(v._db, "028_gaji_cabang")

ACCOUNTS = v.ACCOUNTS  # bagan akun milik buku besar (base)
ROLES = {
    "owner": None,
    "finance": {"gl", "report"},
    "hr": {"hr"},
    "gudang": {"inv"},
    "marketing": {"mkt"},
    "admin_pusat": {"owner", "gl", "report", "hr", "inv", "mkt", "cabang"},
    "cabang": {"cabang"},  # staf cabang: hanya aksi berarea "cabang"
    "agen": set(),  # agen AI: hanya agen_ajukan dan saya; mandat diperiksa vexra_v31_kendali
}

#  Aksi yang datanya disaring basis data per cabang (lanjutan.rls_cabang). Akun yang diikat ke cabang hanya
#  boleh memakai ini dan SELF_CABANG; aksi lain ditolak sampai tabelnya membawa cabang (tolak secara bawaan).
#  so_konfirmasi dan so_tagih_gabung sengaja tidak masuk: plafon kredit dihitung atas seluruh perusahaan.
SARING_CABANG = frozenset({"scan_gudang", "baca_foto", "hitung_palet", "terima_palet", "so_buat", "so_kirim", "so_batal", "so_daftar", "so_rencana", "so_ambil_siapkan", "so_ambil_serahkan", "so_laba", "so_belum_faktur",
                           "harga_daftar", "piutang_daftar", "piutang_bayar", "laba_dimensi",
                           "po_new", "po_receive", "stok_gudang",
                           "pos_katalog", "pos_hitung", "pos_jual", "pos_daftar", "pos_batal", "pos_tutup", "pos_modal", "opname_hitung", "opname_putus",
                           "opname_daftar", "mutu_daftar", "mutu_catat", "mutu_putus",
                           #  sub_tagih tetap pusat: plafon kredit dihitung atas seluruh perusahaan
                           "sub_tambah", "sub_berhenti", "sub_daftar", "sub_mrr", "ltv",
                           #  peluang_tagih tetap pusat, alasannya sama dengan sub_tagih
                           "peluang_daftar", "peluang_get", "peluang_ramal", "peluang_radar", "peluang_simpan",
                           "peluang_tambah", "peluang_maju", "peluang_selesai"})
TABEL_CABANG = ("so_order", "so_baris", "ar_faktur", "ar_serah", "ar_bayar", "gl_entries", "gl_lines",
                "pos", "wms_locations", "wms_bins",
                "opn_sesi", "opn_baris", "qm_inspections", "pos_nota", "sub_pelanggan", "peluang")
#  Satu-satunya aksi "self" tanpa data perusahaan yang boleh dipakai akun terikat cabang.
SELF_CABANG = {"saya", "mfa_enroll", "mfa_confirm", "passkey_options", "passkey_register"}


Bad = v.Bad


def sen(x) -> int:
    try:
        d = Decimal(str(x))
    except Exception as err:
        raise Bad(f"angka tidak sah: {x}") from err
    if not d.is_finite() or d < 0 or d > 100_000_000:
        raise Bad(f"angka di luar batas: {x}")
    return int((d * 100).to_integral_value(ROUND_HALF_UP))


def rm(s: int) -> float:
    return s / 100


def whole(x, lo=1, hi=1_000_000) -> int:
    try:
        n = int(str(x))
    except ValueError as err:
        raise Bad(f"bilangan bulat tidak sah: {x}") from err
    if not lo <= n <= hi:
        raise Bad(f"di luar batas {lo}..{hi}")
    return n


def text(x, n=120) -> str:
    s = str(x or "").strip()[:n]
    if not s:
        raise Bad("isian wajib kosong")
    return s


def day_of(x) -> str:
    try:
        return datetime.strptime(str(x), "%Y-%m-%d").date().isoformat()
    except ValueError as err:
        raise Bad("format tanggal harus YYYY-MM-DD") from err


def today() -> str:
    return v.local().date().isoformat()


def all_(q, a=()):
    return [dict(r) for r in v.sql(q, a).fetchall()]


#  AUTH
def _pbkdf2(p: str, salt: str) -> str:  # format lama, hanya untuk verifikasi
    return hashlib.pbkdf2_hmac("sha256", p.encode(), bytes.fromhex(salt), 200_000).hex()


def _pw(p: str, salt: str) -> str:
    #  scrypt memory-hard (setelan OWASP N=2^15, r=8, p=3): tebakan massal dengan GPU jadi mahal
    h = hashlib.scrypt(p.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=3, maxmem=2**26, dklen=32)
    return "s1$" + h.hex()


def user_set(name: str, password: str, role: str, cabang: str = "") -> None:
    if role not in ROLES:
        raise Bad("peran tidak dikenal")
    cabang = "" if role in ("owner", "admin_pusat") else str(cabang or "").strip().upper()
    if (role == "cabang" or cabang) and not (
        cabang and v.sql("SELECT 1 FROM ent_branches WHERE tenant_id=%s AND kode=%s", (TENANT, cabang)).fetchone()
    ):
        raise Bad("akun cabang wajib memakai kode cabang yang terdaftar")
    if len(str(password)) < 12 or len(set(str(password))) < 6:
        raise Bad("kata sandi minimal 12 karakter dan tidak boleh berulang-ulang")
    salt = secrets.token_hex(16)
    name = text(name, 40).lower()
    if (
        role != "owner"
        and v.sql("SELECT 1 FROM erp_users WHERE name=%s AND role='owner'", (name,)).fetchone()
        and v.sql("SELECT COUNT(*) FROM erp_users WHERE role='owner'").fetchone()[0] <= 1
    ):
        raise Bad("peran owner terakhir tidak dapat diturunkan")
    v.sql(
        "INSERT INTO erp_users(name,salt,pw,role,cabang) VALUES(%s,%s,%s,%s,%s) "
        "ON CONFLICT (name) DO UPDATE SET salt=excluded.salt,pw=excluded.pw,role=excluded.role,cabang=excluded.cabang",
        (name, salt, _pw(str(password), salt), role, cabang),
    )
    v.sql("DELETE FROM erp_tokens WHERE name=%s", (name,))
    v.sql("DELETE FROM erp_api_key WHERE name=%s", (name,))


def login(name: str, password: str, otp: str = "") -> str:
    name = str(name).strip().lower()[:40]
    #  batas per akun lintas IP; batas ketat per pasangan IP+akun ada di rute
    #  supaya penyerang tidak bisa mengunci akun pemilik dari luar
    if v.limited(f"login:{name}", 30, 900):
        raise Bad("terlalu banyak percobaan; tunggu 15 menit")
    u = v.sql("SELECT * FROM erp_users WHERE name=%s", (name,)).fetchone()
    lama = bool(u) and not u["pw"].startswith("s1$")
    h = (_pbkdf2 if lama else _pw)(str(password), u["salt"] if u else "00" * 16)
    if not u or not hmac.compare_digest(h, u["pw"]):
        raise Bad("nama atau kata sandi salah")
    if mfa_hook and not mfa_hook(name, otp):
        raise Bad("kode OTP wajib diisi atau tidak sesuai")
    if lama:  # tingkatkan hash lama setelah kata sandi terbukti benar
        v.sql("UPDATE erp_users SET pw=%s WHERE name=%s", (_pw(str(password), u["salt"]), name))
    tok = secrets.token_urlsafe(32)
    v.sql(
        "INSERT INTO erp_tokens VALUES(%s,%s,%s)",
        (hashlib.sha256(tok.encode()).hexdigest(), name, time.time() + 8 * 3600),
    )
    return tok


mfa_hook = Kait("mfa_hook")  # dipasang vexra_v31_enterprise
mfa_wajib = Kait("mfa_wajib")  # dipasang vexra_v31_enterprise


#  BATAS KUMULATIF: batas per transaksi saja bisa diakali dengan memecah transaksi
def batas_harian_sen() -> int:
    satuan = v.E("ERP_APPROVAL_LIMIT", "10000")
    return int(Decimal(v.E("ERP_DAILY_LIMIT") or Decimal(satuan) * 3) * 100)


def lewat_batas_harian(name: str, sen_baru: int) -> bool:
    """Panggil di dalam v.tx() bersama catat_nilai supaya periksa dan catat tidak bisa balapan."""
    terpakai = v.sql(
        "SELECT COALESCE(SUM(sen),0) FROM erp_nilai WHERE name=%s AND t>%s",
        (name, time.time() - 86400),
    ).fetchone()[0]
    return int(terpakai) + sen_baru > batas_harian_sen()


def catat_nilai(name: str, sen_baru: int) -> None:
    v.sql("DELETE FROM erp_nilai WHERE t<=%s", (time.time() - 86400,))
    v.sql("INSERT INTO erp_nilai VALUES(%s,%s,%s)", (name, time.time(), sen_baru))


def kunci_terlarang(action: str) -> bool:
    """Akun, sesi, dan keamanan tidak pernah boleh lewat API key."""
    return action.startswith(("kunci_", "mfa_", "passkey_", "user")) or action in ("login", "logout", "decide")


def kunci_boleh(k: dict | None, action: str) -> bool:
    """Cakupan API key di atas izin peran. ``k`` None berarti sesi manusia."""
    if k is None or action in ("katalog", "saya"):
        return True
    if kunci_terlarang(action) or (k["aksi"] and action not in k["aksi"]):
        return False
    return action in READS or k["tulis"]


def who(tok: str):
    if (tok or "").startswith("vxk_"):
        r = v.sql(
            "SELECT u.name,u.role,u.cabang,k.tulis,k.aksi,k.h FROM erp_api_key k JOIN erp_users u ON u.name=k.name "
            "WHERE k.h=%s AND k.expires>%s",
            (hashlib.sha256(tok.encode()).hexdigest(), time.time()),
        ).fetchone()
        if not r:
            return None
        return {"name": r["name"], "role": r["role"], "cabang": r["cabang"],
                "kunci": {"h": r["h"], "tulis": bool(r["tulis"]), "aksi": frozenset(filter(None, r["aksi"].split(",")))}}
    r = v.sql(
        "SELECT u.name,u.role,u.cabang FROM erp_tokens t JOIN erp_users u ON u.name=t.name WHERE t.h=%s AND t.expires>%s",
        (hashlib.sha256((tok or "").encode()).hexdigest(), time.time()),
    ).fetchone()
    return dict(r) if r else None


if v.E("ERP_OWNER_PASSWORD") and not v.sql("SELECT 1 FROM erp_users").fetchone():
    user_set("owner", v.E("ERP_OWNER_PASSWORD"), "owner")


#  AKUNTANSI (double entry, dalam sen, tidak bisa diedit: koreksi lewat jurnal balik)
closed, post = v.periode_ditutup, v.jurnal_post


#  HPP rata-rata tertimbang bergerak (IAS 2 par. 25 dan 27). Satuan: sen per unit.
#  Area valuasi (SAP: valuation area setingkat plant): cabang berbin punya rata-rata sendiri; "" = stok bersama.
#  Cabang tanpa baris mewarisi rata-rata bersama; barisnya dibekukan sebelum rata-rata bersama berubah.
def area(cabang: str = "", lokasi: str = "") -> str:
    """Area valuasi: cabang pemilik bin bila ada lokasi, selain itu cabang dokumen; tanpa bin = stok bersama."""
    import vexra_v31_gudang as gudang  # gudang mengimpor modul ini

    if not (cabang or lokasi) or not gudang.terpasang():
        return ""
    if lokasi:
        cabang = gudang.cabang_lokasi(lokasi)
    return cabang if gudang.berbin(cabang) else ""


def _baris(grade: str, a: str):
    r = v.sql("SELECT rata FROM erp_hpp WHERE grade=%s AND cabang=%s", (grade, a)).fetchone()
    return r[0] if r else None


def hpp(grade: str, cabang: str = "", lokasi: str = ""):
    a = area(cabang, lokasi)
    r = _baris(grade, a)
    if r is None and a:
        r = _baris(grade, "")
    return sen(v.GRADES[grade]["cogs"]) if r is None else r


def _kunci_stok(grade: str) -> None:
    v.stock_of(TENANT, grade)
    v.sql("SELECT 1 FROM stock WHERE tenant_id=%s AND grade=%s FOR UPDATE", (TENANT, grade))


def stok_area(grade: str, a: str) -> int:
    """Unit yang dinilai pada area itu, termasuk kirimannya yang masih dalam perjalanan."""
    import vexra_v31_gudang as gudang

    if not gudang.terpasang():
        return max(0, v.stock_of(TENANT, grade))
    return max(0, gudang.stok_milik(grade, a) + gudang.perjalanan_area(grade, a))


def _cabang_berbin() -> list:
    import vexra_v31_gudang as gudang

    if not gudang.terpasang():
        return []
    return [r[0] for r in v.sql(
        "SELECT DISTINCT l.cabang FROM wms_locations l JOIN ent_branches c ON c.tenant_id=l.tenant_id "
        "AND c.kode=l.cabang WHERE l.tenant_id=%s ORDER BY 1", (TENANT,)).fetchall()]


def areas() -> list:
    """Semua area valuasi: stok bersama lalu tiap cabang berbin."""
    return ["", *_cabang_berbin()]


def _tulis(grade: str, a: str, rata) -> None:
    if not a:  # rata-rata bersama akan berubah: cabang yang masih mewarisi tidak boleh ikut bergeser
        lama = hpp(grade)
        for c in _cabang_berbin():
            v.sql("INSERT INTO erp_hpp(grade,cabang,rata) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING", (grade, c, lama))
    v.sql(
        "INSERT INTO erp_hpp(grade,cabang,rata) VALUES(%s,%s,%s) "
        "ON CONFLICT(grade,cabang) DO UPDATE SET rata=excluded.rata",
        (grade, a, rata),
    )


def terima_hpp(grade: str, qty: int, biaya: int, cabang: str = "", lokasi: str = "") -> None:
    """Panggil di dalam transaksi, SEBELUM stok ditambah."""
    _kunci_stok(grade)
    a = area(cabang, lokasi)
    #  biaya beli untuk lapisan lot (dibaca trigger stok_lot_ikut pada mutasi stok berikutnya)
    v.sql("SELECT set_config('vexra.biaya', %s, true)", (str(biaya),))
    ada = stok_area(grade, a)
    _tulis(grade, a, (ada * hpp(grade, a) + qty * biaya) / (ada + qty))


def koreksi_hpp(grade: str, qty_keluar: int, nilai: int, cabang: str = "") -> None:
    """Klaim pemasok: keluarkan unit dan nilainya dari rata-rata. Panggil SEBELUM stok dikurangi."""
    a = area(cabang)
    if _baris(grade, a) is None and _baris(grade, "") is None:
        return
    _kunci_stok(grade)
    ada = stok_area(grade, a)
    if ada > qty_keluar:
        _tulis(grade, a, max(0, (ada * hpp(grade, a) - nilai) / (ada - qty_keluar)))


def pindah_hpp(grade: str, qty: int, dari: str, ke: str, rujukan: str, by: str) -> None:
    """Barang pindah area valuasi: nilai ikut pada rata-rata asal. Panggil SEBELUM stok di bin berpindah.
    Nilai perusahaan tidak berubah; jurnal per cabang lewat akun kliring 1280 yang selalu bersaldo nol."""
    if dari == ke:
        return
    _kunci_stok(grade)
    satuan, ada = hpp(grade, dari), stok_area(grade, ke)
    if dari:  # rata-rata asal tidak berubah; barisnya cukup dibekukan
        _tulis(grade, dari, satuan)
    _tulis(grade, ke, (ada * hpp(grade, ke) + qty * satuan) / (ada + qty))
    nilai = round(qty * satuan)
    if not nilai:
        return
    kunci = f"{TENANT}:{secrets.token_hex(8)}"
    memo = f"Pindah stok {grade} x{qty} {rujukan}"
    post(today(), memo, [("1280", nilai, 0), ("1200", 0, nilai)], f"pindah-k:{kunci}", by, cabang=dari)
    post(today(), memo, [("1200", nilai, 0), ("1280", 0, nilai)], f"pindah-m:{kunci}", by, cabang=ke)


def keluar_lintas_area(grade: str, qty: int, alasan: str, by: str) -> list:
    """Koreksi perusahaan (recall, kedaluwarsa) yang boleh memotong bin mana pun.
    Kembalikan [(area, qty, nilai_sen)] sesuai stok yang benar-benar berkurang."""
    _kunci_stok(grade)
    daftar = areas()
    awal = {a: stok_area(grade, a) for a in daftar}
    move(grade, -qty, alasan, by, semua=True)
    hasil = []
    for a in daftar:
        n = awal[a] - stok_area(grade, a)
        if n:
            hasil.append((a, n, round(n * hpp(grade, a))))
    return hasil


def ppn_jual(rev: int, hari: str) -> int:
    """PPN yang terkandung dalam harga jual bot (inklusif). Env PPN_PERSEN; PPN_MULAI=YYYY-MM-DD."""
    tarif = Decimal(os.getenv("PPN_PERSEN") or "0")
    if not tarif or hari < (os.getenv("PPN_MULAI") or ""):
        return 0
    pajak_sen(0, tarif)  # validasi rentang
    return rev - int((rev * 100 / (100 + tarif)).to_integral_value(ROUND_HALF_UP))


def jurnal_jual(r) -> bool:
    rev, ship, cogs, sc, ex = (
        sen(max(0, r[k] or 0)) for k in ("revenue", "ship_income", "cogs", "ship_cost", "expense")
    )
    #  setelah ada penerimaan PO, HPP mengikuti harga beli nyata, bukan angka konfigurasi
    qty = r["qty"] or 0
    dari_po = qty > 0 and _baris(r["grade"], "") is not None
    if dari_po:
        cogs = round(qty * hpp(r["grade"]))
    day = datetime.fromisoformat(r["created_at"]).astimezone(v.MYT).date().isoformat()
    ppn = ppn_jual(rev, day)  # menurut tanggal jual, sebelum digeser tutup buku
    if closed(day):
        day = today()  # susulan setelah tutup buku masuk periode berjalan
    baru = post(
        day,
        f"Jualan {r['order_id']}",
        [
            ("1000", rev + ship, 0),
            ("4000", 0, rev - ppn),
            ("2200", 0, ppn),
            ("4100", 0, ship),
            ("5000", cogs, 0),
            ("1200", 0, cogs),
            ("5100", sc, 0),
            ("5200", ex, 0),
            ("2110", 0, sc + ex),
        ],
        f"sale:{r['order_id']}",
        tanda=f"produk:{r['grade']}",
    )
    if baru and dari_po:
        v.sql("UPDATE ledger SET cogs=%s WHERE id=%s", (rm(cogs), r["id"]))
    return baru


def jurnal_saat_bayar(tenant: str, order_id: str) -> None:
    if tenant != TENANT:
        return  # GL ERP masih satu tenant
    for r in all_("SELECT * FROM ledger WHERE tenant_id=%s AND order_id=%s", (tenant, order_id)):
        jurnal_jual(r)


v.jurnal_hook.pasang(jurnal_saat_bayar)


def sync_sales() -> int:  # susulan untuk penjualan lama
    n = 0
    for r in all_(
        "SELECT * FROM ledger WHERE tenant_id=%s AND ('sale:'||order_id) NOT IN (SELECT src FROM gl_entries)",
        (TENANT,),
    ):
        with v.tx():
            n += jurnal_jual(r)
    return n


def balances(frm: str = "0000", to: str = "9999", entity: str = "") -> dict:
    out = {a: 0 for a in ACCOUNTS}
    #  rentang bertanggal awal = pergerakan (laba rugi): jurnal penutup tahunan tidak boleh menghapusnya
    tanpa_penutup = " AND COALESCE(e.src,'') NOT LIKE 'tutup_tahun:%%'" if frm > "0000" else ""
    for r in all_(
        "SELECT l.account a, SUM(l.debit-l.credit) n FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id LEFT JOIN gl_entity t ON t.entry_id=e.id WHERE e.day>=%s AND e.day<=%s AND COALESCE(t.entity,'')=%s" + tanpa_penutup + " GROUP BY l.account",
        (frm, to, entity),
    ):
        #  SUM(bigint) = numeric; uang (sen) harus tetap bilangan bulat
        out[r["a"]] = int(r["n"])
    return out


def report(month: str) -> dict:
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise Bad("format bulan harus YYYY-MM")
    m, b = balances(month + "-01", month + "-31"), balances(to=month + "-31")
    pl = [
        [ACCOUNTS[a][0], rm(-m[a] if k == "R" else m[a])]
        for a, (_, k) in ACCOUNTS.items()
        if k in "RX" and m[a]
    ]
    profit = -sum(m[a] for a, (_, k) in ACCOUNTS.items() if k in "RX")
    sheet = [
        [ACCOUNTS[a][0], rm(b[a] if k == "A" else -b[a])]
        for a, (_, k) in ACCOUNTS.items()
        if k in "ALE" and b[a]
    ]
    retained = -sum(b[a] for a, (_, k) in ACCOUNTS.items() if k in "RX")
    assets = sum(b[a] for a, (_, k) in ACCOUNTS.items() if k == "A")
    claims = -sum(b[a] for a, (_, k) in ACCOUNTS.items() if k in "LE") + retained
    return dict(
        untung_rugi=pl,
        untung_bersih=rm(profit),
        kunci_kira=sheet,
        untung_terkumpul=rm(retained),
        aset=rm(assets),
        liabiliti_ekuiti=rm(claims),
        seimbang=assets == claims,
    )


def cash() -> int:
    b = balances()
    return sum(b[a] for a in v.AKUN_KAS_SETARA)


def opening_stock() -> bool:
    """Stok awal harus masuk buku (Dr Inventori / Cr Modal), kalau tidak akun Inventori jadi minus saat barang terjual."""
    if v.sql("SELECT 1 FROM gl_entries WHERE src=%s", (f"opening:{TENANT}",)).fetchone():
        return False
    total = 0
    for g, x in v.GRADES.items():
        sold = v.sql(
            "SELECT COALESCE(SUM(qty),0) FROM ledger WHERE tenant_id=%s AND grade=%s", (TENANT, g)
        ).fetchone()[0]
        moved = v.sql(
            "SELECT COALESCE(SUM(qty),0) FROM stock_moves WHERE tenant_id=%s AND grade=%s",
            (TENANT, g),
        ).fetchone()[0]
        total += max(0, v.stock_of(TENANT, g) + sold - moved) * sen(x["cogs"])
    return bool(total) and post(
        today(), "Stok awal", [("1200", total, 0), ("3000", 0, total)], f"opening:{TENANT}"
    )


#  INVENTORY
def move(grade: str, qty: int, reason: str, by: str, cabang: str = "", lokasi: str = "", semua: bool = False, sku: str = "") -> None:
    """Satu-satunya perubahan stok ERP. cabang: pemilik stok; lokasi: bin penerima barang masuk;
    semua: koreksi perusahaan (recall, kedaluwarsa) yang boleh memotong bin cabang mana pun."""
    with v.tx():
        _move(grade, qty, reason, by, cabang, lokasi, semua)
        if sku:
            import vexra_v31_varian as varian
            if not varian.gerak(TENANT, sku, qty):
                raise Bad(f"stok varian {sku} tidak cukup")


def _move(grade: str, qty: int, reason: str, by: str, cabang: str, lokasi: str, semua: bool) -> None:
    import vexra_v31_gudang as gudang  # gudang mengimpor modul ini

    v.stock_of(TENANT, grade)
    if qty > 0 and (cabang or lokasi):
        lokasi = gudang.lokasi_terima(cabang, lokasi)
    elif qty < 0 and cabang:
        gudang.ambil_milik_cabang(cabang, grade, -qty)
    if semua:
        v.sql("SELECT set_config('vexra.semua', '1', true)")
    try:
        if (
            v.sql(
                "UPDATE stock SET qty=qty+%s WHERE tenant_id=%s AND grade=%s AND qty+%s>=%s",
                (qty, TENANT, grade, qty, v.reserved(TENANT, grade)),
            ).rowcount
            == 0
        ):
            raise Bad("stok tidak cukup (sebagian sedang ditahan invois)")
    except RaiseException as e:  # invarian trigger gudang: pesan aslinya untuk pengguna
        raise Bad(str(e).splitlines()[0]) from e
    v.sql(
        "INSERT INTO stock_moves(tenant_id,grade,qty,reason,by_user,created_at) VALUES(%s,%s,%s,%s,%s,%s)",
        (TENANT, grade, qty, reason, by, v.now()),
    )
    if qty > 0 and lokasi:
        gudang.masuk_bin(lokasi, grade, qty)


def grade_of(x) -> str:
    g = str(x).upper()
    if g not in v.GRADES:
        raise Bad("mutu tidak dikenal")
    return g


def anggaran_terpakai(p: str) -> int:
    return int(v.sql("SELECT COALESCE(SUM(sen),0) FROM epm_commitments WHERE tenant_id=%s AND period=%s", (TENANT, p)).fetchone()[0])


def cabang_po(pid: int) -> str:
    """Cabang pemilik PO; semua jurnal turunan PO memakainya."""
    r = v.sql("SELECT cabang FROM pos WHERE id=%s", (pid,)).fetchone()
    return r[0] if r else ""


def po_create(grade, qty, unit_cost, supplier, cabang: str = "") -> int:
    cost = sen(unit_cost)
    if not cost:
        raise Bad("biaya per unit harus lebih besar dari 0")
    nilai, p = cost * whole(qty), today()[:7]
    with v.tx():
        #  FOR UPDATE: dua PO bersamaan tidak bisa sama-sama melewati anggaran
        b = v.sql("SELECT sen FROM epm_budgets WHERE tenant_id=%s AND period=%s FOR UPDATE", (TENANT, p)).fetchone()
        if b and anggaran_terpakai(p) + nilai > b[0]:
            raise Bad(f"melebihi anggaran pembelian {p}: sisa {rm(b[0] - anggaran_terpakai(p)):.2f}")
        pid = v.sql(
            "INSERT INTO pos(grade,qty,unit_cost,supplier,status,created_at,cabang) VALUES(%s,%s,%s,%s,'ORDERED',%s,%s) RETURNING id",
            (grade_of(grade), whole(qty), cost, text(supplier), v.now(), cabang),
        ).fetchone()[0]
        v.sql("INSERT INTO epm_commitments VALUES(%s,%s,%s,%s)", (pid, TENANT, p, nilai))
    return pid


def po_receive(pid: int, pay_now: bool, by: str, lokasi: str = "") -> None:
    import vexra_v31_gudang as gudang

    with v.tx():
        p = v.sql("SELECT * FROM pos WHERE id=%s AND status='ORDERED'", (pid,)).fetchone()
        if not p:
            raise Bad("PO tidak ditemukan atau sudah diterima")
        total = p["qty"] * p["unit_cost"]
        lokasi = gudang.lokasi_terima(p["cabang"], lokasi)  # diperiksa sebelum stok bergerak
        cabang = p["cabang"] or area(lokasi=lokasi)
        if cabang != p["cabang"]:  # PO pusat diterima di bin cabang: nilai dan turunannya milik cabang itu
            v.sql("UPDATE pos SET cabang=%s WHERE id=%s", (cabang, pid))
        terima_hpp(p["grade"], p["qty"], p["unit_cost"], cabang, lokasi)
        move(p["grade"], p["qty"], f"PO#{pid}", by)
        if lokasi:
            gudang.masuk_bin(lokasi, p["grade"], p["qty"])
        post(
            today(),
            f"Terima PO#{pid} {p['supplier']}",
            [("1200", total, 0), ("1000" if pay_now else "2000", 0, total)],
            f"po:{pid}",
            by,
            cabang=cabang,
        )
        v.sql("UPDATE pos SET status=%s WHERE id=%s", ("PAID" if pay_now else "RECEIVED", pid))


def pajak_sen(dasar: int, tarif) -> int:
    """Pajak = dasar x tarif%, setengah ke atas. Tarif diisi pengguna sesuai aturan negaranya."""
    t = Decimal(str(tarif or 0))
    if not t.is_finite() or not 0 <= t <= 100:
        raise Bad("tarif pajak harus 0 sampai 100 persen")
    return int((dasar * t / 100).to_integral_value(ROUND_HALF_UP))


def po_pay(pid: int, by: str, wht=0) -> None:
    with v.tx():
        p = v.sql("SELECT * FROM pos WHERE id=%s AND status='RECEIVED'", (pid,)).fetchone()
        if not p:
            raise Bad("tidak ada utang untuk PO ini")
        if v.sql("SELECT 1 FROM klaim_pemasok WHERE po_id=%s AND status='TERBUKA'", (pid,)).fetchone():
            raise Bad(f"PO#{pid} punya klaim pembekal terbuka: putuskan (setuju/tolak) sebelum membayar")
        if v.sql("SELECT 1 FROM retur_beli WHERE po_id=%s AND status='DIAJUKAN'", (pid,)).fetchone():
            raise Bad(f"PO#{pid} punya retur yang belum diputuskan")
        import vexra_v31_tagihan

        vexra_v31_tagihan.izin_bayar(pid)  # three-way matching
        #  klaim yang disetujui saat utang masih terbuka sudah mengurangi akun 2000: bayar nilai bersih
        net = p["qty"] * p["unit_cost"] - v.sql(
            "SELECT COALESCE(SUM(nilai),0) FROM klaim_pemasok WHERE po_id=%s AND status='DISETUJUI' AND piutang=0", (pid,)
        ).fetchone()[0] - v.sql(
            "SELECT COALESCE(SUM(nilai),0) FROM retur_beli WHERE po_id=%s AND status='DISETUJUI' AND piutang=0", (pid,)
        ).fetchone()[0]
        net = int(net)  # SUM database bisa kembali sebagai float
        potong = pajak_sen(max(net, 0), wht)  # dasar WHT tidak termasuk PPN
        ppn = vexra_v31_tagihan.ppn_bayar(pid, net, by)
        if net > 0:
            post(
                today(),
                f"Bayar PO#{pid}",
                [("2000", net + ppn, 0), ("1000", 0, net + ppn - potong), ("2500", 0, potong)],
                f"popay:{pid}",
                by,
                cabang=p["cabang"],
            )
        v.sql("UPDATE pos SET status='PAID' WHERE id=%s", (pid,))


def restock_booked(lanjut, tenant: str, grade: str, qty: int) -> None:
    if tenant != TENANT or qty <= 0:
        return lanjut(tenant, grade, qty)
    opening_stock()  # stok awal dibukukan SEBELUM stok berubah
    #  kunci per pesan WA: retry/putar ulang pesan yang sama tidak menggandakan jurnal & stok
    ev = v.EVENT.get()
    with v.tx():
        nilai = round(qty * hpp(grade))  # tanpa harga beli: dinilai pada rata-rata berjalan
        if not post(
            today(),
            f"Restock WA Gred {grade} x{qty}",
            [
                ("1200", nilai, 0),
                ("2000", 0, nilai),
            ],
            f"warestock:{ev}:{grade}:{qty}" if ev else f"warestock:{secrets.token_hex(8)}",
            "wa-admin",
        ):
            return
        move(grade, qty, "restock WhatsApp", "wa-admin")


#  HR (potongan wajib diisi per pekerja: kadar KWSP/PERKESO/BPJS/pajak berbeda per negara dan berubah)
def payroll(period: str, by: str) -> dict:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise Bad("format periode harus YYYY-MM")
    if period > v.period():
        raise Bad("tidak boleh menjalankan gaji untuk bulan yang belum tiba")
    import vexra_v31_statutori as statutori

    y, m = map(int, period.split("-"))
    last = (datetime(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).date().isoformat()
    with v.tx():
        if v.sql("SELECT 1 FROM payslips WHERE period=%s", (period,)).fetchone():
            raise Bad("gaji periode ini sudah dijalankan")
        gross = ded = net = emp_cost = 0
        per_cabang = {}  # cabang -> [beban, bersih, utang]
        for e in gaji.baca("employees", "WHERE active=1 ORDER BY id"):
            absent = v.sql(
                "SELECT COUNT(*) FROM attendance WHERE emp=%s AND status='UNPAID' AND day LIKE %s",
                (e["id"], period + "-%"),
            ).fetchone()[0]
            #  26 hari kerja; sesuaikan dengan kontrak
            cut = min(e["salary"], round(e["salary"] * absent / 26))
            extra = {}
            for t in gaji.baca("hr_gaji_tambahan", "WHERE emp=%s AND period=%s", (e["id"], period)):
                extra[t["jenis"]] = extra.get(t["jenis"], 0) + t["sen"]
            g = e["salary"] - cut + sum(map(int, extra.values()))
            #  profil pajak ada -> KWSP/PERKESO/PCB dihitung; potongan manual karyawan = potongan LAIN
            wajib = statutori.potong(
                e["id"], period, e["salary"] - cut + int(extra.get("TUNJANGAN", 0)),
                int(extra.get("LEMBUR", 0)), int(extra.get("BONUS", 0)),
            )
            pot, majikan = wajib or (0, 0)
            if pot + e["ded_employee"] > g and wajib:
                raise Bad(f"potongan karyawan #{e['id']} melebihi gaji")
            d = min(g, e["ded_employee"] + pot)
            c = e["cost_employer"] + majikan
            gaji.tulis("payslips", {"period": period, "emp": e["id"], "gross": g, "unpaid": cut, "ded": d,
                                    "net": g - d, "employer": c})
            gross += g
            ded += d
            net += g - d
            emp_cost += c
            x = per_cabang.setdefault(e["cabang"], [0, 0, 0])
            x[0] += g + c
            x[1] += g - d
            x[2] += d + c
        if not gross:
            raise Bad("tidak ada pekerja aktif")
        for cab, (beban, bersih, utang) in sorted(per_cabang.items()):
            if beban:
                post(min(last, today()), f"Gaji {period}", [("5300", beban, 0), ("1000", 0, bersih), ("2100", 0, utang)],
                     f"payroll:{period}:{cab}" if cab else f"payroll:{period}", by, cabang=cab)
    return dict(kasar=rm(gross), bersih=rm(net), potongan_dan_majikan=rm(ded + emp_cost))


#  MARKETING GLOBAL (hanya yang setuju, jam siang LOKAL penerima, draft -> setuju -> kirim)
def contact_add(d: dict) -> None:
    mentah = str(d.get("phone", "")).strip()
    #  pembeli Telegram dikenali dari id tg_<angka>; JANGAN diperas menjadi angka (akan menjadi nomor WA orang lain)
    phone = mentah if v.TG.untuk_tg(mentah) else re.sub(r"\D", "", mentah)
    if not (v.TG.untuk_tg(phone) or 8 <= len(phone) <= 15):
        raise Bad("nomor harus menggunakan format internasional atau id Telegram tg_<angka>")
    consent = str(d.get("consent", "")).lower() in ("1", "true", "ya", "yes")
    note = str(d.get("consent_note", "")).strip()[:160]
    if consent and not note:
        raise Bad("catat bukti persetujuan (dari mana dan bila)")
    off = float(d.get("utc_offset", 8))
    if not -12 <= off <= 14:
        raise Bad("utc_offset -12..14")
    v.sql(
        "INSERT INTO contacts VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (phone) DO UPDATE SET name=excluded.name,country=excluded.country,lang=excluded.lang,utc_offset=excluded.utc_offset,consent=excluded.consent,consent_note=excluded.consent_note",
        (
            phone,
            str(d.get("name", ""))[:80],
            text(d.get("country"), 2).upper(),
            str(d.get("lang", "en"))[:5].lower(),
            off,
            int(consent),
            note,
        ),
    )


def opted_out(phone: str) -> bool:
    return (
        v.sql(
            "SELECT 1 FROM customers WHERE tenant_id=%s AND buyer_id=%s AND optout=1",
            (TENANT, phone),
        ).fetchone()
        is not None
    )


def _audience_inti(countries: str) -> list:
    want = {c.strip().upper() for c in countries.split(",") if c.strip()}
    return [
        c
        for c in all_("SELECT * FROM contacts WHERE consent=1")
        if (not want or c["country"] in want) and not opted_out(c["phone"])
    ]


def audience(countries: str) -> list:
    import vexra_v31_nexus as nx

    blok = {nx.iso2(x) for x in nx.NEXUS.policy.lst("sanctioned_countries")}
    return [c for c in _audience_inti(countries) if nx.iso2(c["country"]) not in blok]


def camp_create(name, texts, countries, channel) -> int:
    if not isinstance(texts, dict) or not str(texts.get("en", "")).strip():
        raise Bad("teks 'en' wajib diisi (cadangan apabila bahasa lain tidak tersedia)")
    texts = {str(k)[:5].lower(): str(t).strip()[:900] for k, t in texts.items() if str(t).strip()}
    if channel != "whatsapp" and channel not in v.HUB:
        raise Bad("channel: whatsapp (kanal chat bot: WhatsApp dan Telegram) atau nama konektor di HUB_CONNECTORS")
    return v.sql(
        "INSERT INTO gcamps(name,texts,countries,channel,status,created_at) VALUES(%s,%s,%s,%s,'DRAFT',%s) RETURNING id",
        (
            text(name),
            json.dumps(texts, ensure_ascii=False),
            str(countries or "")[:200],
            channel,
            v.now(),
        ),
    ).fetchone()[0]


async def camp_dispatch(limit: int = 10) -> int:
    n = 0
    for c in all_("SELECT * FROM gcamps WHERE status='APPROVED'"):
        texts = json.loads(c["texts"])
        pending = 0
        only = {
            x[0]
            for x in v.sql("SELECT phone FROM gcamp_targets WHERE camp=%s", (c["id"],)).fetchall()
        }
        for p in audience(c["countries"]):
            if only and p["phone"] not in only:
                continue
            if v.sql(
                "SELECT 1 FROM gsends WHERE camp=%s AND phone=%s", (c["id"], p["phone"])
            ).fetchone():
                continue
            hour = (datetime.now(timezone.utc) + timedelta(hours=p["utc_offset"])).hour
            recent = v.sql(
                "SELECT 1 FROM gsends WHERE phone=%s AND status='SENT' AND sent_at>%s",
                (p["phone"], time.time() - 7 * 86400),
            ).fetchone()
            if recent:
                pending += 1
                continue  # maksimum 1 promo / 7 hari: tunda, jangan hilang
            if not 9 <= hour < 20 or n >= limit:
                pending += 1
                continue
            if (
                v.sql(
                    "INSERT INTO gsends VALUES(%s,%s,'SENDING',%s) ON CONFLICT DO NOTHING",
                    (c["id"], p["phone"], time.time()),
                ).rowcount
                == 0
            ):
                continue  # klaim dulu: anti kirim ganda
            body = texts.get(p["lang"], texts["en"]).replace("{name}", p["name"] or "")
            try:
                if c["channel"] == "whatsapp" and v.TG.untuk_tg(p["phone"]):
                    #  kanal 'whatsapp' = kanal chat bot (kedua platform); Telegram tanpa jendela 24 jam dan tanpa templat
                    ok = await v.send_text(p["phone"], body + "\nSTOP = berhenti")
                elif c["channel"] == "whatsapp":
                    last = v.sql(
                        "SELECT last_inbound FROM customers WHERE tenant_id=%s AND buyer_id=%s",
                        (TENANT, p["phone"]),
                    ).fetchone()
                    tpl = v.E("WA_TEMPLATE_PROMO")
                    if last and time.time() - (last[0] or 0) < 23 * 3600:
                        ok = await v.send_text(p["phone"], body + "\nSTOP = berhenti")
                    elif tpl:
                        ok = await v.send_template(p["phone"], tpl, params=(p["name"] or "-",))
                    else:
                        ok = None
                else:
                    ok = await v.hub_send(
                        c["channel"], "send", {"to": p["phone"], "text": body, "lang": p["lang"]}
                    )
            #  tanpa ini baris tertinggal 'SENDING' selamanya dan seluruh siklus berhenti
            except Exception as e:
                v.log.warning(
                    "kampanye %s ke %s gagal: %s: %s", c["id"], p["phone"], type(e).__name__, e
                )
                ok = False
            st = "SKIPPED_NO_TEMPLATE" if ok is None else "SENT" if ok else "FAILED"
            v.sql(
                "UPDATE gsends SET status=%s, sent_at=%s WHERE camp=%s AND phone=%s",
                (st, time.time(), c["id"], p["phone"]),
            )
            n += st == "SENT"
        if not pending:
            v.sql("UPDATE gcamps SET status='DONE' WHERE id=%s", (c["id"],))
    return n


#  OTAK USULAN: sistem mengusulkan, manusia memutuskan
def runway() -> dict:
    since = (v.local().date() - timedelta(days=30)).isoformat()
    flow = v.sql(
        "SELECT COALESCE(SUM(l.debit-l.credit),0) FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id WHERE l.account IN ('1000','1050','1060','1070') AND e.day>=%s AND e.src NOT LIKE 'manual:%%' AND e.id NOT IN (SELECT entry_id FROM gl_entity)",
        (since,),
    ).fetchone()[0]
    c = cash()
    return dict(
        tunai=rm(c),
        aliran_30h=rm(flow),
        hari_bertahan=None if flow >= 0 else max(0, math.floor(c / (-flow / 30))),
    )


def think() -> int:
    n = 0
    wk = v.local().strftime("%G-%V")

    def add(key, kind, title, why, payload) -> None:
        nonlocal n
        n += v.sql(
            "INSERT INTO proposals (key,kind,title,why,payload,status,created_at) VALUES(%s,%s,%s,%s,%s,'OPEN',%s) ON CONFLICT DO NOTHING",
            (key, kind, title, why, json.dumps(payload), v.now()),
        ).rowcount

    for x in v.stock_rows(TENANT):
        if (
            x["suggest"]
            and not v.sql(
                "SELECT 1 FROM pos WHERE grade=%s AND status='ORDERED'", (x["grade"],)
            ).fetchone()
        ):
            cost = v.GRADES[x["grade"]]["cogs"]
            add(
                f"po:{x['grade']}:{wk}",
                "po",
                f"Pesan {x['suggest']} unit Gred {x['grade']} (RM{x['suggest'] * cost:.2f})",
                f"Jualan {x['vel']}/hari, stok {x['left']}, cukup {x['cover']} hari",
                dict(grade=x["grade"], qty=x["suggest"], unit_cost=cost, supplier="(isi pembekal)"),
            )
    idle = [
        c
        for c in all_(
            "SELECT * FROM customers WHERE tenant_id=%s AND optin=1 AND optout=0 AND avg_gap>0",
            (TENANT,),
        )
        if (time.time() - c["last_order_ts"]) / 86400 > c["avg_gap"] * 1.5
    ]
    if idle:
        add(
            f"winback:{wk}",
            "winback",
            f"Ajak balik {len(idle)} pelanggan senyap",
            "Sudah lewat 1.5x kitaran beli mereka",
            {"phones": [c["buyer_id"] for c in idle][:200]},
        )
    r = runway()
    if r["hari_bertahan"] is not None and r["hari_bertahan"] < 60:
        add(
            f"cash:{wk}",
            "info",
            f"Tunai hanya cukup ~{r['hari_bertahan']} hari",
            "Aliran tunai 30 hari negatif",
            {},
        )
    return n


def decide(pid: int, approve: bool, by: str) -> str:
    with v.tx():
        return _decide(pid, approve, by)


def _decide(pid: int, approve: bool, by: str) -> str:
    p = v.sql("SELECT * FROM proposals WHERE id=%s AND status='OPEN' FOR UPDATE", (pid,)).fetchone()
    if not p:
        raise Bad("usulan tidak ditemukan atau sudah diputuskan")
    d = json.loads(p["payload"])
    msg = "Ditolak"
    if approve:
        msg = "Dicatat"
        if p["kind"] == "po":
            msg = f"PO#{po_create(d['grade'], d['qty'], d['unit_cost'], d['supplier'])} dibuat (belum dikirim ke pembekal)"
        elif p["kind"] == "winback":
            for ph in d["phones"]:
                if (
                    not v.sql("SELECT 1 FROM contacts WHERE phone=%s", (ph,)).fetchone()
                    and (v.TG.untuk_tg(ph) or 8 <= len(ph) <= 15)
                ):
                    contact_add(
                        dict(
                            phone=ph,
                            country="MY",
                            lang="ms",
                            consent=1,
                            consent_note="optin Telegram" if v.TG.untuk_tg(ph) else "optin WhatsApp",
                        )
                    )
            cid = camp_create(
                p["title"],
                {
                    "en": "Hi {name}, new stock is in. Want a quote?",
                    "ms": "Hai {name}, stok baharu sudah ada. Mahu sebut harga?",
                },
                "",
                "whatsapp",
            )
            for ph in d["phones"]:
                #  hanya pelanggan senyap itu, bukan semua kenalan
                v.sql("INSERT INTO gcamp_targets VALUES(%s,%s) ON CONFLICT DO NOTHING", (cid, ph))
            msg = f"Kempen #{cid} dibuat sebagai DRAF; semak dan luluskan di tab Marketing"
    v.sql(
        "UPDATE proposals SET status=%s WHERE id=%s", ("APPROVED" if approve else "REJECTED", pid)
    )
    return msg


def simulate(price_pct: float, demand_pct: float, extra_salary: float) -> dict:
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    r = v.sql(
        "SELECT COALESCE(SUM(revenue),0) rev, COALESCE(SUM(cogs),0) cg, COALESCE(SUM(ship_income-ship_cost-expense),0) o FROM ledger WHERE tenant_id=%s AND created_at>=%s",
        (TENANT, since),
    ).fetchone()
    pay = (
        sum(e["salary"] + e["cost_employer"] for e in gaji.baca("employees", "WHERE active=1"))
        / 100
    )
    p, q = 1 + price_pct / 100, 1 + demand_pct / 100
    if not (0 < p <= 3 and 0 <= q <= 5 and 0 <= extra_salary <= 1_000_000):
        raise Bad("angka simulasi di luar batas")
    base = r["rev"] - r["cg"] + r["o"] - pay
    new = r["rev"] * p * q - r["cg"] * q + r["o"] * q - pay - extra_salary
    return dict(
        untung_30h_sekarang=round(base, 2),
        untung_30h_simulasi=round(new, 2),
        beda=round(new - base, 2),
        nota="Perubahan permintaan adalah ANDAIAN anda, bukan ramalan.",
    )


#  API: satu pintu, izin per peran
def a_dash(d, u):
    r = v.sql(
        "SELECT COUNT(*) n, COALESCE(SUM(revenue),0) r FROM ledger WHERE tenant_id=%s AND period=%s",
        (TENANT, v.period()),
    ).fetchone()
    return dict(
        pesanan_bulan=r["n"],
        jualan_bulan=round(r["r"], 2),
        **runway(),
        tindakan=plus.command_center(TENANT).split("\n"),
        invarian=plus.invariants(TENANT),
        usulan=all_(
            "SELECT id,title,why FROM proposals WHERE status='OPEN' ORDER BY id DESC LIMIT 20"
        ),
    )


def a_stock(d, u):
    return dict(
        stok=v.stock_rows(TENANT),
        po=[
            dict(p, unit_cost=rm(p["unit_cost"]))
            for p in all_("SELECT * FROM pos ORDER BY id DESC LIMIT 30")
        ],
        pergerakan=all_(
            "SELECT grade,qty,reason,by_user,created_at FROM stock_moves ORDER BY id DESC LIMIT 20"
        ),
    )


def a_po_new(d, u):
    #  cabang sudah diperiksa dan diisi oleh kait "lengkapi" fondasi (aplikasi penuh)
    return {"id": po_create(d.get("grade"), d.get("qty"), d.get("unit_cost"), d.get("supplier"), str(d.get("cabang") or ""))}


def a_po_receive(d, u):
    pay = str(d.get("pay_now", "")).lower() in ("1", "ya", "true")
    if pay and u["role"] not in ("owner", "admin_pusat", "finance"):
        raise Bad("peran Anda dapat menerima barang, tetapi tidak dapat melakukan pembayaran")
    po_receive(whole(d.get("id")), pay, u["name"], str(d.get("lokasi") or "").strip().upper()[:30])
    return "diterima"


def a_po_pay(d, u):
    po_pay(whole(d.get("id")), u["name"], d.get("wht"))
    return "dibayar"


def a_adjust(d, u):
    g, q, why = (
        grade_of(d.get("grade")),
        whole(d.get("qty"), -100000, 100000),
        text(d.get("reason")),
    )
    if not q:
        raise Bad("qty tidak boleh 0")
    cabang = u.get("cabang") or str(d.get("cabang") or "").strip().upper()
    lokasi = str(d.get("lokasi") or "").strip()
    with v.tx():
        move(g, q, why, u["name"], cabang, lokasi)
        val = round(abs(q) * hpp(g, cabang, lokasi))
        post(
            today(),
            f"Pelarasan Gred {g}: {why}",
            [("5900", val, 0), ("1200", 0, val)] if q < 0 else [("1200", val, 0), ("5900", 0, val)],
            f"adj:{secrets.token_hex(8)}",
            u["name"],
        )
    return "disesuaikan"


def pusat_sah(cc, pc) -> tuple:
    """Kode pusat biaya/laba dari isian pengguna: kosong, atau terdaftar, aktif, dan jenisnya cocok."""
    hasil = []
    for kode, jenis in ((cc, "CC"), (pc, "PC")):
        kode = str(kode or "").strip().upper()
        if kode and not v.sql("SELECT 1 FROM co_pusat WHERE kode=%s AND jenis=%s AND aktif=1", (kode, jenis)).fetchone():
            raise Bad(f"{jenis} tidak terdaftar atau nonaktif: {kode}")
        hasil.append(kode)
    return tuple(hasil)


def a_journal(d, u):
    amt = sen(d.get("amount"))
    if not amt or d.get("debit") == d.get("credit"):
        raise Bad("jumlah > 0 dan dua akun berbeda")
    bulan = day_of(d.get("day") or today())[:7]
    if u["role"] != "owner" and v.sql("SELECT 1 FROM ent_soft WHERE period=%s", (bulan,)).fetchone():
        raise Bad(f"periode {bulan} soft close: jurnal manual hanya oleh owner")
    new = (
        post(
            day_of(d.get("day") or today()),
            text(d.get("memo")),
            [(str(d.get("debit")), amt, 0), (str(d.get("credit")), 0, amt)],
            f"manual:{str(d.get('key') or secrets.token_hex(8))[:64]}",
            u["name"],
            pusat=pusat_sah(d.get("cost_center"), d.get("profit_center")),
        )
        if {str(d.get("debit")), str(d.get("credit"))}.isdisjoint({"1300", "2300"})
        else None
    )
    if new is None:
        raise Bad("akun antar-entitas hanya lewat aksi intercompany")
    return "dicatat" if new else "sudah dicatat sebelumnya"


def a_report(d, u):
    opening_stock()
    sync_sales()
    return report(d.get("month") or v.period())


def a_accounts(d, u):
    return [[k, n] for k, (n, _) in ACCOUNTS.items()]


def a_emps(d, u):
    return [
        dict(
            e,
            salary=rm(e["salary"]),
            ded_employee=rm(e["ded_employee"]),
            cost_employer=rm(e["cost_employer"]),
        )
        for e in gaji.baca("employees", "ORDER BY id")
    ]


def a_emp_add(d, u):
    baris = {"name": text(d.get("name")), "role": text(d.get("role")), "country": text(d.get("country"), 2).upper(),
             "salary": sen(d.get("salary")), "ded_employee": sen(d.get("ded_employee") or 0),
             "cost_employer": sen(d.get("cost_employer") or 0)}
    import vexra_v31_fondasi as fondasi

    baris["cabang"] = fondasi.cabang_dokumen(d.get("cabang"), u["name"])
    return {"id": gaji.tulis("employees", baris)}


def a_emp_off(d, u):
    v.sql("UPDATE employees SET active=0 WHERE id=%s", (whole(d.get("id")),))
    return "dinonaktifkan"


def a_attend(d, u):
    st = str(d.get("status", "")).upper()
    if st not in ("HADIR", "CUTI", "SAKIT", "UNPAID"):
        raise Bad("status: HADIR, CUTI, SAKIT, UNPAID")
    e = whole(d.get("emp"))
    if not v.sql("SELECT 1 FROM employees WHERE id=%s", (e,)).fetchone():
        raise Bad("pekerja tidak ditemukan")
    v.sql(
        "INSERT INTO attendance VALUES(%s,%s,%s) ON CONFLICT (emp,day) DO UPDATE SET status=excluded.status",
        (e, day_of(d.get("day") or today()), st),
    )
    return "dicatat"


def a_payroll(d, u):
    return payroll(str(d.get("period") or v.period()), u["name"])


def a_contacts(d, u):
    return all_("SELECT * FROM contacts ORDER BY country,phone LIMIT 200")


def a_contact_add(d, u):
    contact_add(d)
    return "disimpan"


def a_camps(d, u):
    return all_(
        "SELECT g.id,g.name,g.countries,g.channel,g.status,(SELECT COUNT(*) FROM gsends s WHERE s.camp=g.id AND s.status='SENT') terkirim FROM gcamps g ORDER BY g.id DESC LIMIT 30"
    )


def a_camp_new(d, u):
    texts = {k[5:]: val for k, val in d.items() if k.startswith("text_")}
    cid = camp_create(d.get("name"), texts, d.get("countries"), d.get("channel") or "whatsapp")
    return {"id": cid, "sasaran": len(audience(d.get("countries") or "")), "status": "DRAF"}


def a_camp_approve(d, u):
    if (
        v.sql(
            "UPDATE gcamps SET status='APPROVED' WHERE id=%s AND status='DRAFT'",
            (whole(d.get("id")),),
        ).rowcount
        == 0
    ):
        raise Bad("hanya dokumen berstatus DRAF yang dapat disetujui")
    return "diluluskan, dikirim bertahap pada jam siang penerima"


def a_think(d, u):
    sync_sales()
    return {"usulan_baharu": think()}


def a_decide(d, u):
    return decide(
        whole(d.get("id")), str(d.get("approve")).lower() in ("1", "true", "ya"), u["name"]
    )


def a_sim(d, u):
    try:
        return simulate(
            float(d.get("price_pct") or 0),
            float(d.get("demand_pct") or 0),
            float(d.get("extra_salary") or 0),
        )
    except ValueError as err:
        raise Bad("angka tidak sah") from err


def a_user(d, u):
    #  admin pusat tidak boleh membuat/mengubah akun bos
    if u["role"] != "owner":
        nama = text(d.get("name"), 40).lower()
        if (
            d.get("role") == "owner"
            or v.sql("SELECT 1 FROM erp_users WHERE name=%s AND role='owner'", (nama,)).fetchone()
        ):
            raise Bad("hanya owner yang dapat mengelola akun owner")
    user_set(d.get("name"), d.get("password"), d.get("role"), d.get("cabang"))
    return "pengguna disimpan"


def a_saya(d, u):
    boleh = sorted(
        a for a, (area, _) in {**API, **importlib.import_module("vexra_v31_growth").ASYNC_API}.items() if diizinkan(u["role"], a, area, u.get("cabang", ""))
    )
    return {"name": u["name"], "role": u["role"], "cabang": u["cabang"], "boleh": boleh}


def a_user_daftar(d, u):
    return [dict(r) for r in v.sql("SELECT name,role,cabang FROM erp_users ORDER BY name").fetchall()]


def a_inbox(d, u):
    return v.crm_daftar(TENANT)


def _pembeli(d) -> str:
    b = text(d.get("buyer"), 40)
    if not v.sql(
        "SELECT 1 FROM crm_msgs WHERE tenant_id=%s AND buyer_id=%s UNION ALL SELECT 1 FROM sessions WHERE k=%s LIMIT 1",
        (TENANT, b, f"{TENANT}:{b}"),
    ).fetchone():
        raise Bad("pembeli tidak ditemukan di riwayat")
    return b


def a_percakapan(d, u):
    b = _pembeli(d)
    c = v.sql("SELECT name FROM customers WHERE tenant_id=%s AND buyer_id=%s", (TENANT, b)).fetchone()
    return dict(
        buyer=b,
        nama=(c["name"] if c else "") or "",
        kanal="telegram" if v.TG.untuk_tg(b) else "whatsapp",
        takeover=bool(v.load(TENANT, b).human_takeover),
        pesan=v.crm_utas(TENANT, b),
    )


def a_tugas(d, u):
    return v.crm_tugas(TENANT)


def a_tugas_selesai(d, u):
    if not v.tugas_selesai(TENANT, whole(d.get("id")), u["name"]):
        raise Bad("tugas tidak ada atau sudah selesai")
    return "tugas selesai"


API = {
    "dash": ("owner", a_dash),
    "think": ("owner", a_think),
    "decide": ("owner", a_decide),
    "sim": ("owner", a_sim),
    "user": ("owner", a_user),
    "user_daftar": ("owner", a_user_daftar),
    "saya": ("self", a_saya),
    "stock": ("inv", a_stock),
    "po_new": ("inv", a_po_new),
    "po_receive": ("inv", a_po_receive),
    "adjust": ("inv", a_adjust),
    "po_pay": ("gl", a_po_pay),
    "report": ("report", a_report),
    "journal": ("gl", a_journal),
    "accounts": ("gl", a_accounts),
    "emps": ("hr", a_emps),
    "emp_add": ("hr", a_emp_add),
    "emp_off": ("hr", a_emp_off),
    "attend": ("hr", a_attend),
    "payroll": ("owner", a_payroll),
    "contacts": ("mkt", a_contacts),
    "contact_add": ("mkt", a_contact_add),
    "camps": ("mkt", a_camps),
    "camp_new": ("mkt", a_camp_new),
    "camp_approve": ("owner", a_camp_approve),
    "inbox": ("mkt", a_inbox),
    "percakapan": ("mkt", a_percakapan),
    "tugas": ("mkt", a_tugas),
    "tugas_selesai": ("mkt", a_tugas_selesai),
}
READS = {"dash", "stock", "report", "accounts", "emps", "contacts", "camps", "sim", "inbox", "percakapan", "tugas", "saya", "user_daftar"}


def diizinkan(peran: str, action: str, area: str, cabang: str = "") -> bool:
    """Satu-satunya aturan peran (gerbang, katalog, dan layar memakai ini). Tolak secara bawaan."""
    if peran == "owner":
        return True
    if peran == "agen":  # tanpa aksi "self": agen tidak boleh memutuskan pengajuan
        return action in ("agen_ajukan", "saya")
    if peran == "cabang":
        return area == "cabang" or action in SELF_CABANG
    boleh = area == "self" or area in (ROLES.get(peran) or set())
    if cabang and peran != "admin_pusat":
        return action in SELF_CABANG or (boleh and action in SARING_CABANG)
    return boleh


def saringan_berlaku() -> bool:
    """False bila koneksi melewati RLS (superuser atau BYPASSRLS) atau kebijakan belum terpasang."""
    return all(v.sql("SELECT row_security_active(%s::regclass)", (t,)).fetchone()[0] for t in TABEL_CABANG)


def gerbang(action: str, entri: tuple | None, token: str) -> tuple:
    """Satu-satunya pemeriksaan sesi, MFA, dan peran (tolak secara bawaan). Mengembalikan (pengguna, None) atau (None, penolakan)."""
    u = who(token)
    if not u:
        return None, (401, {"error": "sila log masuk semula"})
    if (
        mfa_wajib
        and action not in ("mfa_enroll", "mfa_confirm")
        and mfa_wajib(u["name"], u["role"])
    ):
        return None, (403, {"error": "MFA wajib diaktifkan untuk peran ini sebelum melanjutkan"})
    if entri is None:
        return None, (404, {"error": "tindakan tidak dikenal"})
    area = entri[0]
    if not diizinkan(u["role"], action, area, u.get("cabang", "")):
        return None, (403, {"error": "peran anda tidak dibenarkan"})
    k = u.get("kunci")
    if not kunci_boleh(k, action):
        return None, (403, {"error": "di luar cakupan API key"})
    if k and v.limited("apikey:" + k["h"], 120, 60):
        return None, (429, {"error": "terlalu banyak permintaan"})
    return u, None


AUDIT_TANPA = {
    "emp_add": ("salary", "ded_employee", "cost_employer"),
    "gaji_tambah": ("jumlah", "ket", "jam", "pengali", "jam_per_hari"),
    "gaji_profil": ("lahir", "warga", "residen", "kategori", "anak", "difabel", "pasangan_difabel", "skbbk", "zakat"),
}


def catat_aksi(action: str, data: dict, u) -> None:
    safe = {k: x for k, x in data.items() if k not in ("password", "otp", "data", "csv", "xlsx", "gambar", "wa_token", "tg_token", "tg_secret")}
    #  angka gaji dan profil pajak tidak boleh bocor lewat jejak audit
    safe = {k: x for k, x in safe.items() if k not in AUDIT_TANPA.get(action, ())}
    v.audit(v.Sess(buyer_id=u["name"], tenant_id=TENANT), "ERP_" + action.upper(), {"data": safe})


def dispatch(action: str, data: dict, token: str) -> tuple:
    if action == "login" and data.get("ticket"):
        import vexra_v31_passkey as pk

        try:
            return 200, {"token": pk.finish(data)}
        except Bad as err:
            return 401, {"error": str(err)}
    if action == "login":
        try:
            tok = login(data.get("name", ""), data.get("password", ""), data.get("otp", ""))
            u = who(tok)
            import vexra_v31_passkey as pk

            minta = pk.challenge(tok, u["name"])
            if minta:
                return 200, minta
            return 200, {"token": tok, "mfa_wajib": bool(mfa_wajib and mfa_wajib(u["name"], u["role"]))}
        except Bad as e:
            return 401, {"error": str(e)}
    if action == "logout":
        if not who(token):
            return 401, {"error": "sila log masuk semula"}
        v.sql("DELETE FROM erp_tokens WHERE h=%s", (hashlib.sha256(token.encode()).hexdigest(),))
        return 200, {"result": "keluar"}
    u, tolak = gerbang(action, API.get(action), token)
    if tolak:
        return tolak
    lingkup = pg.CABANG.set(u.get("cabang", ""))  # "" untuk akun pusat
    try:
        if u.get("cabang") and action in SARING_CABANG and not saringan_berlaku():
            return 403, {"error": "isolasi cabang tidak aktif: jalankan aplikasi dengan peran basis data tanpa SUPERUSER/BYPASSRLS"}
        try:
            out = jalankan(action, data, u)
        except Bad as e:
            return 400, {"error": str(e)}
        except (ValueError, TypeError, KeyError, OverflowError):
            return 400, {"error": "input tidak sah"}
        if action not in READS:
            catat_aksi(action, data, u)
        return 200, {"result": out}
    finally:
        pg.CABANG.reset(lingkup)


PAGE = Path(__file__).with_name("vexra_v31_baru.html")
def _csp(page: Path = PAGE) -> str:
    """Hanya skrip milik halaman ini (dikenali lewat hash) yang boleh jalan; skrip sisipan ditolak peramban."""
    skrip = re.findall(r"<script>(.*?)</script>", page.read_text(encoding="utf-8"), re.S)
    izin = " ".join(
        "'sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() + "'"
        for s in skrip
    )
    if page.name == "vexra_v31_baru.html":
        izin += " https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"
    gaya = huruf = ""
    if page.name == "vexra_v31_pos.html":
        izin += (
            " https://cdn.tailwindcss.com/3.4.17 https://cdn.jsdelivr.net/npm/lucide@0.460.0/dist/umd/lucide.min.js"
            " https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"
        )
        gaya, huruf = " https://fonts.googleapis.com", "font-src https://fonts.gstatic.com; "
    return (
        f"default-src 'self'; script-src {izin}; style-src 'unsafe-inline'{gaya}; img-src data:; {huruf}"
        "media-src data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )


HEAD = {
    "X-Frame-Options": "DENY",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": _csp(),
}


#  Halaman utama (peluang penjualan); aksinya didaftarkan vexra_v31_peluang
HALAMAN = Path(__file__).with_name("vexra_v31_baru.html")
HEAD_HALAMAN = {**HEAD, "Content-Security-Policy": _csp(HALAMAN)}


def reklas(lama: str, baru: str, awalan: tuple) -> None:
    """Pindahkan saldo jurnal lama yang salah akun dengan jurnal reklas (jurnal asli tidak diubah). Sekali saja."""
    with v.tx():
        syarat = " OR ".join(["e.src LIKE %s"] * len(awalan))
        n = int(
            v.sql(
                f"SELECT COALESCE(SUM(l.debit-l.credit),0) FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id WHERE l.account=%s AND ({syarat})",
                (lama, *[a + "%" for a in awalan]),
            ).fetchone()[0]
        )
        if n:
            naik, turun = max(n, 0), max(-n, 0)
            post(today(), f"Reklas akun {lama} ke {baru}", [(baru, naik, turun), (lama, turun, naik)], f"reklas:{lama}:{baru}", "sistem")


def daftarkan_aksi(aksi: dict, baca: set | frozenset = frozenset()) -> None:
    """Daftarkan aksi API milik modul lain. ``baca`` menandai aksi tanpa perubahan data."""
    for nama, (_, penangan) in aksi.items():
        lama = API.get(nama)
        if lama and (lama[1].__module__, lama[1].__qualname__) != (penangan.__module__, penangan.__qualname__):
            raise RuntimeError(f"aksi ganda: {nama} ({lama[1].__module__} dan {penangan.__module__})")
    API.update(aksi)
    READS.update(baca)


#  Satu pintu eksekusi aksi. Modul TIDAK mengganti penangan; ia mendaftarkan kait bernama pada tahap tetap
#  (padanan "explicit enhancement spot / BAdI" SAP). Urutan ditentukan di sini, bukan oleh urutan pemasangan.
#    tahan    : boleh menahan aksi sebelum apa pun dijalankan (persetujuan bertingkat)
#    lengkapi : mengembalikan data yang dilengkapi/dinormalkan
#    periksa  : menolak (Bad), menahan, atau meminta pencatatan setelah aksi berhasil
#    sesudah  : pemberitahuan setelah transaksi selesai
TAHAP = {
    "tahan": ("alur",),
    "lengkapi": ("satuan", "cabang"),
    "periksa": ("mandat", "sod", "fraud_fisika", "sanksi", "batas_nilai"),
    "sesudah": ("webhook",),
}
_KAIT: dict = {}  # (tahap, kunci) -> (aksi, fungsi)
TANPA_TAHAN = object()


class Periksa(NamedTuple):
    """Hasil kait ``periksa``: ``tahan`` menghentikan aksi, ``catatan`` digabung ke hasil,
    ``setelah(hasil)`` dijalankan dalam transaksi yang sama bila aksi benar-benar berjalan."""

    tahan: object = TANPA_TAHAN
    catatan: dict | None = None
    setelah: Callable | None = None


def kait_aksi(tahap: str, kunci: str, aksi, fn) -> None:
    """Daftarkan kait; pendaftaran ulang dengan kunci sama mengganti di tempat (pemasangan idempoten)."""
    if kunci not in TAHAP.get(tahap, ()):
        raise RuntimeError(f"kait tidak dideklarasikan: {tahap}/{kunci}")
    _KAIT[tahap, kunci] = (frozenset(aksi), fn)


def _kait(tahap: str, nama: str, sudah=()) -> list:
    pasangan = ((k, _KAIT.get((tahap, k))) for k in TAHAP[tahap] if k not in sudah)
    return [x[1] for _, x in pasangan if x and nama in x[0]]


def jalankan(nama: str, d: dict, u, sudah: frozenset = frozenset()):
    """Satu-satunya cara menjalankan aksi: dari web, modul lain, maupun persetujuan yang tertunda.

    ``sudah`` hanya berisi gerbang persetujuan yang SUDAH dipenuhi ("alur", "batas_nilai").
    Semua pemeriksaan lain selalu diulang saat aksi benar-benar dijalankan.
    """
    penangan = API[nama][1]
    hasil, tertahan = TANPA_TAHAN, False
    for fn in _kait("tahan", nama, sudah):
        hasil = fn(nama, d, u)
        if hasil is not TANPA_TAHAN:
            tertahan = True
            break
    if not tertahan:
        periksa = _kait("periksa", nama, sudah)
        with v.tx() if periksa else contextlib.nullcontext():
            for fn in _kait("lengkapi", nama):
                d = fn(nama, d, u)
            setelah, catatan = [], {}
            for fn in periksa:
                p = fn(nama, d, u) or Periksa()
                if p.tahan is not TANPA_TAHAN:
                    hasil = p.tahan
                    break
                catatan.update(p.catatan or {})
                if p.setelah:
                    setelah.append(p.setelah)
            else:
                hasil = penangan(d, u)
                for fn in setelah:
                    fn(hasil)
                if catatan:
                    hasil = dict(hasil, **catatan)
    if not _SIMULASI.get():  # simulasi tidak boleh memberi tahu pihak luar
        for fn in _kait("sesudah", nama):
            fn(nama)
    return hasil


_SIMULASI = contextvars.ContextVar("simulasi", default=False)


class _Batalkan(Exception):
    """Pemicu ROLLBACK di akhir simulasi."""


def _potret() -> tuple:
    stok = {g: v.stock_of(TENANT, g) for g in v.GRADES}
    nilai = {(r["grade"], r["cabang"]): float(r["rata"]) for r in all_("SELECT grade,cabang,rata FROM erp_hpp")}
    return stok, nilai


def simulasikan(eksekusi: Callable) -> dict:
    """Jalankan ``eksekusi`` sungguhan, catat dampaknya, lalu batalkan seluruhnya (padanan Document > Simulate SAP).

    Hanya untuk aksi yang efeknya seluruhnya di database. Nomor urut (sequence) PostgreSQL tetap maju.
    """
    if v._db.in_transaction:
        raise RuntimeError("simulasi tidak boleh di dalam transaksi lain")
    dampak = {}
    tanda = _SIMULASI.set(True)
    try:
        with v.tx():
            akhir = v.sql("SELECT COALESCE(MAX(id),0) FROM gl_entries").fetchone()[0]
            stok0, hpp0 = _potret()
            try:
                eksekusi()
            except Bad as e:
                dampak = {"bisa_dijalankan": False, "alasan": str(e)}
            else:
                stok1, hpp1 = _potret()
                dampak = {
                    "bisa_dijalankan": True,
                    "jurnal": [
                        {"akun": r["account"], "debit": rm(r["debit"]), "kredit": rm(r["credit"])}
                        for r in all_("SELECT account,debit,credit FROM gl_lines WHERE entry_id>%s ORDER BY entry_id,account", (akhir,))
                    ],
                    "stok": [{"kode": g, "sebelum": stok0[g], "sesudah": n} for g, n in stok1.items() if n != stok0[g]],
                    "hpp": [
                        {"kode": k[0], "cabang": k[1], "sebelum": rm(hpp0[k]) if k in hpp0 else None, "sesudah": rm(n)}
                        for k, n in hpp1.items() if hpp0.get(k) != n
                    ],
                }
            raise _Batalkan
    except _Batalkan:
        return dampak
    finally:
        _SIMULASI.reset(tanda)


async def web_dispatch(action: str, data: dict, token: str) -> tuple:
    """Satu pintu web: aksi async dan sinkron."""
    import vexra_v31_growth as growth

    return await growth.dispatch_async(action, data, token)


@app.get("/app")
@app.get("/app/peluang")
async def web_utama():
    return HTMLResponse(PAGE.read_text(encoding="utf-8"), headers=HEAD)


@app.get("/app/komando")
async def web_app():
    return HTMLResponse(PAGE.read_text(encoding="utf-8"), headers=HEAD)


@app.get("/world-110m.json")
async def web_peta():
    p = Path(__file__).with_name("world-110m.json")
    if not p.exists():
        raise HTTPException(404, "world-110m.json belum dipasang")
    return Response(
        p.read_bytes(),
        media_type="application/json",
        headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )


def token_bearer(request: Request) -> str:
    return re.sub(r"^\s*bearer\s+", "", request.headers.get("authorization", ""), count=1, flags=re.I)


@app.post("/api/{action}")
async def web_api(action: str, request: Request):
    raw = await request.body()
    if len(raw) > (1_400_000 if action in ("berkas_unggah", "media_unggah", "impor_csv", "pindai_grup") else 200_000 if action in ("produk_gambar", "produk_simpan") else 65536):
        raise HTTPException(status_code=413, detail="Ukuran permintaan terlalu besar")
    try:
        data = json.loads(raw or b"{}")
        if not isinstance(data, dict):
            raise ValueError
    except ValueError as err:
        raise HTTPException(status_code=400, detail="JSON tidak valid") from err
    if action == "login":
        ip = request.client.host if request.client else "?"
        nama = str(data.get("name", "")).strip().lower()[:40]
        if v.limited("loginip:" + ip, 20, 300) or v.limited(f"loginpasangan:{ip}:{nama}", 5, 300):
            raise HTTPException(status_code=429, detail="terlalu banyak percobaan")
    #  skema auth tidak peka huruf besar/kecil (RFC 7235)
    tok = token_bearer(request)
    kunci = request.headers.get("idempotency-key", "")
    #  putar ulang hanya untuk pemakai yang SAAT INI masih berhak atas aksinya
    import vexra_v31_growth as growth

    entri = API.get(action) or growth.ASYNC_API.get(action)
    u = gerbang(action, entri, tok)[0] if kunci and action not in ("login", "logout") and action not in READS else None
    if u:
        import vexra_v31_sekali as sekali

        code, body = await sekali.jalankan(kunci, u["name"], u["role"], action, data, lambda: web_dispatch(action, data, tok))
    else:
        code, body = await web_dispatch(action, data, tok)
    if code != 200:
        raise HTTPException(status_code=code, detail=body["error"])
    return body


@v.daftar("erp")
async def t_erp() -> None:
    opening_stock()
    sync_sales()
    think()
    tok = v.NO_OUTBOX.set(True)
    try:
        await camp_dispatch()
    finally:
        v.NO_OUTBOX.reset(tok)


def _selftest_erp() -> None:
    def ok(c, name) -> None:
        assert c, name
        print("PASS", name)

    import vexra_v31_cabang
    import vexra_v31_fondasi
    import vexra_v31_statutori

    vexra_v31_statutori.pasang()  # payroll membaca tabel profil pajak
    vexra_v31_cabang.pasang()  # profil cabang
    vexra_v31_fondasi.pasang()  # emp_add membaca cabang aktif
    opening_stock()
    user_set("owner", "rahsia-sangat-panjang", "owner")
    user_set("siti", "kata-laluan-hr-1", "hr")
    T = dispatch("login", {"name": "owner", "password": "rahsia-sangat-panjang"}, "")[1]["token"]
    H = dispatch("login", {"name": "siti", "password": "kata-laluan-hr-1"}, "")[1]["token"]

    def call(a, d=None, t=T):
        c, b = dispatch(a, d or {}, t)
        return c, b.get("result", b.get("error"))

    ok(
        dispatch("login", {"name": "owner", "password": "salah"}, "")[0] == 401
        and call("dash", t="palsu")[0] == 401,
        "login salah dan token palsu ditolak",
    )
    ok(
        call("report", t=H)[0] == 403
        and call("payroll", t=H)[0] == 403
        and call("emps", t=H)[0] == 200,
        "izin per peran",
    )
    ok(
        call("journal", {"amount": "10000", "debit": "1000", "credit": "3000", "memo": "modal"})[0]
        == 200,
        "jurnal modal",
    )
    before = v.stock_of(TENANT, "A")
    pid = call("po_new", {"grade": "A", "qty": 10, "unit_cost": 90, "supplier": "Ali"})[1]["id"]
    ok(
        call("po_receive", {"id": pid})[0] == 200
        and v.stock_of(TENANT, "A") == before + 10
        and call("po_receive", {"id": pid})[0] == 400,
        "PO diterima sekali saja",
    )
    ok(call("po_pay", {"id": pid})[0] == 200, "bayar hutang pembekal")
    ok(
        call("adjust", {"grade": "A", "qty": -999999, "reason": "x"})[0] == 400
        and call("adjust", {"grade": "A", "qty": -1, "reason": "rosak"})[0] == 200,
        "stok tak boleh negatif",
    )
    s = v.Sess(buyer_id="60123456789", tenant_id=TENANT)
    v.cust(TENANT, s.buyer_id)
    s.is_new_buyer = False
    s.grade, s.qty = "C", 2
    v.brain(s, "nak bayar", None, None)
    v.save(s)
    inv = v.get_invoice(s)
    R, D = [], []
    v.settle(s, "x", dict(risk=0.0, claimed=inv["total"], ref="R1", tpl=""), R, D)
    ok(
        v.sql("SELECT COUNT(*) FROM gl_entries WHERE src LIKE 'sale:%%'").fetchone()[0] == 1
        and sync_sales() == 0,
        "jualan WhatsApp masuk jurnal sekali saja",
    )
    rep = call("report")[1]
    ok(rep["seimbang"], "neraca seimbang setelah PO, susut, jualan")
    e = call(
        "emp_add",
        {
            "name": "Siti",
            "role": "admin",
            "country": "MY",
            "salary": "2600",
            "ded_employee": "286",
            "cost_employer": "338",
        },
    )[1]["id"]
    call("attend", {"emp": e, "day": v.period() + "-02", "status": "UNPAID"})
    pr = call("payroll")[1]
    ok(
        pr == {"kasar": 2500.0, "bersih": 2214.0, "potongan_dan_majikan": 624.0}
        and call("payroll")[0] == 400,
        "gaji benar dan tidak dobel",
    )
    ok(call("report")[1]["seimbang"], "neraca seimbang setelah gaji")
    ok(
        call(
            "contact_add",
            {
                "phone": "+62 812-3456-7890",
                "country": "id",
                "lang": "id",
                "utc_offset": 7,
                "consent": 1,
            },
        )[0]
        == 400,
        "persetujuan tanpa bukti ditolak",
    )
    #  pastikan penerima uji sedang siang
    off = (13 - datetime.now(timezone.utc).hour + 12) % 24 - 12
    call(
        "contact_add",
        {
            "phone": "6281234567890",
            "country": "ID",
            "lang": "id",
            "utc_offset": off,
            "consent": 1,
            "consent_note": "borang web",
        },
    )
    call(
        "contact_add",
        {"phone": "6591234567", "country": "SG", "lang": "en", "utc_offset": off, "consent": 0},
    )
    cid = call("camp_new", {"name": "Raya", "text_en": "Hi {name}", "text_id": "Halo {name}"})[1][
        "id"
    ]
    sent = []

    async def st(to, body):
        sent.append((to, body))
        return True

    async def tp(to, name, lang="ms", params=()):
        sent.append((to, "tpl"))
        return True

    pulihkan = (v.send_text.alihkan(st), v.send_template.alihkan(tp))
    os.environ["WA_TEMPLATE_PROMO"] = "promo"
    try:
        asyncio.run(camp_dispatch())
        ok(not sent, "kempen draf tidak terkirim")
        call("camp_approve", {"id": cid})
        asyncio.run(camp_dispatch())
        asyncio.run(camp_dispatch())
        ok([x[0] for x in sent] == ["6281234567890"], "hanya yang setuju, sekali saja")
    finally:
        for pulih in pulihkan:
            pulih()
    ok(
        call("think")[0] == 200 and call("dash")[0] == 200 and call("stock")[0] == 200,
        "dashboard, stok, otak usulan",
    )
    v.sql(
        "INSERT INTO proposals(key,kind,title,why,payload,status,created_at) VALUES('t','po','PO uji','x',%s,'OPEN','')",
        (json.dumps(dict(grade="B", qty=3, unit_cost=65, supplier="Z")),),
    )
    i = v.sql("SELECT id FROM proposals WHERE key='t'").fetchone()[0]
    ok(
        call("decide", {"id": i, "approve": 1})[0] == 200
        and call("decide", {"id": i, "approve": 1})[0] == 400,
        "usulan hanya bisa diputuskan sekali",
    )
    q0, h0 = v.stock_of(TENANT, "A"), balances()["2000"]
    v.restock_apply(TENANT, "A", 2)
    ok(
        v.stock_of(TENANT, "A") == q0 + 2
        and balances()["2000"] == h0 - 2 * sen(v.GRADES["A"]["cogs"])
        and report(v.period())["seimbang"],
        "restock WhatsApp ikut dibukukan",
    )
    ok(
        call("sim", {"price_pct": 10})[0] == 200 and call("sim", {"price_pct": "abc"})[0] == 400,
        "simulator",
    )
    ok(
        call("user", {"name": "ali", "password": "pendek", "role": "hr"})[0] == 400
        and v.audit_verify(),
        "kata laluan lemah ditolak, rantai audit utuh",
    )
    print("\nVEXRA ERP LULUS")


if __name__ == "__main__" and "--selftest" in sys.argv:
    _selftest_erp()

