"""python test_nvidia_e2e.py (butuh PostgreSQL): akal.pikir lawan server NVIDIA tiruan: alat, riwayat, anti-ulang, alert gambar."""
import asyncio
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
LOG = []
class H(BaseHTTPRequestHandler):
    def do_POST(s):
        b = json.loads(s.rfile.read(int(s.headers["content-length"])))
        LOG.append(b); last = b["messages"][-1]
        if "SISTEM:" in (last["content"] or "") or "Qr?" in str(last["content"]):
            msg = {"content": "Untuk QR, staf kami beri QR rasmi sekejap lagi. Awak nak bayar guna transfer?"}
        elif last["role"] == "tool":
            msg = {"content": "Siap, saya dah catat satu bale. Nak saya terbitkan invois sekarang?"}
        elif "gambar" in (last["content"] or ""):
            msg = {"content": "**Terima kasih, Aldi.** Boleh, staf kami hantar gambar sekejap lagi ya. Nak terus kunci satu bale?"}
        else:
            msg = {"content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "set_pesanan", "arguments": json.dumps({"produk": GR, "qty": 1})}}]}
        out = json.dumps({"choices": [{"message": msg}]}).encode()
        s.send_response(200); s.send_header("content-type", "application/json"); s.end_headers(); s.wfile.write(out)
    def log_message(s, *a): pass
srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ.update(LLM_BASE_URL=f"http://127.0.0.1:{srv.server_port}/v1", NVIDIA_API_KEY="k")
import vexra_v31_base as v  # noqa: E402
import vexra_v31_akal as A  # noqa: E402
GR = list(v.GRADES)[0]
s = v.Sess(buyer_id="tg:x" + str(time.time()), tenant_id="t")
async def main():
    r1 = await A.pikir(s, "Saya nak satu bale je")
    assert r1 and s.stage == "QUOTE" and (s.grade, s.qty) == (GR, 1), "alat set_pesanan jalan lewat gerbang"
    r2 = await A.pikir(s, "Boleh tolong hantar kan saya gambar")
    assert r2 and not r2[0][0].lower().startswith("terima kasih"), "sapaan berulang ditolak lalu ditulis ulang"
    assert any("gambar" in a for a in r2[1]["alert"]), "staf diberi tahu soal gambar"


asyncio.run(main())
roles = [x["role"] for x in LOG[-1]["messages"]]
assert LOG[0]["model"] == "nvidia/nemotron-3-ultra-550b-a55b" and "chat_template_kwargs" in LOG[0]
assert all(a != b for a, b in zip(roles[1:], roles[2:]) if "tool" not in (a, b)), roles
assert all("anthropic" not in json.dumps(b) for b in LOG)
print("PASS akal lewat NVIDIA tiruan: alat, riwayat berselang-seling, anti-ulang, alert gambar")

