"""python test_manusia.py  (tanpa internet/DB): 10 ide manusia + gerbang LLM dengan httpx dipalsukan."""
import asyncio
import os
import time
from types import SimpleNamespace as N

os.environ["NVIDIA_API_KEY"] = "k"
os.environ["LLM_FALLBACK_MODEL"] = "cadangan/model"
import vexra_v31_llm as G  # noqa: E402
import vexra_v31_manusia as M  # noqa: E402

#  --- ide ---
assert M.bahasa("Nak cari bale knitwear Ade la") == "ms" and M.bahasa("gak bisa kirim banget") == "id"
assert M.bahasa("how much is the price") == "en" and M.bahasa("Qr?", "id") == "id" and M.bahasa("Qr?") == "ms"
assert M.emosi("mahal la") == "ragu" and M.emosi("scam ni") == "marah" and M.emosi("ok") == "netral"
assert M.maks_kata("Qr?") == 18 and M.maks_kata("a " * 40) == 60
assert M.slot_kosong(N(grade=None, qty=0)) == "gred/jenis bale" and M.slot_kosong(N(grade="A", qty=1)) == ""
assert M.waktu(time.mktime((2026, 12, 20, 15, 0, 0, 0, 0, 0)) - time.timezone + 8 * 3600)["luar_jam"] in (True, False)
assert any("gambar" in a for a in M.minta_media("Boleh tolong hantar kan saya gambar", "tg:1"))
assert any("QR" in a for a in M.minta_media("Qr?", "tg:1")) and not M.minta_media("harga?", "tg:1")
h = [["pelanggan", "saya nak satu bale je"], ["toko", "Harga satu bale RM350 ya"]]
assert [m["role"] for m in M.giliran(h, "gambar?")] == ["user", "assistant", "user"]
assert M.giliran([["toko", "x"]], "hai") == [{"role": "user", "content": "hai"}]
assert "berulang" in M.ulang("Terima kasih, Aldi. Harga RM350.", h)
assert "pembuka" in M.ulang("Harga satu bale RM350 ya, lagi?", h) and "satu pertanyaan" in M.ulang("a? b?", [])
assert M.ulang("Boleh, staf kirim gambar sekejap lagi.", h) == ""
assert M.rapikan("**Karena** Anda mau kirim", "nak hantar je", h) == "Kerana awak nak hantar"
assert M.rapikan("**Karena** Anda", "gak bisa deh", h) == "Karena Anda"
assert M.jeda(["x" * 400]) == 2.5 and M.jeda([]) == 0.0
assert M.petunjuk(N(grade="A", qty=0, lang="ms"), "Qr?", h, 0)["permintaan_khusus"]

#  --- gerbang LLM: model dicabut (410) -> cadangan; balasan kosong -> ulang; 400 -> tanpa saklar penalaran ---
log = []


def palsu(urutan):
    class R:
        def __init__(s, kode, j):
            s.status_code, s._j, s.text = kode, j, str(j)

        def json(s):
            return s._j

    class C:
        def __init__(s, **k): pass
        async def __aenter__(s): return s
        async def __aexit__(s, *e): return False
        async def post(s, url, json=None, headers=None):
            log.append((json["model"], json["max_tokens"], "chat_template_kwargs" in json))
            return R(*urutan.pop(0))
    return C


ok = {"choices": [{"message": {"content": "<think>x</think>**Boleh** ya"}}]}
kosong = {"choices": [{"message": {"content": None}, "finish_reason": "length"}]}
alat = {"choices": [{"message": {"content": None, "tool_calls": [{"id": "c1", "function": {"name": "set_pesanan", "arguments": '{"produk":"A","qty":1}'}}]}}]}
G.httpx.AsyncClient = palsu([(410, {"d": "Gone"}), (200, kosong), (200, ok)])
r = asyncio.run(G.pesan("s", [{"role": "user", "content": "hai"}]))
assert r["content"][0]["text"] == "Boleh ya" and r["stop_reason"] == "end_turn", r
assert log[0][0] == G.MODEL and log[1][0] == "cadangan/model" and log[2][1] == 2 * log[1][1], log
log.clear()
G.httpx.AsyncClient = palsu([(400, {"e": "x"}), (200, alat)])
r = asyncio.run(G.pesan("s", [{"role": "user", "content": "hai"}], [{"name": "set_pesanan", "description": "d", "input_schema": {"type": "object"}}]))
assert log[0][2] and not log[1][2] and r["stop_reason"] == "tool_use" and r["content"][0]["input"] == {"produk": "A", "qty": 1}
oa = G._oa("sis", [{"role": "user", "content": "hai"}, {"role": "assistant", "content": r["content"]}, {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "{}"}]}])
assert [m["role"] for m in oa] == ["system", "user", "assistant", "tool"] and oa[2]["tool_calls"][0]["id"] == "c1"
G.httpx.AsyncClient = palsu([(401, {"e": "x"})])
assert asyncio.run(G.pesan("s", [{"role": "user", "content": "hai"}])) is None and "401" in G.GALAT["e"]
print("PASS manusia + gerbang LLM")

