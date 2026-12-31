#  vexra_v31_extras.py - VEXRA v31: Vexra bukan lagi "bot WA", tapi OS transaksi B2B multi-kanal dengan bukti kriptografis.
#  Hanya stdlib. Tes: python vexra_v31_extras.py --selftest      Tempel: from vexra_v31_extras import Bus, Ladder, Outbox, restock, mad_score
from __future__ import annotations
import hashlib
import hmac
import math
import random
import statistics
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

#  1) Merkle: DIPINDAH ke vexra_v31_merkle.py (satu implementasi RFC 6962 untuk seluruh sistem)


#  2) Anomali: skor-Z robust (median/MAD, Iglewicz-Hoaglin) — satu order raksasa tidak merusak baseline
def mad_score(hist: List[float], x: float) -> float:
    if len(hist) < 5:
        return 0.0
    m = statistics.median(hist)
    mad = statistics.median(abs(v - m) for v in hist) or 1e-9
    return 0.6745 * (x - m) / mad  # |skor| > 3.5 => curiga, tahan untuk staf


#  3) Harga diskon belajar sendiri: Thompson sampling memaksimalkan LABA (p_menang x (margin - diskon)), bukan sekadar closing
class Ladder:
    def __init__(
        s, arms=(0.0, 0.03, 0.05, 0.08, 0.12), margin: float = 0.25, seed: Optional[int] = None
    ) -> None:
        s.margin, s.ab, s.r = margin, {a: [1, 1] for a in arms}, random.Random(seed)

    def pick(s) -> float:
        #  tidak pernah menawar sampai rugi
        ok = {a: b for a, b in s.ab.items() if a < s.margin}
        return max(ok, key=lambda a: s.r.betavariate(*ok[a]) * (s.margin - a)) if ok else 0.0

    def update(s, arm: float, won: bool) -> None:
        s.ab[arm][0 if won else 1] += 1


#  4) Restock newsvendor: stok optimal = kuantil rasio kritis, bukan "rata-rata + safety"
def forecast(series: List[float], alpha: float = 0.35) -> Tuple[float, float]:
    if not series:
        return 0.0, 0.0
    lv, res = series[0], []
    for x in series[1:]:
        res.append(x - lv)
        lv = alpha * x + (1 - alpha) * lv
    return lv, (statistics.pstdev(res) if len(res) > 1 else 0.0)


def restock(mu: float, sigma: float, cost: float, price: float, salvage: float = 0.0) -> int:
    cu, co = price - cost, cost - salvage
    if cu <= 0 or sigma <= 0:
        return max(0, math.ceil(mu))
    return max(0, math.ceil(statistics.NormalDist(mu, sigma).inv_cdf(cu / (cu + co))))


#  5) Kotak keluar idempoten: pesan keluar tidak dobel, tidak hilang, backoff + jitter
@dataclass
class Msg:
    key: str
    to: str
    text: str
    tries: int = 0
    due: float = 0.0


class Outbox:
    def __init__(s) -> None:
        s.q: Dict[str, Msg] = {}
        s.done: set = set()

    def add(s, key, to, text, now=None) -> bool:
        if key in s.q or key in s.done:
            return False  # idempoten: kunci sama = tidak dikirim ulang
        s.q[key] = Msg(key, to, text, 0, time.time() if now is None else now)
        return True

    def due(s, now=None) -> List[Msg]:
        n = time.time() if now is None else now
        return [m for m in s.q.values() if m.due <= n]

    def ack(s, key) -> None:
        s.q.pop(key, None)
        s.done.add(key)

    def fail(s, key, now=None) -> None:
        m = s.q[key]
        m.tries += 1
        m.due = (time.time() if now is None else now) + min(3600, 5 * 2**m.tries) * (
            0.5 + random.random()
        )


#  6) Kredit B2B: batas kredit dari EWMA keterlambatan bayar (hari), bukan feeling
def credit_limit(base: float, late_days: List[float], a: float = 0.4) -> float:
    e = 0.0
    for d in late_days:
        e = a * d + (1 - a) * e
    return round(base * max(0.0, 1 - e / 30), 2)


#  7) Bus peristiwa multi-kanal: WA, email, web, API dinormalkan -> satu otak. WA hanyalah SATU adaptor
@dataclass
class Event:
    channel: str
    sender: str
    text: str
    meta: Dict[str, Any] = field(default_factory=dict)


def from_email(d: dict) -> Event:
    return Event(
        "email",
        d.get("from", ""),
        d.get("subject", "") + "\n" + d.get("body", ""),
        {"id": d.get("message_id")},
    )


class Bus:
    def __init__(s) -> None:
        s.h: List[Tuple[Callable[[Event], bool], Callable[[Event], Any]]] = []
        s.seen: set = set()

    def on(s, pred, fn) -> None:
        s.h.append((pred, fn))

    def emit(s, e: Event) -> List[Any]:
        k = (e.channel, e.meta.get("id"))
        if e.meta.get("id") and k in s.seen:
            return []  # dedupe lintas kanal
        s.seen.add(k)
        return [fn(e) for p, fn in s.h if p(e)]


def _selftest() -> None:
    h = [100, 110, 95, 105, 120, 100, 98]
    assert abs(mad_score(h, 108)) < 3.5 and mad_score(h, 900) > 3.5
    L, rng = Ladder(seed=1), random.Random(2)
    for _ in range(4000):
        a = L.pick()
        L.update(a, rng.random() < {0.0: 0.30, 0.03: 0.38, 0.05: 0.52, 0.08: 0.55, 0.12: 0.58}[a])
    assert max(L.ab, key=lambda a: L.ab[a][0] / sum(L.ab[a]) * (L.margin - a)) in (
        0.03,
        0.05,
        0.08,
    ), "bandit harus konvergen ke laba terbaik"
    mu, sg = forecast([50, 55, 48, 60, 52, 58, 61])
    assert restock(mu, sg, 8, 10) < restock(mu, sg, 2, 10), "margin tinggi -> stok lebih besar"
    o = Outbox()
    assert o.add("k1", "6012", "hai", 0) and not o.add("k1", "6012", "hai", 0)
    o.fail("k1", 0)
    assert not o.due(0) and o.due(10_000)
    o.ack("k1")
    assert not o.add("k1", "x", "y")
    assert credit_limit(1000, [0, 0, 0]) == 1000 and credit_limit(1000, [20, 25, 30]) < 600
    b = Bus()
    b.on(lambda e: "harga" in e.text.lower(), lambda e: e.channel)
    assert b.emit(
        from_email({"from": "a@b", "subject": "Harga?", "body": "x", "message_id": "1"})
    ) == ["email"]
    assert (
        b.emit(from_email({"from": "a@b", "subject": "Harga?", "body": "x", "message_id": "1"}))
        == []
    )
    print("SELFTEST OK")


if __name__ == "__main__" and "--selftest" in sys.argv:
    _selftest()

