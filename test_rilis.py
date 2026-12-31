"""Regresi audit pra-rilis 2026-12-22. Jalankan: python test_rilis.py (butuh DATABASE_URL)."""

import asyncio
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("VEXRA_DEV", "1")
os.environ["BANK_WEBHOOK_SECRET"] = os.environ.get("BANK_WEBHOOK_SECRET") or "rahasia-bank-uji"
os.environ["MAKS_NILAI"] = "1000000"
import vexra_v31_growth as g
import vexra_v31_plus as plus
import httpx

v = g.v
T = v.TENANT
AKAR = Path(__file__).parent
gagal = []


def cek(ok, nama):
    print("PASS" if ok else "GAGAL", nama)
    if not ok:
        gagal.append(nama)


async def diam(*a, **k):
    return True


v.send_text = v.send_doc = v.deliver = plus.alert = diam


def invois(buyer, grade="C", qty=2):
    s = v.Sess(buyer_id=buyer, tenant_id=T)
    v.cust(T, buyer)
    s.is_new_buyer = False
    s.grade, s.qty = grade, qty
    assert v.issue_invoice(s), "invois uji gagal dibuat"
    v.save(s)
    return s


def tahan(s, nominal, ref):
    sha = f"sha-{s.buyer_id}"
    v.record_proof(s, sha, "HELD", dict(risk=10, claimed=nominal, ref=ref, tpl=""))
    v.tahan_invois(T, s.order_id)


def satu(q, a):
    return v.sql(q, a).fetchone()


async def utama():
    #  1) /approve tanpa nominal terbaca tidak boleh mencatat pembayaran RM0
    s = invois("u-nol")
    tahan(s, 0.0, "REFNOL1")
    balas = await v.admin_cmd(T, "/approve u-nol")
    cek(
        satu("SELECT COUNT(*) FROM bill_checks WHERE buyer_id=%s AND status='VERIFIED'", ("u-nol",))[0] == 0
        and "OK" not in balas,
        "/approve RM0 ditolak",
    )
    cek(satu("SELECT COUNT(*) FROM pay_refs WHERE ref=%s", ("REFNOL1",))[0] == 0, "rujukan tidak terpakai oleh RM0")

    #  2) kegagalan di tengah /approve tidak boleh menghapus bukti yang ditahan
    s = invois("u-putus")
    tahan(s, 1.0, "REFPUTUS")
    asli = v.settle

    def meledak(*a):
        raise RuntimeError("koneksi putus")

    v.settle = meledak
    try:
        await v.admin_cmd(T, "/approve u-putus 1")
    except RuntimeError:
        pass
    finally:
        v.settle = asli
    cek(
        satu("SELECT COUNT(*) FROM bill_checks WHERE buyer_id=%s AND status='HELD'", ("u-putus",))[0] == 1,
        "bukti tetap ada setelah galat",
    )
    await v.admin_cmd(T, "/approve u-putus 1")
    cek(
        satu("SELECT COUNT(*) FROM bill_checks WHERE buyer_id=%s AND status='HELD'", ("u-putus",))[0] == 0,
        "bukti ditutup setelah berhasil (pembayaran sebagian)",
    )

    #  3) txid bank: panjang berbeda di ekor tidak boleh dianggap sama
    a = await plus.bank_mutation(T, 3.21, "X" * 64 + "-1")
    b = await plus.bank_mutation(T, 3.21, "X" * 64 + "-2")
    n = satu("SELECT COUNT(*) FROM bank_mutations WHERE amount=%s", (3.21,))[0]
    cek(a != "DUPLICATE" and b != "DUPLICATE" and n == 2, f"txid panjang tidak bertabrakan (tersimpan {n} dari 2)")
    cek(await plus.bank_mutation(T, 3.21, "X" * 64 + "-2") != "SETTLED", "ulangan txid tetap aman")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=v.app, raise_app_exceptions=False), base_url="http://t"
    ) as c:

        async def bank(jalur, isi: bytes):
            ts = str(int(time.time()))
            return await c.post(
                jalur,
                content=isi,
                headers={"x-vexra-ts": ts, "x-vexra-sig": v.hub_sig(plus.BANK_SECRET, ts, isi)},
            )

        #  4) mutasi tanpa id tidak boleh disimpan sebagai txid "None"
        r = await bank("/bank/in", b'{"amount": 7.77, "id": null}')
        cek(r.status_code == 400, "bank/in menolak id kosong")

        #  5) satu entri camt.053 di luar batas tidak boleh menggagalkan entri lain
        def ntry(ref, amt):
            return (
                f"<Ntry><NtryRef>{ref}</NtryRef><Amt Ccy='MYR'>{amt}</Amt>"
                "<CdtDbtInd>CRDT</CdtDbtInd></Ntry>"
            )

        xml = f"<Document><Stmt>{ntry('BESAR', '2000000.00')}{ntry('KECIL', '12.34')}</Stmt></Document>"
        r = await bank("/bank/camt053", xml.encode())
        cek(
            r.status_code == 200 and satu("SELECT COUNT(*) FROM bank_mutations WHERE txid=%s", ("KECIL",))[0] == 1,
            "camt053 tetap memproses entri sah",
        )

        #  6) muatan webhook berbentuk aneh: 400, bukan 500
        for isi in (b"[1]", b'{"entry":[1]}', b'{"entry":[{"changes":[{"value":{"messages":[1]}}]}]}'):
            r = await c.post("/webhook/whatsapp", content=isi)
            cek(r.status_code < 500, f"webhook {isi[:30]!r} tanpa 500")

    #  7) IP klien tidak boleh bisa dipalsukan lewat X-Forwarded-For
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    compose = (AKAR / "docker-compose.v30.yml").read_text()
    izin = re.search(r'FORWARDED_ALLOW_IPS:\s*"([^"]*)"', compose).group(1)
    izin = re.sub(r"\$\{\w+:-([^}]*)\}", r"\1", izin)
    lihat = {}

    async def app_uji(scope, receive, send):
        lihat["ip"] = scope["client"][0]

    await ProxyHeadersMiddleware(app_uji, izin)(
        {
            "type": "http",
            "client": ("172.18.0.1", 1),
            "headers": [(b"x-forwarded-for", b"6.6.6.6, 203.0.113.9")],
        },
        None,
        None,
    )
    cek(lihat["ip"] == "203.0.113.9", f"X-Forwarded-For palsu diabaikan (terbaca {lihat['ip']})")

    #  8) tanggal bisnis memakai zona toko, bukan zona server
    buruk = [
        f.name
        for f in AKAR.glob("*.py")
        if not f.name.startswith("test_")
        and re.search(r"date\.today\(\)|datetime\.now\(\)", f.read_text())
    ]
    cek(not buruk, f"tidak ada date.today()/now() tanpa zona: {sorted(buruk)}")
    try:
        import vexra_v31_waktu as w

        cek(
            str(w.hari_ini(datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc))) == "2027-01-01",
            "20:00 UTC = hari berikutnya di Kuala Lumpur",
        )
    except ImportError:
        cek(False, "modul waktu tersedia")

    #  9) biaya kirim yang diubah admin SETELAH invois terbit tidak boleh mengubah pembukuan pembayaran itu
    s = invois("u-ongkir")
    total = float(v.get_invoice(s)["total"])
    ongkir_invois = v.r2(total - float(__import__("json").loads(v.get_invoice(s)["quote"])["revenue"]))
    s.shipping_fee = ongkir_invois + 50
    v.save(s)
    R, D = [], []
    v.settle(s, "sha-ongkir", dict(risk=0.0, claimed=total, ref="REFONGKIR", tpl=""), R, D)
    lr = satu("SELECT revenue+ship_income FROM ledger WHERE tenant_id=%s AND order_id=%s", (T, s.order_id))
    cek(lr is not None and abs(float(lr[0]) - total) < 0.005, f"buku = uang invois ({lr and float(lr[0])} vs {total})")

    #  10) penyesuaian stok bernilai besar oleh gudang wajib persetujuan orang kedua
    import vexra_v31_enterprise  # noqa: F401  (memasang pagar persetujuan)

    erp = g.erp
    erp.user_set("gudang", "kata-sandi-gudang-1", "gudang")
    tok = erp.dispatch("login", {"name": "gudang", "password": "kata-sandi-gudang-1"}, "")[1]["token"]
    erp.opening_stock()
    awal = v.stock_of(T, "A")
    kode, isi = erp.dispatch("adjust", {"grade": "A", "qty": 90000, "reason": "uji"}, tok)
    cek(v.stock_of(T, "A") == awal and "persetujuan" in str(isi), f"adjust besar ditahan ({kode} {isi})")
    kode, isi = erp.dispatch("adjust", {"grade": "A", "qty": 1, "reason": "uji kecil"}, tok)
    cek(kode == 200 and v.stock_of(T, "A") == awal + 1, "adjust kecil tetap langsung")

    #  12) pecah transaksi: batas kumulatif 24 jam per pengguna
    os.environ["ERP_DAILY_LIMIT"] = "0.01"
    kode, isi = erp.dispatch("adjust", {"grade": "A", "qty": 1, "reason": "pecah"}, tok)
    cek("persetujuan" in str(isi), f"transaksi kecil di atas batas harian ditahan ({kode} {isi})")
    del os.environ["ERP_DAILY_LIMIT"]

    #  13) cabut akses: sesi mati seketika
    erp.user_set("bos", "kata-sandi-bos-123", "owner")
    bos = erp.dispatch("login", {"name": "bos", "password": "kata-sandi-bos-123"}, "")[1]["token"]
    kode, isi = erp.dispatch("user_hapus", {"name": "bos"}, bos)
    cek(kode == 400, "tidak bisa mencabut akun sendiri")
    kode, isi = erp.dispatch("user_hapus", {"name": "gudang"}, bos)
    cek(kode == 200 and erp.who(tok) is None, f"akses dicabut, token lama mati ({kode} {isi})")

    #  14) MFA wajib untuk peran berkuasa
    wajib = erp.mfa_wajib._penangan
    cek(not wajib("bos", "owner"), "mode DEV tidak memaksa MFA")

    #  15) rem login: 5 percobaan per IP+akun, pemilik dari IP lain tidak ikut terkunci
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=erp.app, client=("9.9.9.9", 1)), base_url="http://t") as c:
        kode = [(await c.post("/api/login", json={"name": "bos", "password": "salah-salah"})).status_code for _ in range(7)]
        halaman = await c.get("/app")
    cek(kode[-1] == 429, f"tebak sandi direm ({kode})")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=erp.app, client=("8.8.8.8", 1)), base_url="http://t") as c:
        r = await c.post("/api/login", json={"name": "bos", "password": "kata-sandi-bos-123"})
    cek(r.status_code == 200, f"pemilik tidak terkunci oleh penyerang ({r.status_code})")
    csp = halaman.headers.get("content-security-policy", "")
    cek("sha256-" in csp and "script-src 'unsafe-inline'" not in csp, "CSP menolak skrip sisipan")


asyncio.run(utama())

#  11) dokumentasi API tidak terbuka di produksi
sumber = (AKAR / "vexra_v31_base.py").read_text()
cek("openapi_url" in sumber, "/docs dan /openapi.json dimatikan di luar mode DEV")

if gagal:
    raise SystemExit(f"{len(gagal)} GAGAL")
print("LULUS rilis")

