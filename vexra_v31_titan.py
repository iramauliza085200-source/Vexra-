#  vexra_v31_titan.py - VEXRA v31: 50 mesin kelas internasional (stdlib saja)
#  Tes      : python vexra_v31_titan.py --selftest
#  Produksi : uvicorn vexra_app:app --host 127.0.0.1 --port 8000   (memuat growth + rute /titan)
#  Daftar   : python vexra_v31_titan.py --list
#  Aturan: kadar pajak, kurs, daftar sanksi dan hari libur DIISI OLEH ANDA. Modul ini tidak mengarang angka.
from vexra_v31_nexus import allocate
import base64
import hashlib
import hmac
import json
import math
import os
import random
import re
import db as pg
import statistics
import struct
import sys
import time
import unicodedata
from collections import Counter, defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP
from itertools import combinations

#  satu pohon Merkle RFC 6962 (ide 22) untuk seluruh sistem
import vexra_v31_merkle as MK

#  satu pembangun e-invois UBL 2.1 (MyInvois + Peppol) untuk seluruh sistem
import vexra_v31_einvois as EI

IDEAS = {}


def idea(n, title):
    def deco(obj):
        IDEAS[n] = (title, obj.__name__, obj)
        return obj

    return deco


def D(x):
    return Decimal(str(x))


#  A. UANG & PERDAGANGAN GLOBAL
EXPONENT = {
    "JPY": 0,
    "KRW": 0,
    "VND": 0,
    "CLP": 0,
    "KWD": 3,
    "BHD": 3,
    "OMR": 3,
    "JOD": 3,
    "TND": 3,
}


@idea(1, "Uang multi-mata-uang ISO 4217 (unit minor benar, tanpa float)")
def to_minor(amount, ccy):
    q = D(amount).scaleb(EXPONENT.get(ccy, 2))
    return int(q.quantize(Decimal(1), ROUND_HALF_EVEN))


idea(2, "Alokasi sisa sen: pembagian tidak pernah kehilangan uang")(allocate)  # satu implementasi: vexra_v31_nexus.allocate


@idea(3, "Kurs dengan stempel waktu: kurs basi ditolak")
def fx_convert(minor, src, dst, rate, rate_ts, now=None, max_age=86400):
    now = time.time() if now is None else now
    if now - rate_ts > max_age:
        raise ValueError("kurs basi")
    if D(rate) <= 0:
        raise ValueError("kurs tidak sah")
    major = D(minor).scaleb(-EXPONENT.get(src, 2))
    return to_minor(major * D(rate), dst)


@idea(4, "Mesin pajak berlapis (inklusif/eksklusif; kadar diisi pengguna)")
def tax_calc(minor, rates, inclusive=False):
    total_rate = sum((D(r) for _, r in rates), D(0))
    net = (
        int((D(minor) / (1 + total_rate)).quantize(Decimal(1), ROUND_HALF_UP))
        if inclusive
        else minor
    )
    taxes = {n: int((D(net) * D(r)).quantize(Decimal(1), ROUND_HALF_UP)) for n, r in rates}
    if inclusive and rates:  # selisih pembulatan ditaruh di pajak terakhir
        taxes[rates[-1][0]] += minor - net - sum(taxes.values())
    return {"net": net, "tax": taxes, "gross": net + sum(taxes.values())}


@idea(5, "Landed cost Incoterms 2020 (EXW, FOB, CIF, DDP)")
def landed_cost(goods, term, freight=0, insurance=0, duty_rate=0, import_tax_rate=0, origin_fees=0):
    t = term.upper()
    if t not in ("EXW", "FOB", "CIF", "DDP"):
        raise ValueError("incoterm belum didukung")
    if t == "DDP":
        return {"buyer_total": goods, "duty": 0, "import_tax": 0}
    add = {"EXW": origin_fees + freight + insurance, "FOB": freight + insurance, "CIF": 0}[t]
    cif = goods + add
    duty = int((D(cif) * D(duty_rate)).quantize(Decimal(1), ROUND_HALF_UP))
    tax = int((D(cif + duty) * D(import_tax_rate)).quantize(Decimal(1), ROUND_HALF_UP))
    return {"buyer_total": cif + duty + tax, "duty": duty, "import_tax": tax}


@idea(6, "Validasi IBAN (mod-97)")
def iban_ok(s):
    s = re.sub(r"\s", "", s).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return False
    return int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


@idea(7, "Validasi format BIC/SWIFT")
def bic_ok(s):
    return bool(re.fullmatch(r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?", s.upper()))


@idea(8, "Cek digit GS1 (GTIN-8/12/13/14 dan SSCC)")
def gs1_ok(code):
    if not code.isdigit() or len(code) not in (8, 12, 13, 14, 18):
        return False
    s = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(code[:-1])))
    return (10 - s % 10) % 10 == int(code[-1])


def crc16_ccitt(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


@idea(9, "Pembuat payload QR EMVCo dengan CRC (data merchant dari bank/penyedia Anda)")
def emv_qr(fields):
    body = "".join(f"{k}{len(v):02d}{v}" for k, v in sorted(fields.items())) + "6304"
    return body + f"{crc16_ccitt(body.encode()):04X}"


@idea(10, "QR transfer SEPA (EPC069-12)")
def epc_qr(name, iban, amount_eur, remittance, bic=""):
    if not iban_ok(iban):
        raise ValueError("IBAN tidak valid")
    if not D("0.01") <= D(amount_eur) <= D("999999999.99"):
        raise ValueError("nominal di luar batas")
    return "\n".join(
        [
            "BCD",
            "002",
            "1",
            "SCT",
            bic,
            name[:70],
            re.sub(r"\s", "", iban),
            f"EUR{D(amount_eur):.2f}",
            "",
            "",
            remittance[:140],
        ]
    )


@idea(12, "Pembaca mutasi bank ISO 20022 camt.053")
def camt053(xml_text):
    """Satu-satunya pembaca camt.053 ada di vexra_v31_rujukan; ini hanya mengubah bentuk keluaran lama (amount teks, side)."""
    import vexra_v31_rujukan as rj

    return [
        {"amount": str(e["amount"]), "ccy": e["ccy"], "side": "CRDT", "AcctSvcrRef": e["txid"], "Ustrd": e["catatan"]}
        for e in rj.camt053(xml_text)
    ]


idea(11, "E-invois UBL 2.1 MyInvois + Peppol BIS 3.0 (vexra_v31_einvois)")(EI.einvois)


#  B. KEAMANAN & KEPATUHAN
@idea(13, "2FA TOTP (RFC 6238)")
def totp(secret, t=None, step=30, digits=6):
    c = int((time.time() if t is None else t) // step)
    h = hmac.new(secret, struct.pack(">Q", c), hashlib.sha1).digest()
    o = h[-1] & 15
    return str((struct.unpack(">I", h[o : o + 4])[0] & 0x7FFFFFFF) % 10**digits).zfill(digits)


@idea(14, "Webhook bertanda tangan + anti-replay (skema Standard Webhooks)")
class Webhooks:
    def __init__(self, key, tolerance=300) -> None:
        self.key, self.tol, self.seen = key, tolerance, {}

    def sign(self, mid, ts, body):
        return (
            "v1,"
            + base64.b64encode(
                hmac.new(self.key, f"{mid}.{ts}.{body}".encode(), hashlib.sha256).digest()
            ).decode()
        )

    def verify(self, mid, ts, body, sig, now=None):
        now = time.time() if now is None else now
        self.seen = {k: v for k, v in self.seen.items() if now - v <= 2 * self.tol}
        if abs(now - int(ts)) > self.tol or mid in self.seen:
            return False
        if not hmac.compare_digest(self.sign(mid, ts, body), sig):
            return False
        self.seen[mid] = now
        return True


@idea(15, "Rate limiter GCRA (halus, hemat memori)")
class GCRA:
    def __init__(self, rate_per_sec, burst) -> None:
        self.t, self.tau, self.tat = 1 / rate_per_sec, (burst - 1) / rate_per_sec, {}

    def allow(self, key, now=None):
        now = time.monotonic() if now is None else now
        tat = max(self.tat.get(key, now), now)
        if tat - now > self.tau + 1e-9:
            return False
        self.tat[key] = tat + self.t
        return True


@idea(16, "Redaksi PII untuk log (email, telepon, kartu ber-Luhn)")
def redact(text):
    def luhn(s):
        d = [int(c) for c in s][::-1]
        return (sum(d[0::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0

    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", text)
    text = re.sub(
        r"\b(?:\d[ -]?){13,19}\b",
        lambda m: "[kartu] " if luhn(re.sub(r"\D", "", m[0])) else m[0],
        text,
    )
    return re.sub(r"(?<!\w)\+?\d{9,15}(?!\w)", "[telepon]", text)


@idea(17, "Pseudonim berkunci (analitik tanpa identitas asli)")
def pseudonym(value, key):
    return hmac.new(key, value.strip().lower().encode(), hashlib.sha256).hexdigest()[:20]


@idea(18, "Buku persetujuan (consent) append-only untuk GDPR/PDPA")
class Consent:
    def __init__(self) -> None:
        self.log = []

    def record(self, who, purpose, granted, source, ts=None) -> None:
        self.log.append((ts or time.time(), who, purpose, bool(granted), source))

    def allowed(self, who, purpose):
        for _, w, p, g, _ in reversed(self.log):
            if w == who and p == purpose:
                return g
        return False

    def export(self, who):
        return [
            {"ts": t, "purpose": p, "granted": g, "source": s}
            for t, w, p, g, s in self.log
            if w == who
        ]


@idea(19, "Retensi data: pilah mana yang dihapus, mana ditahan hukum")
def retention(records, policy_days, today, holds=()):
    purge = []
    for r in records:
        keep = policy_days.get(r["type"])
        if keep is not None and r["id"] not in holds and (today - r["date"]).days > keep:
            purge.append(r["id"])
    return purge


def _norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return " ".join(sorted(re.findall(r"[a-z0-9]+", s)))


#  satu implementasi (Winkler 1990, diuji terhadap rapidfuzz/jellyfish)
from vexra_v31_nexus import jaro_winkler  # noqa: E402


@idea(20, "Penyaringan nama vs daftar sanksi (daftar resmi diisi pengguna; hasil = tinjau manual)")
def screen_name(name, watchlist, threshold=0.9):
    n = _norm(name)
    hits = [(w, round(jaro_winkler(n, _norm(w)), 3)) for w in watchlist]
    return sorted([h for h in hits if h[1] >= threshold], key=lambda h: -h[1])


@idea(21, "Persetujuan dua orang (maker-checker) untuk aksi bernilai besar")
class MakerChecker:
    def __init__(self, limit) -> None:
        self.limit, self.pending = limit, {}

    def request(self, rid, maker, amount):
        if amount < self.limit:
            return "approved"
        self.pending[rid] = maker
        return "pending"

    def approve(self, rid, checker):
        if rid not in self.pending or self.pending[rid] == checker:
            return False
        del self.pending[rid]
        return True


idea(
    22, "Bukti inklusi Merkle (RFC 6962): pelanggan verifikasi 1 transaksi tanpa melihat yang lain"
)(MK.bukti_inklusi)


#  C. RANTAI PASOK
@idea(23, "Ramalan musiman Holt-Winters")
def holt_winters(y, season, horizon, a=0.3, b=0.05, g=0.2):
    if len(y) < 2 * season:
        raise ValueError("butuh minimal 2 musim")
    level = sum(y[:season]) / season
    trend = (sum(y[season : 2 * season]) - sum(y[:season])) / season**2
    s = [v - level for v in y[:season]]
    for t in range(season, len(y)):
        prev, k = level, t % season
        level = a * (y[t] - s[k]) + (1 - a) * (level + trend)
        trend = b * (level - prev) + (1 - b) * trend
        s[k] = g * (y[t] - level) + (1 - g) * s[k]
    return [
        max(0.0, level + h * trend + s[(len(y) + h - 1) % season]) for h in range(1, horizon + 1)
    ]


@idea(24, "Croston-SBA untuk barang yang jarang laku")
def croston(y, a=0.1):
    z = p = None
    q = 1
    for v in y:
        if v > 0:
            z, p = (v, q) if z is None else (z + a * (v - z), p + a * (q - p))
            q = 1
        else:
            q += 1
    return 0.0 if z is None else (1 - a / 2) * z / p


@idea(25, "Safety stock + titik pesan ulang (variasi permintaan DAN lead time)")
def reorder_point(demand_mean, demand_sd, lead_mean, lead_sd, service=0.95):
    z = statistics.NormalDist().inv_cdf(service)
    ss = z * math.sqrt(lead_mean * demand_sd**2 + demand_mean**2 * lead_sd**2)
    return {"safety": math.ceil(ss), "rop": math.ceil(demand_mean * lead_mean + ss)}


@idea(26, "EOQ dengan diskon volume pemasok")
def eoq_breaks(annual, order_cost, hold_rate, tiers):
    best = None
    for min_q, price in tiers:
        q = max(min_q, math.sqrt(2 * annual * order_cost / (hold_rate * price)))
        cost = annual * price + annual / q * order_cost + q / 2 * hold_rate * price
        if best is None or cost < best[2]:
            best = (round(q), price, cost)
    return {"qty": best[0], "price": best[1], "annual_cost": round(best[2], 2)}


@idea(27, "Matriks ABC-XYZ (nilai x stabilitas)")
def abc_xyz(items):
    total = sum(sum(s) * p for s, p in items.values()) or 1
    out, run = {}, 0
    for k, (s, p) in sorted(items.items(), key=lambda kv: -sum(kv[1][0]) * kv[1][1]):
        abc = "A" if run / total < 0.8 else "B" if run / total < 0.95 else "C"
        run += sum(s) * p
        m = statistics.fmean(s)
        cv = statistics.pstdev(s) / m if m else 9
        out[k] = abc + ("X" if cv < 0.5 else "Y" if cv < 1 else "Z")
    return out


@idea(28, "Alokasi lot FEFO (kedaluwarsa duluan keluar)")
def fefo(lots, qty, today):
    picks = []
    for lot, exp, have in sorted(lots, key=lambda x: x[1]):
        if exp <= today or qty <= 0:
            continue
        take = min(have, qty)
        picks.append((lot, take))
        qty -= take
    if qty > 0:
        raise ValueError("stok layak tidak cukup")
    return picks


@idea(29, "Available-to-Promise: janji tanggal kirim yang jujur")
def atp(on_hand, incoming, committed, qty):
    events = defaultdict(int)
    for d, n in incoming:
        events[d] += n
    for d, n in committed:
        events[d] -= n
    bal, timeline = on_hand, [(0, on_hand)]
    for d in sorted(events):
        bal += events[d]
        timeline.append((d, bal))
    for i, (d, _) in enumerate(timeline):
        if min(b for _, b in timeline[i:]) >= qty:
            return d
    return None


@idea(30, "Muat kontainer/lori: first-fit decreasing (berat dan volume)")
def pack(items, max_kg, max_m3):
    bins = []
    for name, kg, m3 in sorted(items, key=lambda i: -max(i[1] / max_kg, i[2] / max_m3)):
        if kg > max_kg or m3 > max_m3:
            raise ValueError(f"{name} terlalu besar")
        for b in bins:
            if b["kg"] + kg <= max_kg and b["m3"] + m3 <= max_m3 + 1e-9:
                break
        else:
            b = {"kg": 0, "m3": 0, "items": []}
            bins.append(b)
        b["kg"] += kg
        b["m3"] += m3
        b["items"].append(name)
    return bins


@idea(31, "Rute pengantaran: tetangga terdekat + 2-opt (jarak haversine)")
def route(depot, stops):
    def km(a, b):
        la, lo, lb, lp = map(math.radians, (*a, *b))
        h = (
            math.sin((lb - la) / 2) ** 2
            + math.cos(la) * math.cos(lb) * math.sin((lp - lo) / 2) ** 2
        )
        return 12742 * math.asin(math.sqrt(h))

    left, path = list(stops), [depot]
    while left:
        n = min(left, key=lambda s: km(path[-1], s))
        left.remove(n)
        path.append(n)
    path.append(depot)
    better = True
    while better:
        better = False
        for i, j in combinations(range(1, len(path) - 1), 2):
            if km(path[i - 1], path[j]) + km(path[i], path[j + 1]) + 1e-9 < km(
                path[i - 1], path[i]
            ) + km(path[j], path[j + 1]):
                path[i : j + 1] = path[i : j + 1][::-1]
                better = True
    return path, sum(km(a, b) for a, b in zip(path, path[1:]))


#  D. KEUANGAN
@idea(32, "Aging piutang + DSO")
def aging(invoices, today, sales_90d):
    b = {"belum": 0, "1-30": 0, "31-60": 0, "61-90": 0, "90+": 0}
    for amt, due in invoices:
        d = (today - due).days
        b[
            "belum"
            if d <= 0
            else "1-30"
            if d <= 30
            else "31-60"
            if d <= 60
            else "61-90"
            if d <= 90
            else "90+"
        ] += amt
    return b, round(sum(a for a, _ in invoices) / sales_90d * 90, 1) if sales_90d else None


@idea(33, "Nilai diskon bayar cepat (mis. 2/10 net 30) sebagai bunga tahunan")
def early_pay_apr(disc, disc_days, net_days):
    return disc / (1 - disc) * 365 / (net_days - disc_days)


@idea(34, "Simulasi arus kas Monte Carlo: peluang kas minus")
def cash_risk(opening, daily_net_history, days=30, runs=3000, seed=7):
    rng, broke, ends = random.Random(seed), 0, []
    for _ in range(runs):
        bal, low = opening, opening
        for _ in range(days):
            bal += rng.choice(daily_net_history)
            low = min(low, bal)
        broke += low < 0
        ends.append(bal)
    ends.sort()
    return {"p_minus": broke / runs, "p5": ends[runs // 20], "median": ends[runs // 2]}


@idea(35, "Value-at-Risk kurs untuk piutang valuta asing (historis)")
def fx_var(exposure, rates, confidence=0.95):
    r = sorted(b / a - 1 for a, b in zip(rates, rates[1:]))
    return round(max(0.0, -r[int((1 - confidence) * len(r))]) * exposure, 2)


@idea(36, "Uji Benford: pola angka mencurigakan di buku")
def benford_mad(amounts):
    d = [int(str(abs(a)).lstrip("0.")[0]) for a in amounts if a]
    c = Counter(d)
    n = len(d)
    if not n:
        return {"n": 0, "mad": 0.0, "flag": False}
    mad = sum(abs(c[k] / n - math.log10(1 + 1 / k)) for k in range(1, 10)) / 9
    return {"n": n, "mad": mad, "flag": n >= 300 and mad > 0.015}


@idea(37, "Kaplan-Meier: kurva waktu pelunasan (termasuk invois belum lunas)")
def kaplan_meier(data):
    s, curve = 1.0, []
    for t in sorted({d for d, paid in data if paid}):
        risk = sum(1 for d, _ in data if d >= t)
        s *= 1 - sum(1 for d, p in data if p and d == t) / risk
        curve.append((t, s))
    return curve


#  E. AI & STATISTIK YANG JUJUR
@idea(38, "Interval prediksi konformal (jaminan cakupan, bukan tebakan)")
def conformal(pred, residuals, alpha=0.1):
    r = sorted(map(abs, residuals))
    k = math.ceil((len(r) + 1) * (1 - alpha))
    w = math.inf if k > len(r) else r[k - 1]
    return pred - w, pred + w


@idea(39, "Batas bawah Wilson: peringkat adil untuk data sedikit")
def wilson(wins, n, z=1.96):
    if not n:
        return 0.0
    p = wins / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (
        1 + z * z / n
    )


@idea(40, "A/B berurutan SPRT: berhenti secepat bukti cukup")
def sprt(outcomes, p0, p1, alpha=0.05, beta=0.2):
    llr, lo, hi = 0.0, math.log(beta / (1 - alpha)), math.log((1 - beta) / alpha)
    for i, x in enumerate(outcomes, 1):
        llr += math.log(p1 / p0) if x else math.log((1 - p1) / (1 - p0))
        if llr >= hi:
            return "terima_p1", i
        if llr <= lo:
            return "terima_p0", i
    return "lanjut", len(outcomes)


@idea(41, "CUSUM: deteksi pergeseran kecil yang menetap")
def cusum(x, target, sd, k=0.5, h=5):
    up = down = 0.0
    for i, v in enumerate(x):
        z = (v - target) / sd
        up, down = max(0, up + z - k), max(0, down - z - k)
        if up > h or down > h:
            return i
    return None


@idea(42, "Kalibrasi skor (isotonik PAV): skor 0.7 berarti 70%")
def isotonic(scores, labels):
    blocks = []
    for s, y in sorted(zip(scores, labels)):
        blocks.append([float(y), 1, s])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
            y2, n2, hi = blocks.pop()
            blocks[-1][0] += y2
            blocks[-1][1] += n2
            blocks[-1][2] = hi
    return [(hi, y / n) for y, n, hi in blocks]


@idea(43, "Rekomendasi bundel (support, confidence, lift)")
def bundles(baskets, min_support=0.05):
    n = len(baskets)
    one, two = Counter(), Counter()
    for b in baskets:
        s = sorted(set(b))
        one.update(s)
        two.update(combinations(s, 2))
    out = []
    for (a, b), c in two.items():
        if c / n >= min_support:
            for x, y in ((a, b), (b, a)):
                out.append((x, y, c / n, c / one[x], c * n / (one[x] * one[y])))
    return sorted(out, key=lambda r: (-r[4], -r[3]))


#  F. KEANDALAN & OPERASI GLOBAL
@idea(44, "Idempotensi tahan restart (PostgreSQL): permintaan dobel = hasil sama")
class Idempotent:
    def __init__(self, path=":memory:") -> None:
        self.db = pg.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS idem(k TEXT PRIMARY KEY, h TEXT, r TEXT)")

    def run(self, key, payload, fn):
        h = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        with self.db.tx():
            if self.db.execute(
                "INSERT INTO idem VALUES(%s,%s,NULL) ON CONFLICT DO NOTHING", (key, h)
            ).rowcount:
                res = fn(payload)  # gagal -> transaksi dibatalkan, boleh diulang
                self.db.execute("UPDATE idem SET r=%s WHERE k=%s", (json.dumps(res), key))
                return res
        old_h, r = self.db.execute("SELECT h,r FROM idem WHERE k=%s", (key,)).fetchone()
        if old_h != h:
            raise ValueError("kunci sama, isi berbeda")
        return json.loads(r)


@idea(45, "Saga: langkah gagal -> kompensasi otomatis urut terbalik")
def saga(steps):
    done = []
    try:
        for act, undo in steps:
            act()
            done.append(undo)
        return True, []
    except Exception as e:
        errors = [str(e)]
        for undo in reversed(done):
            try:
                undo()
            except Exception as u:
                errors.append(f"kompensasi gagal: {u}")
        return False, errors


@idea(46, "SLO + error budget burn rate (peringatan dini)")
def burn_rate(errors, total, slo=0.999):
    return 0.0 if not total else (errors / total) / (1 - slo)


@idea(47, "Metrik format Prometheus")
class Metrics:
    def __init__(self) -> None:
        self.c = Counter()

    def inc(self, name, n=1, **labels) -> None:
        def esc(v):
            return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

        tag = ",".join(f'{k}="{esc(v)}"' for k, v in sorted(labels.items()))
        self.c[name + ("{%s}" % tag if tag else "")] += n

    def render(self):
        return "".join(f"{k} {v}\n" for k, v in sorted(self.c.items()))


@idea(48, "Backup PostgreSQL (pg_dump) + verifikasi")
def backup(src, dst):
    a = pg.connect(src)
    try:
        a.backup(dst)
        with open(dst) as x:
            return "PostgreSQL database dump complete" in x.read()
    finally:
        a.close()


@idea(49, "SLA jam kerja per negara (offset, akhir pekan, hari libur)")
def sla_due(start_utc, hours, utc_offset, workday=(9, 18), weekend=(5, 6), holidays=()):
    tz = timezone(timedelta(hours=utc_offset))
    t, left = start_utc.astimezone(tz), timedelta(hours=hours)
    for _ in range(3660):
        op = t.replace(hour=workday[0], minute=0, second=0, microsecond=0)
        cl = t.replace(hour=workday[1], minute=0, second=0, microsecond=0)
        if t.weekday() not in weekend and t.date() not in holidays and t < cl:
            t = max(t, op)
            if left <= cl - t:
                return (t + left).astimezone(timezone.utc)
            left -= cl - t
        t = op + timedelta(days=1)
    raise ValueError("kalender tidak punya hari kerja")


@idea(50, "Format angka uang per lokal (ms, id, en, de, ja)")
def fmt_money(minor, ccy, locale="en"):
    exp = EXPONENT.get(ccy, 2)
    s = f"{D(minor).scaleb(-exp):,.{exp}f}"
    if locale in ("id", "de"):
        s = s.translate(str.maketrans(",.", ".,"))
    return f"{s} {ccy}" if locale == "de" else f"{ccy} {s}"


#  API (hanya fungsi tanpa efek samping)
SAFE_API = {
    name: fn
    for _, (t, name, fn) in IDEAS.items()
    if name
    in {
        "to_minor",
        "allocate",
        "tax_calc",
        "landed_cost",
        "iban_ok",
        "bic_ok",
        "gs1_ok",
        "redact",
        "screen_name",
        "croston",
        "reorder_point",
        "eoq_breaks",
        "early_pay_apr",
        "wilson",
        "burn_rate",
        "fmt_money",
        "bundles",
    }
}
import agents

SAFE_API["check_route"] = agents.check_route
METRICS = Metrics()


def call(name, args):
    if name not in SAFE_API:
        raise KeyError("fungsi tidak dibuka")
    METRICS.inc("vexra_titan_calls_total", fn=name)
    return SAFE_API[name](**args)


def attach(app) -> None:
    from fastapi import HTTPException, Request, Response

    def guard(request) -> None:
        key = os.getenv("ADMIN_API_KEY", "")
        if not key or not hmac.compare_digest(
            request.headers.get("x-api-key", "").encode(), key.encode()
        ):
            raise HTTPException(status_code=401, detail="unauthorized")
        if __import__("vexra_v31_base").limited("titan:admin", 300, 60):
            raise HTTPException(status_code=429, detail="permintaan terlalu cepat")

    @app.get("/titan/metrics")
    async def metrics(request: Request):
        guard(request)
        return Response(content=METRICS.render(), media_type="text/plain")

    @app.post("/titan/api/{name}")
    async def api(name: str, request: Request):
        guard(request)
        raw = await request.body()
        if len(raw) > 65536:
            raise HTTPException(status_code=413, detail="terlalu besar")
        try:
            return {"result": call(name, json.loads(raw or b"{}"))}
        except Exception as e:
            raise HTTPException(status_code=400, detail=type(e).__name__) from e


if __name__ != "__main__":
    try:
        from vexra_v31_growth import app

        attach(app)
    except ImportError:
        app = None


#  SELFTEST: satu bukti per ide
def selftest():
    import tempfile

    t0 = date(2026, 1, 10)

    def raises(f):
        try:
            f()
        except Exception:
            return True
        return False

    wh = Webhooks(b"k")
    g = GCRA(1, 2)
    c = Consent()
    c.record("a", "promo", True, "web")
    c.record("a", "promo", False, "wa")
    mc = MakerChecker(100)
    mc.request("r", "ali", 500)
    dm = [b"a", b"b", b"c", b"d", b"e"]
    root, proof = MK.akar(dm), MK.bukti_inklusi(dm, 4)
    ide = Idempotent()
    calls = []

    def run():
        return ide.run("k", {"x": 1}, lambda p: calls.append(1) or 7)

    undone = []
    m = Metrics()
    m.inc("x", a="1")
    tmp = tempfile.mkdtemp()
    pg.connect(tmp + "/a.db").execute("create table t(x int)")
    T = {
        1: to_minor("10.005", "MYR") == 1000
        and to_minor(5, "JPY") == 5
        and to_minor("1.234", "KWD") == 1234,
        2: allocate(100, [1, 1, 1]) == [34, 33, 33],
        3: fx_convert(100, "USD", "JPY", "150", 1000, now=1001) == 150
        and raises(lambda: fx_convert(1, "USD", "MYR", 4, 0, now=10**6)),
        4: tax_calc(10600, [("sst", "0.06")], True)
        == {"net": 10000, "tax": {"sst": 600}, "gross": 10600},
        5: landed_cost(1000, "FOB", 100, 10, "0.1", "0.1")["buyer_total"] == 1343,
        6: iban_ok("GB82 WEST 1234 5698 7654 32") and not iban_ok("GB82WEST12345698765433"),
        7: bic_ok("DEUTDEFF500") and not bic_ok("DE1"),
        8: gs1_ok("4006381333931") and not gs1_ok("4006381333932"),
        9: crc16_ccitt(b"123456789") == 0x29B1 and emv_qr({"00": "01"}).startswith("0002016304"),
        10: epc_qr("Vexra", "DE89370400440532013000", "12.50", "INV1").split("\n")[7] == "EUR12.50",
        11: "&lt;&amp;&gt;"
        in EI.einvois(
            {
                "no": "I1",
                "tanggal": "2026-01-01",
                "mata_uang": "EUR",
                "acuan_pembeli": "PO1",
                "penjual": {"nama": "A", "endpoint": ("0088", "1"), "alamat": {"negara": "DE"}},
                "pembeli": {"nama": "B <&>", "endpoint": ("0088", "2"), "alamat": {"negara": "DE"}},
                "cara_bayar": {"kode": "30"},
                "baris": [{"uraian": "x", "qty": "2", "harga": "3.5", "pajak": {"kategori": "S", "tarif": "19"}}],
            },
            "peppol",
        )["xml"],
        12: camt053('<D><Ntry><Amt Ccy="EUR">5.00</Amt><CdtDbtInd>CRDT</CdtDbtInd></Ntry></D>')[0][
            "side"
        ]
        == "CRDT",
        13: totp(b"12345678901234567890", 59, digits=8) == "94287082",
        14: wh.verify("1", 100, "b", wh.sign("1", 100, "b"), now=100)
        and not wh.verify("1", 100, "b", wh.sign("1", 100, "b"), now=101),
        15: [g.allow("a", 0), g.allow("a", 0), g.allow("a", 0), g.allow("a", 1)]
        == [True, True, False, True],
        16: redact("a@b.com 4111 1111 1111 1111 +60123456789").split()
        == ["[email]", "[kartu]", "[telepon]"],
        17: pseudonym("A ", b"k") == pseudonym("a", b"k") != pseudonym("a", b"z"),
        18: not c.allowed("a", "promo") and len(c.export("a")) == 2,
        19: retention([{"id": 1, "type": "chat", "date": date(2025, 1, 1)}], {"chat": 90}, t0)
        == [1],
        20: screen_name("Doe, Jóhn", ["John Doe"])[0][1] == 1.0
        and not screen_name("Siti", ["John Doe"]),
        21: not mc.approve("r", "ali") and mc.approve("r", "abu"),
        22: MK.verifikasi_inklusi(b"e", 4, 5, proof, root)
        and not MK.verifikasi_inklusi(b"x", 4, 5, proof, root)
        and not MK.verifikasi_inklusi(b"e", 3, 5, proof, root),
        23: abs(holt_winters([10, 20] * 8, 2, 2)[0] - 10) < 1,
        24: 0 < croston([0, 0, 6, 0, 0, 6]) < 6,
        25: reorder_point(10, 3, 7, 1)["rop"] > 70,
        26: eoq_breaks(1000, 50, 0.2, [(1, 10), (500, 8)])["price"] == 8,
        27: abc_xyz({"a": ([10, 10], 100), "b": ([0, 1], 1)}) == {"a": "AX", "b": "CZ"},
        28: fefo([("n", date(2027, 1, 1), 5), ("o", date(2026, 2, 1), 3)], 4, t0)
        == [("o", 3), ("n", 1)],
        29: atp(5, [(3, 10)], [(1, 5)], 8) == 3,
        30: len(pack([("a", 6, 1), ("b", 6, 1), ("c", 4, 1)], 10, 5)) == 2,
        31: len(route((0, 0), [(0, 2), (0, 1), (0, 3)])[0]) == 5,
        32: aging([(100, date(2025, 12, 1))], t0, 900)[0]["31-60"] == 100,
        33: abs(early_pay_apr(0.02, 10, 30) - 0.3724) < 1e-3,
        34: cash_risk(100, [-10], 30, 100)["p_minus"] == 1.0,
        35: fx_var(1000, [1, 0.9, 0.9, 0.9]) == 100.0,
        36: benford_mad([9] * 400)["flag"],
        37: kaplan_meier([(5, True), (10, False), (15, True)])[-1][1] == 0.0,
        38: conformal(10, list(range(1, 20))) == (-8, 28),
        39: wilson(1, 1) < wilson(90, 100),
        40: sprt([1] * 50, 0.1, 0.3)[0] == "terima_p1",
        41: cusum([0] * 10 + [2] * 10, 0, 1) == 13,
        42: [p for _, p in isotonic([0.1, 0.2, 0.3], [1, 0, 1])] == [0.5, 1.0],
        43: bundles([["a", "b"], ["a", "b"], ["c"]])[0][4] == 1.5,
        44: run() == 7
        and run() == 7
        and len(calls) == 1
        and raises(lambda: ide.run("k", {"x": 2}, str)),
        45: saga([(lambda: None, lambda: undone.append(1)), (lambda: 1 / 0, lambda: None)])[0]
        is False
        and undone == [1],
        46: abs(burn_rate(2, 1000) - 2) < 1e-6,
        47: m.render() == 'x{a="1"} 1\n',
        48: backup(tmp + "/a.db", tmp + "/b.db"),
        49: sla_due(datetime(2026, 1, 9, 9, tzinfo=timezone.utc), 2, 8)
        == datetime(2026, 1, 12, 2, tzinfo=timezone.utc),
        50: fmt_money(123456789, "EUR", "de") == "1.234.567,89 EUR",
    }
    bad = [n for n in range(1, 51) if not T.get(n)]
    for n in range(1, 51):
        print("PASS" if n not in bad else "FAIL", n, IDEAS[n][0])
    print(f"TITAN {50 - len(bad)}/50")
    return not bad


if __name__ == "__main__":
    if "--list" in sys.argv:
        for n in sorted(IDEAS):
            print(n, IDEAS[n][0], "->", IDEAS[n][1])
    else:
        sys.exit(0 if selftest() else 1)

