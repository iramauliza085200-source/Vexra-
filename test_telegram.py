"""Tes kanal Telegram: konversi masuk/keluar, rahasia webhook, alur belanja sampai lunas, paritas dengan WhatsApp,
Billplz, kotak keluar, kampanye ERP, dan tindak lanjut. Butuh DATABASE_URL (PostgreSQL). python test_telegram.py"""

import os
import re
import sys
import json
import time
import asyncio
import tempfile

os.environ.update(
    VEXRA_DEV="1",
    DEBOUNCE_SEC="0",
    TELEGRAM_BOT_TOKEN="123456:ABC-token",
    TELEGRAM_WEBHOOK_SECRET="rahasia-uji-1234567890",
    ADMIN_TELEGRAM_IDS="999",
    VEXRA_DB=os.path.join(tempfile.mkdtemp(), "t.db"),
)
os.environ.setdefault("ADMIN_API_KEY", "a" * 30)
os.environ.setdefault("RECEIPT_HMAC_KEY", "h" * 30)
import vexra_v31_base as v
import vexra_v31_telegram as TG
import vexra_v31_plus as plus
import vexra_v31_billplz as bp
import vexra_v31_erp as erp
import vexra_v31_kas

vexra_v31_kas.pasang()


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


#  ---------- panggilan keluar ditangkap ----------
tg_out, wa_out, balas = [], [], {"status": 200, "json": {"ok": True, "result": {}}}


async def tg_palsu(metode, data=None, files=None):
    tg_out.append((metode, data))
    return balas["status"], balas["json"]


async def wa_palsu(body, _ob=False):
    if TG.untuk_tg(body.get("to")):
        return await asli_wa_post(body, _ob)
    wa_out.append(body)
    return True


asli_wa_post, TG.panggil, v.wa_post = v.wa_post, tg_palsu, wa_palsu
_n = [5000]


def pesan_tg(uid, teks, **tambahan):
    _n[0] += 1
    return {
        "update_id": _n[0],
        "message": {
            "message_id": _n[0],
            "from": {"id": uid, "is_bot": False, "first_name": "Ali", "last_name": "B"},
            "chat": {"id": uid, "type": "private"},
            "text": teks,
            **tambahan,
        },
    }


async def tunggu() -> None:
    await asyncio.sleep(0.15)
    for t in list(v.BG):
        await t


async def tg_bilang(uid, teks):
    m, nama, _ = TG.ke_pesan(pesan_tg(uid, teks))
    tg_out.clear()
    await v.handle(v.TENANT, m, nama)
    await tunggu()
    return [d["text"] for mt, d in tg_out if mt == "sendMessage" and d["chat_id"] == uid]


async def wa_bilang(nomor, teks):
    global _n
    _n[0] += 1
    wa_out.clear()
    m = {"id": f"wamid.{_n[0]}", "from": nomor, "type": "text", "text": {"body": teks}}
    await v.handle(v.TENANT, m, "Ali")
    await tunggu()
    return [
        (b.get("text") or {}).get("body") or (b.get("interactive") or {}).get("body", {}).get("text")
        for b in wa_out
        if b.get("type") in ("text", "interactive")
    ]


def netral(daftar, *id_):
    out = []
    for t in daftar:
        t = re.sub(r"\d+\.\d{2}", "N", t or "")
        t = re.sub(r"RF\d{2}(?: [0-9A-Z]{2,4}){3,4}", "RUJUKAN", t)  # rujukan pembayaran acak per invois
        for i in id_:
            t = t.replace(i, "ID")
        out.append(t)
    return out


#  ---------- 1. konversi masuk ----------
def uji_masuk() -> None:
    m, nama, cb = TG.ke_pesan(pesan_tg(7, "halo"))
    cek(m["from"] == "tg_7" and m["type"] == "text" and m["text"]["body"] == "halo" and nama == "Ali B", "teks -> pesan bentuk WA")
    cek(m["id"].startswith("tg_") and cb == "", "id peristiwa unik berawalan tg_")
    cek(TG.ke_pesan(pesan_tg(7, "/start"))[0]["text"]["body"] == "hai", "/start -> hai")
    cek(TG.ke_pesan(pesan_tg(7, "/start ABC123"))[0]["text"]["body"] == "hai ABC123", "/start dengan muatan")
    cek(TG.ke_pesan(pesan_tg(999, "/net@VexraBot 2026-12"))[0]["text"]["body"] == "/net 2026-12", "akhiran @bot dibuang")
    u = pesan_tg(7, "x")
    u["message"].pop("text")
    u["message"]["photo"] = [
        {"file_id": "kecil", "width": 90, "height": 90, "file_size": 1000},
        {"file_id": "besar", "width": 1280, "height": 960, "file_size": 90000},
    ]
    u["message"]["caption"] = "bukti"
    m = TG.ke_pesan(u)[0]
    cek(m["type"] == "image" and m["image"] == {"id": "tgf:besar", "caption": "bukti"}, "foto: resolusi terbesar dipilih")
    u = pesan_tg(7, "x")
    u["message"].pop("text")
    u["message"]["document"] = {"file_id": "dok1", "mime_type": "application/pdf"}
    cek(TG.ke_pesan(u)[0]["type"] == "document", "dokumen -> document")
    u = pesan_tg(7, "x")
    u["message"].pop("text")
    u["message"]["voice"] = {"file_id": "v"}
    cek(TG.ke_pesan(u)[0]["type"] == "audio", "voice -> audio (balasan sama dengan WA)")
    u = pesan_tg(7, "x")
    u["message"].pop("text")
    u["message"]["location"] = {"latitude": 3.1, "longitude": 101.5}
    cek(TG.ke_pesan(u)[0]["location"]["address"] == "3.1,101.5", "lokasi")
    g = pesan_tg(7, "halo")
    g["message"]["chat"] = {"id": -100123, "type": "supergroup"}
    cek(TG.ke_pesan(g) is None, "grup ditolak (id obrolan negatif tidak masuk)")
    b = pesan_tg(7, "halo")
    b["message"]["from"]["is_bot"] = True
    cek(TG.ke_pesan(b) is None, "pengirim bot diabaikan")
    cek(TG.ke_pesan({"update_id": 1, "edited_message": {}}) is None, "update tak dikenal diabaikan")
    cek(TG.ke_pesan({"update_id": "x"}) is None and TG.ke_pesan([]) is None, "bentuk rusak aman")
    cbq = {
        "update_id": 77,
        "callback_query": {
            "id": "cb1",
            "from": {"id": 7, "first_name": "Ali"},
            "data": "Walk-in",
            "message": {"chat": {"id": 7, "type": "private"}},
        },
    }
    m, _, cid = TG.ke_pesan(cbq)
    cek(m["type"] == "interactive" and m["interactive"]["button_reply"]["title"] == "Walk-in" and cid == "cb1", "tombol -> button_reply")
    cek(TG.untuk_tg("tg_12") and not TG.untuk_tg("6012345") and not TG.untuk_tg("tg_-5") and not TG.untuk_tg(None), "untuk_tg ketat")
    cek(TG.rujukan("tg_55") == 55 and TG.rujukan("@kanal") == "@kanal", "rujukan konektor satu arah")


#  ---------- 2. keluar ----------
async def uji_keluar() -> None:
    panjang = ("baris " * 40 + "\n") * 40
    bag = TG.pecah(panjang)
    cek(len(bag) >= 2 and all(len(x) <= 4096 for x in bag), "teks panjang dipecah <= 4096")
    cek("".join(bag).replace("\n", "").replace(" ", "") == panjang.replace("\n", "").replace(" ", ""), "pemecahan tidak menghilangkan isi")
    r = TG.rancang(
        {
            "to": "tg_5",
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": "Pilih"},
                "action": {"buttons": [{"type": "reply", "reply": {"id": "é" * 20, "title": "é" * 20}}]},
            },
        }
    )
    kb = r[0][1]["reply_markup"]["inline_keyboard"][0][0]
    cek(len(kb["callback_data"].encode()) <= 64, "callback_data <= 64 byte")
    r = TG.rancang({"to": "tg_5", "type": "template", "template": {"name": "promo", "components": [{"parameters": [{"text": "Ali"}]}]}})
    cek(r[0][1]["text"] == "Ali", "templat WA menjadi teks biasa")
    balas.update(status=403, json={"ok": False})
    cek(await TG.kirim({"to": "tg_5", "type": "text", "text": {"body": "x"}}) == (False, True), "403 (diblokir) = gagal permanen")
    balas.update(status=500, json={})
    cek(await TG.kirim({"to": "tg_5", "type": "text", "text": {"body": "x"}}) == (False, False), "500 = boleh diulang")
    balas.update(status=200, json={"ok": True})
    cek(await TG.kirim({"to": "tg_5", "type": "text", "text": {"body": "x"}}) == (True, False), "200 = berhasil")
    cek(await TG.kirim({"to": "6012", "type": "text", "text": {"body": "x"}}) == (False, True), "nomor WA tidak pernah dikirim ke Telegram")


#  ---------- 3. webhook ----------
def uji_webhook() -> None:
    from fastapi.testclient import TestClient

    c = TestClient(v.app)
    asli = v.DEV
    v.DEV = False
    try:
        u = pesan_tg(31, "hai")
        cek(c.post("/webhook/telegram", json=u).status_code == 401, "tanpa rahasia ditolak")
        cek(c.post("/webhook/telegram", json=u, headers={"X-Telegram-Bot-Api-Secret-Token": "salah"}).status_code == 401, "rahasia salah ditolak")
        tg_out.clear()
        r = c.post("/webhook/telegram", json=u, headers={"X-Telegram-Bot-Api-Secret-Token": os.environ["TELEGRAM_WEBHOOK_SECRET"]})
        cek(r.status_code == 200, "rahasia benar diterima")
    finally:
        v.DEV = asli
    cek(c.post("/webhook/telegram", content=b"{bukan json", headers={"X-Telegram-Bot-Api-Secret-Token": "x"}).status_code in (400, 401), "JSON rusak ditolak")
    cek(c.get("/health").json()["telegram"] is True, "/health melaporkan Telegram")
    v.DEV, kunci = False, v.ADMIN_KEY
    v.ADMIN_KEY = "k" * 30
    try:
        cek(c.post("/admin/telegram/webhook", json={"url": "https://x.id"}, headers={"X-Admin-Key": "salah"}).status_code in (401, 403), "pasang webhook: kunci admin salah ditolak")
        tg_out.clear()
        r = c.post("/admin/telegram/webhook", json={"url": "https://x.id/"}, headers={"X-Admin-Key": "k" * 30})
        isi = [d for mt, d in tg_out if mt == "setWebhook"]
        cek(r.json()["ok"] is True and isi and isi[0]["url"] == "https://x.id/webhook/telegram" and isi[0]["secret_token"] == os.environ["TELEGRAM_WEBHOOK_SECRET"] and isi[0]["allowed_updates"] == ["message", "callback_query"], "setWebhook: URL, rahasia, dan jenis update benar")
        r = c.post("/admin/telegram/webhook", json={"url": "http://x.id"}, headers={"X-Admin-Key": "k" * 30})
        cek(r.json()["ok"] is False, "URL non-https ditolak")
    finally:
        v.DEV, v.ADMIN_KEY = asli, kunci


async def uji_dua_kali() -> None:
    """Telegram mengirim ulang update yang sama bila webhook lambat: hanya diproses sekali."""
    m, nama, _ = TG.ke_pesan(pesan_tg(32, "hai"))
    tg_out.clear()
    await v.handle(v.TENANT, m, nama)
    await tunggu()
    n1 = len([1 for mt, _ in tg_out if mt == "sendMessage"])
    await v.handle(v.TENANT, m, nama)
    await tunggu()
    n2 = len([1 for mt, _ in tg_out if mt == "sendMessage"])
    cek(n1 >= 1 and n1 == n2, "update ganda diproses satu kali (idempoten)")
    sisa = v.sql("SELECT COUNT(*) FROM wa_pending WHERE event_id=%s", (m["id"],)).fetchone()[0]
    cek(sisa == 0, "catatan pemulihan dibersihkan setelah selesai")


#  ---------- 4. paritas WA <-> Telegram dan alur sampai lunas ----------
async def uji_paritas_dan_bayar() -> None:
    skrip = ["hai", "nak order gred A 10 unit", "ok setuju ambil", "ambil sendiri saja"]
    wa, tg = [], []
    for t in skrip:
        wa.append(netral(await wa_bilang("60177000111", t), "60177000111"))
        tg.append(netral(await tg_bilang(555, t), "tg_555"))
    cek(wa[0] and tg[0], "sapaan dijawab di kedua kanal (varian sapaan memang diacak)")
    cek(wa[1:] == tg[1:], "balasan identik untuk skrip yang sama (WA vs Telegram)")
    r = v.sql("SELECT * FROM invoices WHERE buyer_id='tg_555'").fetchone()
    cek(r is not None and r["order_id"] == "ORD-tg_555-1" and r["status"] == "OPEN", "invois Telegram dibuat")
    sen = v.sisa_invois(r)
    tg_out.clear()
    hasil = await plus.bank_mutation(v.TENANT, sen / 100, "TX-TG-1", r["order_id"])
    cek(hasil == "SETTLED", "mutasi bank melunasi invois pembeli Telegram")
    jenis = [mt for mt, _ in tg_out]
    cek("sendDocument" in jenis, "resit PDF dikirim ke Telegram")
    cek(any(d.get("chat_id") == 999 and "LUNAS" in d.get("text", "") for mt, d in tg_out if mt == "sendMessage"), "admin Telegram menerima notifikasi lunas")
    cek(v.sql("SELECT status FROM invoices WHERE buyer_id='tg_555'").fetchone()[0] == "PAID", "status invois PAID")
    cek(await plus.bank_mutation(v.TENANT, sen / 100, "TX-TG-1", r["order_id"]) == "DUPLICATE", "mutasi ganda tidak melunasi dua kali")
    s = (await tg_bilang(999, "/stock"))[0]
    cek("Gred A" in s, "perintah admin lewat Telegram")
    cek(await tg_bilang(556, "/stock") != [s], "bukan admin tidak mendapat data admin")
    #  Kas Laci lewat Telegram: perintah, kalimat bebas tanpa garis miring, dan bukan-admin tidak bisa membukukan
    cek("Laci menurut buku" in (await tg_bilang(999, "/kas saldo"))[0], "perintah /kas lewat Telegram")
    await tg_bilang(999, "/kas modal 50")
    n0 = v.sql("SELECT COUNT(*) FROM kas_gerak WHERE tenant_id=%s AND jenis='prive'", (v.TENANT,)).fetchone()[0]
    cek((await tg_bilang(999, "bos ambil rm 20"))[0].startswith("VONIS HIJAU"), "kalimat bebas admin Telegram dibukukan sebagai prive")
    await tg_bilang(556, "bos ambil rm 20")
    n1 = v.sql("SELECT COUNT(*) FROM kas_gerak WHERE tenant_id=%s AND jenis='prive'", (v.TENANT,)).fetchone()[0]
    cek(n1 == n0 + 1, "kalimat yang sama dari bukan-admin tidak membukukan kas")


#  ---------- 5. Billplz ----------
def uji_billplz() -> None:
    os.environ.update(PAY_PROVIDER="billplz", PAY_SANDBOX="1", VEXRA_NOMOR_UJI="tg_555,60123456789", PAY_EMAIL="")
    c = {"collection_id": "x", **bp.setelan(), "koleksi": "K", "publik": "https://x.id"}
    try:
        bp.isi_bill(c, "tg_555", "ORD-tg_555-2", 12345)
        cek(False, "tanpa email pembeli Telegram wajib ditolak")
    except ValueError:
        cek(True, "pembeli Telegram tanpa PAY_EMAIL ditolak (tidak ada nomor HP palsu)")
    c["email"] = "kas@contoh.id"
    d = bp.isi_bill(c, "tg_555", "ORD-tg_555-2", 12345)
    cek("mobile" not in d and d["email"] == "kas@contoh.id", "bill Telegram memakai email, bukan nomor palsu dari id")
    d = bp.isi_bill(c, "60123456789", "ORD-1", 100)
    cek(d["mobile"] == "+60123456789", "bill WA tetap memakai nomor HP")
    cek(bp.boleh(c, "tg_555") and not bp.boleh(c, "tg_556"), "sandbox: hanya id uji yang menerima tautan")
    cek(bp.nomor("tg_555") == "tg_555" and bp.nomor("0123456789") == "60123456789", "nomor() membedakan id Telegram dan telepon")


async def uji_billplz_tautan() -> None:
    """Tugas penjadwal Billplz mengirim tautan ke pembeli Telegram lewat jalur kirim yang sama."""
    os.environ.update(
        PAY_PROVIDER="billplz", PAY_SANDBOX="1", PAY_API_KEY="k", PAY_X_SIGNATURE="s", PAY_COLLECTION_ID="K",
        PAY_PUBLIC_URL="https://x.id", VEXRA_NOMOR_UJI="tg_557", PAY_EMAIL="kas@contoh.id",
    )
    for x in ("nak order gred B 5 unit", "ok setuju ambil", "ambil sendiri saja"):
        await tg_bilang(557, x)
    cek(v.sql("SELECT 1 FROM invoices WHERE buyer_id='tg_557' AND status='OPEN'").fetchone() is not None, "invois pembeli uji ada")

    class Rute:
        def post(self, *a, **k):
            return lambda f: f

    async def bill_palsu(c, data):
        cek("email" in data and "mobile" not in data, "payload bill: email saja")
        return "BID1", "https://billplz.example/bid1"

    asli = bp.buat_bill
    bp.buat_bill = bill_palsu
    try:
        cek(bp.pasang(Rute(), v) is True, "Billplz terpasang")
        tg_out.clear()
        await v.TUGAS["billplz"]()
    finally:
        bp.buat_bill = asli
    cek(any(d.get("chat_id") == 557 and "billplz.example/bid1" in d.get("text", "") for mt, d in tg_out if mt == "sendMessage"), "tautan bayar terkirim ke Telegram")
    os.environ["PAY_PROVIDER"] = ""


#  ---------- 6. kotak keluar, ERP, tindak lanjut ----------
async def uji_outbox() -> None:
    balas.update(status=500, json={})
    tg_out.clear()
    ok = await v.send_text("tg_558", "tes outbox")
    cek(ok is False and v.sql("SELECT COUNT(*) FROM outbox WHERE body LIKE %s", ('%tg_558%',)).fetchone()[0] == 1, "gagal kirim Telegram masuk kotak keluar persisten")
    balas.update(status=200, json={"ok": True})
    v.sql("UPDATE outbox SET due=0 WHERE body LIKE %s", ('%tg_558%',))
    tg_out.clear()
    await v.ob_flush()
    cek(any(d.get("chat_id") == 558 for mt, d in tg_out) and v.sql("SELECT COUNT(*) FROM outbox WHERE body LIKE %s", ('%tg_558%',)).fetchone()[0] == 0, "kotak keluar dikirim ulang lewat Telegram")
    balas.update(status=403, json={"ok": False})
    v.sql("DELETE FROM outbox")
    await v.send_text("tg_559", "diblokir")
    cek(v.sql("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0, "403 permanen: tidak diulang selamanya")
    balas.update(status=200, json={"ok": True})


def uji_erp() -> None:
    erp.contact_add(dict(phone="tg_555", country="MY", lang="ms", consent=1, consent_note="optin Telegram"))
    cek(v.sql("SELECT 1 FROM contacts WHERE phone='tg_555'").fetchone() is not None, "kontak Telegram disimpan utuh")
    cek(v.sql("SELECT 1 FROM contacts WHERE phone='555'").fetchone() is None, "id Telegram TIDAK diperas jadi nomor WA")
    erp.contact_add(dict(phone="+60 12-345 6789", country="MY", lang="ms", consent=0))
    cek(v.sql("SELECT 1 FROM contacts WHERE phone='60123456789'").fetchone() is not None, "nomor WA tetap dinormalkan")
    try:
        erp.contact_add(dict(phone="tg_", country="MY"))
        cek(False, "id Telegram rusak ditolak")
    except Exception:
        cek(True, "id Telegram rusak ditolak")


async def uji_tindak_lanjut() -> None:
    ASLI = v.local
    import datetime as dt

    v.local = lambda: dt.datetime(2026, 12, 11, 10)
    try:
        await tg_bilang(560, "nak order gred C 4 unit")
        v.sql("UPDATE customers SET last_inbound=1 WHERE buyer_id='tg_560'")  # jauh di luar 23 jam
        v.sql("UPDATE followups SET due=0 WHERE buyer_id='tg_560'")
        tg_out.clear()
        await v.run_followups()
        st = [r[0] for r in v.sql("SELECT status FROM followups WHERE buyer_id='tg_560'").fetchall()]
        cek("SENT" in st and "SKIPPED_NO_TEMPLATE" not in st, "tindak lanjut Telegram terkirim tanpa jendela 24 jam/templat")
        cek(any(d.get("chat_id") == 560 for mt, d in tg_out if mt == "sendMessage"), "pesan tindak lanjut sampai ke Telegram")
    finally:
        v.local = ASLI


#  ---------- 7. kompatibilitas ----------
def uji_admin_dan_lama() -> None:
    cek("tg_999" in v.ADMINS, "ADMIN_TELEGRAM_IDS masuk ADMINS")
    os.environ["TELEGRAM_BOT_TOKEN"] = ""
    os.environ["TELEGRAM_TOKEN"] = "lama:token"
    cek(TG.token() == "lama:token", "nama env lama TELEGRAM_TOKEN tetap terbaca")
    os.environ["TELEGRAM_BOT_TOKEN"] = "123456:ABC-token"
    cek(TG.token() == "123456:ABC-token", "TELEGRAM_BOT_TOKEN diutamakan")
    os.environ.pop("TELEGRAM_TOKEN")


async def utama() -> None:
    uji_masuk()
    await uji_keluar()
    uji_webhook()
    await uji_dua_kali()
    await uji_paritas_dan_bayar()
    uji_billplz()
    await uji_billplz_tautan()
    await uji_outbox()
    uji_erp()
    await uji_tindak_lanjut()
    uji_admin_dan_lama()
    print("SEMUA TES TELEGRAM LULUS")


if __name__ == "__main__":
    asyncio.run(utama())

