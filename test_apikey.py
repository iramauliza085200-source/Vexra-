"""API key, OpenAPI, MCP tulis, dan jurnal terkunci. Butuh DATABASE_URL."""
import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

from fastapi.testclient import TestClient

import vexra_app
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_mcp as mcp


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


erp.user_set("kbos", "sandi-uji-panjang-123", "owner")
T = erp.login("kbos", "sandi-uji-panjang-123")
c = TestClient(vexra_app.app)


def api(aksi, data, tok):
    return c.post("/api/" + aksi, json=data, headers={"authorization": "Bearer " + tok})


def buat(**d):
    k = api("kunci_buat", dict(pemakai="kbos", nama="uji", hari=7, **d), T).json()["result"].split()[-1]
    return {"kunci": k, "id": __import__("hashlib").sha256(k.encode()).hexdigest()[:16]}


baca = buat()
tulis = buat(tulis=True, aksi=["stock", "tugas_selesai"])
K, W = baca["kunci"], tulis["kunci"]
cek(api("stock", {}, K).status_code == 200, "kunci baca membaca")
cek(c.get("/ext/ringkas", headers={"x-api-key": K}).status_code == 200, "/ext/ringkas memakai kunci yang sama")
cek(api("tugas_selesai", {"id": 1}, K).status_code == 403, "kunci baca tidak bisa menulis")
cek(api("kunci_list", {}, K).status_code == 403, "kunci tidak bisa mengelola kunci")
cek(api("report", {}, W).status_code == 403, "di luar daftar aksi ditolak")
cek(api("kunci_buat", {"pemakai": "kbos", "nama": "x", "hari": 1, "tulis": True}, T).status_code == 400, "tulis tanpa daftar ditolak")
cek(api("kunci_buat", {"pemakai": "kbos", "nama": "x", "hari": 1, "aksi": ["user"]}, T).status_code == 400, "aksi akun ditolak")

doc = c.get("/mitra/openapi.json", headers={"authorization": "Bearer " + W}).json()
cek(set(doc["paths"]) == {"/api/stock", "/api/tugas_selesai"}, "OpenAPI mengikuti izin kunci")
try:
    from openapi_spec_validator import validate
    validate(c.get("/mitra/openapi.json", headers={"authorization": "Bearer " + T}).json())
    print("PASS OpenAPI 3.1 sah menurut validator")
except ImportError:
    print("LEWATI validator OpenAPI tidak terpasang")


def rpc(metode, tok, **p):
    p["_meta"] = {mcp.META + "protocolVersion": mcp.MODERN, mcp.META + "clientCapabilities": {}}
    h = {"authorization": "Bearer " + tok, "mcp-protocol-version": mcp.MODERN, "mcp-method": metode}
    if "name" in p:
        h["mcp-name"] = p["name"]
    return c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": metode, "params": p}, headers=h).json()


def alat(tok):
    return {t["name"] for t in rpc("tools/list", tok)["result"]["tools"]}


cek("tugas_selesai" in alat(W) and "tugas_selesai" not in alat(K) | alat(T), "alat tulis hanya untuk kunci tulis")
v.buat_tugas(erp.TENANT, "uji", "uji_kunci", "coba")
tid = v.sql("SELECT MAX(id) FROM crm_tasks").fetchone()[0]
r = rpc("tools/call", W, name="tugas_selesai", arguments={"id": tid})["result"]
cek(r["isError"], "tulis tanpa kunci_idempoten ditolak")
arg = {"id": tid, "kunci_idempoten": "uji-idempoten-0001"}
a, b = (rpc("tools/call", W, name="tugas_selesai", arguments=dict(arg))["result"] for _ in range(2))
cek(not a["isError"] and a["content"] == b["content"], "panggilan ulang tidak menulis dua kali")

api("kunci_cabut", {"id": baca["id"]}, T)
cek(api("stock", {}, K).status_code == 401, "kunci dicabut mati")
v.sql("UPDATE erp_api_key SET expires=0 WHERE substr(h,1,16)=%s", (tulis["id"],))
cek(api("stock", {}, W).status_code == 401, "kunci kedaluwarsa mati")

v.sql("INSERT INTO gl_entries(day,memo,src,by_user) VALUES('2026-12-28','uji','uji:kunci','uji') ON CONFLICT DO NOTHING")
eid = v.sql("SELECT id FROM gl_entries WHERE src='uji:kunci'").fetchone()[0]
v.sql("INSERT INTO gl_lines(entry_id,account,debit,credit) VALUES(%s,'1000',1,0)", (eid,))
for q in ("UPDATE gl_lines SET debit=9 WHERE entry_id=%s", "DELETE FROM gl_lines WHERE entry_id=%s",
          "UPDATE gl_entries SET memo='x' WHERE id=%s", "DELETE FROM gl_entries WHERE id=%s"):
    try:
        v.sql(q, (eid,))
    except Exception as e:  # noqa: BLE001
        cek("append-only" in str(e), "jurnal menolak " + q.split(" WHERE")[0])
    else:
        raise AssertionError("jurnal bisa diubah: " + q)
print("\nSEMUA TES API KEY LULUS")

