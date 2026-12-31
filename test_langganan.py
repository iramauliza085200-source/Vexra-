import contextlib
import hashlib
import hmac
import json
import os
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient

import vexra_v31_langganan as L


class Bot:
    TENANT = "t1"

    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)

    def sql(self, q, a=()):
        q = q.replace("%s", "?")
        if q.startswith("INSERT INTO langganan("):
            q = q.replace("INSERT INTO", "INSERT OR IGNORE INTO").replace(
                " ON CONFLICT DO NOTHING", ""
            )
        return self.db.execute(q, a)

    def tx(self):
        return contextlib.nullcontext()


def test_siklus(monkeypatch):
    monkeypatch.setenv("LANGGANAN_PROVIDER", "creem")
    monkeypatch.setenv("CREEM_WEBHOOK_SECRET", "rahasia")
    monkeypatch.setenv("ADMIN_API_KEY", "kunci-uji")
    app = FastAPI()

    @app.post("/tulis")
    def tulis():
        return {}

    L.pasang(app, Bot())
    c = TestClient(app)

    def kirim(i, jenis, ms, tenant="t1", tanda=None):
        obj = {
            "object": "subscription",
            "id": "sub_1",
            "metadata": {"tenant_id": tenant},
            "current_period_end_date": "2099-01-01T00:00:00Z",
        }
        b = json.dumps({"id": i, "eventType": jenis, "created_at": ms, "object": obj}).encode()
        t = tanda or hmac.new(b"rahasia", b, hashlib.sha256).hexdigest()
        return c.post(L.RUTE, content=b, headers={"creem-signature": t})

    assert c.post("/tulis").status_code == 200  # masa uji coba
    assert kirim("a", "subscription.paid", 10, tanda="salah").status_code == 401
    assert kirim("b", "subscription.canceled", 20).json()["status"] == "DITERAPKAN"
    assert c.post("/tulis").status_code == 402
    assert c.get("/v31/langganan", headers={"X-API-Key": "kunci-uji"}).json()["aktif"] is False
    assert kirim("c", "subscription.paid", 15).json()["status"] == "USANG"
    assert kirim("d", "subscription.paid", 30).json()["status"] == "DITERAPKAN"
    assert kirim("d", "subscription.paid", 30).json()["status"] == "ULANGAN"
    assert c.post("/tulis").status_code == 200
    assert (
        kirim("e", "subscription.canceled", 40, tenant="lain").json()["status"] == "DITERAPKAN"
    )  # dikenali lewat sub_id tersimpan
    assert L.aksi_baca("/api/login") and not L.aksi_baca("/api/adjust")
    assert c.get("/v31/langganan").status_code == 401


if __name__ == "__main__":
    from types import SimpleNamespace

    test_siklus(SimpleNamespace(setenv=os.environ.__setitem__))
    print("LULUS langganan")

