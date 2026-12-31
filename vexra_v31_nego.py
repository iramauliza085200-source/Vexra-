"""VEXRA v31 otak: angka diputus mesin matematik, LLM hanya telinga dan mulut."""

import os
import re
import json
import math
import time
import hmac
from fastapi import Request, HTTPException
import vexra_v31_base as v


def _nom(x):
    import vexra_v31_base as b

    return b._n(x)


def _nama(k):
    import vexra_v31_base as b

    return b.label(k)


def E(k, d):
    return float(os.getenv(k, d))


MAXPCT, WACC, LAMBDA, ALPHA = (
    E("NEGO_MAXPCT", 0.11),
    E("WACC", 0.12),
    E("LAMBDA_RISK", 1),
    E("ES_ALPHA", 0.95),
)
#  Faratin, Sierra & Jennings 1998: a(t)=(t/T)^(1/beta). beta<1 Boulware (tahan harga), beta>1 Conceder (menyerah cepat).
#  Dulu (1.2, 2.0, 3.0) = semuanya Conceder: 58-69% ruang diskon habis di ronde 1. Kini Boulware sampai linear.
BETAS = (0.4, 0.7, 1.0)
FAKTA = json.loads(os.getenv("VEXRA_FAKTA", "{}"))
PASAR = {
    "MY": "Bahasa Melayu santai, RM",
    "ID": "Bahasa Indonesia santai, Rp",
    "SG": "Singapore English, SGD",
    "TH": "Thai, THB",
    "VN": "Vietnamese, VND",
    "GLOBAL": "plain business English",
}
INTENT = ("tawar", "harga", "isi", "ragu", "protes", "lain")
TRANSAKSI = re.compile(
    r"\b(bayar|transfer|invois|invoice|walk ?in|lalamove|j&t|jnt|alamat penuh|staf|admin|refund|scam|tipu|penipu|stop|berhenti|ref)\b"
)
PCT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|persen|peratus|percent)")

#  1 POMDP: b'(s') ~ O(o|s') * sum_s T(s'|s) b(s)
TIPE = ("harga", "ragu", "cepat")
OBS = {
    "tawar": (0.6, 0.15, 0.25),
    "harga": (0.45, 0.3, 0.25),
    "isi": (0.3, 0.4, 0.3),
    "ragu": (0.15, 0.75, 0.1),
    "protes": (0.25, 0.6, 0.15),
    "lain": (0.34, 0.33, 0.33),
}


def belief(b, o):
    pred = [0.9 * x + 0.1 / 3 for x in b]
    post = [p * l for p, l in zip(pred, OBS[o])]
    return [p / sum(post) for p in post]


def H(b):
    return -sum(p * math.log(p) for p in b if p > 0)


#  5 Mutual information: q* = argmax H(b) - E[H(b|O)]
TANYA = {
    "Awak lebih utamakan harga, atau kualiti yang terjamin?": (0.85, 0.15, 0.5),
    "Barang ni nak guna cepat minggu ni?": (0.4, 0.2, 0.9),
    "Pernah jual bale sebelum ni, atau ini kali pertama?": (0.5, 0.9, 0.3),
}


def tanya_terbaik(b):
    def mi(l):
        py = sum(p * x for p, x in zip(b, l))
        ya = [p * x / py for p, x in zip(b, l)]
        tk = [p * (1 - x) / (1 - py) for p, x in zip(b, l)]
        return H(b) - py * H(ya) - (1 - py) * H(tk)

    return max(TANYA, key=lambda q: mi(TANYA[q]))


#  3 Liquid decay minat ; 4 Hawkes lambda(t)=mu+sum a*exp(-k(t-ti))
def minat(m, jam, o):
    return min(1.0, m * math.exp(-jam / (24 if o == "ragu" else 48)) + 0.2)


def jeda_followup(ts, now, mu=0.02, a=0.5, k=0.15):
    for jam in range(4, 49):
        if mu + sum(a * math.exp(-k * ((now - t) / 3600 + jam)) for t in ts) < 0.05:
            return jam
    return 48


#  10 beta1 = E - V + 1 : percakapan berputar
def beta1(jejak):
    edges = {frozenset(p) for p in zip(jejak, jejak[1:])}
    return len(edges) - len(set(jejak)) + 1 if jejak else 0


def berputar(jejak):
    return len(jejak) >= 3 and (
        len(set(jejak[-3:])) == 1 and jejak[-1] != "tawar" or beta1(jejak[-8:]) >= 2
    )


#  11 Rubinstein: x* = (1-db)/(1-ds*db)
def bagian_pembeli(b, m, ds=0.9):
    db = max(0.5, min(0.97, 0.95 - 0.25 * b[2] - 0.1 * m))
    return 1 - (1 - db) / (1 - ds * db)


#  41 NPV ; 43 Expected Shortfall ; 31 CBF h = NPV - l*ES - Mmin >= 0
def npv(revenue, biaya, hari):
    return revenue / (1 + WACC) ** (hari / 365) - biaya


def es(rugi, alpha=ALPHA):
    if not rugi:
        return 0.0
    x = sorted(rugi)
    ekor = x[min(len(x) - 1, int(alpha * len(x))) :]
    return max(0.0, sum(ekor) / len(ekor))


def cbf(diskon, gross, biaya, hari, risiko, mmin):
    def h(d):
        return npv(gross - d, biaya, hari) - LAMBDA * risiko - mmin

    if h(diskon) >= 0:
        return diskon
    lo, hi = 0.0, diskon
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if h(mid) >= 0 else (lo, mid)
    return math.floor(lo * 100) / 100


#  38 Hedge + 8 KL control: pi(beta) ~ p0 * exp(skor)
def bobot(t):
    return json.loads(v.kv_get(f"hedge:{t}", "[1,1,1]"))


def pilih_beta(t):
    w = bobot(t)
    return BETAS[w.index(max(w))] if len(set(w)) > 1 else 0.7


def belajar(t, beta, rugi, eta=0.5) -> None:
    w = bobot(t)
    i = BETAS.index(beta)
    w[i] *= math.exp(-eta * rugi)
    s = sum(w)
    v.kv_set(f"hedge:{t}", json.dumps([max(0.05, 3 * x / s) for x in w]))


def st_get(s):
    st = json.loads(
        v.kv_get(f"v27:{s.tenant_id}:{s.buyer_id}", "")
        or '{"b":[0.34,0.33,0.33],"m":0.3,"t":[],"j":[],"beta":0.7}'
    )
    if st.get("beta") not in BETAS:  # status tersimpan lama (beta Conceder) dipindah ke bawaan Boulware
        st["beta"] = 0.7
    return st


def st_set(s, st) -> None:
    v.kv_set(f"v27:{s.tenant_id}:{s.buyer_id}", json.dumps(st))


def tawar(s, pct, st):
    inv = v.get_invoice(s)
    if inv:
        return [
            f"Invois {_nom(inv['total'])} sudah dikeluarkan, harga dikunci. Staf boleh bantu kalau nak ubah."
        ]
    s.bargain_round += 1
    s.nego_discount = 0.0
    q0 = v.quote(s)
    gross = q0["gross"]
    d0 = q0["discount"] / gross
    T = max(d0, min(pct if pct is not None else MAXPCT, MAXPCT))
    st["beta"] = pilih_beta(s.tenant_id)
    beta = st["beta"] * (1 + bagian_pembeli(st["b"], st["m"]))
    r = min(s.bargain_round, 3)
    d = d0 if v.panic(s.tenant_id) else d0 + (T - d0) * (r / 3) ** (1 / beta)
    tambah = max(0.0, min(q0["room"], (d - d0) * gross))
    rugi = [
        -float(x[0])
        for x in v.sql(
            "SELECT revenue+ship_income-cogs-ship_cost-expense FROM ledger WHERE tenant_id=%s",
            (s.tenant_id,),
        ).fetchall()
    ]
    total_d = cbf(
        q0["discount"] + tambah,
        gross,
        q0["cogs"] + s.expense + v.ship_cost(s) - s.shipping_fee,
        1,
        es(rugi),
        s.min_net_floor,
    )
    s.nego_discount = v.r2(max(0.0, total_d - q0["discount"]))
    q = v.quote(s)
    dapat = q["discount"] / gross
    s.stage = "NEGOTIATE"
    f = [f"{s.qty} unit {_nama(s.grade)}: jumlah {_nom(q['total'])}, diskaun {dapat * 100:.1f}%."]
    if pct is not None and dapat + 0.0005 >= pct:
        f.append("DIPERSETUJUI. Ajak sahkan order.")
    elif pct is not None:
        f.append(f"ARAHAN: belum boleh {pct * 100:.0f}%, ini tawaran balas.")
    #  9 Snell: henti jika g(sekarang) >= nilai teruskan
    naik = d0 + (T - d0) * (min(r + 1, 3) / 3) ** (1 / beta)
    g = (1 - dapat) * min(1, dapat / T if T else 1)
    U = (1 - naik) * min(1, naik / T if T else 1) * st["m"]
    if r >= 3 or (r == 2 and g >= U):
        f.append("ARAHAN: ini tawaran terakhir, sampaikan dengan sopan.")
    nt = v.next_tier(s.qty)
    if nt:
        f.append(f"Kalau ambil {nt[0]} unit, diskaun volume asas {nt[1] * 100:.0f}%.")
    return f


def telinga_aturan(low):
    pct = PCT.search(low)
    q = re.search(r"\b(\d{1,4})\s*(?:unit|bale|bal|pcs)\b", low)
    g = re.search(r"\b(?:gred|grade)\s*([abc])\b", low)
    if re.search(r"helai|keping|isi|dalam (dia|bale)", low):
        it = "isi"
    elif re.search(r"risau|takut|tak yakin|ragu|rugi|duit (last|terakhir)|worried", low):
        it = "ragu"
    elif re.search(r"nape|kenapa .*harga|bukan itu|tengah cakap|ulang|bodoh", low):
        it = "protes"
    elif pct or re.search(r"diskaun|diskon|nego|mahal|kurang|discount", low):
        it = "tawar"
    elif re.search(r"harga|berapa|price", low):
        it = "harga"
    else:
        it = "lain"
    return {
        "intent": it,
        "pct": float(pct[1].replace(",", ".")) / 100 if pct else None,
        "qty": int(q[1]) if q else None,
        "grade": g[1].upper() if g else None,
    }


def fu_set27(lanjut, s, kind, hours):
    if kind == "quote_nudge":
        hours = jeda_followup(st_get(s)["t"], time.time())
    return lanjut(s, kind, hours)


def ab_win27(lanjut, s):
    belajar(s.tenant_id, st_get(s)["beta"], 0.0)
    for b in BETAS:
        if b != st_get(s)["beta"]:
            belajar(s.tenant_id, b, 0.3)
    return lanjut(s)


@v.app.post("/v27/chat/{kanal}")
async def chat(kanal: str, req: Request):
    key = os.getenv("CHANNEL_KEY", "")
    if not key or not hmac.compare_digest(req.headers.get("x-key", "").encode(), key.encode()):
        raise HTTPException(401)
    j = await req.json()
    uid = f"{kanal}:{str(j['user'])[:64]}"
    text = str(j["text"])[:1000]
    tenant = v.TENANT
    async with v.lock_for(f"{tenant}:{uid}"):
        s = v.load(tenant, uid)
        s.msg_count += 1
        out = v.brain(s, text, None, None)
        if out["unhandled"]:
            out = await v.free_flow(s, text, out)
        r = out["replies"] + out["locked"]
        s.hist = (s.hist + [["U", text[:300]], ["B", " | ".join(r)[:300]]])[-8:]
        v.save(s)
    if out["alert"]:
        for a in v.ADMINS:
            await v.send_text(a, out["alert"])
    return {"replies": r}

