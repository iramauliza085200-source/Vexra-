"""Regresi untuk pembaruan keamanan/ketahanan: backup tanpa sandi di argumen, sesi rusak, kode rujukan bentrok,
putar ulang pesan WA, restock idempoten, katalog admin, batas laju webhook, RLS idempoten. Butuh PostgreSQL (DATABASE_URL)."""

import os
import re
import sys
import json
import time
import asyncio
import shutil
import tempfile
import subprocess

for d in ("/usr/lib/postgresql/16/bin", "/usr/lib/postgresql/15/bin", "/usr/lib/postgresql/14/bin"):
    if os.path.isdir(d) and shutil.which("pg_dump") is None:
        os.environ["PATH"] += os.pathsep + d
BK = tempfile.mkdtemp()
base = os.environ["DATABASE_URL"]
os.environ.update(
    VEXRA_DEV="1",
    VEXRA_DB="/tmp/uji_tambalan_baru.db",
    VEXRA_DOCS=tempfile.mkdtemp(),
    BACKUP_DIR=BK,
    BANK_ACCOUNT_NUMBER="1234567890",
    BANK_NAME="B",
    BANK_HOLDER="H",
)
import vexra_v31_base as v
import vexra_v31_erp as erp


def ok(c, m):
    return print("PASS", m) if c else (_ for _ in ()).throw(AssertionError(m))


#  1. room(): katalog kosong tidak KeyError (kedua lapisan)
asli = dict(v.GRADES)
v.GRADES.clear()
try:
    ok(v.room(v.Sess(buyer_id="x", tenant_id="t")) == 0.0, "room() dengan katalog kosong = 0")
finally:
    v.GRADES.update(asli)
ok(v.room(v.Sess(buyer_id="x", tenant_id="t")) >= 0.0, "room() normal tetap jalan")

#  2. cust(): bentrok kode rujukan tidak menghilangkan baris pelanggan
v.cust("t", "lama")
import hashlib

kode = hashlib.sha1(b"t:baru").hexdigest()[:8].upper()
v.sql("UPDATE customers SET ref_code=%s WHERE tenant_id='t' AND buyer_id='lama'", (kode,))
r = v.cust("t", "baru", "Budi")
ok(
    r is not None
    and r["buyer_id"] == "baru"
    and r["ref_code"] != kode
    and re.fullmatch(r"[0-9A-F]{8}", r["ref_code"]),
    "cust(): bentrok -> kode baru bergaram, baris ada",
)
ok(v.cust("t", "baru")["ref_code"] == r["ref_code"], "cust(): panggilan kedua stabil")
ok(v.cust("t", "baru", "Lain")["name"] == "Budi", "cust(): nama tidak ditimpa")

#  3. load(): sesi rusak -> takeover manual, nomor order lanjut dari invois
s = v.Sess(buyer_id="9", tenant_id="t")
v.cust("t", "9")
s.is_new_buyer = False
s.grade, s.qty = "C", 2
v.brain(s, "nak bayar", None, None)
v.save(s)
ok(v.get_invoice(s), "invois uji terbit")
v.sql("UPDATE sessions SET data='{rusak' WHERE k='t:9'")
x = v.load("t", "9")
ok(
    x.human_takeover and x.seq == 2 and not x.is_new_buyer,
    "sesi rusak: takeover, seq lanjut (2), bukan pembeli baru",
)
v.sql("INSERT INTO sessions VALUES('t:77','###')")
y = v.load("t", "77")
ok(y.human_takeover and y.seq == 1 and y.is_new_buyer, "sesi rusak tanpa invois: takeover, seq 1")
ok(v.load("t", "belum-ada").human_takeover is False, "sesi tidak ada: normal")

#  4. restock: kunci per pesan WA, putar ulang tidak menggandakan stok maupun jurnal
T = erp.TENANT
q0, h0 = v.stock_of(T, "A"), erp.balances()["2000"]
v.EVENT.set("wamid.1")
v.restock_apply(T, "A", 2)
v.restock_apply(T, "A", 2)
ok(
    v.stock_of(T, "A") == q0 + 2
    and erp.balances()["2000"] == h0 - 2 * erp.sen(v.GRADES["A"]["cogs"]),
    "restock dengan event sama: sekali saja (stok & jurnal)",
)
v.EVENT.set("wamid.2")
v.restock_apply(T, "A", 3)
ok(v.stock_of(T, "A") == q0 + 5, "event berbeda: tercatat")
v.EVENT.set("")
v.restock_apply(T, "A", 1)
v.restock_apply(T, "A", 1)
ok(
    v.stock_of(T, "A") == q0 + 7 and erp.report(v.period())["seimbang"],
    "tanpa event: perilaku lama, buku tetap seimbang",
)

#  5. pesan WA tertunda diputar ulang; hapus setelah selesai; menyerah setelah 3 kali
dapat = []


async def palsu(tenant, m, name="") -> None:
    dapat.append(m["id"])


async def pecah(tenant, m, name="") -> None:
    raise RuntimeError("meledak")


asli_handle = v.handle


async def putar() -> None:
    await v.t_pulih_wa()
    await asyncio.gather(*list(v.BG))


def pend(i, umur, tries=0) -> None:
    v.sql(
        "INSERT INTO wa_pending VALUES(%s,'t',%s,'N',%s,%s)",
        (
            i,
            json.dumps({"id": i, "from": "601", "type": "text", "text": {"body": "hai"}}),
            time.time() - umur,
            tries,
        ),
    )
    v.sql("INSERT INTO seen_events VALUES(%s,%s) ON CONFLICT DO NOTHING", (i, v.now()))


pend("w-lama", 500)
pend("w-baru", 5)
pend("w-nyerah", 500, 3)
v.handle = palsu
try:
    asyncio.run(putar())
finally:
    v.handle = asli_handle


def ids():
    return {r[0] for r in v.sql("SELECT event_id FROM wa_pending").fetchall()}


ok(dapat == ["w-lama"], "hanya pesan tertunda >120 dtk yang diputar ulang")
ok(ids() == {"w-baru"}, "selesai -> dihapus; menyerah -> dihapus; baru -> dibiarkan")
ok(
    v.sql("SELECT 1 FROM seen_events WHERE event_id='w-lama'").fetchone() is None,
    "klaim idempotensi dilepas sebelum diulang",
)
pend("w-gagal", 500)
v.handle = pecah
try:
    asyncio.run(putar())
finally:
    v.handle = asli_handle
ok(
    "w-gagal" not in ids(),
    "handle gagal tidak membiarkan baris menggantung (tidak diulang tanpa akhir)",
)
#  putaran serentak tidak memutar ulang pesan yang sedang jalan
mulai = asyncio.Event()
selesai = asyncio.Event()
n = []


async def lambat(tenant, m, name="") -> None:
    n.append(m["id"])
    await selesai.wait()


async def serentak() -> None:
    v.handle = lambat
    pend("w-lambat", 500)
    await v.t_pulih_wa()
    await asyncio.sleep(0.05)
    await v.t_pulih_wa()
    selesai.set()
    await asyncio.gather(*list(v.BG))


try:
    asyncio.run(serentak())
finally:
    v.handle = asli_handle
ok(n == ["w-lambat"], "pesan yang sedang diproses tidak diputar ulang (sewa di database)")

#  6. /backup: sandi tidak ada di argumen/lingkungan DATABASE_URL, berkas jadi, tidak memblokir event loop
if shutil.which("pg_dump"):
    ditangkap = {}
    asli_run = subprocess.run
    from psycopg.conninfo import conninfo_to_dict

    #  URL yang benar-benar dipakai backup
    var = "BACKUP_DATABASE_URL" if os.environ.get("BACKUP_DATABASE_URL") else "DATABASE_URL"
    asal = os.environ[var]
    sandi = conninfo_to_dict(asal).get("password", "")

    #  catat apa yang dikirim aplikasi, lalu jalankan dengan sandi asli supaya server bersandi juga lulus
    def tangkap(a, **k):
        ditangkap.update(a=a, env=k.get("env"))
        return asli_run(a, **{**k, "env": dict(k["env"], PGPASSWORD=sandi)})

    subprocess.run = tangkap
    try:
        os.environ[var] = re.sub(
            r"^postgresql://([^:@/]+)(:[^@]*)?@", r"postgresql://\1:rahasia-uji@", asal
        )
        hasil = asyncio.run(v.admin_cmd("t", "/backup"))[0]
    finally:
        subprocess.run = asli_run
        os.environ[var] = asal
    ok("Backup konsisten" in hasil, "backup: " + hasil[:70])
    ok(
        "rahasia-uji" not in " ".join(ditangkap["a"]) and "DATABASE_URL" not in ditangkap["env"],
        "sandi tidak ada di argumen pg_dump",
    )
    ok(
        ditangkap["env"].get("PGPASSWORD") == "rahasia-uji"
        and ditangkap["env"].get("PGHOST")
        and ditangkap["env"].get("PGDATABASE"),
        "sandi/host/db lewat PG* env",
    )
    f = [x for x in os.listdir(BK) if x.startswith("vexra_backup_")]
    ok(
        len(f) == 1 and "CREATE TABLE" in open(os.path.join(BK, f[0])).read(),
        "berkas backup di BACKUP_DIR berisi skema",
    )
else:
    print("LEWATI backup: pg_dump tidak ada")

#  7. /catalog/132 hanya untuk admin
from fastapi import HTTPException

v.DEV, v.ADMIN_KEY = False, "k" * 32
try:
    try:
        asyncio.run(v.catalog(None))
        gagal = False
    except HTTPException as e:
        gagal = e.status_code == 401
    ok(gagal, "katalog tanpa kunci -> 401")
    ok("items" in asyncio.run(v.catalog("k" * 32)), "katalog dengan kunci admin -> isi")
finally:
    v.DEV = True

#  8. batas laju: webhook punya ember longgar sendiri, rute lain tetap ketat
import vexra_v31 as V31


async def panggil(g, path):
    kode = []

    async def app(scope, rcv, snd) -> None:
        await snd({"type": "http.response.start", "status": 200, "headers": []})
        await snd({"type": "http.response.body", "body": b""})

    async def snd(m) -> None:
        if m["type"] == "http.response.start":
            kode.append(m["status"])

    async def rcv():
        return {"type": "http.request", "body": b"", "more_body": False}

    g.app = app
    await g({"type": "http", "path": path, "headers": [], "client": ("1.2.3.4", 1)}, rcv, snd)
    return kode[0]


async def banjir():
    g = V31.Guarded(None)
    biasa = [await panggil(g, "/x") for _ in range(100)]
    wa = [await panggil(g, "/webhook/whatsapp") for _ in range(300)]
    return biasa, wa


biasa, wa = asyncio.run(banjir())
ok(biasa.count(200) < 100 and 429 in biasa, "rute biasa tetap dibatasi (burst 60)")
ok(
    set(wa) == {200},
    "300 webhook beruntun dari satu IP lolos; ember webhook terpisah dari rute biasa",
)

print("LULUS tambalan baru")

