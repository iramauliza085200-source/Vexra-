"""Server MCP: protokol, peran, dan penolakan. Butuh DATABASE_URL."""
import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

from fastapi.testclient import TestClient

import vexra_app
import vexra_v31_erp as erp
import vexra_v31_mcp as mcp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("mcpbos", "sandi-uji-panjang-123", "owner")
erp.user_set("mcpgudang", "sandi-uji-panjang-123", "gudang")
BOS, GD = (erp.login(n, "sandi-uji-panjang-123") for n in ("mcpbos", "mcpgudang"))
c = TestClient(vexra_app.app)


def kirim(metode, params=None, token=BOS, kepala=None, versi=mcp.MODERN):
    p = dict(params or {}, _meta={mcp.META + "protocolVersion": versi, mcp.META + "clientCapabilities": {}})
    h = {"authorization": "Bearer " + token, "mcp-protocol-version": versi, "mcp-method": metode}
    if "name" in p:
        h["mcp-name"] = p["name"]
    h.update(kepala or {})
    return c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": metode, "params": p}, headers=h)


cek(mcp.MODERN in kirim("server/discover").json()["result"]["supportedVersions"], "server/discover")
semua = [t["name"] for t in kirim("tools/list").json()["result"]["tools"]]
gudang = [t["name"] for t in kirim("tools/list", token=GD).json()["result"]["tools"]]
cek("stock" in semua and "po_new" not in semua and "user" not in semua, "hanya aksi baca")
cek("stock" in gudang and "report" not in gudang, "daftar alat mengikuti peran")
r = kirim("tools/call", {"name": "stock", "arguments": {}}).json()["result"]
cek(r["isError"] is False and r["content"][0]["text"], "tools/call stock")
cek(kirim("tools/call", {"name": "po_new", "arguments": {}}).json()["error"]["code"] == -32602, "aksi tulis ditolak")
cek(kirim("tools/call", {"name": "report"}, token=GD).json()["error"]["code"] == -32602, "di luar peran ditolak")
cek(kirim("tools/list", token="palsu").status_code == 401, "token palsu 401")
cek(kirim("tools/list", kepala={"origin": "https://jahat.example"}).status_code == 403, "Origin asing 403")
cek(kirim("tools/list", kepala={"mcp-method": "lain"}).json()["error"]["code"] == -32020, "header tidak cocok")
cek(kirim("tools/list", versi="1900-01-01").json()["error"]["code"] == -32022, "versi asing ditolak")
cek(kirim("tidak/ada").status_code == 404, "metode asing 404")
cek(c.get("/mcp").status_code == 405, "GET 405")
print("\nSEMUA TES MCP LULUS")

