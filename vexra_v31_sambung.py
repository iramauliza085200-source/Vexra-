"""VEXRA v31: sambungkan bot WhatsApp ke 88 modul, kirim antrean pesan, tarif kurir, cadangan terenkripsi.
Jalankan : python vexra_v31_sambung.py          Tes: python vexra_v31_sambung.py --tes
ENV      : BACKUP_KEY (buat: --kunci), TARIF_URL (opsional), V26_COMPANY (bawaan HQ), pip install cryptography"""

import logging
import os
import sys
import json
import time
import asyncio
from vexra_v31_url import buka as buka_url
from decimal import Decimal

log = logging.getLogger("vexra.v26")

import vexra_v31_lokal as lokal
import vexra_v31_outbox as O

log = logging.getLogger("vexra.sambung")

def CO():
    return os.getenv("V26_COMPANY", "HQ")


def wajib(core, n, data):
    r = core.call(n, data, "OWNER", "sambung", CO())
    if not r.get("ok"):
        raise RuntimeError(f"modul {n}: {r.get('err')}")
    return r


def sinkron(core, bot, tenant) -> None:
    """Bot adalah sumber kebenaran stok. Aman diulang. Jurnal penjualan tidak disalin: sudah ada di buku besar."""
    toko = core.Toko(CO())
    #  Satu lintasan riwayat mutasi untuk semua gred.
    ada_per_sku: dict = {}
    for _, v in toko.items("mutasi"):
        if str(v["sku"]).startswith("GRED-"):
            ada_per_sku[v["sku"]] = ada_per_sku.get(v["sku"], Decimal(0)) + Decimal(str(v["qty"]))
    for g in bot.GRADES:
        sku, nyata = "GRED-" + g, bot.stock_of(tenant, g)
        ada = ada_per_sku.get(sku, Decimal(0))
        selisih = Decimal(str(nyata)) - ada
        if selisih:
            h = wajib(
                core,
                33,
                {
                    "kunci": f"SYNC-{sku}-{time.time_ns()}",
                    "sku": sku,
                    "jenis": "ADJUSTMENT",
                    "qty": str(selisih),
                },
            )
            if h["status"] != "TERCATAT":
                log.warning("stok %s: %s", sku, h["status"])


def _lingkup(core):
    return getattr(core, "lingkup", lambda c: [c])(CO())


def _pengirim(bot, tenant):
    """Pengirim antrean modul 40 memakai setelan, bahasa, opt-out, dan jejak pesan milik bot."""

    def kirim(p):
        ke = p["tujuan"].lstrip("+")
        if bot.sql("SELECT 1 FROM customers WHERE tenant_id=%s AND buyer_id=%s AND optout=1", (tenant, ke)).fetchone():
            return "MATI", "OPT_OUT"
        badan = lokal.keluar_pesan({"to": ke, **O.isi_pesan(p)})
        q = dict(p, teks=badan["text"]["body"]) if badan["type"] == "text" else p
        hasil, galat = O.kirim_whatsapp(q, bot.WA_TOKEN, bot.WA_PHONE, bot.GRAPH)
        bot.jejak_keluar(badan, {"OK": "TERKIRIM", "ULANG": "ANTRE_ULANG"}.get(hasil, "GAGAL"), True)
        return hasil, galat

    return kirim


async def kirim_antrean(core, bot, tenant, maks=10, pengirim=None) -> None:
    """Kirim antrean modul 40 lewat klaim -> kirim -> hasil; beri tahu admin bila ada yang butuh keputusan."""
    if os.getenv("VEXRA_MODE") and O.periksa_lingkungan():
        log.error("antrean tidak dikirim: %s", "; ".join(O.periksa_lingkungan()))
        return
    pengirim = pengirim or _pengirim(bot, tenant)
    macet = []
    for co in _lingkup(core):
        if core.Toko(co).get("sistem", "safe", False):
            continue

        def panggil(n, d, co=co):
            return core.call(n, d, "OWNER", "pekerja-outbox", co)

        selesai = await asyncio.to_thread(O.putaran, panggil, pengirim, maks)
        macet += [(p, s) for p, s, galat in selesai if s in ("MATI", "TAK_PASTI") and galat != "OPT_OUT"]
    if macet:
        teks = f"{len(macet)} pesan butuh keputusan (" + ", ".join(f"{p['id']}={s}" for p, s in macet[:5]) + "). Buka dlq_daftar."
        for a in bot.ADMINS:
            await bot.send_text(a, teks)


def ongkir(core, kg, dim_cm, zona):
    """TARIF_URL harus mengembalikan list: [{"zona","berlaku":"YYYY-MM-DD","per_kg","minimum"}]."""
    url = os.environ["TARIF_URL"]
    with buka_url(url, 15) as r:
        tarif = json.load(r)
    return wajib(core, 5, {"kg": kg, "dim_cm": dim_cm, "zona": zona, "tarif": tarif})


RUANG = ("jurnal", "mutasi", "deal", "kontrak", "order", "invois")


def cadangkan(core, berkas):
    from cryptography.fernet import Fernet

    f = Fernet(os.environ["BACKUP_KEY"])
    teks = json.dumps(
        {
            (n if s == CO() else f"{s}:{n}"): core.Toko(s).items(n)
            for s in _lingkup(core)
            for n in RUANG
        },
        sort_keys=True,
    ).encode()
    with open(berkas + ".tmp", "wb") as o:
        o.write(f.encrypt(teks))
    with open(berkas + ".tmp", "rb") as i:
        if f.decrypt(i.read()) != teks:
            raise RuntimeError("uji pulih gagal")
    os.replace(berkas + ".tmp", berkas)
    return berkas


def pasang(core, bot) -> None:
    tenant = os.getenv("WA_PHONE_NUMBER_ID") or "default"

    @bot.daftar("sambung")
    async def t_sambung():
        sinkron(core, bot, tenant)
        await kirim_antrean(core, bot, tenant)
        if os.getenv("BACKUP_KEY"):
            nama = os.path.join(os.getenv("BACKUP_DIR", "."), f"cadangan_{bot.local():%Y%m%d}.enc")
            if not os.path.exists(nama):
                cadangkan(core, nama)


def tes() -> None:
    import tempfile
    import datetime as dt
    import vexra_v31_modul as V
    from cryptography.fernet import Fernet

    S = V.Memori()

    class Core:
        Toko = staticmethod(lambda co: S)
        call = staticmethod(
            lambda n, p, role, actor, co: V.jalankan(n, p, V.Konteks(S, role, actor))
        )

    class Hasil(list):
        def fetchall(self):
            return self

        def fetchone(self):
            return self[0] if self else None

    kirim = []

    class Bot:
        ADMINS = set()
        GRADES = {"A": 0}
        stok = 30

        def sql(self, q, a):
            baris = {"id": 1, "order_id": "O1", "revenue": 150.0, "cogs": 90.0, "ship_income": 10.0}
            return Hasil([baris] if "ledger" in q and a[1] < 1 else [])

        def stock_of(self, t, g):
            return self.stok

        def local(self):
            return dt.datetime(2026, 12, 11, 10)

    b = Bot()
    sinkron(Core, b, "t")
    b.stok = 27
    sinkron(Core, b, "t")
    sinkron(Core, b, "t")
    assert not S.items("jurnal") and sum(float(v["qty"]) for _, v in S.items("mutasi")) == 27
    S.put(
        "outbox", "m1", {"tujuan": "+601", "teks": "hai", "hari": "2026-12-11", "terkirim": False}
    )
    def kirim_tiruan(p):
        kirim.append(p)
        return "OK", ""

    Core.call = staticmethod(lambda n, p, role, actor, co: V.jalankan(
        n, p, V.Konteks(S, role, actor, 1_800_000_000 - 1_800_000_000 % 86400 + 2 * 3600, None, None, None, b"k")))
    asyncio.run(kirim_antrean(Core, b, "t", pengirim=kirim_tiruan))
    asyncio.run(kirim_antrean(Core, b, "t", pengirim=kirim_tiruan))
    assert len(kirim) == 1
    os.environ["BACKUP_KEY"] = Fernet.generate_key().decode()
    cadangkan(Core, os.path.join(tempfile.mkdtemp(), "c.enc"))
    print("TES OK")


if __name__ == "__main__":
    if "--tes" in sys.argv:
        tes()
    elif "--kunci" in sys.argv:
        from cryptography.fernet import Fernet

        print(Fernet.generate_key().decode())
    elif sys.argv[1:]:
        sys.exit(
            "argumen tidak dikenal; pakai --tes, --kunci, atau tanpa argumen untuk menjalankan server"
        )
    else:
        sys.exit(
            __import__("subprocess").call(
                [
                    sys.executable,
                    os.path.join(os.path.dirname(os.path.abspath(__file__)), "vexra_app.py"),
                ]
            )
        )

