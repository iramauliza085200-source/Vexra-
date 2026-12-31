"""VEXRA TITAN core. Python 3.10+, stdlib saja (Windows: pip install tzdata)."""

from vexra_v31_waktu import hari_ini
import sys
import os
import json
import math
import time
import hmac
import hashlib
import db as pg
import urllib.request
from vexra_v31_url import buka as buka_url
import urllib.parse
from datetime import datetime, timedelta, timezone, date
from decimal import Decimal as D, ROUND_UP
from zoneinfo import ZoneInfo

#  ISO2 ISO3 M49 zona
RAW = """ID IDN 360 Asia/Jakarta;MY MYS 458 Asia/Kuala_Lumpur;SG SGP 702 Asia/Singapore;TH THA 764 Asia/Bangkok;VN VNM 704 Asia/Ho_Chi_Minh
PH PHL 608 Asia/Manila;CN CHN 156 Asia/Shanghai;JP JPN 392 Asia/Tokyo;KR KOR 410 Asia/Seoul;IN IND 699 Asia/Kolkata
PK PAK 586 Asia/Karachi;BD BGD 50 Asia/Dhaka;AU AUS 36 Australia/Sydney;NZ NZL 554 Pacific/Auckland;AE ARE 784 Asia/Dubai
SA SAU 682 Asia/Riyadh;QA QAT 634 Asia/Qatar;KW KWT 414 Asia/Kuwait;OM OMN 512 Asia/Muscat;TR TUR 792 Europe/Istanbul
IL ISR 376 Asia/Jerusalem;HK HKG 344 Asia/Hong_Kong;EG EGY 818 Africa/Cairo;MA MAR 504 Africa/Casablanca;ZA ZAF 710 Africa/Johannesburg
NG NGA 566 Africa/Lagos;KE KEN 404 Africa/Nairobi;GH GHA 288 Africa/Accra;DE DEU 276 Europe/Berlin;FR FRA 251 Europe/Paris
IT ITA 380 Europe/Rome;ES ESP 724 Europe/Madrid;NL NLD 528 Europe/Amsterdam;BE BEL 56 Europe/Brussels;PL POL 616 Europe/Warsaw
SE SWE 752 Europe/Stockholm;DK DNK 208 Europe/Copenhagen;FI FIN 246 Europe/Helsinki;NO NOR 579 Europe/Oslo;CH CHE 757 Europe/Zurich
AT AUT 40 Europe/Vienna;PT PRT 620 Europe/Lisbon;GR GRC 300 Europe/Athens;CZ CZE 203 Europe/Prague;GB GBR 826 Europe/London
US USA 842 America/New_York;CA CAN 124 America/Toronto;MX MEX 484 America/Mexico_City;BR BRA 76 America/Sao_Paulo;CL CHL 152 America/Santiago"""
C = {
    p[0]: {"iso3": p[1], "m49": p[2], "tz": p[3]}
    for p in (x.split() for x in RAW.replace("\n", ";").split(";"))
}
assert len(C) == 50

db = pg.connect(os.getenv("TITAN_DB", "titan.db"), check_same_thread=False)
db.executescript("""
CREATE TABLE IF NOT EXISTS lead(id TEXT PRIMARY KEY, src TEXT, country TEXT, title TEXT, seen TEXT);
CREATE TABLE IF NOT EXISTS ledger(n BIGSERIAL PRIMARY KEY, body TEXT, prev TEXT, h TEXT);
CREATE TABLE IF NOT EXISTS outbox(key TEXT PRIMARY KEY, channel TEXT, rcpt TEXT, body TEXT, ts DOUBLE PRECISION);""")
KEY = os.getenv("TITAN_HMAC", "").encode()


def canon(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":"), default=str)


def sha(o):
    return hashlib.sha256(canon(o).encode()).hexdigest()


def mac(s):
    return hmac.new(KEY or b"DEV-ONLY", s.encode(), hashlib.sha256).hexdigest()


def log(actor, event, **data) -> None:
    with db.tx():
        row = db.execute("SELECT h FROM ledger ORDER BY n DESC LIMIT 1").fetchone()
        prev = row[0] if row else ""
        body = canon(
            {"a": actor, "e": event, "d": data, "t": datetime.now(timezone.utc).isoformat()}
        )
        db.execute(
            "INSERT INTO ledger(body,prev,h) VALUES(%s,%s,%s)",
            (body, prev, mac(canon([prev, body]))),
        )


def verify():
    prev = ""
    for body, p, h in db.execute("SELECT body,prev,h FROM ledger ORDER BY n"):
        if p != prev or not hmac.compare_digest(h, mac(canon([p, body]))):
            return False
        prev = h
    return True


#  uang: Decimal, bukan float
def price_floor(cogs, freight, fx_buf, ops, margin):
    m = D(str(margin))
    if not 0 <= m < 1:
        raise ValueError("margin harus 0 <= m < 1")
    cost = sum(D(str(x)) for x in (cogs, freight, fx_buf, ops))
    return (cost / (1 - m)).quantize(D("0.01"), ROUND_UP)


def next_offer(current, floor, rnd, got_something, step=D("0.02"), max_rounds=3):
    """Diskon hanya bila ada timbal balik (volume/termin) dan putaran masih ada."""
    if not got_something or rnd > max_rounds:
        return max(current, floor)
    return max(floor, (current * (1 - step)).quantize(D("0.01"), ROUND_UP))


#  gerbang kirim
def killed():
    return os.path.exists("KILL")


def queue_draft(deal, channel, rcpt, ver, intent, text, price, floor, opted_in, cap=20):
    if killed():
        return "BLOK: kill-switch"
    if not opted_in:
        return "BLOK: penerima belum setuju dihubungi"
    if D(str(price)) < D(str(floor)):
        return "BLOK: di bawah harga lantai"
    key = sha([deal, channel, rcpt, ver, intent])
    with db.tx():
        n = db.execute(
            "SELECT COUNT(*) FROM outbox WHERE channel=%s AND ts>%s", (channel, time.time() - 86400)
        ).fetchone()[0]
        if n >= cap:
            return "BLOK: batas harian"
        cur = db.execute(
            "INSERT INTO outbox VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (key, channel, rcpt, text, time.time()),
        )
    if not cur.rowcount:
        return "BLOK: duplikat"
    log("system", "draft", deal=deal, channel=channel, key=key)
    return "DRAFT"


#  sumber data publik tanpa API key
def http(url, payload=None, tries=3):
    for i in range(tries):
        if killed():
            raise RuntimeError("penghentian darurat sedang aktif")
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode() if payload else None,
                headers={
                    "User-Agent": "VexraTitan/1.0",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            with buka_url(req, 30) as r:
                return json.load(r)
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2**i * 2)


def qs(base, **p):
    return base + "?" + urllib.parse.urlencode(p)


def ted(word):
    since = (hari_ini() - timedelta(days=30)).strftime("%Y%m%d")
    j = http(
        "https://api.ted.europa.eu/v3/notices/search",
        {
            "query": f'FT~"{word}" AND publication-date>={since}',
            "fields": ["publication-number", "notice-title", "buyer-country"],
            "limit": 50,
        },
    )
    for n in j.get("notices", []):
        t = n.get("notice-title") or {}
        title = t.get("eng") or next(iter(t.values()), "")
        yield n["publication-number"], (n.get("buyer-country") or [""])[0], str(title)


def worldbank(word):
    j = http(
        qs("https://search.worldbank.org/api/v2/procnotices", format="json", rows=50, qterm=word)
    )
    rows = j.get("procnotices", [])
    for n in rows.values() if isinstance(rows, dict) else rows:
        yield n.get("id", ""), n.get("project_ctry_name", ""), n.get("bid_description", "")


def uk(word):
    since = (hari_ini() - timedelta(days=14)).isoformat()
    j = http(
        qs(
            "https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search",
            publishedFrom=since,
            limit=100,
        )
    )
    for r in j.get("releases", []):
        title = r.get("tender", {}).get("title", "")
        if word.lower() in title.lower():
            yield r.get("id", ""), "GBR", title


def indicator(code):
    ids = ";".join(C)
    j = http(
        f"https://api.worldbank.org/v2/country/{ids}/indicator/{code}?format=json&mrnev=1&per_page=100"
    )
    return {x["country"]["id"]: x["value"] for x in j[1] if x["value"] is not None}


def comtrade(iso2, hs, year):
    j = http(
        qs(
            f"https://comtradeapi.un.org/public/v1/preview/C/A/HS",
            reporterCode=C[iso2]["m49"],
            period=year,
            cmdCode=hs,
            flowCode="M",
            partnerCode=0,
        )
    )
    return max((x.get("primaryValue") or 0 for x in j.get("data", [])), default=0)


#  radar
def norm_title(t):
    return " ".join("".join(c if c.isalnum() else " " for c in t.lower()).split())


def radar(word, hs) -> None:
    word = word.replace('"', "")
    new = 0
    for name, src in (("TED", ted), ("WorldBank", worldbank), ("UK", uk)):
        try:
            for ref, ctry, title in src(word):
                if not title:
                    continue
                new += db.execute(
                    "INSERT INTO lead VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (
                        sha([norm_title(title), ctry])[:16],
                        f"{name}:{ref}",
                        ctry,
                        title,
                        hari_ini().isoformat(),
                    ),
                ).rowcount
            print("ok", name)
        except Exception as e:
            print("GAGAL", name, e)
    imports, infl = {}, {}
    try:
        infl = indicator("FP.CPI.TOTL.ZG")
    except Exception as e:
        print("GAGAL inflasi", e)
    for cc in C:
        try:
            imports[cc] = comtrade(cc, hs, hari_ini().year - 2)
        except Exception as e:
            print("GAGAL comtrade", cc, e)
        time.sleep(1.5)
    top = math.log1p(max(imports.values(), default=0)) or 1
    rank = []
    for cc, v in imports.items():
        if not v:
            continue
        risk = min(max(infl.get(cc, 20), 0) / 40, 1)  # proksi kasar: inflasi
        rank.append((0.7 * math.log1p(v) / top + 0.3 * (1 - risk), cc, v))
    print(f"{new} lead baru. Top 10 pasar impor HS {hs}:")
    for s, cc, v in sorted(rank, reverse=True)[:10]:
        print(f"  {cc} skor={s:.3f} impor=USD {v:,.0f}")
    log("system", "radar", word=word, hs=hs, new=new)


def next_run_utc(cc, hour=9):
    """Aman terhadap DST."""
    z = ZoneInfo(C[cc]["tz"])
    now = datetime.now(z)
    run = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if run <= now:
        run += timedelta(days=1)
    return run.astimezone(timezone.utc)


def test() -> None:
    assert price_floor(70, 5, 2, 3, 0.2) == D("100.00")
    assert next_offer(D("101"), D("100"), 1, True) == D("100")
    assert next_offer(D("120"), D("100"), 1, False) == D("120")
    assert queue_draft("t", "email", "x", 1, "q", "hi", 99, 100, True).startswith("BLOK")
    log("test", "ping")
    assert verify()
    print("SEMUA TES LULUS")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["test"]:
        test()
    elif a[:1] == ["radar"] and len(a) == 3:
        radar(a[1], a[2])
    elif a[:1] == ["verify"]:
        print(verify())
    elif a[:1] == ["jadwal"]:
        [print(c, next_run_utc(c)) for c in C]
    else:
        print("pakai: test | radar <kata> <hs> | verify | jadwal")

