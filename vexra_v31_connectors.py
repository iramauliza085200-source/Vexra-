#  vexra_v31_connectors.py - konektor API global (stdlib). Isi token di ENV; konektor tanpa token otomatis nonaktif.
#  Tes: python vexra_v31_connectors.py --list
import os
import json
import sys
import time

import vexra_v31_bersama as bersama
import threading
import urllib.request
from vexra_v31_url import buka as buka_url
import urllib.parse
import smtplib
from email.message import EmailMessage


def _http(method, url, body=None, headers=None, timeout=20, tries=3):
    data = json.dumps(body).encode() if body is not None else None
    h = {"content-type": "application/json", "user-agent": "vexra-v26"} | (headers or {})
    for i in range(tries):
        try:
            with buka_url(
                urllib.request.Request(url, data, h, method=method), timeout
            ) as r:
                t = r.read().decode()
                return json.loads(t) if t.strip().startswith(("{", "[")) else t
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and i < tries - 1:
                time.sleep(2**i)
                continue
            raise RuntimeError(f"{e.code} {e.read()[:300]!r}") from e


E = os.getenv
#  LLM: router multi-penyedia, jatuh ke penyedia berikutnya bila gagal
#  (nama, env token, url OpenAI-compatible, model bawaan). Ganti model lewat ENV <NAMA>_MODEL.
LLM = [
    (
        "openrouter",
        "OPENROUTER_API_KEY",
        "https://openrouter.ai/api/v1/chat/completions",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
    ),
    (
        "groq",
        "GROQ_API_KEY",
        "https://api.groq.com/openai/v1/chat/completions",
        "openai/gpt-oss-120b",
    ),
    (
        "gemini",
        "GEMINI_API_KEY",
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "gemini-3.5-flash",
    ),
    (
        "nvidia",
        "NVIDIA_API_KEY",
        "https://integrate.api.nvidia.com/v1/chat/completions",
        "nvidia/nemotron-3-ultra-550b-a55b",
    ),
    ("zai", "ZAI_API_KEY", "https://api.z.ai/api/paas/v4/chat/completions", "glm-4.7-flash"),
    (
        "mistral",
        "MISTRAL_API_KEY",
        "https://api.mistral.ai/v1/chat/completions",
        "mistral-small-latest",
    ),
    ("cerebras", "CEREBRAS_API_KEY", "https://api.cerebras.ai/v1/chat/completions", "gpt-oss-120b"),
    (
        "huggingface",
        "HF_TOKEN",
        "https://router.huggingface.co/v1/chat/completions",
        "openai/gpt-oss-120b",
    ),
    (
        "github",
        "GITHUB_MODELS_TOKEN",
        "https://models.github.ai/inference/chat/completions",
        "openai/gpt-4.1-mini",
    ),
    (
        "cohere",
        "COHERE_API_KEY",
        "https://api.cohere.ai/compatibility/v1/chat/completions",
        "command-a-03-2025",
    ),
    ("ollama", "OLLAMA_URL", None, "llama3.1"),
]
BATAS_HARIAN = {"openrouter": 50}  # ubah lewat ENV <NAMA>_RPD
_kunci, _giliran = threading.Lock(), [0]


def _pilih(sudah):
    """Giliran bergilir antar penyedia aktif; lewati yang sedang istirahat atau jatah hariannya habis."""
    hari = time.strftime("%Y-%m-%d", time.gmtime())
    with _kunci:
        aktif = [x for x in LLM if E(x[1])]
        for i in range(len(aktif)):
            x = aktif[(_giliran[0] + i) % len(aktif)]
            nama = x[0]
            batas = int(E(nama.upper() + "_RPD") or BATAS_HARIAN.get(nama, 10**9))
            if nama in sudah or bersama.sisa(f"istirahat:llm:{nama}"):
                continue
            #  jatah harian dihitung bersama, bukan per worker
            if bersama.hitung(f"pakai:{nama}:{hari}", 172800) > batas:
                continue
            _giliran[0] = (_giliran[0] + i + 1) % len(aktif)
            return x


def _hukum(nama, galat) -> None:
    t = str(galat)
    detik = (
        3600 if t.startswith(("401", "402", "403", "404")) else 60 if t.startswith("429") else 15
    )
    bersama.tunda(f"istirahat:llm:{nama}", detik)


def ask(prompt, system="", json_mode=False):
    err, sudah = [], set()
    while x := _pilih(sudah):
        name, env, url, model = x
        sudah.add(name)
        tok = E(env)
        if name == "ollama":
            url, tok = tok.rstrip("/") + "/v1/chat/completions", "ollama"
        msgs = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": prompt}
        ]
        body = {"model": E(name.upper() + "_MODEL") or model, "messages": msgs, "temperature": 0.2}
        if json_mode and name in ("groq", "gemini", "mistral", "cerebras"):
            body["response_format"] = {"type": "json_object"}
        try:
            teks = _http("POST", url, body, {"authorization": "Bearer " + tok}, 60, 1)["choices"][
                0
            ]["message"]["content"]
            if json_mode:
                #  jawaban rusak: coba penyedia lain
                json.loads(teks[teks.find("{") : teks.rfind("}") + 1])
            return name, teks
        except Exception as e:
            err.append(f"{name}: {e}")
            _hukum(name, e)
    raise RuntimeError("Semua LLM gagal, habis jatah, atau belum dikonfigurasi: " + "; ".join(err))


#  Pesan & media sosial (resmi)
def whatsapp(to, text):
    return _http(
        "POST",
        f"https://graph.facebook.com/{E('GRAPH_VERSION', 'v26.0')}/{E('WA_PHONE_NUMBER_ID')}/messages",
        {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}},
        {"authorization": "Bearer " + E("WA_ACCESS_TOKEN", "")},
    )


def telegram(chat_id, text):
    import vexra_v31_telegram as tg  # satu sumber token dan URL untuk seluruh kanal Telegram

    return _http("POST", f"{tg.api()}/bot{tg.token()}/sendMessage", {"chat_id": tg.rujukan(chat_id), "text": text})


def facebook_page_post(msg):
    return _http(
        "POST",
        f"https://graph.facebook.com/{E('GRAPH_VERSION', 'v26.0')}/{E('FB_PAGE_ID')}/feed?"
        + urllib.parse.urlencode({"message": msg, "access_token": E("FB_PAGE_TOKEN", "")}),
    )


def instagram_post(image_url, caption):
    ig, tok = E("IG_USER_ID"), E("FB_PAGE_TOKEN", "")
    c = _http(
        "POST",
        f"https://graph.facebook.com/{E('GRAPH_VERSION', 'v26.0')}/{ig}/media?"
        + urllib.parse.urlencode({"image_url": image_url, "caption": caption, "access_token": tok}),
    )
    return _http(
        "POST",
        f"https://graph.facebook.com/{E('GRAPH_VERSION', 'v26.0')}/{ig}/media_publish?"
        + urllib.parse.urlencode({"creation_id": c["id"], "access_token": tok}),
    )


def linkedin_post(text):
    if not E("LINKEDIN_VERSION"):
        raise RuntimeError("isi LINKEDIN_VERSION (format YYYYMM, lihat dokumentasi LinkedIn)")
    return _http(
        "POST",
        "https://api.linkedin.com/rest/posts",
        {
            "author": E("LI_AUTHOR_URN"),
            "commentary": text,
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        },
        {
            "authorization": "Bearer " + E("LI_TOKEN", ""),
            "LinkedIn-Version": E("LINKEDIN_VERSION"),
            "X-Restli-Protocol-Version": "2.0.0",
        },
        tries=1,
    )


def x_post(text):
    #  berbayar per panggilan
    return _http(
        "POST",
        "https://api.x.com/2/tweets",
        {"text": text},
        {"authorization": "Bearer " + E("X_USER_TOKEN", "")},
    )


def bluesky_post(text):
    s = _http(
        "POST",
        "https://bsky.social/xrpc/com.atproto.server.createSession",
        {"identifier": E("BSKY_HANDLE"), "password": E("BSKY_APP_PASSWORD")},
    )
    return _http(
        "POST",
        "https://bsky.social/xrpc/com.atproto.repo.createRecord",
        {
            "repo": s["did"],
            "collection": "app.bsky.feed.post",
            "record": {
                "text": text,
                "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
        },
        {"authorization": "Bearer " + s["accessJwt"]},
    )


def mastodon_post(text):
    return _http(
        "POST",
        E("MASTODON_URL", "").rstrip("/") + "/api/v1/statuses",
        {"status": text},
        {"authorization": "Bearer " + E("MASTODON_TOKEN", "")},
    )


def discord(text):
    return _http("POST", E("DISCORD_WEBHOOK_URL"), {"content": text})


def line_push(to, text):
    return _http(
        "POST",
        "https://api.line.me/v2/bot/message/push",
        {"to": to, "messages": [{"type": "text", "text": text}]},
        {"authorization": "Bearer " + E("LINE_TOKEN", "")},
    )


def youtube_search(q, n=10):
    return _http(
        "GET",
        "https://www.googleapis.com/youtube/v3/search?"
        + urllib.parse.urlencode(
            {"part": "snippet", "q": q, "maxResults": n, "key": E("YOUTUBE_API_KEY")}
        ),
    )


def email(to, subject, body) -> None:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = E("MAIL_FROM"), to, subject
    m.set_content(body + "\n\n" + E("MAIL_UNSUB_FOOTER", "Balas STOP untuk berhenti."))
    with smtplib.SMTP(E("SMTP_HOST"), int(E("SMTP_PORT", "587"))) as s:
        s.starttls()
        s.login(E("SMTP_USER"), E("SMTP_PASS"))
        s.send_message(m)


#  Data global (sebagian besar tanpa kunci)
def worldbank(ind, cc="all", year="2023"):
    return _http(
        "GET",
        f"https://api.worldbank.org/v2/country/{cc}/indicator/{ind}?format=json&date={year}&per_page=400",
    )


def comtrade(reporter_m49, hs, year, flow="M"):
    return _http(
        "GET",
        f"https://comtradeapi.un.org/data/v1/get/C/A/HS?reporterCode={reporter_m49}&period={year}&cmdCode={hs}&flowCode={flow}",
        headers={"Ocp-Apim-Subscription-Key": E("COMTRADE_KEY", "")},
    )


def fx(base="USD"):
    import vexra_v31_api_pool as P

    return P.ambil("kurs", base=base)


def sanctions(name):
    return _http(
        "GET",
        "https://api.opensanctions.org/search/default?" + urllib.parse.urlencode({"q": name}),
        headers={"authorization": "ApiKey " + E("OPENSANCTIONS_KEY", "")},
    )


def gdelt_news(q):
    return _http(
        "GET",
        "https://api.gdeltproject.org/api/v2/doc/doc?"
        + urllib.parse.urlencode(
            {"query": q, "mode": "artlist", "format": "json", "maxrecords": 50}
        ),
    )


def holidays(cc, year):
    return _http("GET", f"https://date.nager.at/api/v3/PublicHolidays/{year}/{cc}")


def countries():
    return _http(
        "GET", "https://restcountries.com/v3.1/all?fields=cca2,cca3,currencies,languages,region"
    )


def geocode(q):
    import vexra_v31_api_pool as P

    return [P.ambil("geo", q=q)]


def weather(lat, lon):
    return _http(
        "GET",
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&daily=precipitation_sum&timezone=auto",
    )


def sam_gov(q):
    return _http(
        "GET",
        "https://api.sam.gov/opportunities/v2/search?"
        + urllib.parse.urlencode(
            {
                "api_key": E("SAM_API_KEY", ""),
                "title": q,
                "limit": 50,
                "postedFrom": time.strftime("%m/%d/%Y", time.gmtime(time.time() - 30 * 86400)),
                "postedTo": time.strftime("%m/%d/%Y"),
            }
        ),
    )


NEED = {
    "whatsapp": "WA_ACCESS_TOKEN",
    "telegram": "TELEGRAM_BOT_TOKEN",
    "facebook_page_post": "FB_PAGE_TOKEN",
    "instagram_post": "IG_USER_ID",
    "linkedin_post": "LI_TOKEN",
    "x_post": "X_USER_TOKEN",
    "bluesky_post": "BSKY_APP_PASSWORD",
    "mastodon_post": "MASTODON_TOKEN",
    "discord": "DISCORD_WEBHOOK_URL",
    "line_push": "LINE_TOKEN",
    "youtube_search": "YOUTUBE_API_KEY",
    "email": "SMTP_HOST",
    "comtrade": "COMTRADE_KEY",
    "sanctions": "OPENSANCTIONS_KEY",
    "sam_gov": "SAM_API_KEY",
}


def status():
    return {k: bool(E(v)) for k, v in NEED.items()} | {f"llm_{n}": bool(E(e)) for n, e, _, _ in LLM}


if __name__ == "__main__":
    if "--list" in sys.argv or "--selftest" in sys.argv:
        for k, v in status().items():
            print(("AKTIF " if v else "butuh token ") + k)
        print("Tanpa token: worldbank fx gdelt_news holidays countries geocode weather")

