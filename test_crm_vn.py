"""Regresi CRM + voice note: riwayat masuk/keluar, status kirim, tenant satu sumber, VN -> teks (dan jalur aman saat gagal),
surat mati menjadi tugas staf, aksi web inbox/percakapan/tugas/handoff/balas. Butuh DATABASE_URL. python test_crm_vn.py"""

import os
import sys
import time
import types
import asyncio
import tempfile

os.environ.update(
    VEXRA_DEV="1",
    DEBOUNCE_SEC="0",
    VEXRA_TENANT="HQ",
    WA_PHONE_NUMBER_ID="PN1",
    ADMIN_WA_NUMBERS="60999",
    TELEGRAM_BOT_TOKEN="123456:ABC-token",
    TELEGRAM_WEBHOOK_SECRET="rahasia-uji-1234567890",
    VEXRA_DB=os.path.join(tempfile.mkdtemp(), "t.db"),
)
os.environ.pop("STT_URL", None)
os.environ.pop("STT_KEY", None)
os.environ.setdefault("ADMIN_API_KEY", "a" * 30)
os.environ.setdefault("RECEIPT_HMAC_KEY", "h" * 30)
import httpx
import vexra_v31_base as v
import vexra_v31_suara as SUARA
import vexra_v31_telegram as TG
import vexra_v31_growth as g  # aksi async (balas) lewat tabel statis ASYNC_API
import vexra_v31_erp as erp

v.WA_TOKEN = "tok"  # token palsu hanya di memori; VEXRA_DEV melarang token asli lewat env


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


U = str(time.time_ns())[-8:]
A, Bp, Cp, Dp = "6011" + U, "6012" + U, "6013" + U, "6014" + U
T = "HQ"
kabar = []


async def catat(to, teks, *a, **kw) -> bool:
    kabar.append((to, teks))
    return True


v.send_text.alihkan(catat)


def baris(buyer, arah=None):
    q, a = "SELECT * FROM crm_msgs WHERE tenant_id=%s AND buyer_id=%s", [T, buyer]
    if arah:
        q, a = q + " AND dir=%s", a + [arah]
    return [dict(r) for r in v.sql(q + " ORDER BY id", tuple(a)).fetchall()]


def tugas(buyer, kind=None):
    q, a = "SELECT * FROM crm_tasks WHERE tenant_id=%s AND buyer_id=%s AND status='OPEN'", [T, buyer]
    if kind:
        q, a = q + " AND kind=%s", a + [kind]
    return [dict(r) for r in v.sql(q, tuple(a)).fetchall()]


async def tunggu() -> None:
    for _ in range(20):
        if not v.BG:
            return
        await asyncio.gather(*list(v.BG), return_exceptions=True)


async def utama() -> None:
    #  1 tenant: nomor toko ini = TENANT (sama dengan Telegram dan ERP); nomor lain tetap sendiri
    cek(v.TENANT == "HQ" and v.tenant_wa("PN1") == "HQ" and v.tenant_wa("PN9") == "PN9", "tenant WA = tenant ERP")

    #  2 pesan masuk tercatat sekali, walau webhook diulang
    aman, v.safe_handle = v.safe_handle, (lambda *a: asyncio.sleep(0))
    m = {"id": "wamid.in1" + U, "from": A, "type": "text", "text": {"body": "hai kain A ada?"}}
    await v.terima(T, m, "Ali")
    await v.terima(T, m, "Ali")
    v.safe_handle = aman
    r = baris(A, "IN")
    cek(len(r) == 1 and r[0]["text"] == "hai kain A ada?" and r[0]["channel"] == "whatsapp", "pesan masuk tercatat sekali")
    await v.terima(T, {"id": "tg_5" + U, "from": "tg_77" + U, "type": "text", "text": {"body": "halo"}}, "Tia")
    await tunggu()
    cek(baris("tg_77" + U)[0]["channel"] == "telegram", "kanal Telegram dikenali")
    cek(not v.catat_pesan(T, "60999", "IN", "text", "/stock"), "pesan admin tidak masuk CRM")

    #  3 pesan keluar + status kirim
    n = [0]

    def handler(req: httpx.Request) -> httpx.Response:
        n[0] += 1
        return httpx.Response(200, json={"messages": [{"id": f"wamid.out{n[0]}{U}"}]})

    asli = v.httpx
    nyata = httpx.AsyncClient
    v.httpx = types.SimpleNamespace(
        AsyncClient=lambda **kw: nyata(transport=httpx.MockTransport(handler), timeout=kw.get("timeout")),
        HTTPError=httpx.HTTPError,
    )
    try:
        cek(await v.wa_post({"to": A, "type": "text", "text": {"body": "ada, stok 20"}}), "kirim WA berhasil")
        await v.wa_post({"to": A, "type": "text", "text": {"body": "kedua"}})
    finally:
        v.httpx = asli
    o = baris(A, "OUT")
    cek(len(o) == 2 and o[0]["status"] == "TERKIRIM" and o[0]["ext_id"] == f"wamid.out1{U}", "keluar tercatat dengan id WA")
    v.status_keluar({"id": o[0]["ext_id"], "status": "delivered"})
    v.status_keluar({"id": o[0]["ext_id"], "status": "sent"})
    cek(baris(A, "OUT")[0]["status"] == "SAMPAI", "status tidak pernah turun")
    v.status_keluar({"id": o[0]["ext_id"], "status": "read"})
    cek(baris(A, "OUT")[0]["status"] == "DIBACA", "status dibaca")
    v.status_keluar({"id": o[1]["ext_id"], "status": "failed", "errors": [{"code": 131047, "title": "Re-engagement"}]})
    cek(baris(A, "OUT")[1]["status"] == "GAGAL" and len(tugas(A, "kirim_gagal")) == 1, "gagal kirim = tugas staf")
    v.status_keluar({"id": o[1]["ext_id"], "status": "failed", "errors": [{"code": 131047, "title": "Re-engagement"}]})
    cek(len(tugas(A, "kirim_gagal")) == 1, "tugas yang sama tidak ganda")
    body = {"to": Bp, "type": "text", "text": {"body": "antre"}}
    v.jejak_keluar(body, "ANTRE_ULANG", False)
    v.jejak_keluar(body, "TERKIRIM", True, "wamid.ulang" + U)
    cek(baris(Bp, "OUT")[0]["status"] == "TERKIRIM" and len(baris(Bp, "OUT")) == 1, "kotak keluar memperbarui baris, tidak menggandakan")
    TG.kirim, asli_kirim = (lambda b: asyncio.sleep(0, (True, False))), TG.kirim
    try:
        await v.wa_post({"to": "tg_77" + U, "type": "text", "text": {"body": "balas tg"}})
    finally:
        TG.kirim = asli_kirim
    cek(baris("tg_77" + U, "OUT")[0]["status"] == "TERKIRIM", "keluar Telegram tercatat")

    #  4 Telegram: file_id VN tidak lagi dibuang
    up = {"update_id": 9, "message": {"chat": {"id": 77, "type": "private"}, "from": {"id": 77, "first_name": "T"}, "voice": {"file_id": "FID1", "duration": 3}}}
    cek(TG.ke_pesan(up)[0]["audio"] == {"id": "tgf:FID1"}, "VN Telegram membawa file_id")

    #  5 VN tanpa STT: tidak dibuang, jadi tugas staf
    kabar.clear()
    mv = {"id": "wamid.vn1" + U, "from": Bp, "type": "audio", "audio": {"id": "mid1"}}
    await v.terima(T, mv, "Budi")
    await tunggu()
    cek(len(tugas(Bp, "vn")) == 1 and any("Voice note" in t for to, t in kabar if to == Bp), "VN tanpa STT -> tugas staf + pembeli diberi tahu")
    cek(baris(Bp, "IN")[0]["text"] == "[voice note]", "VN tercatat di riwayat")

    #  6 VN dengan STT: teks masuk ke mesin yang sama dengan teks ketikan
    os.environ.update(STT_URL="https://stt.example/v1/audio/transcriptions", STT_KEY="k")
    dapat = []

    async def proses(*a) -> None:
        dapat.append(a[2])

    async def media(mid):
        return b"OggS-bukan-suara", "audio/ogg; codecs=opus"

    async def stt_ok(data, mime):
        return "  harga kain A\nberapa  "

    p0, m0, s0 = v.process, v.wa_media, SUARA.panggil
    v.process, v.wa_media, SUARA.panggil = proses, media, stt_ok
    try:
        kabar.clear()
        await v.terima(T, {"id": "wamid.vn2" + U, "from": Cp, "type": "audio", "audio": {"id": "mid2"}}, "Cici")
        await tunggu()
        cek(dapat == ["harga kain A berapa"], "teks VN diproses seperti teks biasa")
        cek(any("Saya dengar" in t and "harga kain A berapa" in t for to, t in kabar if to == Cp), "pembeli melihat gema transkripsi")
        r = baris(Cp, "IN")[0]
        cek(r["kind"] == "vn" and r["text"] == "[VN] harga kain A berapa", "CRM menyimpan transkripsi")

        #  7 admin tidak bisa menjalankan perintah lewat VN
        panggil_admin = []

        async def admin_palsu(*a):
            panggil_admin.append(a)
            return ["x"]

        a0 = v.admin_cmd
        v.admin_cmd = admin_palsu

        async def stt_cmd(data, mime):
            return "/approve 1"

        SUARA.panggil = stt_cmd
        dapat.clear()
        await v.handle(T, {"id": "wamid.vn3" + U, "from": "60999", "type": "audio", "audio": {"id": "mid3"}})
        await tunggu()
        v.admin_cmd = a0
        cek(not panggil_admin, "perintah admin tidak berjalan dari transkripsi suara")

        #  8 STT gagal: tugas staf, tidak ada teks palsu
        async def stt_rusak(data, mime):
            raise ValueError("STT ditolak 500")

        SUARA.panggil = stt_rusak
        dapat.clear()
        await v.terima(T, {"id": "wamid.vn4" + U, "from": Dp, "type": "audio", "audio": {"id": "mid4"}}, "Dedi")
        await tunggu()
        cek(not dapat and len(tugas(Dp, "vn")) == 1, "STT gagal -> tugas staf, tanpa teks karangan")
    finally:
        v.process, v.wa_media, SUARA.panggil = p0, m0, s0
        os.environ.pop("STT_URL"), os.environ.pop("STT_KEY")
    cek(SUARA.bersihkan("a\x00b\x1f  c") == "a b c" and not SUARA.aktif(), "pembersih transkripsi dan STT mati tanpa env")

    #  9 surat mati: handle yang gagal menjadi tugas
    async def rusak(*a):
        raise RuntimeError("db terkunci")

    h0 = v.handle
    v.handle = rusak
    try:
        await v._safe_handle(T, {"id": "x" + U, "from": "6015" + U})
    finally:
        v.handle = h0
    cek(len(tugas("6015" + U, "gagal_proses")) == 1, "pesan gagal diproses = tugas staf")

    #  10 aksi web
    erp.user_set("bos" + U, "kata-sandi-bos-1", "owner")
    erp.user_set("hr" + U, "kata-sandi-hr-01", "hr")
    tok = lambda n, p: erp.dispatch("login", {"name": n, "password": p}, "")[1]["token"]  # noqa: E731
    O, Hr = tok("bos" + U, "kata-sandi-bos-1"), tok("hr" + U, "kata-sandi-hr-01")
    call = lambda a, d=None, t=O: erp.dispatch(a, d or {}, t)  # noqa: E731
    c, ib = call("inbox")
    cek(c == 200 and any(x["buyer_id"] == A for x in ib["result"]), "inbox menampilkan percakapan")
    cek(call("inbox", t=Hr)[0] == 403, "peran HR tidak boleh membuka inbox")
    c, pc = call("percakapan", {"buyer": A})
    cek(c == 200 and [x["dir"] for x in pc["result"]["pesan"]][:1] == ["IN"] and pc["result"]["kanal"] == "whatsapp", "percakapan lengkap urut waktu")
    cek(call("percakapan", {"buyer": "tidak-ada"})[0] == 400, "pembeli tak dikenal ditolak")
    c, tg = call("tugas")
    tid = next(x["id"] for x in tg["result"] if x["buyer_id"] == Bp)
    cek(call("tugas_selesai", {"id": tid})[0] == 200 and call("tugas_selesai", {"id": tid})[0] == 400, "tugas selesai sekali")
    v.cust(T, A, "Ali")
    cek((await erp.web_dispatch("handoff", {"buyer": A, "on": 1}, O))[0] == 200 and v.load(T, A).human_takeover, "ambil alih oleh staf")
    cek((await erp.web_dispatch("handoff", {"buyer": A, "on": 0}, O))[0] == 200 and not v.load(T, A).human_takeover, "dikembalikan ke AI")
    v.sql("UPDATE customers SET last_inbound=%s WHERE tenant_id=%s AND buyer_id=%s", (time.time() - 30 * 3600, T, A))
    cek((await g.dispatch_async("balas", {"buyer": A, "text": "x"}, O))[0] == 400, "balas di luar jendela 24 jam WA ditolak")
    v.sql("UPDATE customers SET last_inbound=%s WHERE tenant_id=%s AND buyer_id=%s", (time.time(), T, A))
    kabar.clear()
    c, _ = await g.dispatch_async("balas", {"buyer": A, "text": "siap kak"}, O)
    cek(c == 200 and (A, "siap kak") in kabar and v.load(T, A).human_takeover, "balas dari web terkirim dan AI dijeda")
    cek(v.audit_verify(), "rantai audit utuh")
    print("\nSEMUA TES CRM + VN LULUS")


asyncio.run(utama())

