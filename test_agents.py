"""python test_agents.py   (tanpa internet, LLM dipalsukan)"""

import json
import vexra_v31_agents as AG
import vexra_v31_connectors as K
import vexra_v31_deal as X

P = json.load(open("policy.example.json"))["HQ"]["SKU-1"]["PT Contoh"]
BAIK = P | {"price": 100, "qty": 100, "sanctioned": False}
dipanggil = []


def llm(skor):
    def ask(prompt, system="", json_mode=False):
        dipanggil.append(prompt)
        return "palsu", json.dumps({"score": skor, "reason": "uji"})

    return ask


def mati(*a) -> None:
    raise RuntimeError("429")


r = AG.panel_penuh(BAIK, llm(0.9))
assert r["putusan"] == "REKOMENDASI_LANJUT" and len(r["agen"]) == 12 and len(dipanggil) == 12, r
assert AG.panel_penuh(BAIK, mati)["putusan"] == "TAHAN_LLM"
assert AG.panel_penuh(BAIK, llm(0.1))["putusan"] == "ESKALASI_MANUSIA"
assert AG.panel_penuh(BAIK, llm(7))["putusan"] == "TAHAN_LLM"
dipanggil.clear()
assert AG.panel_penuh(BAIK | {"sanctioned": True}, llm(0.9))["putusan"] == "TOLAK"
assert (
    AG.panel_penuh(BAIK | {"new_buyer": True, "bank_changed": True, "urgent": True}, llm(0.9))["putusan"]
    == "TOLAK"
)
assert (
    AG.panel_penuh({k: v for k, v in BAIK.items() if k != "cash"}, llm(0.9))["putusan"] == "DATA_KURANG"
)
assert AG.panel_penuh(BAIK | {"urgent": "false"}, llm(0.9))["putusan"] == "DATA_KURANG" and not dipanggil
#  rumus dihitung ulang dengan tangan
h = {a["agen"]: a["hitungan"] for a in r["agen"]}
assert abs(h["Risk Auditor"]["peluang_gagal_bayar"] - 1 / 14) < 1e-9
assert abs(h["Risk Auditor"]["kerugian_harapan"] - (1 / 14) * 0.6 * 5000) < 1e-9
assert (
    abs(h["Quant Pricing"]["margin_persen"] - 30) < 1e-9
    and h["Cash Forecaster"]["kas_terendah"] == 48000
)
assert abs(h["Mediator"]["tawaran_balik"] - (85 + 102) / 2) < 1e-9
#  alur deal penuh
d = {"buyer": "PT Contoh", "price": 100, "qty": 100}
assert X.evaluate(d, P, lambda c: AG.panel_penuh(c, llm(0.9)))["status"] == "MENUNGGU_PERSETUJUAN"
assert X.evaluate(d, P, lambda c: AG.panel_penuh(c, mati))["status"] == "TAHAN_LLM"
assert not any("PT Contoh" in p for p in dipanggil)
#  router: bergilir rata, yang kena 429 diistirahatkan, jatah harian dihormati
import os

for x in K.LLM:
    os.environ.pop(x[1], None)
os.environ.update(OPENROUTER_API_KEY="a", GROQ_API_KEY="b", GEMINI_API_KEY="c", OPENROUTER_RPD="2")
asli = K._http
K._http = lambda *a, **k: {"choices": [{"message": {"content": '{"score":1}'}}]}
urut = [K.ask("p", "s", True)[0] for _ in range(9)]
assert (
    urut[:3] == ["openrouter", "groq", "gemini"]
    and urut.count("openrouter") == 2
    and set(urut) == {"openrouter", "groq", "gemini"}
), urut
K.bersama.hapus(*(f"{a}:{n}" for n in ("openrouter", "groq", "gemini") for a in ("istirahat:llm", f"pakai:{n}")), *(f"pakai:{n}:{__import__('time').strftime('%Y-%m-%d', __import__('time').gmtime())}" for n in ("openrouter", "groq", "gemini")))


def http(m, url, *a, **k):
    if "groq" in url:
        raise RuntimeError("429 b'limit'")
    return {
        "choices": [{"message": {"content": "rusak" if "openrouter" in url else '{"score":1}'}}]
    }


K._http = http
assert [K.ask("p", "s", True)[0] for _ in range(4)] == ["gemini"] * 4 and K.bersama.sisa("istirahat:llm:groq") > 0
K._http = asli
print("TES AGEN + DEAL + ROUTER OK")

