"""v29: rumus disambung ke keputusan + registri rumus. Dasar: DP/RM (Gallego-van Ryzin 1994),
bandit harga (doi 10.1287/mksc.2018.1129), DRL Tmall (arXiv 1912.02572), kelelahan pengingat (doi 10.1287/msom.2022.1122)."""

import os
import re
import json
import math
import time
import statistics as st
from math import log, exp, sqrt
import vexra_v31_base as v
import vexra_v31_omega_ide as o

N = st.NormalDist()


def env(k, d="{}"):
    return json.loads(os.getenv(k) or d)


def H(p):
    return -sum(x * log(x) for x in p if x > 0)


def bayes(prior, like):
    z = [a * b for a, b in zip(prior, like)]
    return [x / sum(z) for x in z]


def sinkhorn(a, b, C, eps=0.5, n=200):
    K = [[exp(-c / eps) for c in r] for r in C]
    u, w = [1] * len(a), [1] * len(b)
    for _ in range(n):
        u = [a[i] / sum(K[i][j] * w[j] for j in range(len(b))) for i in range(len(a))]
        w = [b[j] / sum(K[i][j] * u[i] for i in range(len(a))) for j in range(len(b))]
    return [[u[i] * K[i][j] * w[j] for j in range(len(b))] for i in range(len(a))]


def betti1(edges):
    """Siklus independen graf: E - V + C."""
    E = {tuple(sorted(e)) for e in edges if e[0] != e[1]}
    P = {}

    def f(x):
        while P.setdefault(x, x) != x:
            x = P[x]
        return x

    for a, b in E:
        P[f(a)] = f(b)
    return len(E) - len(P) + len({f(x) for x in P})


R = {
    "margin_floor": lambda c, m: c * (1 + m),
    "lerner": lambda c, e: c * abs(e) / (abs(e) - 1),
    "hjb": o.hjb_price,
    "kalman": o.kalman,
    "cusum": o.cusum,
    "hawkes": o.hawkes,
    "minat": lambda i0, dt, tau: i0 * exp(-dt / tau),
    "thompson": o.pilih_gaya,
    "rubinstein": o.rubinstein,
    "nash": lambda deals, d1, d2: max(deals, key=lambda u: max(0, u[0] - d1) * max(0, u[1] - d2)),
    "npv": o.npv,
    "ccc": lambda dio, dso, dpo: dio + dso - dpo,
    "es": o.es,
    "kelly": o.kelly,
    "eoq": o.eoq,
    "newsvendor": o.newsvendor,
    "safety_stock": lambda z, sd, L: z * sd * sqrt(L),
    "rop": lambda d, L, ss: d * L + ss,
    "clv": lambda m, r, i, T=36: sum(m * r**t / (1 + i) ** t for t in range(T)),
    "rfm": lambda r, f, m, w=(0.3, 0.3, 0.4): w[0] * r + w[1] * f + w[2] * m,
    "churn": lambda h0, beta, x: h0 * exp(sum(a * b for a, b in zip(beta, x))),
    "uplift": lambda t, c: st.mean(t) - st.mean(c),
    "double_ml": lambda ry, rt: sum(a * b for a, b in zip(ry, rt)) / sum(b * b for b in rt),
    "elastisitas": lambda p, q: (
        st.linear_regression([log(x) for x in p], [log(x) for x in q]).slope
    ),
    "shapley": lambda n, val: [
        sum(
            math.factorial(bin(S).count("1"))
            * math.factorial(n - bin(S).count("1") - 1)
            / math.factorial(n)
            * (val[S | 1 << i] - val[S])
            for S in range(1 << n)
            if not S & 1 << i
        )
        for i in range(n)
    ],
    "markowitz2": lambda v1, v2, cov: (v2 - cov) / (v1 + v2 - 2 * cov),
    "entropi": H,
    "info_gain": lambda prior, post, pa: H(prior) - sum(p * H(q) for p, q in zip(pa, post)),
    "bayes": bayes,
    "logit": lambda b, x: 1 / (1 + exp(-sum(a * c for a, c in zip(b, x)))),
    "brier": lambda p, y: st.mean((a - b) ** 2 for a, b in zip(p, y)),
    "conformal": lambda res, al=0.1: sorted(map(abs, res))[
        min(len(res) - 1, math.ceil((len(res) + 1) * (1 - al)) - 1)
    ],
    "benford": lambda d: log(1 + 1 / d, 10),
    "zscore": lambda x, mu, sd: (x - mu) / sd,
    "ewma": lambda z, x, a=0.3: a * x + (1 - a) * z,
    "sprt": lambda xs, p0, p1: sum(log(p1 / p0) if x else log((1 - p1) / (1 - p0)) for x in xs),
    "ucb": lambda mean, n, ni: mean + sqrt(2 * log(n) / ni),
    "little": lambda lam, W: lam * W,
    "erlang_c": lambda c, a: (
        (a**c / math.factorial(c) * c / (c - a))
        / (sum(a**k / math.factorial(k) for k in range(c)) + a**c / math.factorial(c) * c / (c - a))
    ),
    "fx_forward": lambda S, rd, rf, T: S * (1 + rd * T) / (1 + rf * T),
    "ppp": lambda p0, ppp, fx: p0 * ppp / fx,
    "landed": lambda cif, bea, pajak: cif * (1 + bea) * (1 + pajak),
    "merton_dd": lambda V, D, mu, s, T: (log(V / D) + (mu - s * s / 2) * T) / (s * sqrt(T)),
    "credit_loss": lambda pd, lgd, ead: pd * lgd * ead,
    "bass": lambda F, p, q: (p + q * F) * (1 - F),
    "gravitasi": lambda G, yi, yj, D: G * yi * yj / D,
    "langevin": lambda th, g, eta, T, xi: th + eta * g + sqrt(2 * eta * T) * xi,
    "schrodinger": sinkhorn,
    "sesal": lambda G, w: 0.9 * G + w,
    "snell": lambda g, Pm: __import__("functools").reduce(
        lambda U, t: [max(g[t][i], sum(p * u for p, u in zip(Pm[i], U))) for i in range(len(Pm))],
        range(len(g) - 2, -1, -1),
        g[-1],
    ),
    "hedge": lambda w, l, eta: [
        x / sum(a * exp(-eta * b) for a, b in zip(w, l))
        for x in (a * exp(-eta * b) for a, b in zip(w, l))
    ],
    "betti1": betti1,
}


def saran_harga(tenant="default", hari=30):
    """HJB per gred. Hanya SARAN ke pemilik; bukan harga beda per orang."""
    modal, lam, out = env("VEXRA_MODAL"), env("VEXRA_LAKU_PER_HARI"), {}
    elas = float(os.getenv("VEXRA_ELASTISITAS", "1.5"))
    for g, info in v.GRADES.items():
        stok, p0 = min(200, v.stock_of(tenant, g)), float(info["price"])
        if g not in modal or g not in lam or stok < 1:
            out[g] = "butuh modal, laku/hari, stok"
            continue
        floor = modal[g] * (1 + float(os.getenv("VEXRA_MARGIN", "0.15")))
        grid = [p for p in (p0 * k / 100 for k in range(85, 116, 5)) if p >= floor] or [floor]
        p, nilai = o.hjb_price(stok, hari, grid, lam[g], p0, elas, modal[g] * 0.8)
        out[g] = {
            "sekarang": p0,
            "saran": round(p, 2),
            "lantai": round(floor, 2),
            "nilai_harapan": round(nilai, 2),
        }
    return out


def fu_set(lanjut, s, kind, hours) -> None:
    if kind in ("quote_nudge", "pay_reminder"):
        ts = json.loads(v.kv_get(f"omega:ts:{s.buyer_id}") or "[]")
        if o.hawkes(time.time() / 86400, ts) > 1:
            hours = max(hours, min(23, hours + 2))  # sedang aktif: jangan ganggu
    lanjut(s, kind, hours)


GAYA = {
    "hangat": "Santai saja, tanya apa pun dulu.",
    "ringkas": "Mau lanjut?",
    "data": "Boleh semak gred dan stok dulu sebelum putuskan.",
}


def brain(lanjut, s, text, bill_text, bill_sha):
    k = f"omega:ts:{s.buyer_id}"
    ts = json.loads(v.kv_get(k) or "[]")
    v.kv_set(k, json.dumps((ts + [time.time() / 86400])[-20:]))
    kg = f"omega:pakai:{s.buyer_id}"
    lama, low = v.kv_get(kg), text.lower()
    if lama:  # belajar: hadiah Beta dari hasil nyata
        menang = bool(re.search(r"nak bayar|mau bayar|confirm|jadi ambil", low))
        kalah = bool(re.search(r"tak jadi|batal|mahal|tidak jadi", low))
        if menang or kalah:
            d = env("_", v.kv_get("omega:gaya") or '{"hangat":[1,1],"ringkas":[1,1],"data":[1,1]}')
            d[lama][0 if menang else 1] += 1
            v.kv_set("omega:gaya", json.dumps(d))
            v.kv_set(kg, "")
    out = lanjut(s, text, bill_text, bill_sha)
    if (
        os.getenv("VEXRA_BELAJAR") == "1"
        and out["replies"]
        and re.search(r"jumlah \d", out["replies"][0])
    ):
        gaya = o.pilih_gaya()
        v.kv_set(kg, gaya)
        out["replies"][0] += " " + GAYA[gaya]
    return out


def boost_rubinstein(lanjut, s):
    """Jadwal konsesi: porsi pembeli 1-x* dibuka bertahap. Aktif bila VEXRA_DELTA diisi, mis. [0.95,0.85]."""
    d = env("VEXRA_DELTA", "[]")
    b = lanjut(s)
    if not d:
        return b
    return b * min(1.0, (1 - o.rubinstein(*d)) * max(1, s.bargain_round) / 0.6)


def daftarkan_rumus(rumus: dict) -> None:
    """Tambahkan rumus ke registri R."""
    R.update(rumus)


def pasang(app=None) -> None:
    if app is None:
        return
    import hmac
    from fastapi import Request, HTTPException

    def cek(r) -> None:
        k = os.getenv("ADMIN_API_KEY", "")
        if not k or not hmac.compare_digest(r.headers.get("x-api-key", "").encode(), k.encode()):
            raise HTTPException(401)

    import vexra_v31_erp as erp

    def a_harga(d, u):
        return [{"produk": g, "saran": s} for g, s in saran_harga(erp.TENANT).items()]

    erp.daftarkan_aksi({"omega_harga": ("report", a_harga)}, baca={"omega_harga"})

    @app.post("/omega/rumus/{nama}")
    async def rumus(nama: str, request: Request):
        cek(request)
        args = await request.json()
        if (
            nama not in R
            or nama
            in (
                "hjb",
                "sinkhorn",
                "schrodinger",
                "shapley",
                "erlang_c",
                "clv",
                "snell",
                "hdc",
                "qubo",
                "ising",
                "mean_field",
                "mpc",
                "sheaf",
                "sddp",
            )
            or len(json.dumps(args)) > 5000
        ):
            raise HTTPException(400, "tidak tersedia lewat web")
        try:
            return {"hasil": R[nama](*args)}
        except Exception as e:
            raise HTTPException(400, type(e).__name__) from e

