"""Log JSON per permintaan dengan trace-id W3C. python test_jejak.py"""
import json, logging
from starlette.testclient import TestClient
import vexra_v31 as A

baris = []
class Tangkap(logging.Handler):
    def emit(self, r): baris.append(json.loads(r.getMessage()))
A.LOG.addHandler(Tangkap())

async def app(scope, receive, send):
    if scope["path"] == "/rusak":
        raise RuntimeError("rahasia 0812")
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})

c = TestClient(A.Guarded(app), base_url="http://localhost", raise_server_exceptions=False)
T = "4bf92f3577b34da6a3ce929d0e0e4736"
r = c.get("/r/6281234567890?k=rahasia", headers={"traceparent": f"00-{T}-00f067aa0ba902b7-01"})
assert r.headers["x-request-id"] == T and baris[-1]["jalur"] == "/r/:id" and baris[-1]["status"] == 200, (r.status_code, baris)
assert "rahasia" not in json.dumps(baris)
assert len(c.get("/a", headers={"traceparent": "ngawur"}).headers["x-request-id"]) == 32
c.get("/rusak")
assert baris[-1]["galat"] == "RuntimeError" and "0812" not in json.dumps(baris[-1]), baris[-1]
print("LULUS jejak")

