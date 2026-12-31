"""Banyak proses memakai satu database: stok tidak boleh terjual lebih, jadwal hanya satu pemimpin, pesan tidak diproses ganda."""

import os
import sys
import time
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

os.environ.update(VEXRA_DEV="1", BANK_ACCOUNT_NUMBER="1234567890")
import vexra_v31_base as v

G = list(v.GRADES)[0]


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


if len(sys.argv) > 2:  # proses anak: pesan 1 unit tepat pada waktu yang sama
    T, i, mulai = sys.argv[1], sys.argv[2], float(sys.argv[3])
    s = v.Sess(buyer_id=f"b{i}", tenant_id=T, seq=1)
    s.grade, s.qty = G, 1
    time.sleep(max(0, mulai - time.time()))
    v.issue_invoice(s)
    raise SystemExit(0)
import psycopg
from psycopg.conninfo import make_conninfo

url = os.environ["DATABASE_URL"]
baru = f"nyala{time.time_ns()}"
with psycopg.connect(url, autocommit=True) as c:
    boleh = c.execute(
        "SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname=current_user"
    ).fetchone()[0]
    if boleh:
        c.execute(f"CREATE DATABASE {baru}")
if boleh:
    env = dict(os.environ, DATABASE_URL=make_conninfo(url, dbname=baru))
    anak = [
        subprocess.Popen(
            [sys.executable, "-c", "import vexra_v31_base"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(8)
    ]
    kode = [p.wait() for p in anak]
    with psycopg.connect(url, autocommit=True) as c:
        c.execute(f"DROP DATABASE {baru} WITH (FORCE)")
    cek(kode == [0] * 8, "8 proses menyala bersamaan di database kosong tanpa bertabrakan")
else:
    print("LEWATI nyala serentak: peran tidak boleh CREATE DATABASE")
s0 = v.Sess(buyer_id="kosong", tenant_id="x", seq=1)
s0.grade = ""
cek(v.quote(s0)["total"] == 0, "sesi tanpa gred tidak membuat panel error")
terburuk = 0
for putaran in range(5):
    T = f"multi{time.time_ns()}"
    v.stock_of(T, G)
    v.sql("UPDATE stock SET qty=1 WHERE tenant_id=%s AND grade=%s", (T, G))
    mulai = time.time() + 8
    anak = [
        subprocess.Popen(
            [sys.executable, __file__, T, str(i), str(mulai)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for i in range(8)
    ]
    cek(all(p.wait() == 0 for p in anak), f"putaran {putaran + 1}: 8 proses selesai tanpa galat")
    n = v.sql(
        "SELECT COUNT(*) FROM invoices WHERE tenant_id=%s AND status='OPEN'", (T,)
    ).fetchone()[0]
    terburuk = max(terburuk, n)
    print("  invois untuk stok 1:", n)
cek(terburuk == 1, f"stok 1 tidak pernah dijual ke lebih dari 1 pembeli (terburuk {terburuk})")


#  tugas terjadwal: tepat satu pemimpin, diambil alih bila pemimpin mati
def anak(kode, **kw):
    return subprocess.Popen(
        [sys.executable, "-c", "import vexra_v31_base as v,time\n" + kode],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        **kw,
    )


def baca(p):
    return p.stdout.readline().strip()


TANYA = "print(v.pemimpin(), flush=True); time.sleep(60)"
a = anak(TANYA)
ra = baca(a)
b = anak(TANYA)
rb = baca(b)
cek((ra, rb) == ("True", "False"), "hanya satu proses menjadi pemimpin")
a.kill()
a.wait()
time.sleep(1)
c = anak(TANYA)
rc = baca(c)
cek(rc == "True", "pemimpin mati: proses lain mengambil alih")
for p in (b, c):
    p.kill()
    p.wait()
#  status yang dibagi semua worker
import vexra_v31_eksekutor as EK
import vexra_v31_bayangan as BY

i = EK.taruh("uji", "draf uji banyak proses")
mulai = time.time() + 10
kode = f"import vexra_v31_eksekutor as E\ntime.sleep(max(0,{mulai}-time.time())); print(E.setuju({i}) is not None, flush=True)"
hasil = [baca(p) for p in [anak(kode) for _ in range(6)]]
cek(
    sorted(hasil) == ["False"] * 5 + ["True"],
    f"draf disetujui 6 proses sekaligus: tepat satu berhasil {hasil}",
)
v.kv_set("ttl_takeover", "600")
p = anak("print(v.ttl_takeover(), flush=True)")
cek(baca(p) == "600.0", "/setttl berlaku di proses lain")
v.sql("DELETE FROM kv WHERE k='ttl_takeover'")
v.sql("DELETE FROM outbox_v30") if False else EK.q("DELETE FROM outbox_v30 WHERE id=%s", (i,))
#  STOP/bekukan autopilot berlaku di semua worker
NX = r"""import sys, types, contextlib
import vexra_v31_base as v, vexra_v31_nexus as N
async def nol(*a): return None
API = {}
g = types.SimpleNamespace(v=v, send=nol, outcome=nol, score=lambda o: 1.0, draft=nol,
                          TENANT="t", Bad=ValueError, TERPASANG=set(),
                          erp=types.SimpleNamespace(API=API, whole=int,
                                                    daftarkan_aksi=lambda aksi, baca=(): API.update(aksi)))
N.attach(g)
status = lambda: API["nexus"][1]({}, None)["frozen"]
for line in sys.stdin:
    c = line.strip()
    if c == "bekukan":                     # worker ini membekukan lalu menyimpan
        status(); N.NEXUS.oversight.frozen.add("autopilot"); N._persist(g); print("ok", flush=True)
    elif c == "status": print(status(), flush=True)
    elif c == "buka": API["nexus_unfreeze"][1]({}, None); print("ok", flush=True)
"""


def P():
    return subprocess.Popen(
        [sys.executable, "-c", NX],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )


def t_(p, c):
    p.stdin.write(c + "\n")
    p.stdin.flush()
    return p.stdout.readline().strip()


v.sql("DELETE FROM kv WHERE k='nexus:state'")
a, b = P(), P()
cek(t_(b, "status") == "[]", "awal: autopilot tidak beku")
t_(a, "bekukan")
cek(t_(b, "status") == "['autopilot']", "dibekukan di satu worker, terlihat beku di worker lain")
t_(b, "buka")
cek(t_(a, "status") == "[]", "dibuka di satu worker, terbuka di worker lain")
for p in (a, b):
    p.kill()
    p.wait()
v.sql("DELETE FROM kv WHERE k='nexus:state'")
#  server sungguhan: 4 worker uvicorn
import socket
import urllib.request
import hmac
import hashlib
import json

with socket.socket() as s_:
    s_.bind(("127.0.0.1", 0))
    PORT = s_.getsockname()[1]
RHS = "rahasia-webhook-uji-123"
env = dict(
    os.environ,
    WHATSAPP_APP_SECRET=RHS,
    WA_VERIFY_TOKEN="verifikasi-uji-123456",
    ADMIN_API_KEY="kunci-admin-uji-1234567890abcd",
    RECEIPT_HMAC_KEY="kunci-kuitansi-uji-1234567890ab",
    WA_PHONE_NUMBER_ID="60111",
)
LOG = os.path.join(tempfile.mkdtemp(), "srv.log")
srv = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "vexra_app:app", "--port", str(PORT), "--workers", "4"],
    env=env,
    stdout=open(LOG, "w"),
    stderr=subprocess.STDOUT,
)
U = f"http://127.0.0.1:{PORT}"
try:
    for _ in range(90):
        if open(LOG).read().count("Application startup complete") >= 4:
            break
        time.sleep(1)
    cek(open(LOG).read().count("Application startup complete") == 4, "4 worker menyala tanpa gagal")
    n = v.sql(
        "SELECT COUNT(*) FROM pg_locks WHERE locktype='advisory' AND classid=31001 AND objsubid=2 AND database=(SELECT oid FROM pg_database WHERE datname=current_database()) "
        "AND objid::bigint=(hashtext(%s)::bigint & 4294967295)",
        (v._db.schema,),
    ).fetchone()[0]
    cek(n == 1, f"tepat satu dari 4 worker memegang jadwal ({n})")
    mid = f"multi-{time.time_ns()}"
    badan = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": "60111"},
                                "messages": [
                                    {
                                        "id": mid,
                                        "from": "60177",
                                        "type": "text",
                                        "text": {"body": "harga 5 unit"},
                                    }
                                ],
                            }
                        }
                    ]
                }
            ]
        }
    ).encode()
    tanda = "sha256=" + hmac.new(RHS.encode(), badan, hashlib.sha256).hexdigest()

    def kirim(_):
        return urllib.request.urlopen(
            urllib.request.Request(
                U + "/webhook/whatsapp",
                badan,
                {"x-hub-signature-256": tanda, "content-type": "application/json"},
            ),
            timeout=30,
        ).status

    with ThreadPoolExecutor(12) as tp:
        kode = list(tp.map(kirim, range(12)))
    cek(kode == [200] * 12, "12 kiriman ulang serentak dijawab 200")
    time.sleep(8)
    n = (
        v.sql(
            "SELECT COUNT(*) FROM audit_logs WHERE event='INBOUND' AND detail LIKE %s",
            (f"%{mid}%",),
        ).fetchone()[0]
        if False
        else v.sql("SELECT COUNT(*) FROM seen_events WHERE event_id=%s", (mid,)).fetchone()[0]
    )
    cek(
        n == 1
        and v.sql("SELECT COUNT(*) FROM wa_pending WHERE event_id=%s", (mid,)).fetchone()[0] == 0,
        "pesan yang sama diklaim sekali dan antrean pulih bersih",
    )
    isi = open(LOG).read()
    cek(
        "Traceback" not in isi and "scheduler (" not in isi and "handle gagal" not in isi,
        "log server tanpa galat",
    )
finally:
    srv.terminate()
    try:
        srv.wait(30)
    except subprocess.TimeoutExpired:
        srv.kill()
    if sys.exc_info()[0]:
        print(open(LOG).read()[-3000:])
print("LULUS multi proses")

