"""VEXRA-Ω v28: dipasang di atas v27. Rumus, penjaga, perbaikan chat, panel /omega."""

import os
import re
import json
import math
import random
import statistics as st
import vexra_v31_base as v


#  matematika


def kalman(ys, q=0.05, r=1.0):
    """Level+tren. x=[l,t], F=[[1,1],[0,1]]. Balik (level,tren,varian)."""
    l, t, a, b, d = (ys[0] if ys else 0.0), 0.0, 1.0, 0.0, 1.0
    for y in ys[1:]:
        l, a, b, d = l + t, a + 2 * b + d + q, b + d, d + q
        S = a + r
        k1, k2, e = a / S, b / S, y - l
        l, t = l + k1 * e, t + k2 * e
        a, b, d = (1 - k1) * a, (1 - k1) * b, d - k2 * b
    return l, t, a


def cusum(xs, mu, sd, k=0.5, h=5.0):
    """S+=max(0,S+ + z-k); S-=max(0,S- - z-k). Indeks alarm pertama atau None."""
    hi = lo = 0.0
    for i, x in enumerate(xs):
        z = (x - mu) / (sd or 1)
        hi = max(0, hi + z - k)
        lo = max(0, lo - z - k)
        if hi > h or lo > h:
            return i


def hjb_price(stock, T, prices, lam0, p0, elas, salvage=0.0):
    """HJB diskret: V(t,n)=max_p[l(p)(p+V(t+1,n-1))+(1-l(p))V(t+1,n)], l(p)=lam0*(p/p0)^-elas."""
    V = [n * salvage for n in range(stock + 1)]
    best = p0
    for _ in range(T):
        W = [0.0]
        for n in range(1, stock + 1):
            val, p = max(
                (V[n] + min(1, lam0 * (p / p0) ** -elas) * (p + V[n - 1] - V[n]), p) for p in prices
            )
            W.append(val)
            if n == stock:
                best = p
        V = W
    return best, V[stock]


def hawkes(now, ts, mu=0.05, a=0.6, b=1.0):
    """lambda(t)=mu+sum a*e^{-b(t-ti)}; stabil bila a<b. Waktu dalam hari."""
    return mu + sum(a * math.exp(-b * (now - t)) for t in ts if t < now)


def rubinstein(ds, db):
    return (1 - db) / (1 - ds * db)  # porsi penawar pertama (penjual)


def es(losses, al=0.95):
    s = sorted(losses)
    tail = s[int(al * len(s)) :] or s[-1:]
    return st.mean(tail)


def npv(cfs, wacc):
    return sum(c / (1 + wacc) ** i for i, c in enumerate(cfs))


def eoq(D, S, H):
    return math.sqrt(2 * D * S / H)


#  Kelly pecahan 1/4 untuk taruhan biner; satu implementasi di vexra_v31_mesin
def kelly(p, b, c=0.25):
    from vexra_v31_mesin import kelly as _kelly

    return _kelly([b, -1.0], [p, 1 - p], c)["f"]


def newsvendor(mu, sd, price, cost, salvage=0.0):
    return st.NormalDist(mu, sd).inv_cdf((price - cost) / (price - salvage))


#  belajar + "rasa bersalah"
def pilih_gaya():
    """Thompson sampling: theta~Beta(1+menang, 1+kalah)."""
    d = json.loads(v.kv_get("omega:gaya") or '{"hangat":[1,1],"ringkas":[1,1],"data":[1,1]}')
    return max(d, key=lambda k: random.betavariate(*d[k]))


def sesal(buyer, sebab, bobot=1.0):
    """Buku kesalahan: G=0.9*G+bobot. G>=3 berarti berhenti otomatis, minta manusia."""
    k = f"omega:sesal:{buyer}"
    G = 0.9 * float(v.kv_get(k) or 0) + bobot
    v.kv_set(k, str(G))
    v.kv_set("omega:sesal_akhir", f"{sebab} (G={G:.1f})")
    return G


#  perbaikan chat
KELUH = re.compile(
    r"tengah cakap|(nape|kenapa).*(pula|lagi|harga)|bukan (itu|tu)|tak faham|gak nyambung"
)
RAGU = re.compile(r"tak yakin|risau|rugi|ragu|takut|duit last|uang terakhir")
ISI = re.compile(r"helai|lembar|\bpcs\b|isi (bale|bal)\b")
TXT = {
    "ms": {
        "maaf": "Maaf, saya tersalah jawab tadi. ",
        "ragu": "Faham, lebih-lebih kalau ini duit terakhir. Jangan ambil dulu kalau belum yakin. Boleh datang tengok, atau mula dengan 1 bale. Apa yang paling awak risaukan?",
        "isi": "Anggaran isi: {x}.",
        "tanpa": "Saya belum ada data isi yang sahih, jadi tak nak teka. Saya minta team sahkan.",
        "staf": "Saya serahkan kepada team untuk sambung dengan awak.",
    },
    "id": {
        "maaf": "Maaf, jawaban saya tadi tidak nyambung. ",
        "ragu": "Paham, apalagi kalau ini uang terakhir. Jangan beli dulu kalau belum yakin. Boleh lihat barangnya, atau mulai 1 bal. Apa yang paling dikhawatirkan?",
        "isi": "Perkiraan isi: {x}.",
        "tanpa": "Saya belum punya data isi yang valid, jadi tidak mau menebak. Saya minta tim cek.",
        "staf": "Saya teruskan ke tim supaya dilanjutkan.",
    },
}


def nego_aman(lanjut, s, ask):
    """Potongan tidak boleh melebihi yang DIMINTA pelanggan."""
    out = lanjut(s, ask)
    if ask is None:
        return out
    q = v.quote(s)
    lebih = ask - q["total"]
    if lebih > 0.005 and s.nego_discount > 0:
        s.nego_discount = v.r2(max(0, s.nego_discount - lebih))
        q = v.quote(s)
        out = [f"Boleh, untuk {s.qty} unit {v.label(s.grade)} jumlahnya {v._n(q['total'])}."]
    return out


def brain(lanjut, s, text, bill_text, bill_sha):
    low = text.lower()
    t = TXT["id" if re.search(r"\b(gak|bisa|gimana|kamu)\b", low) else "ms"]
    k = f"omega:last:{s.tenant_id}:{s.buyer_id}"
    msg = ""
    alert = ""
    if bill_text is None and not v.GRADE_CLAIM.search(low):  # komplain mutu wajib sampai ke staf
        if KELUH.search(low):
            G = sesal(s.buyer_id, "pelanggan protes jawaban")
            msg = t["maaf"] + (
                t["staf"] if G >= 3 else t["ragu"] if v.kv_get(k + ":topik") == "ragu" else ""
            )
        elif RAGU.search(low):
            msg = t["ragu"]
            v.kv_set(k + ":topik", "ragu")
        elif ISI.search(low):
            d = json.loads(os.getenv("VEXRA_ISI", "{}"))
            x = ", ".join(f"Gred {g} {n}" for g, n in d.items() if not s.grade or g == s.grade)
            msg = t["isi"].format(x=x) if x else t["tanpa"]
    if msg:
        if t["staf"] in msg or t["tanpa"] == msg:
            alert = f"STAF: {s.buyer_id} perlu dibantu"
        out = dict(replies=[msg], docs=[], locked=[], alert=alert, unhandled=False, quick=[])
    else:
        out = lanjut(s, text, bill_text, bill_sha)
        R = " ".join(out.get("replies", []))
        if R and not out.get("docs") and not out.get("locked"):
            if R == v.kv_get(k):
                sesal(s.buyer_id, "jawaban berulang")
                out.update(replies=[t["staf"]], alert=f"STAF: {s.buyer_id} jawaban berulang")
            else:
                out["replies"] = [R]  # satu balasan: hemat biaya per pesan
    v.kv_set(k, " ".join(out.get("replies", [])))
    return out


#  penjaga + panel
def ringkas(tenant="default"):
    rows = v.sql(
        "SELECT total,status FROM invoices WHERE tenant_id=%s ORDER BY expires", (tenant,)
    ).fetchall()
    ys = [float(r["total"]) for r in rows][-200:]
    l, tr, P = kalman(ys, r=(st.pvariance(ys) if len(ys) > 1 else 1) or 1)
    base = ys[: max(2, len(ys) // 2)]
    alarm = cusum(ys[len(base) :], st.mean(base), st.pstdev(base)) if len(ys) >= 20 else None
    lost = v.sql(
        "SELECT COUNT(*) AS n, COALESCE(SUM(asked),0) AS a FROM lost_deals WHERE tenant_id=%s",
        (tenant,),
    ).fetchone()
    return {
        "invois": len(rows),
        "nilai": sum(ys),
        "seri": ys,
        "ramal": max(0, l + tr),
        "sd": math.sqrt(P),
        "alarm": "ADA ANOMALI NILAI INVOIS"
        if alarm is not None
        else ("normal" if len(ys) >= 20 else "data < 20"),
        "lepas": lost["n"],
        "nilai_lepas": float(lost["a"]),
        "sesal": v.kv_get("omega:sesal_akhir") or "-",
    }


def a_omega_ringkas(d, u):
    r = ringkas(v.TENANT)
    label = (
        ("Invois", "invois"), ("Nilai invois", "nilai"), ("Ramalan berikut", "ramal"), ("Simpangan ramalan", "sd"),
        ("Penjaga CUSUM", "alarm"), ("Deal lepas", "lepas"), ("Diminta di deal lepas", "nilai_lepas"), ("Kesalahan terakhir", "sesal"),
    )
    return [{"metrik": n, "nilai": round(r[k], 2) if isinstance(r[k], float) else r[k]} for n, k in label]


def pasang(app=None) -> None:
    if app is None:
        return
    import vexra_v31_erp as erp

    erp.daftarkan_aksi({"omega_ringkas": ("report", a_omega_ringkas)}, baca={"omega_ringkas"})

