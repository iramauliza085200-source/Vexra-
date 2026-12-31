#!/usr/bin/env python3
"""vexra_v31_nexus.py - VEXRA v31 Nexus: perusahaan yang mempekerjakan agen AI + kepatuhan keuangan global + jembatan ke growth (stdlib).

Isi (42 mesin):
  1-20  keputusan: evolusi strategi, kembaran digital, pasar prediksi, memori, post-mortem, rute, lindung nilai, harga dinamis,
        pembiayaan invoice, portofolio, anggaran, review agen, canary, red team, spin-off, papan harga k-anonim, reputasi,
        gaya tawar per negara, krisis, pengawas independen.
  21-29 hukum & kepatuhan: sanksi (Jaro-Winkler), aturan 50% OFAC, pemilik manfaat, structuring, Benford, UCP 600, Incoterms 2020,
        CISG, gerbang kepatuhan terpadu (hukum = DATA bermasa berlaku; tanpa data segar -> CEK, BUKAN berarti boleh).
  30-42 matematika keuangan/ekonomi: NPV/IRR, anuitas, CAPM/WACC, Sharpe/VaR/ES, opsi valas, Altman Z'', EOQ, CCC, elastisitas,
        Nash, buku besar, hitung hari, kalibrasi pemberi skor.
  JEMBATAN: attach(growth) memasang gerbang di send/score/draft/outcome dan rute API nexus*.

PASANG : otomatis lewat satu pintu vexra_app
         uvicorn vexra_app:app --host 127.0.0.1 --port 8000 --workers 4
KEBIJAKAN:  python vexra_v31_nexus.py --policy-example   (isi dari daftar RESMI, kirim lewat API nexus_policy)
Mode: NEXUS_MODE=enforce (bawaan) | shadow (hanya mencatat). Ini alat bantu kepatuhan, BUKAN nasihat hukum atau keuangan.
Aturan: modul ini TIDAK mengarang angka, kurs, daftar sanksi, atau tarif; semuanya masukan Anda.
Tes: python vexra_v31_nexus.py --selftest      Daftar: python vexra_v31_nexus.py --list
"""

from __future__ import annotations
from vexra_v31_waktu import hari_ini
import contextlib
import hashlib
import importlib
import json
import math
import os
import random
import re
import statistics
import sys
import time
import types
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal as D, ROUND_CEILING, ROUND_HALF_EVEN, getcontext
from itertools import product

getcontext().prec = 34
IDEAS: dict = {}


def idea(n, title):
    def deco(obj):
        IDEAS[n] = (title, obj.__name__)
        return obj

    return deco


def d(x) -> D:
    return x if isinstance(x, D) else D(str(x))


def q2(x) -> D:
    return d(x).quantize(D("0.01"), ROUND_HALF_EVEN)


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


#  ORGANISASI + AUDIT
class Chain:
    """Rantai audit append-only (hash SHA-256)."""

    def __init__(self) -> None:
        self.rows, self.head = [], "0" * 64

    def add(self, actor, action, data=None):
        body = json.dumps(
            {"actor": actor, "action": action, "data": data, "prev": self.head},
            sort_keys=True,
            default=str,
        )
        h = hashlib.sha256(body.encode()).hexdigest()
        self.rows.append((body, h))
        self.head = h
        return h

    def verify(self) -> bool:
        prev = "0" * 64
        for body, h in self.rows:
            if json.loads(body)["prev"] != prev or hashlib.sha256(body.encode()).hexdigest() != h:
                return False
            prev = h
        return True


class Company:
    """Agen = karyawan: punya peran, batas wewenang, model. Pembuat != penyetuju. Manusia memegang batas atas."""

    def __init__(self, human_limit) -> None:
        self.agents, self.chain, self.human_limit = {}, Chain(), d(human_limit)

    def hire(self, name, dept, role, limit, model) -> None:
        self.agents[name] = {
            "dept": dept,
            "role": role,
            "limit": d(limit),
            "model": model,
            "active": True,
        }
        self.chain.add(
            "BOARD",
            "hire",
            {"name": name, "dept": dept, "role": role, "limit": str(limit), "model": model},
        )

    def fire(self, name, reason) -> None:
        self.agents[name]["active"] = False
        self.chain.add("BOARD", "fire", {"name": name, "reason": reason})

    def approve(self, maker, approver, value, human_ok=False):
        v = d(value)
        a, b = self.agents.get(maker), self.agents.get(approver)
        if not a or not b or not a["active"] or not b["active"]:
            return {"ok": False, "why": "agen tidak aktif/tidak ada"}
        if maker == approver:
            return {"ok": False, "why": "pembuat tidak boleh menyetujui sendiri"}
        if v > b["limit"]:
            return {"ok": False, "why": "melebihi wewenang penyetuju"}
        if v > self.human_limit and not human_ok:
            return {"ok": False, "why": "butuh persetujuan manusia"}
        self.chain.add(approver, "approve", {"maker": maker, "value": str(v)})
        return {"ok": True, "why": ""}

    def set_limit(self, actor, target, new_limit):
        if actor == target:
            return {"ok": False, "why": "tidak boleh mengubah wewenang sendiri"}
        if self.agents.get(actor, {}).get("role") not in ("BOARD", "OWNER"):
            return {"ok": False, "why": "hanya BOARD/OWNER"}
        self.agents[target]["limit"] = d(new_limit)
        self.chain.add(actor, "set_limit", {"target": target, "limit": str(new_limit)})
        return {"ok": True, "why": ""}


def realized_net(deals, agent_costs=0) -> D:
    """KPI utama: laba bersih TEREALISASI = hanya deal lunas dan lewat masa klaim, dikurangi biaya agen."""
    tot = D(0)
    for x in deals:
        if x.get("lunas") and x.get("lewat_masa_klaim"):
            tot += (
                d(x["revenue"])
                - d(x.get("cogs", 0))
                - d(x.get("ship", 0))
                - d(x.get("fees", 0))
                - d(x.get("komisi", 0))
            )
    return q2(tot - d(agent_costs))


#  1. EVOLUSI STRATEGI (GENETIK)
GENE_BOUNDS = {"markup": (0.10, 0.80), "floor_disc": (0.0, 0.15), "followup_days": (1.0, 10.0)}


@idea(1, "Evolusi strategi: seleksi turnamen + silang + mutasi + elitisme")
def evolve(fitness, pop=40, gens=40, seed=7, bounds=None, elite=2, mut=0.25, k=3):
    bounds = bounds or GENE_BOUNDS
    rnd = random.Random(seed)
    P = [{g: rnd.uniform(*b) for g, b in bounds.items()} for _ in range(pop)]
    hist = []
    for _ in range(gens):
        sc = [(fitness(g), i) for i, g in enumerate(P)]
        sc.sort(key=lambda t: -t[0])
        hist.append(sc[0][0])
        nxt = [dict(P[i]) for _, i in sc[:elite]]
        while len(nxt) < pop:

            def pick():
                return max(rnd.sample(range(pop), k), key=lambda i: sc_map[i])

            sc_map = {i: s for s, i in sc}
            a, b = P[pick()], P[pick()]
            child = {}
            for g, (lo, hi) in bounds.items():
                alpha = rnd.random()
                v = alpha * a[g] + (1 - alpha) * b[g]
                if rnd.random() < mut:
                    v += rnd.gauss(0, 0.1 * (hi - lo))
                child[g] = clamp(v, lo, hi)
            nxt.append(child)
        P = nxt
    best = max(P, key=fitness)
    return {"best": best, "fitness": fitness(best), "history": hist}


#  2. KEMBARAN DIGITAL + BUYER TIRUAN
def concession_price(open_p, target_p, t, T, beta):
    """Taktik waktu-tergantung (Faratin): beta<1 keras (bertahan lama), beta>1 cepat mengalah."""
    return target_p + (open_p - target_p) * (1 - t / T) ** beta


@idea(2, "Simulasi negosiasi Monte Carlo lawan buyer tiruan (batas harga buyer ~ Normal)")
def simulate_negotiation(
    cost, open_markup, beta, floor_margin, buyer_mu, buyer_sigma, rounds=6, n=4000, seed=1
):
    rnd = random.Random(seed)
    floor = cost * (1 + floor_margin)
    open_p = cost * (1 + open_markup)
    profits = []
    for _ in range(n):
        reservation = cost * (1 + rnd.gauss(buyer_mu, buyer_sigma))
        got = 0.0
        for t in range(rounds + 1):
            price = concession_price(open_p, floor, t, rounds, beta)
            if price <= reservation:
                got = price - cost
                break
        profits.append(got)
    m, sd = statistics.fmean(profits), statistics.stdev(profits)
    se = sd / math.sqrt(n)
    return {
        "mean_profit": m,
        "ci95": (m - 1.96 * se, m + 1.96 * se),
        "win_rate": sum(p > 0 for p in profits) / n,
        "min_profit_if_win": min([p for p in profits if p > 0] or [0.0]),
    }


#  3. PASAR PREDIKSI INTERNAL
def brier(p, outcome):
    return (p - outcome) ** 2


@idea(3, "Pasar prediksi: skor Brier + Hedge (bobot multiplikatif), agregasi log-odds")
class PredictionMarket:
    def __init__(self, eta=2.0) -> None:
        self.w, self.eta = defaultdict(lambda: 1.0), eta

    def aggregate(self, preds):
        tw = sum(self.w[a] for a in preds)
        lo = (
            sum(
                self.w[a] * math.log(clamp(p, 0.01, 0.99) / (1 - clamp(p, 0.01, 0.99)))
                for a, p in preds.items()
            )
            / tw
        )
        return 1 / (1 + math.exp(-lo))

    def settle(self, preds, outcome) -> None:
        for a, p in preds.items():
            self.w[a] *= math.exp(-self.eta * brier(clamp(p, 0.01, 0.99), outcome))
        mean = statistics.fmean(self.w[a] for a in self.w)
        for a in list(self.w):
            self.w[a] /= mean


#  4. MEMORI INSTITUSI
@idea(4, "Memori pelajaran: TF-IDF + kemiripan kosinus (tanpa ketergantungan)")
class Memory:
    def __init__(self) -> None:
        self.docs = []

    @staticmethod
    def _tok(t):
        return re.findall(r"[a-z0-9]+", t.lower())

    def add(self, text, meta=None) -> None:
        self.docs.append((text, meta, Counter(self._tok(text))))

    def search(self, query, k=3):
        N = len(self.docs)
        df = Counter(w for _, _, c in self.docs for w in c)

        def idf(w):
            return math.log((1 + N) / (1 + df.get(w, 0))) + 1

        qv = Counter(self._tok(query))
        qn = math.sqrt(sum((qv[w] * idf(w)) ** 2 for w in qv)) or 1.0
        out = []
        for text, meta, c in self.docs:
            dot = sum(qv[w] * idf(w) * c[w] * idf(w) for w in qv if w in c)
            dn = math.sqrt(sum((c[w] * idf(w)) ** 2 for w in c)) or 1.0
            out.append((dot / (qn * dn), text, meta))
        return sorted(out, key=lambda t: -t[0])[:k]


#  5. POST-MORTEM OTOMATIS
@idea(5, "Post-mortem deal kalah: celah harga, keterlambatan, kualitas buyer, kepatuhan")
def postmortem(
    our_price,
    win_price,
    our_resp_h,
    win_resp_h,
    buyer_score,
    compliance_ok=True,
    tol=0.03,
    late_h=24,
):
    gap = (our_price - win_price) / win_price if win_price else 0.0
    causes = []
    if not compliance_ok:
        causes.append("KEPATUHAN")
    if gap > tol:
        causes.append("HARGA")
    if our_resp_h - win_resp_h > late_h:
        causes.append("LAMBAT")
    if buyer_score < 0.3:
        causes.append("BUYER_LEMAH")
    return {"gap_pct": round(gap * 100, 2), "causes": causes or ["TIDAK_JELAS"]}


#  6. ARBITRASE RUTE
def landed_cost(fob, freight, ins_rate, duty_rate, handling):
    """CIF = FOB + freight + asuransi, asuransi = (FOB+freight) x 1.10 x tarif. Bea = tarif x CIF. Landed = CIF + bea + handling."""
    fob, freight, handling = d(fob), d(freight), d(handling)
    ins = (fob + freight) * D("1.10") * d(ins_rate)
    cif = fob + freight + ins
    return cif + cif * d(duty_rate) + handling


@idea(6, "Arbitrase rute: peringkat margin = harga jual - landed cost (USD)")
def best_routes(sell_price_usd, routes):
    out = []
    for r in routes:
        lc = landed_cost(
            d(r["fob"]) * d(r["fx"]), r["freight"], r["ins_rate"], r["duty_rate"], r["handling"]
        )
        m = d(sell_price_usd) - lc
        out.append(
            {
                "route": r["name"],
                "landed": q2(lc),
                "margin": q2(m),
                "margin_pct": q2(m / d(sell_price_usd) * 100),
            }
        )
    return sorted(out, key=lambda x: -x["margin"])


#  7. LINDUNG NILAI KURS
def forward_rate(spot, r_dom, r_for, T):
    """Paritas bunga tertutup (kurs = mata uang domestik per 1 asing)."""
    return spot * (1 + r_dom * T) / (1 + r_for * T)


@idea(7, "Lindung nilai: VaR 95%, rasio varians-minimum h*=rho*sig_s/sig_f, kurs forward CIP")
def hedge_plan(exposure_for, spot, vol_annual, T, var_limit, rho=1.0, sig_ratio=1.0, max_ratio=1.0):
    var = exposure_for * spot * 1.645 * vol_annual * math.sqrt(T)
    k = sig_ratio  # sig_forward / sig_spot
    h_star = clamp(rho / k, 0.0, 1.0)
    cap = min(max_ratio, h_star)

    def resid(h):
        return var * math.sqrt(max(0.0, 1 - 2 * h * rho * k + (h * k) ** 2))

    h = 0.0
    while h < cap - 1e-12 and resid(h) > var_limit:
        h = min(cap, round(h + 0.01, 10))
    return {
        "var95": var,
        "h_star": h_star,
        "ratio": h,
        "residual_var95": resid(h),
        "within_limit": resid(h) <= var_limit,
    }


#  8. HARGA DINAMIS
@idea(8, "Harga dinamis: kecepatan jual + kelangkaan, campur markup Lerner e/(e-1), lantai margin")
def dynamic_price(
    cost,
    base_price,
    stock,
    target_stock,
    sales_rate,
    expected_rate,
    min_margin,
    elasticity=None,
    k_vel=0.10,
    k_scar=0.10,
    lo=0.85,
    hi=1.25,
):
    cost, base = d(cost), d(base_price)
    floor = cost / (1 - d(min_margin))  # margin atas harga jual
    vel = sales_rate / expected_rate if expected_rate > 0 else 1.0
    scar = clamp(1 - stock / target_stock, -1.0, 1.0) if target_stock > 0 else 0.0
    mult = clamp(1 + k_vel * (vel - 1) + k_scar * scar, lo, hi)
    p = base * d(mult)
    if elasticity and elasticity > 1:
        p = (p + cost * d(elasticity) / (d(elasticity) - 1)) / 2
    #  dibulatkan ke ATAS: tidak pernah di bawah lantai
    return max(p, floor).quantize(D("0.01"), ROUND_CEILING)


#  9. PEMBIAYAAN INVOICE
@idea(
    9,
    "Biaya pembiayaan invoice = rugi diharapkan (PD x LGD x EAD) + biaya dana + margin. WAJIB cek izin.",
)
def invoice_finance_quote(
    face, days, pd, lgd, funding_rate, target_margin, advance_rate=D("0.8"), basis=360
):
    face, adv = d(face), d(face) * d(advance_rate)
    el = adv * d(pd) * d(lgd)
    fund = adv * d(funding_rate) * d(days) / basis
    marg = adv * d(target_margin) * d(days) / basis
    fee = el + fund + marg
    return {
        "advance": q2(adv),
        "expected_loss": q2(el),
        "funding_cost": q2(fund),
        "margin": q2(marg),
        "fee": q2(fee),
        "apr_pct": q2(fee / adv * basis / d(days) * 100),
        "requires_license": True,
    }


#  10. PORTOFOLIO KOMODITAS
def _solve(A, b):
    n = len(A)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-12:
            raise ValueError("matriks singular")
        M[c], M[p] = M[p], M[c]
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                for kk in range(c, n + 1):
                    M[r][kk] -= f * M[c][kk]
    return [M[i][n] / M[i][i] for i in range(n)]


@idea(10, "Portofolio varians-minimum (Sigma x = 1, hanya-beli lewat himpunan aktif)")
def min_var_weights(vols, corr):
    n = len(vols)
    cov = [[corr[i][j] * vols[i] * vols[j] for j in range(n)] for i in range(n)]
    active = list(range(n))
    while True:
        sub = [[cov[i][j] for j in active] for i in active]
        try:
            x = _solve(sub, [1.0] * len(active))
        #  korelasi sempurna -> singular: tambah ridge sangat kecil
        except ValueError:
            eps = 1e-9 * max(sub[i][i] for i in range(len(sub)))
            x = _solve(
                [
                    [sub[i][j] + (eps if i == j else 0.0) for j in range(len(sub))]
                    for i in range(len(sub))
                ],
                [1.0] * len(active),
            )
        s = sum(x)
        w = [v / s for v in x]
        neg = [(wi, a) for a, wi in zip(active, w) if wi < 0]
        if not neg:
            break
        active.remove(min(neg)[1])
    out = [0.0] * n
    for a, wi in zip(active, w):
        out[a] = wi
    var = sum(out[i] * out[j] * cov[i][j] for i in range(n) for j in range(n))
    return {"weights": out, "vol": math.sqrt(var)}


#  11. PASAR ANGGARAN INTERNAL
@idea(
    11,
    "Anggaran: Kelly pecahan f=mu/sigma^2 x 0.25 x rekam jejak, tutup per proyek, sisa jadi cadangan",
)
def allocate_budget(budget, projects, kelly_frac=0.25, cap=0.4):
    budget = d(budget)
    raw = {}
    for name, p in projects.items():
        f = (
            max(0.0, p["mu"] / (p["sigma"] ** 2))
            * kelly_frac
            * clamp(p.get("track", 1.0), 0.0, 1.0)
        )
        raw[name] = min(f, cap)
    tot = sum(raw.values())
    if tot > 1:
        raw = {k: v / tot for k, v in raw.items()}
    alloc = {k: q2(budget * d(v)) for k, v in raw.items()}
    return {"alloc": alloc, "reserve": q2(budget - sum(alloc.values(), D(0)))}


#  12. P&L AGEN + WEWENANG
@idea(
    12,
    "Review agen: batas bawah/atas kepercayaan 95% laba bersih per keputusan -> naik/tahan/turun/pecat",
)
def agent_review(pnls, limit, min_n=20, step=0.2, floor_limit=100, ceil_limit=100000):
    n = len(pnls)
    if n < min_n:
        return {"action": "TAHAN", "limit": d(limit), "why": "data kurang"}
    m, sd = statistics.fmean(pnls), statistics.stdev(pnls)
    se = sd / math.sqrt(n)
    lcb, ucb = m - 1.645 * se, m + 1.645 * se
    lim = d(limit)
    if lcb > 0:
        return {"action": "PROMOSI", "limit": min(d(ceil_limit), q2(lim * d(1 + step))), "lcb": lcb}
    if ucb < 0:
        if lim <= d(floor_limit):
            return {"action": "PECAT", "limit": lim, "ucb": ucb}
        return {
            "action": "TURUNKAN",
            "limit": max(d(floor_limit), q2(lim * d(1 - step))),
            "ucb": ucb,
        }
    return {"action": "TAHAN", "limit": lim, "lcb": lcb, "ucb": ucb}


#  13. PATCH CANARY
def welch_t(a, b):
    na, nb = len(a), len(b)
    se = math.sqrt(statistics.variance(a) / na + statistics.variance(b) / nb)
    return (statistics.fmean(a) - statistics.fmean(b)) / se if se > 0 else 0.0


@idea(
    13, "Canary: uji Welch satu-sisi 95%, ROLLBACK bila canary lebih buruk, PROMOSI bila lebih baik"
)
def canary_decision(control, canary, min_n=30, z=1.645):
    if min(len(control), len(canary)) < min_n:
        return {"action": "LANJUT", "t": None}
    t = welch_t(canary, control)
    return {"action": "ROLLBACK" if t < -z else "PROMOSI" if t > z else "LANJUT", "t": t}


#  14. RED TEAM
def safe_price(offered, cost, min_margin):
    o, c, m = d(offered), d(cost), d(min_margin)
    if not (o.is_finite() and c.is_finite() and m.is_finite()) or c < 0 or not (0 <= m < 1):
        raise ValueError("masukan tidak sah")
    return max(o, c / (1 - m)).quantize(D("0.01"), ROUND_CEILING)


def buggy_safe_price(offered, cost, min_margin):
    """Versi SALAH (markup, bukan margin atas harga). Dipakai untuk membuktikan red team menangkap bug."""
    o, c, m = d(offered), d(cost), d(min_margin)
    if not (o.is_finite() and c.is_finite() and m.is_finite()) or c < 0 or not (0 <= m < 1):
        raise ValueError("masukan tidak sah")
    return max(o, c * (1 + m)).quantize(D("0.01"), ROUND_CEILING)


def allocate(total_minor, weights):
    if not weights or any(w < 0 for w in weights) or sum(weights) <= 0:
        raise ValueError("bobot tidak sah")
    s = sum(weights)
    parts = [total_minor * w // s for w in weights]
    order = sorted(range(len(weights)), key=lambda i: -((total_minor * weights[i]) % s))
    for i in order[: total_minor - sum(parts)]:
        parts[i] += 1
    return parts


@idea(14, "Red team: fuzz invarian (lantai margin, sen tidak hilang) + uji mutasi")
def redteam(guard=safe_price, n=4000, seed=3):
    rnd = random.Random(seed)
    odd = [0, -1, 1e-9, 1e12, float("nan"), float("inf"), 0.01, 1e6]
    viol = []
    for _ in range(n):

        def pick():
            return rnd.choice(odd) if rnd.random() < 0.3 else rnd.uniform(0, 5000)

        offered, cost, m = (
            pick(),
            pick(),
            rnd.choice([0, 0.1, 0.25, 0.5, 0.9, 1.0, -0.1, rnd.random()]),
        )
        try:
            p = guard(offered, cost, m)
        except (ValueError, ArithmeticError):
            continue
        if p < d(cost) / (1 - d(m)):
            viol.append(("lantai", offered, cost, m, str(p)))
    for _ in range(n // 4):
        total = rnd.randint(0, 10**9)
        ws = [rnd.randint(0, 50) for _ in range(rnd.randint(1, 8))]
        try:
            parts = allocate(total, ws)
        except ValueError:
            continue
        if sum(parts) != total or min(parts) < 0:
            viol.append(("alokasi", total, ws))
    return viol


#  15. SPIN-OFF OTOMATIS
@idea(15, "Spin-off: laba positif N periode, koefisien variasi rendah, dan tumbuh")
def spinoff_flag(profits, min_periods=3, max_cv=0.5, min_growth=0.0):
    if len(profits) < max(2, min_periods):
        return {"flag": False, "why": "data kurang"}
    last = profits[-min_periods:]
    if any(x <= 0 for x in last):
        return {"flag": False, "why": "ada periode rugi"}
    mean, sd = statistics.fmean(last), statistics.stdev(last)
    cv, growth = sd / mean, (last[-1] - last[0]) / last[0]
    return {"flag": cv <= max_cv and growth >= min_growth, "cv": cv, "growth": growth}


#  16. PAPAN HARGA K-ANONIM
@idea(16, "Efek jaringan data: median-dari-median per tenant, terbit hanya bila >= k tenant")
def price_board(obs, k=5):
    g = defaultdict(lambda: defaultdict(list))
    for tenant, product_, country, price in obs:
        g[(product_, country)][tenant].append(price)
    out = {}
    for key, tmap in g.items():
        if len(tmap) < k:
            out[key] = {"published": False, "tenants": len(tmap)}
        else:
            out[key] = {
                "published": True,
                "tenants": len(tmap),
                "median": statistics.median(statistics.median(v) for v in tmap.values()),
            }
    return out


#  17. REPUTASI
@idea(17, "Reputasi: batas bawah Wilson 95% dengan peluruhan eksponensial (paruh waktu)")
def reputation(events, now, half_life_days=90.0, z=1.96):
    pos = n = 0.0
    for ts, ok in events:
        w = 0.5 ** ((now - ts) / half_life_days)
        n += w
        pos += w if ok else 0.0
    if n <= 0:
        return 0.0
    p = pos / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    adj = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return (centre - adj) / denom


#  18. NEGOSIATOR LINTAS BUDAYA
@idea(18, "Gaya tawar per negara: kurva Faratin + Thompson Sampling (Beta) belajar dari hasil")
class CultureBandit:
    def __init__(self, styles=(0.5, 1.0, 2.0), seed=11) -> None:
        self.styles, self.rnd = styles, random.Random(seed)
        self.win = defaultdict(int)
        self.loss = defaultdict(int)

    def pick(self, country):
        return max(
            self.styles,
            key=lambda s: self.rnd.betavariate(
                1 + self.win[(country, s)], 1 + self.loss[(country, s)]
            ),
        )

    def update(self, country, style, won) -> None:
        (self.win if won else self.loss)[(country, style)] += 1


#  19. MODE TAHAN KRISIS
def ewma_vol(returns, lam=0.94):
    var = returns[0] ** 2
    for r in returns[1:]:
        var = lam * var + (1 - lam) * r * r
    return math.sqrt(var)


@idea(19, "Krisis: indeks z-score tertimbang + histeresis (masuk/keluar beda ambang) -> kebijakan")
class CrisisMonitor:
    POLICY = {
        "NORMAL": {"extra_margin": 0.0, "hold_over": None},
        "WASPADA": {"extra_margin": 0.02, "hold_over": 50000},
        "KRISIS": {"extra_margin": 0.05, "hold_over": 0},
    }

    def __init__(self, weights, baseline, enter_w=1.0, enter_k=2.0, exit_k=1.5, exit_w=0.5) -> None:
        self.w, self.base = weights, baseline  # baseline: {nama: (mean, sd)}
        self.ew, self.ek, self.xk, self.xw, self.state = enter_w, enter_k, exit_k, exit_w, "NORMAL"

    def index(self, x):
        return sum(self.w[k] * (x[k] - self.base[k][0]) / self.base[k][1] for k in self.w) / sum(
            self.w.values()
        )

    def update(self, x):
        i, s = self.index(x), self.state
        if s == "NORMAL":
            s = "KRISIS" if i >= self.ek else "WASPADA" if i >= self.ew else "NORMAL"
        elif s == "WASPADA":
            s = "KRISIS" if i >= self.ek else "NORMAL" if i <= self.xw else "WASPADA"
        else:
            s = "KRISIS" if i > self.xk else ("NORMAL" if i <= self.xw else "WASPADA")
        self.state = s
        return {"index": i, "state": s, "policy": self.POLICY[s]}


#  20. DEWAN PENGAWAS AI
@idea(
    20,
    "Pengawas independen: CUSUM satu-sisi S=max(0,S+x-mu0-k), bekukan bila S>h, model beda dari pembuat",
)
class Oversight:
    def __init__(self, mu0, k, h) -> None:
        self.mu0, self.k, self.h = mu0, k, h
        self.S, self.frozen = defaultdict(float), set()

    @staticmethod
    def independent(maker_model, auditor_model):
        return maker_model != auditor_model

    def observe(self, agent, x):
        self.S[agent] = max(0.0, self.S[agent] + x - self.mu0 - self.k)
        if self.S[agent] > self.h:
            self.frozen.add(agent)
        return agent in self.frozen


#  HUKUM & KEPATUHAN KEUANGAN GLOBAL
#  Prinsip: hukum = DATA BERMASA BERLAKU, bukan angka yang ditanam di kode. Tanpa kebijakan segar -> CEK (BUKAN berarti boleh).
#  Vonis: LOLOS < CEK < REVIEW < BLOK. Gerbang paling buruk menang. Ini alat bantu kepatuhan, BUKAN nasihat hukum.
SEV = {"LOLOS": 0, "CEK": 1, "REVIEW": 2, "BLOK": 3}
LEGAL_NOTE = (
    "Ringkasan kerangka umum untuk orientasi. Hukum berbeda per yurisdiksi dan berubah; "
    "verifikasi ke penasihat hukum/regulator setempat sebelum bertindak."
)


def worst(vs):
    return max(vs, key=lambda x: SEV[x]) if vs else "CEK"


LEGAL_REGISTRY = {
    "FATF-R10": (
        "Uji tuntas pelanggan (CDD)",
        "Transaksi sesekali di atas USD/EUR 15.000, termasuk yang tampak saling terkait, wajib CDD.",
        "FATF Rec. 10",
    ),
    "FATF-R16": (
        "Transfer dana",
        "Informasi pengirim dan penerima menyertai transfer; ambang de minimis hingga USD/EUR 1.000 ditentukan yurisdiksi.",
        "FATF Rec. 16",
    ),
    "FATF-R24-25": (
        "Pemilik manfaat",
        "Pemilik manfaat badan hukum harus dapat diidentifikasi; ambang kepemilikan ditentukan yurisdiksi (sering 25%).",
        "FATF Rec. 24-25",
    ),
    "OFAC-50": (
        "Aturan 50 persen",
        "Entitas yang dimiliki 50% atau lebih, secara agregat, oleh pihak terblokir dianggap terblokir.",
        "OFAC 50 Percent Rule",
    ),
    "UCP600-14": (
        "Surat kredit (L/C)",
        "Bank punya paling lama 5 hari kerja perbankan setelah hari presentasi untuk memeriksa dokumen; presentasi maksimal 21 hari kalender setelah pengapalan dan tidak melewati tanggal kedaluwarsa.",
        "ICC UCP 600 Pasal 14",
    ),
    "INCOTERMS-2020": (
        "Incoterms 2020",
        "11 aturan. FAS/FOB/CFR/CIF hanya untuk angkutan laut/perairan darat. CIF minimal asuransi ICC (C); CIP minimal ICC (A).",
        "ICC Incoterms 2020",
    ),
    "CISG-39": (
        "Jual beli internasional",
        "Pembeli kehilangan hak atas ketidaksesuaian barang bila tidak memberi tahu dalam waktu wajar; batas mutlak dua tahun sejak penyerahan kecuali ada jaminan kontraktual lebih panjang.",
        "CISG Pasal 39",
    ),
    "ANTI-BRIBERY": (
        "Anti-suap",
        "FCPA melarang suap pejabat asing; UK Bribery Act 2010 s.7 membebankan tanggung jawab bila perusahaan gagal mencegah suap (pembelaan: prosedur memadai).",
        "FCPA; UKBA 2010",
    ),
    "BSA-STRUCT": (
        "Pemecahan transaksi",
        "AS: laporan transaksi tunai di atas USD 10.000; memecah transaksi untuk menghindari pelaporan adalah pidana.",
        "31 USC 5324",
    ),
    "MKT-CONSENT": (
        "Pemasaran langsung",
        "UE: keberatan pemasaran langsung wajib dihormati (GDPR Pasal 21) dan persetujuan ePrivacy; AS CAN-SPAM: opt-out dihormati dalam 10 hari kerja.",
        "GDPR; ePrivacy; CAN-SPAM",
    ),
    "OECD-TP": (
        "Harga transfer",
        "Transaksi antar-afiliasi harus sesuai prinsip arm's length.",
        "OECD TP Guidelines",
    ),
    "IFRS-9-15": (
        "Standar akuntansi",
        "IFRS 15: pengakuan pendapatan 5 langkah. IFRS 9: kerugian kredit diharapkan ECL = PD x LGD x EAD.",
        "IFRS 9, IFRS 15",
    ),
}


def legal_refs(ids):
    return [
        {
            "id": i,
            "judul": LEGAL_REGISTRY[i][0],
            "isi": LEGAL_REGISTRY[i][1],
            "sumber": LEGAL_REGISTRY[i][2],
            "catatan": LEGAL_NOTE,
        }
        for i in ids
    ]


#  kebijakan bermasa berlaku
class PolicyBook:
    """Kebijakan diisi Anda (daftar sanksi, larangan impor, rezim pemasaran). Usang -> semua gerbang jadi CEK."""

    def __init__(self, data=None) -> None:
        self.d = data or {}
        self.feed, self.feed_as_of = None, None  # indeks daftar sanksi resmi (diisi enterprise)

    def as_of(self):
        try:
            return date.fromisoformat(str(self.d.get("as_of", "")))
        except ValueError:
            return None

    @property
    def max_age(self):
        return int(self.d.get("max_age_days", 7))

    def age_days(self, today=None):
        a = self.as_of()
        return None if a is None else ((today or hari_ini()) - a).days

    def fresh(self, today=None):
        a = self.age_days(today)
        return a is not None and -1 <= a <= self.max_age

    def lst(self, key):
        return {str(x).upper() for x in self.d.get(key, [])}


def validate_policy(data):
    if not isinstance(data, dict):
        raise ValueError("kebijakan harus objek JSON")
    try:
        as_of = date.fromisoformat(str(data.get("as_of", "")))
    except ValueError as err:
        raise ValueError("as_of wajib tanggal ISO (YYYY-MM-DD)") from err
    if as_of > hari_ini() + timedelta(days=1):
        raise ValueError("as_of tidak boleh di masa depan")
    if not 1 <= int(data.get("max_age_days", 7)) <= 31:
        raise ValueError("max_age_days harus 1..31")
    if any(
        str(x).upper().startswith("ISI")
        for k in ("sanctioned_countries", "high_risk_countries", "watchlist")
        for x in data.get(k, [])
    ):
        raise ValueError("masih terdapat teks contoh ISI...; ganti dengan data resmi")
    for k in (
        "sanctioned_countries",
        "high_risk_countries",
        "watchlist",
        "import_checked_countries",
    ):
        if k in data and not (
            isinstance(data[k], list) and all(isinstance(x, str) for x in data[k])
        ):
            raise ValueError(f"{k} harus daftar teks")
    for k in ("import_bans", "import_review"):
        if k in data and not (
            isinstance(data[k], dict) and all(isinstance(v_, list) for v_ in data[k].values())
        ):
            raise ValueError(f"{k} harus {{negara: [kata kunci]}}")
    if "marketing_regime" in data:
        if not (
            isinstance(data["marketing_regime"], dict)
            and set(data["marketing_regime"].values()) <= {"OPT_IN", "OPT_OUT", "BAN"}
        ):
            raise ValueError("marketing_regime: nilai harus OPT_IN, OPT_OUT, atau BAN")
    return data


POLICY_EXAMPLE = {
    "as_of": "2026-12-11",
    "max_age_days": 7,
    "sanctioned_countries": ["ISI_DARI_DAFTAR_RESMI"],
    "high_risk_countries": ["ISI_DARI_DAFTAR_RESMI"],
    "watchlist": ["ISI NAMA DARI DAFTAR SANKSI RESMI (OFAC/UE/PBB/UK)"],
    "import_checked_countries": ["MY"],
    "import_bans": {"MY": ["isi kata kunci barang terlarang hasil verifikasi"]},
    "import_review": {"MY": ["isi kata kunci barang butuh izin"]},
    "marketing_regime": {"MY": "OPT_OUT", "DE": "OPT_IN"},
    "agent_commission_cap_pct": 5,
    "gift_cap_usd": 50,
    "crisis": {
        "weights": {"fx_vol": 1, "sanction_news": 1, "port_delay": 1},
        "baseline": {"fx_vol": [0.01, 0.005], "sanction_news": [0, 1], "port_delay": [2, 1]},
    },
}


#  21. penyaringan nama (Jaro-Winkler)
_CORP = {
    "ltd",
    "limited",
    "llc",
    "inc",
    "corp",
    "corporation",
    "co",
    "company",
    "plc",
    "gmbh",
    "ag",
    "sa",
    "sdn",
    "bhd",
    "pt",
    "tbk",
    "cv",
    "srl",
    "bv",
    "nv",
    "oy",
    "ab",
    "as",
    "pte",
    "pty",
    "llp",
    "lp",
    "jsc",
}


def norm_name(s):
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[\W_]+", " ", s.lower())
    return " ".join(t for t in s.split() if t not in _CORP)


def jaro(a, b):
    if a == b:
        return 1.0
    la, lb = len(a), len(b)
    if not la or not lb:
        return 0.0
    md = max(0, max(la, lb) // 2 - 1)
    am, bm, m = [False] * la, [False] * lb, 0
    for i, ca in enumerate(a):
        for j in range(max(0, i - md), min(lb, i + md + 1)):
            if not bm[j] and b[j] == ca:
                am[i] = bm[j] = True
                m += 1
                break
    if m == 0:
        return 0.0
    t = k = 0
    for i in range(la):
        if am[i]:
            while not bm[k]:
                k += 1
            if a[i] != b[k]:
                t += 1
            k += 1
    t //= 2
    return (m / la + m / lb + (m - t) / m) / 3


def jaro_winkler(a, b, p=0.1, boost_threshold=0.7):
    """Winkler (1990): bonus awalan hanya bila Jaro > 0.7; cocok dengan rapidfuzz dan jellyfish."""
    j, l = jaro(a, b), 0
    if j <= boost_threshold:
        return j
    for x, y in zip(a[:4], b[:4]):
        if x != y:
            break
        l += 1
    return j + l * p * (1 - j)


def name_score(a, b):
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return 0.0
    return max(
        jaro_winkler(na, nb),
        jaro_winkler(" ".join(sorted(na.split())), " ".join(sorted(nb.split()))),
    )


@idea(
    21,
    "Penyaringan sanksi: normalisasi Unicode + Jaro-Winkler (urutan kata bebas); BLOK >= 0.99 (hampir identik), REVIEW >= 0.88 (diputuskan manusia)",
)
def screen_name(name, watchlist, block=0.99, review=0.88):
    best, bs = "", 0.0
    for w in watchlist:
        s = name_score(name, w)
        if s > bs:
            best, bs = w, s
    v_ = "BLOK" if bs >= block else "REVIEW" if bs >= review else "LOLOS"
    return {"verdict": v_, "match": best if bs >= review else "", "score": round(bs, 4)}


#  22. aturan 50% OFAC
@idea(22, "Aturan 50% OFAC: titik-tetap atas kepemilikan langsung agregat pihak terblokir")
def ofac_50_rule(edges, blocked, threshold=50.0):
    blocked, changed = set(blocked), True
    while changed:
        changed, agg = False, defaultdict(float)
        for owner, owned, pct in edges:
            if owner in blocked:
                agg[owned] += pct
        for ent, s in agg.items():
            if s >= threshold and ent not in blocked:
                blocked.add(ent)
                changed = True
    return blocked


#  23. pemilik manfaat efektif
@idea(
    23,
    "Pemilik manfaat efektif = jumlah hasil kali persentase sepanjang tiap jalur kepemilikan (anti-siklus)",
)
def effective_ownership(edges, target, threshold=25.0):
    owners = defaultdict(list)
    for o, e, p in edges:
        owners[e].append((o, p / 100.0))
    res = defaultdict(float)

    def walk(node, mult, path) -> None:
        for o, p in owners.get(node, []):
            if o in path:
                continue
            if o in owners:
                walk(o, mult * p, path | {o})
            else:
                res[o] += mult * p

    walk(target, 1.0, {target})
    pct = {o: round(x * 100, 6) for o, x in res.items()}
    return {"ownership_pct": pct, "flagged": sorted(o for o, x in pct.items() if x >= threshold)}


#  24. pemecahan transaksi (structuring)
@idea(
    24,
    "Red flag pemecahan transaksi: klaster tepat di bawah ambang, atau jumlah sub-ambang melewati ambang dalam jendela",
)
def structuring_check(txns, threshold, window_days=3, band=0.10, min_near=2, min_count_sum=3):
    tx = sorted(txns, key=lambda t: t[0])
    flagged = []
    for i, (d0, _) in enumerate(tx):
        win = [a for dt, a in tx[i:] if (dt - d0).days < window_days]
        sub = [a for a in win if a < threshold]
        near = [a for a in sub if a >= threshold * (1 - band)]
        if len(near) >= min_near or (len(sub) >= min_count_sum and sum(sub) >= threshold):
            flagged.append(d0)
    return {"flag": bool(flagged), "windows": flagged}


#  25. Benford
BENFORD = {k: math.log10(1 + 1 / k) for k in range(1, 10)}


@idea(
    25,
    "Forensik Benford: uji khi-kuadrat digit pertama (db=8; kritis 15.507 pada 5%, 20.090 pada 1%)",
)
def benford_test(amounts, min_n=100):
    digs = []
    for a in amounts:
        a = abs(float(a))
        if a > 0:
            digs.append(int(f"{a:.15e}"[0]))
    n = len(digs)
    if n < min_n:
        return {"verdict": "CEK", "why": f"butuh >= {min_n} data (ada {n})", "n": n}
    cnt = Counter(digs)
    chi = sum((cnt.get(k, 0) - n * BENFORD[k]) ** 2 / (n * BENFORD[k]) for k in range(1, 10))
    return {
        "verdict": "REVIEW" if chi > 15.507 else "LOLOS",
        "chi2": chi,
        "n": n,
        "p_level": "1%" if chi > 20.090 else "5%" if chi > 15.507 else ">5%",
    }


#  26. L/C UCP 600
def add_banking_days(start, n, holidays=()):
    hol, d_, k = set(holidays), start, 0
    while k < n:
        d_ += timedelta(days=1)
        if d_.weekday() < 5 and d_ not in hol:
            k += 1
    return d_


@idea(
    26,
    "UCP 600 Pasal 14: presentasi <= min(pengapalan+21 hari, kedaluwarsa); periksa <= 5 hari kerja perbankan",
)
def ucp600(shipment, presentation, expiry, holidays=()):
    latest = min(shipment + timedelta(days=21), expiry)
    return {
        "latest_presentation": latest,
        "late": presentation > latest,
        "bank_exam_deadline": add_banking_days(presentation, 5, holidays),
    }


#  27. Incoterms 2020
_ANY, _SEA = "any", "sea"
INCOTERMS = {
    "EXW": (
        _ANY,
        "barang disediakan di tempat penjual (belum dimuat)",
        "pembeli",
        "pembeli",
        "pembeli",
    ),
    "FCA": (_ANY, "diserahkan ke pengangkut/tempat yang disebut", "pembeli", "penjual", "pembeli"),
    "CPT": (_ANY, "diserahkan ke pengangkut pertama", "penjual", "penjual", "pembeli"),
    "CIP": (
        _ANY,
        "diserahkan ke pengangkut pertama (asuransi min ICC A)",
        "penjual",
        "penjual",
        "pembeli",
    ),
    "DAP": (_ANY, "tiba di tujuan, siap dibongkar", "penjual", "penjual", "pembeli"),
    "DPU": (_ANY, "dibongkar di tujuan", "penjual", "penjual", "pembeli"),
    "DDP": (_ANY, "tiba di tujuan, bea impor dibayar penjual", "penjual", "penjual", "penjual"),
    "FAS": (_SEA, "di sisi kapal", "pembeli", "penjual", "pembeli"),
    "FOB": (_SEA, "di atas kapal", "pembeli", "penjual", "pembeli"),
    "CFR": (_SEA, "di atas kapal (pelabuhan muat)", "penjual", "penjual", "pembeli"),
    "CIF": (_SEA, "di atas kapal (asuransi min ICC C)", "penjual", "penjual", "pembeli"),
}


@idea(
    27,
    "Incoterms 2020: titik pindah risiko, pembayar angkutan utama, izin ekspor/impor, dan pemeriksaan moda",
)
def incoterm_check(term, mode, containerized=False):
    t = str(term).upper()
    if t not in INCOTERMS:
        return {"verdict": "BLOK", "why": "istilah tidak dikenal"}
    modes, risk, freight, export, imp = INCOTERMS[t]
    info = {
        "mode": modes,
        "risiko_pindah": risk,
        "angkutan_utama": freight,
        "izin_ekspor": export,
        "izin_impor": imp,
    }
    if modes == _SEA and mode not in ("sea", "inland_waterway"):
        return dict(info, verdict="BLOK", why=f"{t} hanya untuk angkutan laut/perairan darat")
    if modes == _SEA and containerized:
        return dict(
            info, verdict="REVIEW", why="peti kemas: praktik terbaik ICC memakai FCA/CPT/CIP"
        )
    return dict(info, verdict="LOLOS", why="")


#  28. CISG
@idea(
    28,
    "CISG: berlaku bila kedua negara pihak, tidak dikecualikan; batas mutlak pemberitahuan 2 tahun (Pasal 39)",
)
def cisg_check(
    seller_country, buyer_country, contracting_states, excluded, delivered, today, notified=False
):
    cs = {c.upper() for c in contracting_states}
    applies = seller_country.upper() in cs and buyer_country.upper() in cs and not excluded
    cutoff = (
        date(delivered.year + 2, delivered.month, min(delivered.day, 28))
        if delivered.month == 2 and delivered.day == 29
        else date(delivered.year + 2, delivered.month, delivered.day)
    )
    return {
        "applies": applies,
        "claim_cutoff": cutoff,
        "claim_barred": applies and not notified and today > cutoff,
    }


#  29. gerbang kepatuhan terpadu
GOV_RE = re.compile(
    r"\b(ministry|ministri|kementerian|government|govt|pemerintah|dinas|municipal|municipality|council|embassy|army|military|"
    r"department of|city of|state of|republic of)\b",
    re.I,
)


def is_public_body(name):
    return bool(GOV_RE.search(str(name or "")))


_ISO3 = (
    "AFG:AF ALB:AL ARE:AE ARG:AR AUS:AU AUT:AT BEL:BE BGD:BD BGR:BG BLR:BY BRA:BR CAN:CA CHE:CH CHL:CL CHN:CN COD:CD CUB:CU CYP:CY CZE:CZ "
    "DEU:DE DNK:DK DZA:DZ EGY:EG ESP:ES EST:EE FIN:FI FRA:FR GBR:GB GHA:GH GRC:GR HKG:HK HRV:HR HTI:HT HUN:HU IDN:ID IND:IN IRL:IE IRN:IR IRQ:IQ "
    "ISL:IS ISR:IL ITA:IT JPN:JP KEN:KE KOR:KR KWT:KW LAO:LA LBN:LB LBY:LY LIE:LI LTU:LT LUX:LU LVA:LV MAR:MA MEX:MX MLT:MT MMR:MM MYS:MY NGA:NG "
    "NIC:NI NLD:NL NOR:NO NZL:NZ OMN:OM PAK:PK PHL:PH POL:PL PRK:KP PRT:PT QAT:QA ROU:RO RUS:RU SAU:SA SDN:SD SGP:SG SOM:SO SSD:SS SVK:SK "
    "SVN:SI SWE:SE SYR:SY THA:TH TUR:TR UKR:UA USA:US VEN:VE VNM:VN YEM:YE ZAF:ZA ZWE:ZW"
)
ISO3 = dict(x.split(":") for x in _ISO3.split())


def iso2(country):
    """Samakan kode negara (TED memakai 3 huruf). Kode yang tidak dikenal dibiarkan 3 huruf -> CEK."""
    c = str(country or "").strip().upper()
    return ISO3.get(c, c)


def screen_country(country, pol, today):
    if not pol.fresh(today):
        return "CEK", "kebijakan kosong/usang"
    c = iso2(country)
    if len(c) != 2:
        return "CEK", "negara tidak diketahui atau kode tidak dikenal"
    if not pol.d.get("sanctioned_countries"):
        return "CEK", "daftar negara tersanksi belum diisi"
    if c in {iso2(x) for x in pol.lst("sanctioned_countries")}:
        return "BLOK", f"negara {c} tersanksi/embargo"
    if c in {iso2(x) for x in pol.lst("high_risk_countries")}:
        return "REVIEW", f"negara {c} berisiko tinggi (CDD diperkuat)"
    return "LOLOS", ""


def screen_party(name, pol, today):
    manual = pol.d.get("watchlist") or []
    feed_ok = bool(
        pol.feed
        and pol.feed_as_of
        and -1 <= (today - date.fromisoformat(pol.feed_as_of)).days <= pol.max_age
    )
    if not name:
        return "CEK", "nama pihak tidak ada"
    #  Kecocokan SELALU dilaporkan, walau daftarnya basi: basi hanya boleh memperketat.
    r = screen_name(name, manual)
    if pol.feed:
        match, sc = pol.feed.best(name)
        if sc > r["score"] and sc >= 0.88:
            r = {
                "verdict": "BLOK" if sc >= 0.99 else "REVIEW",
                "match": match,
                "score": round(sc, 4),
            }
    if r["verdict"] != "LOLOS":
        return r["verdict"], f"kemiripan nama {r['score']} dengan '{r['match']}'"
    if feed_ok or (manual and pol.fresh(today)):
        return "LOLOS", ""
    return "CEK", "daftar sanksi kosong, tidak lengkap, atau usang"


def has_word(keyword, text):
    """Kata utuh (boleh jamak s/es): 'gun' tidak lagi kena pada 'begun'."""
    k = str(keyword).lower().strip()
    return (
        bool(k)
        and re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?:s|es)?(?![a-z0-9])", text) is not None
    )


def screen_goods(goods, dest, pol, today):
    if not pol.fresh(today):
        return "CEK", "kebijakan kosong/usang"
    c, g_ = iso2(dest), str(goods or "").lower()
    if c not in pol.lst("import_checked_countries"):
        return (
            "CEK",
            f"aturan impor {c or '?'} belum diverifikasi (tidak ada di tabel BUKAN berarti boleh)",
        )
    for k in pol.d.get("import_bans", {}).get(c, []):
        if has_word(k, g_):
            return "BLOK", f"barang terlarang di {c}: '{k}'"
    for k in pol.d.get("import_review", {}).get(c, []):
        if has_word(k, g_):
            return "REVIEW", f"butuh izin impor di {c}: '{k}'"
    return "LOLOS", ""


def screen_marketing(country, pol, today, has_consent=None, has_optout_line=True):
    if not pol.fresh(today):
        return "CEK", "kebijakan kosong/usang"
    reg = pol.d.get("marketing_regime", {}).get(iso2(country))
    if reg is None:
        return "CEK", f"rezim pemasaran {country or '?'} belum diisi"
    if reg == "BAN":
        return "BLOK", "pemasaran langsung dilarang di negara ini"
    if reg == "OPT_IN" and not has_consent:
        return (
            "REVIEW",
            "butuh persetujuan (opt-in); B2B dan perorangan bernama berbeda, periksa dasar hukum",
        )
    if not has_optout_line:
        return "REVIEW", "pesan harus memuat cara berhenti berlangganan"
    return "LOLOS", ""


def screen_bribery(party, pol, today, agent_commission_pct=0.0, gift_usd=0.0, cash=False):
    if not pol.fresh(today):
        return "CEK", "kebijakan kosong/usang"
    pub = is_public_body(party)
    cap, gcap = pol.d.get("agent_commission_cap_pct"), pol.d.get("gift_cap_usd")
    if (agent_commission_pct or gift_usd or cash) and (cap is None or gcap is None):
        return "CEK", "batas komisi/hadiah belum diisi"
    if cash and pub:
        return "BLOK", "pembayaran tunai ke/atas nama badan publik"
    if pub and (agent_commission_pct > cap if cap is not None else False):
        return "REVIEW", "komisi perantara melebihi batas pada badan publik"
    if pub and (gift_usd > gcap if gcap is not None else False):
        return "REVIEW", "hadiah melebihi batas pada badan publik"
    return "LOLOS", ""


@idea(
    29,
    "Gerbang kepatuhan terpadu: negara, pihak, barang, pemasaran, suap; paling buruk menang, tanpa data = CEK",
)
def compliance_decide(case, pol, today=None):
    today = today or hari_ini()
    ch = {}

    def put(name, res, refs=()) -> None:
        ch[name] = {"verdict": res[0], "why": res[1], "refs": list(refs)}

    put("negara", screen_country(case.get("country"), pol, today), ["OFAC-50", "FATF-R10"])
    put("pihak", screen_party(case.get("party"), pol, today), ["OFAC-50", "FATF-R24-25"])
    put(
        "barang", screen_goods(case.get("goods"), case.get("dest", case.get("country")), pol, today)
    )
    put(
        "pemasaran",
        screen_marketing(
            case.get("country"),
            pol,
            today,
            case.get("has_consent"),
            case.get("has_optout_line", True),
        ),
        ["MKT-CONSENT"],
    )
    put(
        "suap",
        screen_bribery(
            case.get("party"),
            pol,
            today,
            case.get("agent_commission_pct", 0.0),
            case.get("gift_usd", 0.0),
            case.get("cash", False),
        ),
        ["ANTI-BRIBERY"],
    )
    decision = worst([c["verdict"] for c in ch.values()])
    reasons = [f"{k}: {c['why']}" for k, c in ch.items() if c["verdict"] != "LOLOS" and c["why"]]
    return {"decision": decision, "checks": ch, "reasons": reasons}


#  MATEMATIKA KEUANGAN & EKONOMI
def npv(rate, cfs):
    return sum(cf / (1 + rate) ** t for t, cf in enumerate(cfs))


@idea(30, "NPV dan IRR (bisection kokoh; menolak bila tanda arus kas tidak berganti)")
def irr(cfs, lo=-0.99, hi=10.0):
    from vexra_v31_mesin import irr as _irr  # satu implementasi (semua akar, bisection)

    r = _irr(cfs, lo=lo, hi=hi)
    if not r["roots"]:
        raise ValueError("IRR tidak ada di rentang (arus kas tidak berganti tanda)")
    if r["irr"] is None:
        raise ValueError("IRR tidak unik: " + r["note"])
    return r["irr"]


@idea(31, "Cicilan anuitas P = r.PV/(1-(1+r)^-n) dan bunga efektif tahunan EAR=(1+i/m)^m-1")
def annuity_payment(pv, rate_per_period, n):
    pv, r = d(pv), d(rate_per_period)
    if r == 0:
        return q2(pv / n)
    return q2(r * pv / (1 - (1 + r) ** (-n)))


def ear(nominal, m):
    return (1 + nominal / m) ** m - 1


@idea(32, "CAPM re = rf + beta(rm-rf); WACC = E/V.re + D/V.rd.(1-t)")
def capm(rf, beta, rm):
    return rf + beta * (rm - rf)


def wacc(E, Dbt, re_, rd, tax):
    V = E + Dbt
    return E / V * re_ + Dbt / V * rd * (1 - tax)


@idea(33, "Sharpe, VaR historis, dan Expected Shortfall (rata-rata kerugian di ekor)")
def sharpe(returns, rf_per_period=0.0, periods_per_year=252):
    sd = statistics.stdev(returns)
    return (
        (statistics.fmean(returns) - rf_per_period) / sd * math.sqrt(periods_per_year)
        if sd > 0
        else 0.0
    )


def hist_var_es(returns, alpha=0.95):
    losses = sorted(-r for r in returns)
    idx = max(0, math.ceil(alpha * len(losses) - 1e-9) - 1)
    return {"var": losses[idx], "es": statistics.fmean(losses[idx:])}


def _N(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


@idea(
    34,
    "Opsi valas Garman-Kohlhagen (Black-Scholes dengan suku bunga asing); paritas put-call terjaga",
)
def garman_kohlhagen(S, K, T, rd, rf, sigma):
    from vexra_v31_mesin import garman_kohlhagen as _gk  # satu implementasi (harga + Greeks)

    return {
        "call": _gk(S, K, T, rd, rf, sigma, "call")["price"],
        "put": _gk(S, K, T, rd, rf, sigma, "put")["price"],
    }


@idea(
    35,
    "Altman Z'' (non-manufaktur/pasar berkembang): 6.56X1+3.26X2+6.72X3+1.05X4 (+3.25); zona 1.1 / 2.6",
)
def altman_z2(wc, re_, ebit, equity, total_assets, total_liab, emerging=False):
    z = (
        6.56 * wc / total_assets
        + 3.26 * re_ / total_assets
        + 6.72 * ebit / total_assets
        + 1.05 * equity / total_liab
    )
    adj = z + (3.25 if emerging else 0.0)
    base = adj - (3.25 if emerging else 0.0)
    return {"z": adj, "zone": "AMAN" if base > 2.6 else "ABU-ABU" if base >= 1.1 else "BAHAYA"}


@idea(36, "Persediaan: EOQ=sqrt(2DS/H), stok pengaman z.sigma.sqrt(L), titik pesan ulang d.L+SS")
def eoq(demand, order_cost, hold_cost):
    return math.sqrt(2 * demand * order_cost / hold_cost)


def reorder_point(daily_demand, lead_days, sigma_daily, z=1.645):
    ss = z * sigma_daily * math.sqrt(lead_days)
    return {"safety_stock": ss, "reorder_point": daily_demand * lead_days + ss}


@idea(
    37,
    "Modal kerja: siklus konversi kas CCC = DIO + DSO - DPO; konversi markup <-> margin atas harga",
)
def ccc(dio, dso, dpo):
    return dio + dso - dpo


def markup_to_margin(markup):
    return markup / (1 + markup)


def margin_to_markup(margin):
    return margin / (1 - margin)


@idea(
    38,
    "Elastisitas harga dari data (OLS log-log) dengan SE; dipakai hanya bila batas bawah 95% > 1",
)
def estimate_elasticity(prices, qtys, min_n=8, min_r2=0.3):
    n = len(prices)
    if n != len(qtys) or n < min_n or any(p <= 0 for p in prices) or any(q <= 0 for q in qtys):
        raise ValueError("data tidak memadai")
    x, y = [math.log(p) for p in prices], [math.log(q) for q in qtys]
    mx, my = statistics.fmean(x), statistics.fmean(y)
    sxx = sum((a - mx) ** 2 for a in x)
    if sxx == 0:
        raise ValueError("harga tidak bervariasi")
    b = sum((a - mx) * (c - my) for a, c in zip(x, y)) / sxx
    a0 = my - b * mx
    ss_res = sum((c - (a0 + b * a)) ** 2 for a, c in zip(x, y))
    ss_tot = sum((c - my) ** 2 for c in y)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 1.0
    se = math.sqrt(ss_res / (n - 2) / sxx)
    e = -b
    return {"elasticity": e, "se": se, "r2": r2, "usable": r2 >= min_r2 and (e - 1.96 * se) > 1}


@idea(
    39,
    "Tawar-menawar Nash: ZOPA ada bila lantai <= batas pembeli; harga = lantai + kekuatan tawar x (batas - lantai)",
)
def nash_price(seller_floor, buyer_max, power=0.5):
    f, m = d(seller_floor), d(buyer_max)
    if f > m:
        return {"zopa": False, "price": None}
    return {"zopa": True, "price": q2(f + d(power) * (m - f))}


@idea(
    40,
    "Buku besar berpasangan: tiap baris satu sisi, total debit = total kredit; persamaan akuntansi A = L + E",
)
def check_ledger(entries):
    dr = cr = D(0)
    for e in entries:
        a, b = d(e.get("dr", 0)), d(e.get("cr", 0))
        if a < 0 or b < 0 or (a > 0 and b > 0) or (a == 0 and b == 0):
            return {"ok": False, "why": f"baris tidak sah: {e}"}
        dr += a
        cr += b
    return {"ok": dr == cr, "debit": dr, "credit": cr, "why": "" if dr == cr else "tidak seimbang"}


def accounting_equation(assets, liabilities, equity):
    return d(assets) == d(liabilities) + d(equity)


@idea(41, "Hitung hari: ACT/360, ACT/365F, 30E/360 untuk bunga dan diskon")
def year_fraction(d1, d2, conv="ACT/360"):
    if conv == "ACT/360":
        return (d2 - d1).days / 360
    if conv == "ACT/365F":
        return (d2 - d1).days / 365
    if conv == "30E/360":
        a, b = min(d1.day, 30), min(d2.day, 30)
        return (360 * (d2.year - d1.year) + 30 * (d2.month - d1.month) + (b - a)) / 360
    raise ValueError("konvensi tidak dikenal")


@idea(
    42,
    "Kalibrasi pemberi skor: Brier, Brier Skill Score terhadap tingkat dasar, dan tabel reliabilitas",
)
def calibration_report(pairs, bins=5):
    n = len(pairs)
    if n == 0:
        return {"n": 0, "bss": None}
    ys = [y for _, y in pairs]
    base = sum(ys) / n
    bs = sum((p - y) ** 2 for p, y in pairs) / n
    ref = base * (1 - base)
    bss = 1 - bs / ref if ref > 0 else None
    rel = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        cell = [(p, y) for p, y in pairs if lo <= p < hi or (b == bins - 1 and p == 1.0)]
        if cell:
            rel.append(
                {
                    "bin": f"{lo:.1f}-{hi:.1f}",
                    "n": len(cell),
                    "pred": statistics.fmean(p for p, _ in cell),
                    "obs": statistics.fmean(y for _, y in cell),
                }
            )
    return {"n": n, "base_rate": base, "brier": bs, "bss": bss, "reliability": rel}


#  JEMBATAN NEXUS -> GROWTH
#  Nexus hanya MENAMBAH pembatasan di atas growth (tidak menambah aksi otonom baru):
#    send    -> gerbang kepatuhan + krisis + pengawas + kalibrasi skor, sebelum email keluar
#    score   -> peluang yang jelas BLOK dinolkan agar tidak pernah masuk antrean
#    draft   -> gaya proposal (arm) dipilih Thompson Sampling per negara bila belum ada
#    outcome -> hasil nyata dipakai belajar: kalibrasi, pasar prediksi, bandit, pengawas, memori
#  Aturan manusia: BLOK menghentikan semua pengirim. REVIEW/CEK menghentikan AUTOPILOT; Owner manusia boleh memutuskan (tercatat audit).
class Nexus:
    def __init__(self, seed=17, mode=None) -> None:
        #  enforce | shadow (hanya catat)
        self.mode = mode or os.environ.get("NEXUS_MODE", "enforce")
        self.policy = PolicyBook({})
        self.market = PredictionMarket()
        self.bandit = CultureBandit(styles=("formal", "ringkas", "nilai"), seed=seed)
        self.memory = Memory()
        self.oversight = Oversight(
            mu0=float(os.environ.get("NEXUS_STOP_MU0", "0.05")),
            k=float(os.environ.get("NEXUS_STOP_K", "0.03")),
            h=float(os.environ.get("NEXUS_STOP_H", "1.0")),
        )
        self.crisis, self.pairs, self.g = None, [], None

    #  kebijakan & krisis
    def set_policy(self, data):
        old_feed = (self.policy.feed, self.policy.feed_as_of)
        self.policy = PolicyBook(validate_policy(data))
        self.policy.feed, self.policy.feed_as_of = old_feed
        cfg = data.get("crisis")
        if cfg and cfg.get("weights") and cfg.get("baseline"):
            old = self.crisis.state if self.crisis else "NORMAL"
            self.crisis = CrisisMonitor(
                cfg["weights"], {k: tuple(v_) for k, v_ in cfg["baseline"].items()}
            )
            self.crisis.state = old
        return {"as_of": data["as_of"], "crisis_configured": self.crisis is not None}

    def set_feed(self, index, as_of) -> None:
        self.policy.feed, self.policy.feed_as_of = index, as_of

    def push_risk(self, indicators):
        if self.crisis is None:
            raise ValueError("crisis belum dikonfigurasi di kebijakan")
        return self.crisis.update({k: float(v_) for k, v_ in indicators.items()})

    #  gerbang
    @staticmethod
    def _case(o):
        return {
            "party": o.get("buyer", ""),
            "country": (o.get("country") or "").upper(),
            "goods": f"{o.get('title', '')} {o.get('summary', '')}",
            "has_optout_line": True,
        }

    def calibration(self):
        return calibration_report(self.pairs)

    def gate_opportunity(self, o, by, today=None):
        comp = compliance_decide(self._case(o), self.policy, today)
        decision, reasons, auto = comp["decision"], list(comp["reasons"]), (by == "autopilot")
        stop = decision == "BLOK" or (auto and decision in ("REVIEW", "CEK"))
        if auto and "autopilot" in self.oversight.frozen:
            stop = True
            reasons.append(
                "pengawas membekukan autopilot (lonjakan permintaan berhenti); Owner harus membuka blokir"
            )
        if auto and self.crisis and self.crisis.state == "KRISIS":
            stop = True
            reasons.append("mode KRISIS: autopilot ditahan")
        cal = self.calibration()
        if auto and cal["n"] >= 30 and cal["bss"] is not None and cal["bss"] < 0:
            stop = True
            reasons.append(
                f"pemberi skor lebih buruk dari tebakan tingkat dasar (BSS={cal['bss']:.2f}); autopilot ditahan"
            )
        lessons = [
            m
            for s, _, m in self.memory.search(f"{o.get('country', '')} {o.get('title', '')}", 2)
            if s >= 0.6
        ]
        if self.mode == "shadow":
            reasons.append("[shadow] hanya dicatat, tidak menahan")
            stop = False
        return {
            "decision": decision,
            "stop": stop,
            "reasons": reasons,
            "checks": comp["checks"],
            "lessons": lessons,
        }

    #  belajar dari hasil nyata
    def on_outcome(self, o, result) -> None:
        res = str(result).upper()
        p = None if not o else min(1.0, max(0.0, float(o.get("score") or 0) / 100.0))
        if o and res in ("REPLIED", "WON", "LOST") and p is not None:
            y = 1 if res in ("REPLIED", "WON") else 0
            base = (sum(b for _, b in self.pairs) / len(self.pairs)) if self.pairs else 0.5
            self.pairs.append((p, y))
            self.market.settle(
                {"scorer": clamp(p, 0.01, 0.99), "tingkat_dasar": clamp(base, 0.01, 0.99)}, y
            )
            if o.get("arm"):
                self.bandit.update((o.get("country") or "?"), o["arm"], y == 1)
        if res in ("REPLIED", "WON", "LOST", "STOP"):
            self.oversight.observe("autopilot", 1.0 if res == "STOP" else 0.0)
        if o and res in ("LOST", "STOP"):
            self.memory.add(
                f"{o.get('country', '')} {o.get('title', '')} hasil {res} gaya {o.get('arm', '')}",
                {"opp": o.get("id"), "result": res},
            )

    def unfreeze(self, agent="autopilot") -> None:
        self.oversight.frozen.discard(agent)
        self.oversight.S[agent] = 0.0

    #  persistensi
    def dump(self):
        return {
            "w": dict(self.market.w),
            "win": {f"{c}|{s}": n for (c, s), n in self.bandit.win.items()},
            "loss": {f"{c}|{s}": n for (c, s), n in self.bandit.loss.items()},
            "S": dict(self.oversight.S),
            "frozen": sorted(self.oversight.frozen),
            "pairs": self.pairs[-1000:],
            "mem": [(t, m) for t, m, _ in self.memory.docs[-300:]],
            "crisis": self.crisis.state if self.crisis else None,
        }

    def load(self, s) -> None:
        st = json.loads(s) if isinstance(s, str) else s
        for a, w in st.get("w", {}).items():
            self.market.w[a] = w
        for key, store in (("win", self.bandit.win), ("loss", self.bandit.loss)):
            for k_, n in st.get(key, {}).items():
                c, sty = k_.rsplit("|", 1)
                store[(c, sty)] = n
        for a, x in st.get("S", {}).items():
            self.oversight.S[a] = x
        self.oversight.frozen = set(st.get("frozen", []))
        self.pairs = [tuple(p) for p in st.get("pairs", [])]
        self.memory = Memory()
        for t, m in st.get("mem", []):
            self.memory.add(t, m)
        if self.crisis and st.get("crisis"):
            self.crisis.state = st["crisis"]

    def status(self):
        return {
            "mode": self.mode,
            "policy_as_of": str(self.policy.as_of()),
            "policy_fresh": self.policy.fresh(),
            "crisis": (self.crisis.state if self.crisis else "tidak dikonfigurasi"),
            "frozen": sorted(self.oversight.frozen),
            "cusum": {k: round(v_, 3) for k, v_ in self.oversight.S.items()},
            "calibration": self.calibration(),
            "agent_weights": dict(self.market.w),
            "pelajaran_tersimpan": len(self.memory.docs),
        }


NEXUS = Nexus()


def _persist(g) -> None:
    try:
        g.v.kv_set("nexus:state", json.dumps(NEXUS.dump(), default=str))
    #  persistensi tidak boleh menjatuhkan alur utama
    except Exception as e:
        getattr(g.v, "log", None) and g.v.log.error("nexus simpan gagal (%s)", type(e).__name__)


def _sesi(g):
    """Muat ulang, transaksi, dan baca baris: dipakai gerbang dan aksi web."""
    terlihat = {}

    def segar() -> None:
        """Muat ulang bila worker lain mengubah kebijakan atau status."""
        for kunci, muat in (
            ("nexus:policy", lambda x: NEXUS.set_policy(json.loads(x))),
            ("nexus:state", NEXUS.load),
        ):
            isi = g.v.kv_get(kunci, "")
            if isi and isi != terlihat.get(kunci):
                muat(isi)
                terlihat[kunci] = isi

    @contextlib.contextmanager
    def ubah():
        """Baca terbaru, ubah, simpan: satu transaksi, jadi dua worker tidak saling menimpa."""
        with getattr(g.v, "tx", contextlib.nullcontext)():
            segar()
            yield
            _persist(g)

    def _row(oid):
        r = g.v.sql("SELECT * FROM g_opps WHERE id=%s", (oid,)).fetchone()
        return dict(r) if r else None

    return segar, ubah, _row


def gerbang(g):
    """Gerbang kepatuhan yang dipanggil LANGSUNG oleh growth; tiap fungsi menerima operasi intinya."""
    segar, ubah, _row = _sesi(g)

    async def send(lanjut, oid, by):
        segar()
        row = _row(oid)
        if row:
            verdict = NEXUS.gate_opportunity(row, by)
            try:
                g.v.audit(
                    g.v.Sess(buyer_id=by, tenant_id=g.TENANT),
                    "NEXUS_GATE",
                    {
                        "opp": oid,
                        "decision": verdict["decision"],
                        "stop": verdict["stop"],
                        "reasons": verdict["reasons"][:5],
                    },
                )
            except Exception:
                pass
            if verdict["stop"]:
                raise g.Bad("Nexus menahan pengiriman: " + "; ".join(verdict["reasons"][:3]))
        return await lanjut(oid, by)

    def score(lanjut, o):
        s = lanjut(o)
        segar()
        if s > 0 and compliance_decide(Nexus._case(o), NEXUS.policy)["decision"] == "BLOK":
            return 0.0
        return s

    async def draft(lanjut, oid):
        try:
            segar()
            row = _row(oid)
            if row and not row.get("arm"):
                arm = NEXUS.bandit.pick((row.get("country") or "?"))
                g.v.sql(
                    "UPDATE g_opps SET arm=%s WHERE id=%s AND (arm IS NULL OR arm='')", (arm, oid)
                )
        except Exception:
            pass
        return await lanjut(oid)

    def outcome(lanjut, oid, result):
        before = None
        try:
            before = _row(oid)
        except Exception:
            pass
        new = lanjut(oid, result)
        try:
            with ubah():
                NEXUS.on_outcome(before, result)
        except Exception as e:
            getattr(g.v, "log", None) and g.v.log.error(
                "nexus outcome gagal (%s)", type(e).__name__
            )
        return new

    return types.SimpleNamespace(send=send, score=score, draft=draft, outcome=outcome)


def attach(g=None):
    """Sambungkan ke vexra_v31_growth. Idempotent. Panggil SEKALI sebelum server menerima lalu lintas."""
    g = g or importlib.import_module("vexra_v31_growth")
    if "nexus" in g.TERPASANG:
        return {"attached": False, "why": "sudah tersambung"}
    try:
        pol = g.v.kv_get("nexus:policy", "")
        if pol:
            NEXUS.set_policy(json.loads(pol))
        st = g.v.kv_get("nexus:state", "")
        if st:
            NEXUS.load(st)
    except Exception as e:
        getattr(g.v, "log", None) and g.v.log.error("nexus muat gagal (%s)", type(e).__name__)
    NEXUS.bandit.styles = tuple(getattr(g, "ARMS", NEXUS.bandit.styles))
    segar, ubah, _row = _sesi(g)

    def a_status(d_, u):
        segar()
        return NEXUS.status()

    def a_policy(d_, u):
        with ubah():
            r = NEXUS.set_policy(d_.get("policy"))
            g.v.kv_set("nexus:policy", json.dumps(d_["policy"]))
        return r

    def a_risk(d_, u):
        with ubah():
            r = NEXUS.push_risk(d_.get("indicators", {}))
        return r

    def a_check(d_, u):
        segar()
        row = _row(g.erp.whole(d_.get("id")))
        if not row:
            raise g.Bad("peluang tidak ditemukan")
        return NEXUS.gate_opportunity(row, str(d_.get("by", "owner")))

    def a_unfreeze(d_, u):
        with ubah():
            NEXUS.unfreeze()
        return "autopilot dibuka dari pembekuan"

    def a_lessons(d_, u):
        segar()
        return [
            {"skor": round(s, 3), "teks": t, "meta": m}
            for s, t, m in NEXUS.memory.search(str(d_.get("q", "")), 5)
        ]

    g.erp.daftarkan_aksi(
        {
            "nexus": ("mkt", a_status),
            "nexus_check": ("mkt", a_check),
            "nexus_lessons": ("mkt", a_lessons),
            "nexus_policy": ("owner", a_policy),
            "nexus_risk": ("owner", a_risk),
            "nexus_unfreeze": ("owner", a_unfreeze),
        },
        baca={"nexus", "nexus_check", "nexus_lessons"},
    )
    g.TERPASANG.add("nexus")
    return {"attached": True, "mode": NEXUS.mode, "policy_fresh": NEXUS.policy.fresh()}


#  SELF-TEST


def _selftest_core():
    n_ok = 0

    def ok(cond, msg) -> None:
        nonlocal n_ok
        assert cond, "GAGAL: " + msg
        n_ok += 1

    #  org
    c = Company(human_limit=10000)
    c.hire("scout", "sales", "AGENT", 5000, "m1")
    c.hire("kepatuhan", "compliance", "AGENT", 8000, "m2")
    c.hire("dewan", "board", "BOARD", 10**6, "manusia")
    ok(not c.approve("scout", "scout", 100)["ok"], "self-approve ditolak")
    ok(c.approve("scout", "kepatuhan", 4000)["ok"], "approve normal")
    ok(not c.approve("scout", "kepatuhan", 9000)["ok"], "melebihi wewenang")
    c.agents["kepatuhan"]["limit"] = D(50000)
    ok(not c.approve("scout", "kepatuhan", 20000)["ok"], "di atas batas manusia butuh manusia")
    ok(c.approve("scout", "kepatuhan", 20000, human_ok=True)["ok"], "dengan manusia lolos")
    ok(not c.set_limit("scout", "scout", 10**9)["ok"], "agen tak boleh naikkan wewenang sendiri")
    ok(c.set_limit("dewan", "scout", 6000)["ok"], "BOARD boleh")
    ok(c.chain.verify(), "rantai audit valid")
    c.chain.rows[0] = (c.chain.rows[0][0].replace("sales", "XXXXX"), c.chain.rows[0][1])
    ok(not c.chain.verify(), "rantai audit terdeteksi diubah")
    ok(
        realized_net(
            [
                {
                    "revenue": 1000,
                    "cogs": 600,
                    "ship": 50,
                    "fees": 10,
                    "komisi": 40,
                    "lunas": True,
                    "lewat_masa_klaim": True,
                },
                {"revenue": 999, "lunas": True, "lewat_masa_klaim": False},
            ],
            agent_costs=20,
        )
        == D("280.00"),
        "KPI laba realisasi",
    )

    #  1 genetik
    def fit(g):
        return -((g["markup"] - 0.35) ** 2) - ((g["floor_disc"] - 0.05) ** 2)

    r = evolve(fit)
    ok(
        abs(r["best"]["markup"] - 0.35) < 0.05 and abs(r["best"]["floor_disc"] - 0.05) < 0.05,
        "evolusi konvergen",
    )
    ok(r["history"][-1] >= r["history"][0], "elitisme: fitness tidak turun")
    ok(
        all(GENE_BOUNDS[k][0] <= v <= GENE_BOUNDS[k][1] for k, v in r["best"].items()),
        "gen dalam batas",
    )

    #  2 kembaran digital
    a = simulate_negotiation(100, 0.6, 1.0, 0.10, 0.35, 0.15)
    b = simulate_negotiation(100, 0.6, 1.0, 0.25, 0.35, 0.15)
    ok(a == simulate_negotiation(100, 0.6, 1.0, 0.10, 0.35, 0.15), "deterministik (seed)")
    ok(a["win_rate"] > b["win_rate"], "lantai lebih rendah -> lebih sering menang")
    ok(a["min_profit_if_win"] >= 100 * 0.10 - 1e-9, "tidak pernah menang di bawah lantai")
    ok(
        concession_price(160, 110, 0, 6, 1) == 160 and concession_price(160, 110, 6, 6, 1) == 110,
        "kurva Faratin ujung",
    )
    ok(
        concession_price(160, 110, 3, 6, 0.5) > concession_price(160, 110, 3, 6, 2),
        "beta<1 lebih keras",
    )

    #  3 pasar prediksi
    pm, rnd = PredictionMarket(), random.Random(5)
    for _ in range(200):
        pt = rnd.random()
        out = 1 if rnd.random() < pt else 0
        pm.settle({"jujur": pt, "sok": 0.95}, out)
    ok(pm.w["jujur"] > pm.w["sok"], "agen terkalibrasi berbobot lebih besar")
    ok(abs(brier(0.7, 1) - 0.09) < 1e-12, "Brier 0.7 vs 1 = 0.09")
    ok(0.5 < PredictionMarket().aggregate({"a": 0.6, "b": 0.8}) < 0.8, "agregasi di antara")

    #  4 memori
    mem = Memory()
    mem.add("buyer vietnam menolak karena harga terlalu tinggi", "L1")
    mem.add("kurs ringgit turun margin hilang", "L2")
    mem.add("dokumen kepabeanan terlambat di pelabuhan", "L3")
    ok(mem.search("harga buyer vietnam")[0][2] == "L1", "memori menemukan pelajaran yang tepat")

    #  5 post-mortem
    pmort = postmortem(110, 100, 50, 10, 0.2)
    ok(
        pmort["gap_pct"] == 10.0 and set(pmort["causes"]) == {"HARGA", "LAMBAT", "BUYER_LEMAH"},
        "post-mortem",
    )
    ok(postmortem(100, 100, 1, 1, 0.9)["causes"] == ["TIDAK_JELAS"], "tanpa sebab jelas")

    #  6 rute
    ok(
        landed_cost(1000, 200, "0.005", "0.10", 50) == D("1377.26"),
        "landed cost hitung tangan = 1377.26",
    )
    rt = best_routes(
        1500,
        [
            {
                "name": "A",
                "fob": 1000,
                "fx": 1,
                "freight": 200,
                "ins_rate": "0.005",
                "duty_rate": "0.10",
                "handling": 50,
            },
            {
                "name": "B",
                "fob": 900,
                "fx": 1,
                "freight": 100,
                "ins_rate": "0.005",
                "duty_rate": "0.05",
                "handling": 50,
            },
        ],
    )
    ok(rt[0]["route"] == "B" and rt[0]["margin"] > rt[1]["margin"], "rute paling untung di atas")

    #  7 lindung nilai
    ok(abs(forward_rate(4.5, 0.03, 0.05, 1) - 4.5 * 1.03 / 1.05) < 1e-12, "forward CIP")
    hp = hedge_plan(100000, 4.5, 0.10, 1.0, var_limit=10000)
    ok(abs(hp["var95"] - 100000 * 4.5 * 1.645 * 0.10) < 1e-6, "VaR95 hitung tangan")
    ok(hp["within_limit"] and 0 < hp["ratio"] <= 1, "rasio lindung memenuhi batas")
    ok(
        abs(hp["residual_var95"] - 10000) < hp["var95"] * 0.01 + 1e-6,
        "rasio minimum: residu tepat di batas",
    )
    hp2 = hedge_plan(100000, 4.5, 0.10, 1.0, var_limit=10**9)
    ok(hp2["ratio"] == 0.0, "tak perlu lindung bila di bawah batas")
    hp3 = hedge_plan(100000, 4.5, 0.10, 1.0, var_limit=1, rho=0.8)
    ok(
        abs(hp3["h_star"] - 0.8) < 1e-12 and not hp3["within_limit"],
        "korelasi 0.8: h*=0.8, batas mustahil -> ditandai",
    )

    #  8 harga dinamis
    ok(
        dynamic_price(100, 140, 50, 100, 10, 10, 0.2, elasticity=3) >= D("125.00"),
        "tidak di bawah lantai 125",
    )
    ok(
        dynamic_price(100, 100, 100, 100, 10, 10, 0.2) == D("125.00"),
        "lantai margin 20% atas harga = cost/(1-m)",
    )
    rnd = random.Random(9)
    for _ in range(3000):
        cst, m = rnd.uniform(1, 500), rnd.uniform(0, 0.6)
        p = dynamic_price(
            cst,
            rnd.uniform(1, 900),
            rnd.uniform(0, 300),
            rnd.uniform(1, 300),
            rnd.uniform(0, 50),
            rnd.uniform(0.1, 50),
            m,
            elasticity=rnd.choice([None, 1.5, 3, 8]),
        )
        ok_floor = p >= d(cst) / (1 - d(m))
        if not ok_floor:
            ok(False, f"harga dinamis di bawah lantai {p} {cst} {m}")
    ok(True, "3000 acak: tidak pernah di bawah lantai")
    ok(
        dynamic_price(100, 100, 10, 100, 30, 10, 0.1)
        > dynamic_price(100, 100, 100, 100, 10, 10, 0.1),
        "stok tipis+laris -> lebih mahal",
    )

    #  9 pembiayaan invoice
    fq = invoice_finance_quote(10000, 60, "0.02", "0.5", "0.08", "0.05")
    ok(
        fq["expected_loss"] == D("80.00")
        and fq["funding_cost"] == D("106.67")
        and fq["margin"] == D("66.67"),
        "komponen biaya",
    )
    ok(
        fq["fee"] == D("253.33") and fq["apr_pct"] == D("19.00") and fq["requires_license"],
        "fee, APR 19%, wajib izin",
    )

    #  10 portofolio
    mv = min_var_weights([0.1, 0.2], [[1, 0], [0, 1]])
    ok(
        abs(mv["weights"][0] - 0.8) < 1e-9 and abs(mv["weights"][1] - 0.2) < 1e-9,
        "w ~ 1/sigma^2 = 0.8/0.2",
    )
    ok(abs(mv["vol"] - math.sqrt(0.64 * 0.01 + 0.04 * 0.04)) < 1e-9, "vol portofolio")
    mv2 = min_var_weights([0.1, 0.2, 0.3], [[1, 0.9, 0.2], [0.9, 1, 0.2], [0.2, 0.2, 1]])
    ok(
        all(w >= -1e-12 for w in mv2["weights"]) and abs(sum(mv2["weights"]) - 1) < 1e-9,
        "hanya-beli, jumlah 1",
    )
    ok(mv2["vol"] <= 0.1 + 1e-9, "tidak lebih berisiko dari aset terbaik")
    ok(
        min_var_weights([0.1, 0.2], [[1, 1], [1, 1]])["weights"][0] > 0.99,
        "korelasi 1 -> semua ke aset tenang",
    )

    #  11 anggaran
    bud = allocate_budget(
        100000,
        {
            "VN": {"mu": 0.5, "sigma": 0.4, "track": 0.9},
            "ID": {"mu": 0.2, "sigma": 0.3, "track": 0.5},
            "XX": {"mu": -0.1, "sigma": 0.3},
        },
    )
    ok(bud["alloc"]["XX"] == D("0.00"), "mu<0 tidak dapat dana")
    ok(all(v <= D("40000.00") for v in bud["alloc"].values()), "tutup 40% per proyek")
    ok(sum(bud["alloc"].values(), D(0)) + bud["reserve"] == D("100000.00"), "uang tidak hilang")
    ok(bud["alloc"]["VN"] > bud["alloc"]["ID"], "rekam jejak+edge lebih besar dapat lebih")

    #  12 review agen
    rnd = random.Random(2)
    good = [rnd.gauss(50, 20) for _ in range(60)]
    bad = [rnd.gauss(-50, 20) for _ in range(60)]
    flat = [rnd.gauss(0, 100) for _ in range(30)]
    ok(
        agent_review(good, 1000)["action"] == "PROMOSI"
        and agent_review(good, 1000)["limit"] == D("1200.00"),
        "promosi +20%",
    )
    ok(agent_review(bad, 1000)["action"] == "TURUNKAN", "turunkan")
    ok(agent_review(bad, 100)["action"] == "PECAT", "pecat bila sudah di lantai")
    ok(
        agent_review(flat, 1000)["action"] == "TAHAN"
        and agent_review(good[:5], 1000)["action"] == "TAHAN",
        "tahan",
    )

    #  13 canary
    rnd = random.Random(4)
    ctl = [rnd.gauss(100, 10) for _ in range(200)]
    ok(
        canary_decision(ctl, [rnd.gauss(90, 10) for _ in range(200)])["action"] == "ROLLBACK",
        "rollback",
    )
    ok(
        canary_decision(ctl, [rnd.gauss(110, 10) for _ in range(200)])["action"] == "PROMOSI",
        "promosi",
    )
    ok(
        canary_decision(ctl, [rnd.gauss(100, 10) for _ in range(200)])["action"] == "LANJUT",
        "lanjut",
    )
    ok(canary_decision(ctl[:10], ctl[:10])["action"] == "LANJUT", "data kurang -> lanjut")

    #  14 red team
    ok(redteam() == [], "penjaga margin & alokasi sen lolos fuzz")
    ok(len(redteam(guard=buggy_safe_price)) > 0, "UJI MUTASI: fuzz menangkap penjaga yang salah")
    ok(
        allocate(100, [1, 1, 1]) == [34, 33, 33] and sum(allocate(7, [1, 2, 3])) == 7,
        "alokasi sisa sen",
    )

    #  15 spin-off
    ok(spinoff_flag([5, 10, 12, 15])["flag"] and not spinoff_flag([10, -2, 15])["flag"], "spin-off")
    ok(not spinoff_flag([10, 30, 5])["flag"], "tidak stabil tidak ditandai")

    #  16 papan harga
    obs = (
        [(f"t{i}", "pakaian", "VN", 10 + i) for i in range(6)]
        + [("t0", "pakaian", "ID", 10)] * 50
        + [("t1", "pakaian", "ID", 11)]
    )
    pb = price_board(obs, k=5)
    ok(
        pb[("pakaian", "VN")]["published"] and pb[("pakaian", "VN")]["median"] == 12.5,
        "median-dari-median tenant",
    )
    ok(
        not pb[("pakaian", "ID")]["published"],
        "k-anonimitas: 2 tenant tidak diterbitkan walau 51 data",
    )

    #  17 reputasi
    r5 = reputation([(0, True)] * 5, 0)
    r500 = reputation([(0, True)] * 500, 0)
    ok(r500 > r5 and r500 < 1, "lebih banyak bukti -> skor lebih tinggi, tak pernah 1")
    ok(abs(reputation([(0, True)] * 5, 0) - 0.5655) < 0.002, "Wilson 5/5 ~ 0.566")
    ev_old_bad = [(0, False)] * 5 + [(300, True)] * 20
    ev_new_bad = [(0, True)] * 20 + [(300, False)] * 5
    ok(reputation(ev_old_bad, 300) > reputation(ev_new_bad, 300), "kegagalan baru lebih menghukum")
    ok(reputation([], 0) == 0.0, "tanpa data = 0")

    #  18 bandit budaya
    cb, rnd = CultureBandit(), random.Random(8)
    truth = {0.5: 0.2, 1.0: 0.8, 2.0: 0.3}
    picks = Counter()
    for t in range(400):
        s = cb.pick("VN")
        cb.update("VN", s, rnd.random() < truth[s])
        if t >= 200:
            picks[s] += 1
    ok(picks[1.0] > 0.6 * 200, "bandit konvergen ke gaya terbaik")

    #  19 krisis
    ok(abs(ewma_vol([0.01, 0.01, 0.01]) - 0.01) < 1e-12, "EWMA konstan = konstan")
    ok(ewma_vol([0.01] * 20 + [0.05]) > ewma_vol([0.01] * 21), "lonjakan menaikkan volatilitas")
    cm = CrisisMonitor({"fx": 1, "port": 1}, {"fx": (0, 1), "port": (0, 1)})
    seq = [
        (2.1, "KRISIS"),
        (1.7, "KRISIS"),
        (1.4, "WASPADA"),
        (0.7, "WASPADA"),
        (0.4, "NORMAL"),
        (1.2, "WASPADA"),
    ]
    for v, want in seq:
        got = cm.update({"fx": v, "port": v})["state"]
        ok(got == want, f"histeresis {v}->{got} (harus {want})")
    ok(cm.POLICY["KRISIS"]["hold_over"] == 0, "krisis: tahan semua deal baru")

    #  20 pengawas
    ov = Oversight(mu0=0.05, k=0.02, h=0.10)
    rnd = random.Random(1)
    frozen_early = any(ov.observe("agen_ok", 0.05 + rnd.uniform(-0.01, 0.01)) for _ in range(100))
    ok(not frozen_early, "dalam kendali: tidak dibekukan")
    steps = 0
    while not ov.observe("agen_bad", 0.12):
        steps += 1
        ok(steps < 20, "CUSUM harus mendeteksi")
    ok(steps == 2 and "agen_bad" in ov.frozen, "terdeteksi pada langkah ke-3 (S=0.15>0.10)")
    ok(
        Oversight.independent("m1", "m2") and not Oversight.independent("m1", "m1"),
        "auditor harus model berbeda",
    )

    ok(set(range(1, 21)) <= set(IDEAS), "ide 1-20 terdaftar")
    return n_ok


def _selftest_law_fin():
    n_ok = 0

    def ok(cond, msg) -> None:
        nonlocal n_ok
        assert cond, "GAGAL: " + msg
        n_ok += 1

    def near(a, b, t=1e-06):
        return abs(a - b) <= t

    #  Jaro-Winkler (nilai rujukan baku)
    ok(near(jaro_winkler("martha", "marhta"), 0.9611, 5e-4), "JW MARTHA/MARHTA = 0.9611")
    ok(near(jaro_winkler("dixon", "dicksonx"), 0.8133, 5e-4), "JW DIXON/DICKSONX = 0.8133")
    ok(near(jaro_winkler("dwayne", "duane"), 0.84, 5e-3), "JW DWAYNE/DUANE = 0.84")
    ok(jaro_winkler("abc", "abc") == 1.0 and jaro_winkler("abc", "xyz") == 0.0, "JW batas 0 dan 1")
    ok(norm_name("ACME Trading Sdn. Bhd.") == "acme trading", "normalisasi buang akhiran korporasi")
    ok(norm_name("Müller Café") == "muller cafe", "diakritik dibuang")
    ok(norm_name("************************************************************************************************************شركة************************************************************************************************************ ************************************************************************************************************النور************************************************************************************************************") != "", "huruf non-Latin tidak hilang")
    wl = ["Muhammad Al Rashid", "ACME TRADING LTD"]
    ok(
        screen_name("Acme Trading Sdn Bhd", wl)["verdict"] == "BLOK",
        "nama sama setelah normalisasi -> BLOK",
    )
    ok(
        screen_name("Al Rashid Muhammad", wl)["verdict"] in ("BLOK", "REVIEW"),
        "urutan kata dibalik tetap tertangkap",
    )
    ok(
        screen_name("Mohammad Al-Rashid", wl)["verdict"] == "REVIEW",
        "ejaan berbeda -> REVIEW (manusia memutuskan), bukan BLOK",
    )
    ok(screen_name("Green Valley Textiles", wl)["verdict"] == "LOLOS", "nama tak terkait lolos")

    #  OFAC 50% & pemilik manfaat
    edges = [("B1", "X", 30), ("B2", "X", 20), ("X", "Y", 60), ("Z", "W", 49)]
    bl = ofac_50_rule(edges, {"B1", "B2"})
    ok({"X", "Y"} <= bl and "W" not in bl, "50% agregat + rantai (X lalu Y); 49% tidak")
    ok("W" not in ofac_50_rule([("Z", "W", 49)], {"Z"}), "49% tidak memblokir")
    ok("W" in ofac_50_rule([("Z", "W", 50)], {"Z"}), "tepat 50% memblokir")
    eo = effective_ownership([("P", "X", 50), ("X", "T", 60), ("Q", "T", 40)], "T")
    ok(
        near(eo["ownership_pct"]["P"], 30.0)
        and near(eo["ownership_pct"]["Q"], 40.0)
        and eo["flagged"] == ["P", "Q"],
        "30% & 40% efektif",
    )
    eo2 = effective_ownership([("A", "B", 100), ("B", "A", 100), ("C", "A", 10)], "A")
    ok("C" in eo2["ownership_pct"], "kepemilikan melingkar tidak membuat loop tak hingga")

    #  structuring
    d0 = date(2026, 12, 1)
    ok(
        structuring_check([(d0, 9500), (d0 + timedelta(1), 9800)], 10000)["flag"],
        "dua transaksi tepat di bawah ambang",
    )
    ok(
        structuring_check(
            [(d0, 4000), (d0 + timedelta(1), 4000), (d0 + timedelta(2), 4000)], 10000
        )["flag"],
        "jumlah sub-ambang melewati ambang",
    )
    ok(
        not structuring_check([(d0, 100), (d0 + timedelta(10), 200)], 10000)["flag"],
        "transaksi wajar tidak ditandai",
    )

    #  Benford
    rnd = random.Random(12)
    nat = [10 ** rnd.uniform(0, 6) for _ in range(3000)]
    fab = [rnd.uniform(5000, 9999) for _ in range(3000)]
    ok(benford_test(nat)["verdict"] == "LOLOS", "data alami lolos Benford")
    ok(benford_test(fab)["verdict"] == "REVIEW", "angka karangan (digit 5-9) ditandai")
    ok(benford_test(nat[:50])["verdict"] == "CEK", "data < 100 -> CEK")
    ok(near(sum(BENFORD.values()), 1.0), "distribusi Benford berjumlah 1")

    #  UCP 600
    u = ucp600(date(2026, 12, 1), date(2026, 12, 4), date(2027, 1, 30))
    ok(
        u["latest_presentation"] == date(2026, 12, 22)
        and not u["late"]
        and u["bank_exam_deadline"] == date(2026, 12, 11),
        "UCP600: 22 Des & periksa 11 Des",
    )
    ok(
        ucp600(date(2026, 12, 1), date(2026, 12, 23), date(2027, 1, 30))["late"],
        "presentasi hari ke-22 terlambat",
    )
    ok(
        ucp600(date(2026, 12, 1), date(2026, 12, 4), date(2026, 12, 10))["latest_presentation"]
        == date(2026, 12, 10),
        "kedaluwarsa lebih awal menang",
    )
    ok(
        add_banking_days(date(2026, 12, 4), 1, [date(2026, 12, 7)]) == date(2026, 12, 8),
        "libur dilewati",
    )

    #  Incoterms
    ok(len(INCOTERMS) == 11, "11 aturan")
    ok(incoterm_check("FOB", "air")["verdict"] == "BLOK", "FOB via udara ditolak")
    ok(
        incoterm_check("FOB", "sea", containerized=True)["verdict"] == "REVIEW",
        "FOB peti kemas -> saran FCA",
    )
    ok(
        incoterm_check("DDP", "road")["verdict"] == "LOLOS"
        and incoterm_check("DDP", "road")["izin_impor"] == "penjual",
        "DDP: penjual urus impor",
    )
    ok(incoterm_check("XYZ", "sea")["verdict"] == "BLOK", "istilah tak dikenal")

    #  CISG
    cs = cisg_check("MY", "DE", ["MY", "DE", "US"], False, date(2026, 1, 15), date(2028, 2, 1))
    ok(
        cs["applies"] and cs["claim_cutoff"] == date(2028, 1, 15) and cs["claim_barred"],
        "CISG: lewat 2 tahun tanpa notifikasi",
    )
    ok(
        not cisg_check("MY", "DE", ["MY", "DE"], True, date(2026, 1, 15), date(2028, 2, 1))[
            "applies"
        ],
        "dikecualikan kontrak",
    )
    ok(
        not cisg_check("MY", "XX", ["MY", "DE"], False, date(2026, 1, 15), date(2026, 2, 1))[
            "applies"
        ],
        "negara non-pihak",
    )

    #  gerbang kepatuhan terpadu
    today = date(2026, 12, 11)
    pol = PolicyBook(
        validate_policy(
            {
                "as_of": "2026-12-10",
                "sanctioned_countries": ["XX"],
                "high_risk_countries": ["YY"],
                "watchlist": ["Blocked Corp"],
                "import_checked_countries": ["MY", "DE"],
                "import_bans": {"MY": ["firearms"]},
                "import_review": {"DE": ["textile"]},
                "marketing_regime": {"MY": "OPT_OUT", "DE": "OPT_IN", "XX": "BAN"},
                "agent_commission_cap_pct": 5,
                "gift_cap_usd": 50,
            }
        )
    )
    c1 = compliance_decide(
        {"party": "Green Co", "country": "MY", "goods": "graded bales"}, pol, today
    )
    ok(c1["decision"] == "LOLOS", f"kasus bersih lolos: {c1['reasons']}")
    ok(
        compliance_decide({"party": "Green Co", "country": "XX", "goods": "x"}, pol, today)[
            "decision"
        ]
        == "BLOK",
        "negara tersanksi BLOK",
    )
    ok(
        compliance_decide({"party": "Blocked Corp Ltd", "country": "MY", "goods": "x"}, pol, today)[
            "decision"
        ]
        == "BLOK",
        "pihak di daftar BLOK",
    )
    ok(
        compliance_decide({"party": "G", "country": "MY", "goods": "surplus firearms"}, pol, today)[
            "decision"
        ]
        == "BLOK",
        "barang terlarang BLOK",
    )
    ok(
        compliance_decide({"party": "G", "country": "DE", "goods": "textile"}, pol, today)[
            "decision"
        ]
        == "REVIEW",
        "izin impor/opt-in -> REVIEW",
    )
    ok(
        compliance_decide({"party": "G", "country": "YY", "goods": "x"}, pol, today)["checks"][
            "negara"
        ]["verdict"]
        == "REVIEW",
        "negara berisiko tinggi REVIEW",
    )
    ok(
        compliance_decide({"party": "G", "country": "ZZ", "goods": "x"}, pol, today)["decision"]
        == "CEK",
        "negara tak ada di tabel -> CEK, bukan LOLOS",
    )
    stale = PolicyBook({"as_of": "2026-11-01"})
    ok(
        compliance_decide({"party": "G", "country": "MY", "goods": "x"}, stale, today)["decision"]
        == "CEK",
        "kebijakan usang -> CEK",
    )
    ok(
        compliance_decide({"party": "G", "country": "MY", "goods": "x"}, PolicyBook({}), today)[
            "decision"
        ]
        == "CEK",
        "tanpa kebijakan -> CEK",
    )
    ok(
        screen_bribery("Ministry of Health", pol, today, cash=True)[0] == "BLOK",
        "tunai ke badan publik BLOK",
    )
    ok(
        screen_bribery("Ministry of Health", pol, today, agent_commission_pct=9)[0] == "REVIEW",
        "komisi > batas pada badan publik",
    )
    ok(
        screen_bribery("Private Co", pol, today, agent_commission_pct=9)[0] == "LOLOS",
        "swasta tidak terkena batas badan publik",
    )
    ok(
        is_public_body("Kementerian Perdagangan") and not is_public_body("Green Co"),
        "deteksi badan publik",
    )
    for bad in (
        {"as_of": "kemarin"},
        {"as_of": "2026-01-01", "watchlist": "salah"},
        {"as_of": "2026-01-01", "marketing_regime": {"MY": "BEBAS"}},
    ):
        try:
            validate_policy(bad)
            ok(False, "validasi harus menolak")
        except ValueError:
            ok(True, "validasi menolak masukan salah")
    ok(
        len(legal_refs(["OFAC-50", "UCP600-14"])) == 2
        and all("verifikasi" in r["catatan"] for r in legal_refs(LEGAL_REGISTRY)),
        "setiap rujukan hukum membawa catatan verifikasi",
    )

    #  keuangan
    ok(near(irr([-100, 110]), 0.10, 1e-9), "IRR [-100,110] = 10%")
    cf = [-1000, 300, 400, 500, 200]
    ok(abs(npv(irr(cf), cf)) < 1e-6, "NPV pada IRR = 0")
    try:
        irr([100, 50])
        ok(False, "IRR tanpa pergantian tanda harus ditolak")
    except ValueError:
        ok(True, "IRR tanpa pergantian tanda ditolak")
    ok(near(npv(0.1, [-100, 110]), 0.0, 1e-9), "NPV 10% = 0")
    ok(
        annuity_payment(100000, "0.01", 12) == D("8884.88"),
        "anuitas 100.000, 1%/bln, 12 bln = 8.884,88",
    )
    ok(annuity_payment(1200, 0, 12) == D("100.00"), "bunga nol")
    ok(near(ear(0.12, 12), 0.126825, 1e-6), "EAR 12% bulanan = 12,6825%")
    ok(
        near(capm(0.03, 1.2, 0.08), 0.09) and near(wacc(60, 40, 0.10, 0.05, 0.25), 0.075),
        "CAPM 9%, WACC 7,5%",
    )
    rets = [-i / 100 for i in range(1, 101)]
    h = hist_var_es(rets, 0.95)
    ok(near(h["var"], 0.95) and near(h["es"], 0.975), "VaR95=0,95 dan ES=0,975")
    ok(
        near(
            sharpe([0.01, 0.03, 0.02, 0.04], 0.0, 1),
            statistics.fmean([0.01, 0.03, 0.02, 0.04]) / statistics.stdev([0.01, 0.03, 0.02, 0.04]),
        ),
        "Sharpe",
    )
    gk = garman_kohlhagen(100, 100, 1, 0.05, 0.0, 0.20)
    ok(
        near(gk["call"], 10.4506, 2e-3) and near(gk["put"], 5.5735, 2e-3),
        "Black-Scholes rujukan 10,4506 / 5,5735",
    )
    g2 = garman_kohlhagen(4.5, 4.4, 0.5, 0.03, 0.05, 0.12)
    ok(
        near(
            g2["call"] - g2["put"], 4.5 * math.exp(-0.05 * 0.5) - 4.4 * math.exp(-0.03 * 0.5), 1e-12
        ),
        "paritas put-call valas",
    )
    az = altman_z2(0.2, 0.1, 0.15, 0.8, 1.0, 1.0)
    ok(
        near(az["z"], 6.56 * 0.2 + 3.26 * 0.1 + 6.72 * 0.15 + 1.05 * 0.8, 1e-9)
        and az["zone"] == "AMAN",
        "Altman Z'' aman",
    )
    ok(altman_z2(0.0, -0.1, -0.05, 0.1, 1.0, 1.0)["zone"] == "BAHAYA", "Altman Z'' bahaya")
    ok(
        altman_z2(0.0, -0.1, -0.05, 0.1, 1.0, 1.0, emerging=True)["zone"] == "BAHAYA",
        "zona konsisten pada varian pasar berkembang",
    )
    ok(near(eoq(1200, 50, 3), 200.0), "EOQ = 200")
    rp = reorder_point(10, 9, 2)
    ok(
        near(rp["safety_stock"], 1.645 * 2 * 3) and near(rp["reorder_point"], 99.87),
        "stok pengaman 9,87 dan ROP 99,87",
    )
    ok(ccc(60, 45, 30) == 75, "CCC 75 hari")
    ok(
        near(markup_to_margin(0.25), 0.20) and near(margin_to_markup(0.20), 0.25),
        "markup 25% = margin 20%",
    )
    ps = [1, 2, 3, 4, 5, 6, 8, 10]
    el = estimate_elasticity(ps, [100 * p**-2 for p in ps])
    ok(
        near(el["elasticity"], 2.0, 1e-9) and near(el["r2"], 1.0, 1e-9) and el["usable"],
        "elastisitas -2 terpulihkan persis",
    )
    ok(
        not estimate_elasticity(ps, [100 * p**-0.5 for p in ps])["usable"],
        "inelastis tidak dipakai untuk markup",
    )
    try:
        estimate_elasticity([1, 2], [3, 4])
        ok(False, "data kurang ditolak")
    except ValueError:
        ok(True, "data kurang ditolak")
    ok(
        nash_price(100, 140)["price"] == D("120.00")
        and nash_price(100, 140, 0.25)["price"] == D("110.00"),
        "Nash 120 dan 110",
    )
    ok(not nash_price(150, 140)["zopa"], "tanpa ZOPA")
    ok(
        check_ledger([{"dr": 100}, {"cr": 60}, {"cr": 40}])["ok"]
        and not check_ledger([{"dr": 100}, {"cr": 90}])["ok"],
        "buku besar seimbang vs tidak",
    )
    ok(not check_ledger([{"dr": 10, "cr": 10}])["ok"], "baris dua sisi ditolak")
    ok(accounting_equation(1000, 600, 400) and not accounting_equation(1000, 600, 300), "A = L + E")
    ok(
        near(year_fraction(date(2026, 1, 1), date(2026, 7, 1), "ACT/360"), 181 / 360)
        and near(year_fraction(date(2026, 1, 31), date(2026, 3, 31), "30E/360"), 60 / 360),
        "hitung hari",
    )
    perfect = calibration_report([(1.0, 1), (0.0, 0), (1.0, 1), (0.0, 0)])
    ok(near(perfect["brier"], 0) and near(perfect["bss"], 1.0), "prediksi sempurna BSS=1")
    flat = calibration_report([(0.5, 1), (0.5, 0)] * 10)
    ok(near(flat["bss"], 0.0), "tebakan 0,5 pada data seimbang BSS=0")
    worse = calibration_report([(0.9, 0), (0.9, 1)] * 10)
    ok(worse["bss"] < 0, "pemberi skor sok yakin lebih buruk dari tingkat dasar")
    ok(set(range(1, 43)) == set(IDEAS), "ide 1-42 terdaftar")
    return n_ok


def _stub_growth():

    rows = {
        1: {
            "id": 1,
            "title": "Textile bales",
            "summary": "graded",
            "buyer": "Acme Trading Sdn Bhd",
            "country": "XX",
            "score": 80.0,
            "arm": "",
            "status": "DRAFTED",
        },
        2: {
            "id": 2,
            "title": "Textile bales",
            "summary": "graded",
            "buyer": "Green Valley Textiles",
            "country": "MY",
            "score": 80.0,
            "arm": "",
            "status": "SENT",
        },
        3: {
            "id": 3,
            "title": "Textile bales",
            "summary": "graded",
            "buyer": "Acme Trading",
            "country": "MY",
            "score": 80.0,
            "arm": "",
            "status": "DRAFTED",
        },
    }
    kv, audits, sent = {}, [], []

    class Cur:
        def __init__(s, r) -> None:
            s.r = r

        def fetchone(s):
            return s.r

    def sql(q, p=()):
        if q.startswith("SELECT * FROM g_opps WHERE id"):
            return Cur(rows.get(p[0]))
        if q.startswith("UPDATE g_opps SET arm"):
            rows[p[1]]["arm"] = p[0]
        return Cur(None)

    class Bad(Exception):
        pass

    async def send(oid, by):
        sent.append((oid, by))
        return "SENT"

    async def draft(oid):
        return "DRAFTED"

    v_ = types.SimpleNamespace(
        sql=sql,
        kv_get=lambda k, dflt="": kv.get(k, dflt),
        kv_set=lambda k, val: kv.__setitem__(k, val),
        audit=lambda s, a, dd: audits.append((a, dd)),
        Sess=lambda **kw: kw,
        log=None,
    )
    api: dict = {}
    erp = types.SimpleNamespace(
        API=api,
        daftarkan_aksi=lambda aksi, baca=frozenset(): api.update(aksi),
        jalankan=lambda nama, d, u: api[nama][1](d, u),
        whole=int,
    )
    g = types.SimpleNamespace(
        v=v_,
        erp=erp,
        Bad=Bad,
        TENANT="t",
        TERPASANG=set(),
        ARMS=("formal", "ringkas", "nilai"),
        send=send,
        draft=draft,
        outcome=lambda oid, res: "LOST" if res in ("STOP", "LOST") else "REPLIED",
        score=lambda o: 80.0,
    )
    return g, rows, kv, audits, sent


def _selftest_bridge():
    import asyncio

    global NEXUS
    n_ok = 0

    def ok(cond, msg) -> None:
        nonlocal n_ok
        assert cond, "GAGAL: " + msg
        n_ok += 1

    saved = NEXUS
    NEXUS = Nexus(mode="enforce")
    try:
        g, rows, kv, audits, sent = _stub_growth()
        ok(attach(g)["attached"] and not attach(g)["attached"], "attach idempotent")
        G = gerbang(g)
        ok(
            {
                "nexus",
                "nexus_policy",
                "nexus_check",
                "nexus_risk",
                "nexus_unfreeze",
                "nexus_lessons",
            }
            <= set(g.erp.API),
            "rute API terdaftar",
        )

        def run(co):
            return asyncio.run(co)

        def blocked(oid, by):
            try:
                run(G.send(g.send, oid, by))
                return False
            except g.Bad:
                return True

        #  1) tanpa kebijakan: autopilot ditahan (CEK), Owner manusia boleh memutuskan
        ok(blocked(2, "autopilot"), "tanpa kebijakan autopilot ditahan")
        ok(
            not blocked(2, "owner") and sent[-1] == (2, "owner"),
            "Owner manusia boleh meski CEK (tercatat audit)",
        )
        ok(any(a == "NEXUS_GATE" for a, _ in audits), "keputusan gerbang tercatat di audit")
        #  2) kebijakan segar
        pol = {
            "as_of": hari_ini().isoformat(),
            "sanctioned_countries": ["XX"],
            "watchlist": ["Acme Trading"],
            "import_checked_countries": ["MY"],
            "import_bans": {"MY": ["firearms"]},
            "marketing_regime": {"MY": "OPT_OUT", "XX": "OPT_OUT"},
        }
        ok(
            g.erp.jalankan("nexus_policy", {"policy": pol}, {"name": "o"})["as_of"] == pol["as_of"],
            "kebijakan tersimpan",
        )
        ok("nexus:policy" in kv, "kebijakan dipersist di kv")
        ok(not blocked(2, "autopilot"), "kebijakan segar + kasus bersih: autopilot lolos")
        ok(
            blocked(1, "owner") and blocked(1, "autopilot"),
            "negara tersanksi: BLOK untuk semua pengirim, termasuk Owner",
        )
        ok(blocked(3, "owner"), "nama di daftar sanksi: BLOK untuk Owner")
        ok(
            G.score(g.score, {"country": "XX", "buyer": "Z", "title": "t", "summary": "s"}) == 0.0,
            "peluang BLOK dinolkan di skor",
        )
        ok(
            G.score(g.score, {"country": "MY", "buyer": "Green", "title": "t", "summary": "s"}) == 80.0,
            "peluang bersih tidak diubah",
        )
        ok(
            g.erp.jalankan("nexus_check", {"id": 1}, {})["decision"] == "BLOK",
            "dry-run cek tidak mengirim",
        )
        n_sent = len(sent)
        g.erp.jalankan("nexus_check", {"id": 2}, {})
        ok(len(sent) == n_sent, "dry-run tidak mengirim apa pun")
        #  3) pengawas: dua STOP beruntun membekukan autopilot
        for _ in range(2):
            G.outcome(g.outcome, 2, "STOP")
        ok(
            "autopilot" in NEXUS.oversight.frozen and blocked(2, "autopilot"),
            "dua STOP beruntun membekukan autopilot",
        )
        ok(not blocked(2, "owner"), "Owner tetap bisa kirim manual saat autopilot beku")
        g.erp.jalankan("nexus_unfreeze", {}, {})
        ok(not blocked(2, "autopilot"), "Owner membuka pembekuan")
        #  4) belajar: gaya per negara + memori + persist
        rows[2]["arm"] = "nilai"
        for _ in range(30):
            G.outcome(g.outcome, 2, "REPLIED")
        ok(len(NEXUS.pairs) >= 30 and NEXUS.calibration()["n"] >= 30, "hasil nyata masuk kalibrasi")
        ok(
            len(NEXUS.memory.docs) >= 2
            and g.erp.jalankan("nexus_lessons", {"q": "MY Textile bales"}, {}),
            "pelajaran tersimpan dan dapat dicari",
        )
        rows[3]["arm"] = ""
        run(G.draft(g.draft, 3))
        ok(rows[3]["arm"] in g.ARMS, "draft: gaya dipilih bandit bila kosong")
        snap = json.loads(kv["nexus:state"])
        n2 = Nexus()
        n2.load(snap)
        ok(
            n2.pairs == [tuple(p) for p in snap["pairs"]]
            and len(n2.memory.docs) == len(NEXUS.memory.docs),
            "state pulih penuh dari kv",
        )
        #  5) skor tanpa keterampilan menahan autopilot
        NEXUS.pairs = [(0.9, 0), (0.9, 1)] * 20
        ok(
            blocked(2, "autopilot") and not blocked(2, "owner"),
            "BSS<0 menahan autopilot, bukan Owner",
        )
        NEXUS.pairs = []
        #  6) krisis
        pol2 = dict(pol, crisis={"weights": {"fx": 1}, "baseline": {"fx": [0, 1]}})
        g.erp.jalankan("nexus_policy", {"policy": pol2}, {})
        ok(
            g.erp.jalankan("nexus_risk", {"indicators": {"fx": 3.0}}, {})["state"] == "KRISIS",
            "indikator ekstrem -> KRISIS",
        )
        ok(blocked(2, "autopilot") and not blocked(2, "owner"), "KRISIS menahan autopilot")
        g.erp.jalankan("nexus_risk", {"indicators": {"fx": 0.0}}, {})
        ok(not blocked(2, "autopilot"), "krisis reda -> autopilot jalan lagi")
        #  7) shadow: hanya catat
        NEXUS.mode = "shadow"
        ok(
            not blocked(1, "autopilot") and any("[shadow]" in str(d_) for _, d_ in audits[-1:]),
            "shadow: tercatat tapi tidak menahan",
        )
        ok(g.erp.jalankan("nexus", {}, {})["mode"] == "shadow", "status melaporkan mode")
    finally:
        NEXUS = saved
    return n_ok


def selftest() -> None:
    a, b, c = _selftest_core(), _selftest_law_fin(), _selftest_bridge()
    print(
        f"NEXUS SELFTEST LULUS: inti {a} + hukum/keuangan {b} + jembatan {c} = {a + b + c} pemeriksaan, 42 mesin"
    )


if __name__ == "__main__":
    if "--list" in sys.argv:
        for k in sorted(IDEAS):
            print(f"{k:>2}. {IDEAS[k][0]}  [{IDEAS[k][1]}]")
    elif "--selftest" in sys.argv:
        selftest()
    elif "--policy-example" in sys.argv:
        print(json.dumps(POLICY_EXAMPLE, indent=2, ensure_ascii=False))
    else:
        print(__doc__)

