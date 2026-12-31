#  vexra_v31_core.py - mesin inti VEXRA v31: 88 modul berfungsi (PostgreSQL, Decimal, rantai hash), panel 12 agen AI berbobot, penarik API, rute FastAPI.
#  Tes: python vexra_v31_core.py --selftest | Produksi: uvicorn vexra_app:app --host 127.0.0.1 --port 8000 (satu proses)
#  ENV: V26_KEYS=OWNER:kunci1,MANAGER:kunci2,ADMIN:kunci3 | kunci LLM: lihat vexra_v31_connectors.py | FX_URL | VEXRA_V26_DB (default memori; isi path untuk permanen)
import os
import re
import hashlib
import json
import time
import db as pg
import threading
import urllib.request
from vexra_v31_url import buka as buka_url
import urllib.error
import http.server
import hmac
import logging
from decimal import Decimal as D
import sys
from vexra_v31_titik import Titik
import vexra_v31_aura as A

LOCK = threading.RLock()
log = logging.getLogger("vexra.core")
DB = pg.connect(
    os.environ.get(
        "VEXRA_V26_DB",
        ":memory:" if "--selftest" in __import__("sys").argv else "vexra_v31_core.db",
    ),
    check_same_thread=False,
    isolation_level=None,
)
DB.executescript("""
CREATE TABLE IF NOT EXISTS audit(id BIGSERIAL PRIMARY KEY, ts DOUBLE PRECISION, company TEXT, payload TEXT, prev TEXT, hash TEXT);
CREATE OR REPLACE FUNCTION tolak_ubah() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'append-only' USING ERRCODE='23000'; END $$;
CREATE OR REPLACE TRIGGER a_u BEFORE UPDATE ON audit FOR EACH ROW EXECUTE FUNCTION tolak_ubah();
CREATE OR REPLACE TRIGGER a_d BEFORE DELETE ON audit FOR EACH ROW EXECUTE FUNCTION tolak_ubah();
CREATE TABLE IF NOT EXISTS ent(company TEXT, module INT, key TEXT, state TEXT, data TEXT, exp DOUBLE PRECISION, PRIMARY KEY(company,module,key));
CREATE TABLE IF NOT EXISTS led(id BIGSERIAL PRIMARY KEY, company TEXT, ref TEXT, acct TEXT, side TEXT, amt TEXT);
CREATE TABLE IF NOT EXISTS idem(k TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS q(id BIGSERIAL PRIMARY KEY, company TEXT, prio INT, module INT, data TEXT, done INT DEFAULT 0);""")
import vexra_v31_modul as V
from vexra_v31_dasar import saldo
import vexra_v31_outbox as O

REG = {m["n"]: dict(m, k=V.MODUL[m["n"]]["fn"].__name__) for m in A.REGISTRY_88}
ROLE = V.LEVEL


def audit(co, n, actor, p):
    #  Kunci dipegang fungsi ini sendiri, bukan disiplin pemanggil. LOCK: antar-thread; DB.tx(): antar-proses
    #  di dalam tx() (db.py sudah mengambil advisory lock per schema).
    with LOCK:
        with DB.tx():
            r = DB.execute(
                "SELECT hash FROM audit WHERE company=%s ORDER BY id DESC LIMIT 1", (co,)
            ).fetchone()
            prev = r[0] if r else ""
            pl = json.loads(json.dumps({"n": n, "a": actor, "p": p}, default=str))
            h = A.chain_hash(prev, pl)
            DB.execute(
                "INSERT INTO audit(ts,company,payload,prev,hash) VALUES(%s,%s,%s,%s,%s)",
                (time.time(), co, json.dumps(pl), prev, h),
            )
    return h


def verify(co="HQ"):
    prev = ""
    for pl, h, pv in DB.execute(
        "SELECT payload,hash,prev FROM audit WHERE company=%s ORDER BY id", (co,)
    ):
        if pv != prev or A.chain_hash(prev, json.loads(pl)) != h:
            return False
        prev = h
    return True


_PUT_ABAIKAN = "INSERT INTO ent VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (company,module,key) DO NOTHING"
_PUT_GANTI = (
    "INSERT INTO ent VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (company,module,key) DO "
    "UPDATE SET state=excluded.state, data=excluded.data, exp=excluded.exp"
)


def put(co, n, k, st, data, exp=None, ignore=False) -> None:
    DB.execute(
        _PUT_ABAIKAN if ignore else _PUT_GANTI,
        (co, n, k, st, json.dumps(data), exp),
    )


def wake(co="HQ", now=None):
    return DB.execute(
        "SELECT module,key FROM ent WHERE company=%s AND state='HOLD_24H' AND exp<=%s",
        (co, now or time.time()),
    ).fetchall()


#  berlaku untuk seluruh perusahaan, bukan per cabang
BERSAMA = ("optout", "optin", "nonce", "kategori", "arahan")


class Toko:
    """Data modul disimpan di tabel ent (module = -1), terpisah per lingkup: "HQ" (pusat) atau "HQ/KL" (cabang)."""

    buku = None  # penyimpan "jurnal" di buku besar tunggal; dipasang vexra_v31_jurnal.pasang

    def __init__(self, co) -> None:
        self.co = co

    def _co(self, ns):
        return self.co.split("/")[0] if ns in BERSAMA else self.co

    def _baca(self, co, ns, k):
        r = DB.execute(
            "SELECT data FROM ent WHERE company=%s AND module=-1 AND key=%s",
            (co, ns + "\x1f" + str(k)),
        ).fetchone()
        return json.loads(r[0]) if r else None

    def get(self, ns, k, kosong=None):
        if ns == "jurnal" and Toko.buku:
            j = Toko.buku.get(self.co, k)
            return kosong if j is None else j
        v = self._baca(self._co(ns), ns, k)
        if ns == "sistem" and "/" in self.co:  # cabang mewarisi pengaturan pusat
            induk = self._baca(self.co.split("/")[0], ns, k)
            if k == "lisensi":
                v = induk  # lisensi hanya dari pusat
            elif k == "safe":
                #  SAFE_MODE pusat tidak bisa dimatikan cabang
                v = True if induk else v
            elif v is None:
                v = induk
        return kosong if v is None else v

    def put(self, ns, k, v) -> None:
        if ns == "sistem" and k == "lisensi" and "/" in self.co:
            raise ValueError("lisensi hanya bisa diubah di pusat")
        if ns == "jurnal" and Toko.buku:
            return Toko.buku.put(self.co, k, v)
        put(self._co(ns), -1, ns + "\x1f" + str(k), "DATA", v)

    def items(self, ns):
        if ns == "jurnal" and Toko.buku:
            return Toko.buku.items(self.co)
        rows = DB.execute(
            "SELECT key,data FROM ent WHERE company=%s AND module=-1 AND key LIKE %s",
            (self._co(ns), ns + "\x1f%"),
        ).fetchall()
        return sorted(
            (r[0].split("\x1f", 1)[1], json.loads(r[1]))
            for r in rows
            if r[0].startswith(ns + "\x1f")
        )


#  Cabang & identitas: tolak secara bawaan, periksa di setiap permintaan
def daftar_cabang():
    """VEXRA_CABANG=KL,JB,PG (kode unik, paling banyak VEXRA_MAKS_CABANG, bawaan 10)."""
    d = [x.strip().upper() for x in os.environ.get("VEXRA_CABANG", "").split(",") if x.strip()]
    if (
        len(d) != len(set(d))
        or len(d) > int(os.environ.get("VEXRA_MAKS_CABANG", "10"))
        or any(x == "HQ" or not re.fullmatch(r"[A-Z0-9_-]{1,16}", x) for x in d)
    ):
        raise ValueError("VEXRA_CABANG tidak valid (ganda, lebih dari batas, atau kode salah)")
    return d


def lingkup(co="HQ"):
    return [co] + [f"{co}/{c}" for c in daftar_cabang()]


def identitas(k):
    """V26_KEYS: PERAN:kunci|nama|cabang. cabang: kode, HQ (pusat), atau * (semua). -> (peran, pelaku, hak) atau None."""
    hasil = None
    for kv in os.environ.get("V26_KEYS", "").split(","):
        peran, _, sisa = kv.strip().partition(":")
        kunci, nama, hak = (sisa.split("|") + ["", ""])[:3]
        if len(kunci) < 24 and os.environ.get("VEXRA_DEV") != "1":
            #  kunci pendek ditolak di produksi (sama dengan ADMIN_API_KEY di vexra_v31.py)
            continue
        if kunci and hmac.compare_digest(kunci.encode(), str(k).encode()) and peran in ROLE:
            hak = hak.strip().upper()
            if peran == "OWNER" or (peran == "ADMIN" and hak in ("HQ", "*")):
                hak = "*"  # bos & admin pusat
            elif hak in ("", "*"):
                #  peran lain tidak bisa "semua"
                hak = "HQ"
            if hak in ("*", "HQ") or hak in daftar_cabang():
                hasil = (
                    peran,
                    nama.strip() or "kunci-" + hashlib.sha256(kunci.encode()).hexdigest()[:8],
                    hak,
                )
    return hasil


#  Cabang hanya mendapat modul operasional; sisanya ditolak secara bawaan
MODUL_CABANG = frozenset(
    {
        4,
        5,
        6,
        11,
        12,
        13,
        14,
        15,
        17,
        18,
        19,
        20,
        21,
        22,
        23,
        24,
        27,
        28,
        31,
        32,
        33,
        34,
        37,
        38,
        39,
        51,
        52,
        53,
        54,
        55,
        56,
        57,
        58,
        59,
        76,
        83,
    }
)
#  tidak bisa dibuka lewat ENV
HANYA_PUSAT = frozenset({30, 36, 42, 44, 45, 47, 50, 71, 75, 80, 85, 86, 88})


def modul_boleh(hak, n):
    """VEXRA_CABANG_MODUL=25,77 menambah modul untuk cabang (modul HANYA_PUSAT tetap tertutup)."""
    if hak in ("*", "HQ"):
        return True
    tambah = {
        int(x) for x in os.environ.get("VEXRA_CABANG_MODUL", "").split(",") if x.strip().isdigit()
    }
    return n in (MODUL_CABANG | tambah) - HANYA_PUSAT


def pilih_lingkup(co, hak, minta=""):
    minta = (minta or "").strip().upper()
    if hak == "*":
        tujuan = minta or "HQ"
    elif minta and minta != hak:
        raise PermissionError("CABANG_DITOLAK")
    else:
        tujuan = hak
    if tujuan == "HQ":
        return co
    if tujuan not in daftar_cabang():
        raise PermissionError("CABANG_DITOLAK")
    return f"{co}/{tujuan}"


def konsolidasi(co="HQ"):
    """Saldo jurnal tiap lingkup + gabungan. Belum mengeliminasi transaksi antar-cabang."""
    per, total = {}, {}
    for s in lingkup(co):
        per[s] = saldo(V.Konteks(Toko(s)))
        for akun, n in per[s].items():
            total[akun] = total.get(akun, D(0)) + D(n)
    return {
        "per_lingkup": per,
        "gabungan": {a: str(n) for a, n in sorted(total.items())},
        "rantai": {s: verify(s) for s in per},
    }


def safe_on(co="HQ"):
    return Toko(co).get("sistem", "safe", False)


#  Panel 12 agen: satu mesin yang sama dengan alur deal (rumus + LLM wajib)
import vexra_v31_agents as AG

PANEL = AG.AGEN


def panel(c, ask=None):
    r = AG.panel(c, ask or AG.K.ask)
    return r | {"status": r["putusan"]}


LLM_MODUL = (15, 59)


def optout_bot():
    """Nomor yang membalas 'berhenti' ke bot (tabel customers milik skema bot, database yang sama)."""
    tabel = pg.ident(pg._schema(os.environ.get("VEXRA_DB") or "vexra_v31_base.db"), "customers")
    if not DB.execute("SELECT to_regclass(%s)", (tabel,)).fetchone()[0]:
        log.warning("daftar berhenti bot tidak ditemukan; cek VEXRA_DB")
        return []
    #  tabel sudah dikutip oleh pg.ident(); tidak ada nilai pengguna di teks ini
    return [r[0] for r in DB.execute(f"SELECT buyer_id FROM {tabel} WHERE optout=1").fetchall()]  # nosec B608


def _call_inti(n, p=None, role="ADMIN", actor="sys", co="HQ"):
    p = p or {}
    c = V.Konteks(
        Toko(co),
        role,
        actor,
        None,
        AG.K.ask,
        lambda m, key, saat: put(co, m, key, "HOLD_24H", {}, saat),
        lambda: verify(co),
        os.environ.get("V26_HMAC_KEY", "").encode(),
    )

    def jalan():
        if n in (40, 61):
            O.terapkan_optout(c.s, optout_bot())  # gagal baca = tidak ada yang dikirim
        out = V.jalankan(n, p, c)
        if out["ok"]:
            out["modul"], out["mesin"] = REG[n]["t"], REG[n]["k"]
        return out

    try:
        if n in LLM_MODUL:  # panggilan LLM lama: jangan tahan kunci global
            out = jalan()
            if out["ok"]:
                with LOCK:
                    audit(co, n, actor, p)
        else:
            with LOCK:
                with DB.tx():  # gagal di tengah = semua dibatalkan
                    out = jalan()
                    if out["ok"]:
                        audit(co, n, actor, p)
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError, IndexError) as e:
        return {"ok": False, "err": "INPUT_TIDAK_VALID: %r" % e}
    return out


def call(n, p=None, role="ADMIN", actor="sys", co="HQ"):
    import vexra_v31_pengaman as pengaman
    return pengaman.rem_uang(sys.modules[__name__], _call_inti, n, p, role, actor, co)


#  Penarik API: cache TTL, retry backoff, DLQ, jatuh ke cache lama jika sumber mati
def pull(name, url, ttl=3600, tries=3, headers=None):
    now = time.time()
    r = DB.execute(
        "SELECT data,exp FROM ent WHERE company='_API' AND module=0 AND key=%s", (name,)
    ).fetchone()
    if r and r[1] > now:
        return json.loads(r[0])
    for i in range(tries):
        try:
            with buka_url(urllib.request.Request(url, headers=headers or {}), 10) as x:
                d = json.load(x)
            put("_API", 0, name, "OK", d, now + ttl)
            return d
        except Exception:
            if os.environ.get("V26_SLEEP", "1") == "1":
                time.sleep(min(2**i, 4))
    DB.execute(
        "INSERT INTO q(company,prio,module,data) VALUES('_API',9,86,%s)",
        (json.dumps({"dlq": name, "url": url}),),
    )
    return json.loads(r[0]) if r else None


def mount(app) -> None:
    from fastapi import Header, HTTPException, Body

    def who(k):
        i = identitas(k)
        if not i:
            raise HTTPException(401, "kunci tidak dikenal")
        return i

    def sc(i, x_cabang):
        try:
            return pilih_lingkup(os.environ.get("V26_COMPANY", "HQ"), i[2], x_cabang)
        except PermissionError as err:
            raise HTTPException(403, "CABANG_DITOLAK") from err

    import vexra_v31_portal

    vexra_v31_portal.mulai()

    @app.post("/v26/api/{n}")
    def api(
        n: int,
        body: dict = Body(default={}),
        x_api_key: str = Header(""),
        x_cabang: str = Header(""),
    ):
        i = who(x_api_key)
        s = sc(i, x_cabang)
        if not modul_boleh(i[2], n):
            raise HTTPException(403, "MODUL_HANYA_PUSAT")
        return call(n, body, i[0], i[1], s)

    @app.get("/v26/konsolidasi")
    def gabungan(x_api_key: str = Header("")):
        i = who(x_api_key)
        if i[2] != "*":
            raise HTTPException(403, "RBAC_DITOLAK")
        return konsolidasi(os.environ.get("V26_COMPANY", "HQ"))

    @app.post("/v26/ai")
    def ai(body: dict = Body(...), x_api_key: str = Header("")):
        who(x_api_key)
        return panel(body)

    @app.get("/v26/ai/skema")
    def skema(x_api_key: str = Header("")):
        who(x_api_key)
        return AG.skema()

    @app.get("/v26/health")
    def health(x_api_key: str = Header(""), x_cabang: str = Header("")):
        s = sc(who(x_api_key), x_cabang)
        return {"rantai": verify(s), "safe": safe_on(s), "modul": len(REG), "agen": len(PANEL)}


#  Server produksi tanpa dependensi: kunci API, batas laju, UI, penyapu hold 24 jam
UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vexra_v31_baru.html")


def role_of(k):
    i = identitas(k)
    return i[0] if i else None


def allow(k):
    """Token bucket di database, sama untuk semua proses. Kunci API disimpan sebagai hash."""
    cap = float(os.environ.get("V26_RATE", 120))
    t = time.time()
    h = hashlib.sha256(str(k).encode()).hexdigest()
    with LOCK:
        with DB.tx():
            DB.execute(
                "CREATE TABLE IF NOT EXISTS laju(k TEXT PRIMARY KEY, tok DOUBLE PRECISION, t DOUBLE PRECISION)"
            )
            r = DB.execute("SELECT tok,t FROM laju WHERE k=%s", (h,)).fetchone()
            tok = cap if r is None else min(cap, r[0] + (t - r[1]) * cap / 60)
            DB.execute(
                "INSERT INTO laju VALUES(%s,%s,%s) ON CONFLICT (k) DO UPDATE SET tok=excluded.tok,t=excluded.t",
                (h, tok - 1 if tok >= 1 else tok, t),
            )
    return tok >= 1


def sweeper(every=60, boleh=lambda: True) -> None:
    def run() -> None:
        while True:
            time.sleep(every)
            try:
                if not boleh():
                    continue
                with LOCK:
                    for (c,) in DB.execute(
                        "SELECT DISTINCT company FROM ent WHERE state='HOLD_24H' AND exp<=%s",
                        (time.time(),),
                    ).fetchall():
                        for n, k in wake(c):
                            with DB.tx():
                                put(c, n, k, "WAKE_DUE", {})
                                audit(c, n, "sweeper", {"hold_selesai": k})
            except Exception:
                log.exception("penyapu hold gagal, dicoba lagi %s detik lagi", every)

    threading.Thread(target=run, daemon=True).start()


class Hd(http.server.BaseHTTPRequestHandler):
    server_version = "Vexra26"

    def log_message(self, *a) -> None:
        pass

    def _send(self, code, obj, ctype="application/json") -> None:
        b = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        for k, v in (
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "no-referrer"),
            ("Cache-Control", "no-store"),
        ):
            self.send_header(k, v)
        o = os.environ.get("V26_CORS")
        if o:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Access-Control-Allow-Headers", "x-api-key,x-cabang,content-type")
        self.end_headers()
        self.wfile.write(b)

    def _auth(self):
        k = self.headers.get("x-api-key", "")
        r = role_of(k)
        if not r:
            self._send(401, {"ok": False, "err": "KUNCI_TIDAK_DIKENAL"})
            return None
        if not allow(k):
            self._send(429, {"ok": False, "err": "TERLALU_BANYAK_PERMINTAAN"})
            return None
        self.identitas = identitas(k)
        return r

    def _lingkup(self):
        try:
            return pilih_lingkup(
                os.environ.get("V26_COMPANY", "HQ"),
                self.identitas[2],
                self.headers.get("x-cabang", ""),
            )
        except PermissionError:
            self._send(403, {"ok": False, "err": "CABANG_DITOLAK"})
            return None

    def do_OPTIONS(self) -> None:
        self._send(204, b"")

    def _aman(self, kerja) -> None:
        """Klien selalu mendapat jawaban JSON, tidak pernah sambungan terputus begitu saja."""
        try:
            kerja()
        except pg.Error:
            log.exception("database gagal")
            self._send(503, {"ok": False, "err": "DATABASE_TIDAK_TERSEDIA"})
        except Exception:
            log.exception("galat server")
            self._send(500, {"ok": False, "err": "GALAT_SERVER"})

    def do_GET(self) -> None:
        self._aman(self._get)

    def do_POST(self) -> None:
        self._aman(self._post)

    def _get(self):
        path = self.path.split("?")[0]
        if path in ("/", "/v26/ui"):
            try:
                return self._send(200, open(UI, "rb").read(), "text/html")
            except OSError:
                return self._send(404, {"ok": False, "err": "UI_TIDAK_ADA"})
        if path == "/v26/live":
            return self._send(200, {"ok": True})
        r = self._auth()
        if not r:
            return
        if path == "/v26/konsolidasi":
            if self.identitas[2] != "*":
                return self._send(403, {"ok": False, "err": "RBAC_DITOLAK"})
            with LOCK:
                return self._send(200, konsolidasi(os.environ.get("V26_COMPANY", "HQ")))
        co = self._lingkup()
        if not co:
            return
        if path == "/v26/health":
            with LOCK:
                isi = {
                    "ok": True,
                    "rantai": verify(co),
                    "safe": safe_on(co),
                    "modul": len(REG),
                    "agen": len(PANEL),
                    "hold_jatuh_tempo": len(wake(co)),
                }
            return self._send(200, isi)
        if path == "/v26/ai/skema":
            return self._send(200, AG.skema())
        if path == "/v26/modules":
            return self._send(
                200,
                [
                    {
                        "n": n,
                        "judul": m["t"],
                        "bagian": m["s"],
                        "mesin": m["k"],
                        "contoh": V.MODUL[n]["contoh"],
                    }
                    for n, m in REG.items()
                    if modul_boleh(self.identitas[2], n)
                ],
            )
        self._send(404, {"ok": False, "err": "TIDAK_ADA"})

    def _post(self):
        path = self.path.split("?")[0]
        r = self._auth()
        if not r:
            return
        try:
            ln = int(self.headers.get("Content-Length", 0))
            if ln > 1000000:
                return self._send(413, {"ok": False, "err": "TERLALU_BESAR"})
            body = json.loads(self.rfile.read(ln) or b"{}")
        except Exception:
            return self._send(400, {"ok": False, "err": "JSON_TIDAK_VALID"})
        co = self._lingkup()
        if not co:
            return
        if path == "/v26/ai":
            return (
                self._send(200, panel(body))
                if isinstance(body, dict)
                else self._send(400, {"ok": False, "err": "HARUS_OBJEK_JSON"})
            )
        if path.startswith("/v26/api/") and path[9:].isdigit():
            if not modul_boleh(self.identitas[2], int(path[9:])):
                return self._send(403, {"ok": False, "err": "MODUL_HANYA_PUSAT"})
            res = call(int(path[9:]), body, r, self.identitas[1], co)
            return self._send(
                200
                if res.get("ok")
                else 403
                if res.get("err") in ("RBAC_DITOLAK", "SAFE_MODE")
                else 400,
                res,
            )
        self._send(404, {"ok": False, "err": "TIDAK_ADA"})


def selftest() -> None:
    def j(n, p=None, role="OWNER"):
        return call(n, V.MODUL[n]["contoh"] if p is None else p, role)

    for n in (33, 4, 53):
        assert j(n)["ok"]
    for n in sorted(REG):
        r = j(n, role="ADMIN" if n in (13, 54) else "OWNER")
        assert r["ok"] and r["status"], (n, r)
    assert (
        j(25)["status"] == "DUPLIKAT_DIABAIKAN"
        and j(25, role="VIEWER")["err"] == "RBAC_DITOLAK"
        and j(29, role="VIEWER")["ok"]
    )
    assert j(5, {"kg": 1})["err"].startswith("INPUT")
    sebelum = j(29)
    assert j(51, {"order": "SO-9", "items": []})["ok"] is False and j(29) == sebelum
    assert j(42, {"aktif": True})["status"] == "SAFE_MODE_ON" and j(25)["err"] == "SAFE_MODE"
    j(42, {"aktif": False})
    assert len(wake(now=time.time() + 90000)) >= 1 and verify()
    try:
        DB.execute("UPDATE audit SET company='x'")
        raise SystemExit("append-only gagal")
    except pg.IntegrityError:
        pass
    assert (
        panel({"licence_ok": False})["status"] == "TOLAK" and panel({})["status"] == "DATA_KURANG"
    )
    os.environ["V26_SLEEP"] = "0"
    assert pull("x", "http://127.0.0.1:9/none", tries=1) is None
    os.environ.update(V26_KEYS="OWNER:k-owner,VIEWER:k-view,ADMIN:k-rate", V26_RATE="1000")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hd)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]

    def rq(path, body=None, key="k-owner"):
        try:
            with buka_url(
                urllib.request.Request(
                    base + path,
                    None if body is None else json.dumps(body).encode(),
                    {"x-api-key": key},
                ),
                15,
                izinkan_lokal=True,
            ) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    assert (
        rq("/v26/live")[0] == 200
        and rq("/v26/health", key="salah")[0] == 401
        and b"<html" in rq("/v26/ui")[1]
    )
    assert (
        json.loads(rq("/v26/health")[1])["rantai"] is True
        and len(json.loads(rq("/v26/modules")[1])) == 88
    )
    assert (
        rq("/v26/api/29", {}, "k-view")[0] == 200
        and rq("/v26/api/25", V.MODUL[25]["contoh"], "k-view")[0] == 403
        and rq("/v26/api/9999", {})[0] == 400
    )
    assert json.loads(rq("/v26/ai", {})[1])["status"] == "DATA_KURANG"
    os.environ["V26_RATE"] = "2"
    assert [rq("/v26/live" if 0 else "/v26/health", key="k-rate")[0] for _ in range(3)] == [
        200,
        200,
        429,
    ]
    print(
        "SELFTEST CORE OK: 88/88 modul berlogika sendiri, RBAC, idempoten, SAFE_MODE, rantai valid, append-only, panel %d agen, DLQ, server HTTP (auth, 403, 429, UI)"
        % len(PANEL)
    )


if __name__ == "__main__":
    a = __import__("sys").argv
    if "--selftest" in a:
        selftest()
    elif "--serve" in a:
        import sys
        import subprocess

        for f, k in (("--port", "PORT"), ("--host", "HOST")):
            if f in a:
                os.environ[k] = a[a.index(f) + 1]
        sys.exit(
            __import__("subprocess").call(
                [
                    sys.executable,
                    os.path.join(os.path.dirname(os.path.abspath(__file__)), "vexra_app.py"),
                ]
            )
        )
    else:
        print("pakai --selftest, --serve [--port N --host H], atau uvicorn vexra_app:app")
else:
    app = None
    try:
        from vexra_v31_titan import app
    except Exception:
        try:
            from vexra_v31_growth import app
        except Exception:
            pass
    if app is not None:
        mount(app)

