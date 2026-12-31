"""vexra_v31_llm.py - satu-satunya gerbang LLM percakapan (OpenAI-compatible; bawaan NVIDIA Nemotron 3 Ultra).
Akar masalah yang ditutup: dulu 4 jalur Anthropic terpisah (akal, base, growth, agents) dan model lama dicabut
(410) / URL salah (404) lalu bot jadi "AI MATI". Sekarang SEMUA memakai gerbang ini.
ENV: NVIDIA_API_KEY (atau LLM_API_KEY), LLM_MODEL, LLM_BASE_URL, LLM_FALLBACK_MODEL (koma), LLM_THINKING=1, LLM_TIMEOUT
Cek: python vexra_v31_llm.py --cek"""

import asyncio
import json
import logging
import os
import re
import sys
import urllib.request
from vexra_v31_url import buka as buka_url

import httpx

E = os.getenv
BASE = (E("LLM_BASE_URL") or "https://integrate.api.nvidia.com/v1").rstrip("/")
URL = BASE + "/chat/completions"
MODEL = E("LLM_MODEL") or "nvidia/nemotron-3-ultra-550b-a55b"
CADANGAN = [m.strip() for m in (E("LLM_FALLBACK_MODEL") or "").split(",") if m.strip()]
GALAT = {"e": ""}  # alasan gagal terakhir (dibaca akal untuk pesan admin; tidak pernah lagi "?")


def kunci() -> str:
    return E("NVIDIA_API_KEY") or E("LLM_API_KEY") or ""


def bersih(t: str, md: bool = True) -> str:
    """Buang blok pikiran model penalaran, dan markdown yang tampil mentah di Telegram/WhatsApp."""
    t = (t or "").split("</think>")[-1]
    t = re.sub(r"<think>.*?(</think>|$)", "", t, flags=re.S)
    if md:
        t = re.sub(r"\*\*|__|^#{1,6}\s*", "", t, flags=re.M)
    return t.strip()


def _oa(sistem, pesan):
    """Pesan gaya Anthropic (blok text/tool_use/tool_result) -> format OpenAI."""
    out = [{"role": "system", "content": sistem}]
    for m in pesan:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": m["role"], "content": c})
        elif m["role"] == "assistant":
            tk = "\n".join(b.get("text", "") for b in c if b.get("type") == "text").strip()
            tc = [
                {
                    "id": b["id"],
                    "type": "function",
                    "function": {
                        "name": b["name"],
                        "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False),
                    },
                }
                for b in c
                if b.get("type") == "tool_use"
            ]
            if tk or tc:
                out.append({"role": "assistant", "content": tk or None, **({"tool_calls": tc} if tc else {})})
        else:
            for b in c:
                if b.get("type") == "tool_result":
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": b["content"]})
                elif b.get("type") == "text":
                    out.append({"role": "user", "content": b["text"]})
    return out


def _urai(j):
    try:
        m = j["choices"][0]["message"]
    except Exception:
        return None
    blok = []
    if teks := bersih(m.get("content") or ""):
        blok.append({"type": "text", "text": teks})
    for t in m.get("tool_calls") or []:
        f = t.get("function") or {}
        try:
            a = json.loads(f.get("arguments") or "{}")
        except Exception:
            a = {}
        blok.append(
            {
                "type": "tool_use",
                "id": t.get("id") or f"t{len(blok)}",
                "name": f.get("name", ""),
                "input": a if isinstance(a, dict) else {},
            }
        )
    if not blok:
        return None
    pakai = any(b["type"] == "tool_use" for b in blok)
    return {"content": blok, "stop_reason": "tool_use" if pakai else "end_turn"}


def _alat(tools):
    return [
        {
            "type": "function",
            "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]},
        }
        for t in tools
    ]


async def pesan(sistem, msgs, tools=None, max_tokens=2000, temperature=0.5):
    """Satu giliran. Mengembalikan {'content': [blok text/tool_use], 'stop_reason'} atau None (alasan di GALAT)."""
    k = kunci()
    if not k:
        GALAT["e"] = "NVIDIA_API_KEY kosong"
        return None
    body = {"messages": _oa(sistem, msgs), "temperature": temperature, "max_tokens": max_tokens}
    if tools:
        body.update(tools=_alat(tools), tool_choice="auto")
    if E("LLM_THINKING", "0") != "1":
        body["chat_template_kwargs"] = {"enable_thinking": False}  # penalaran memakan token -> balasan kosong
    for model in [MODEL, *CADANGAN]:
        body["model"] = model
        for coba in range(2):
            try:
                async with httpx.AsyncClient(timeout=float(E("LLM_TIMEOUT", "45"))) as c:
                    r = await c.post(URL, json=body, headers={"authorization": "Bearer " + k})
                if r.status_code == 200:
                    if x := _urai(r.json()):
                        return x
                    GALAT["e"] = f"{model}: balasan kosong (token habis oleh penalaran?)"
                    body["max_tokens"] = min(body["max_tokens"] * 2, 8000)
                    continue
                GALAT["e"] = f"{model} {r.status_code}: {r.text[:200]}"
                logging.getLogger("vexra.llm").warning("LLM menolak: %s", GALAT["e"])
                if r.status_code == 400 and body.pop("chat_template_kwargs", None):
                    continue  # model tidak mengenal saklar penalaran: ulangi tanpa itu
                if r.status_code in (404, 410):
                    break  # model/URL salah atau dicabut: coba model cadangan
                if r.status_code < 500 and r.status_code != 429:
                    return None
            except Exception as e:
                GALAT["e"] = f"{model} {type(e).__name__}"
            await asyncio.sleep(1 + coba)
    return None


def tanya(sistem, user, max_tokens=2000, timeout=90):
    """Versi sinkron untuk skrip non-async (agents.py). Galat dilempar, bukan ditelan."""
    k = kunci()
    if not k:
        raise RuntimeError("NVIDIA_API_KEY kosong")
    body = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "temperature": 0.3,
        "messages": [{"role": "system", "content": sistem}, {"role": "user", "content": user}],
    }
    if E("LLM_THINKING", "0") != "1":
        body["chat_template_kwargs"] = {"enable_thinking": False}
    req = urllib.request.Request(
        URL, json.dumps(body).encode(), {"authorization": "Bearer " + k, "content-type": "application/json"}
    )
    with buka_url(req, timeout) as r:
        return bersih(json.load(r)["choices"][0]["message"].get("content") or "", md=False)


if __name__ == "__main__" and "--cek" in sys.argv:
    r = asyncio.run(pesan("Balas satu kalimat.", [{"role": "user", "content": "tes"}]))
    print("AI HIDUP:" if r else "AI MATI:", r["content"] if r else GALAT["e"])

