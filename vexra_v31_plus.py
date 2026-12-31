#  vexra_v31_plus.py - lapisan uang (mutasi bank), pusat komando, kotak hitam, uji tekanan stok, penjaga invarian
#  ENV: BANK_WEBHOOK_SECRET, VEXRA_TENANT
#  ENV: BANK_WEBHOOK_SECRET (wajib untuk POST /bank/in), VEXRA_TENANT (default WA_PHONE_NUMBER_ID)
#  Admin WA: /mutasi <rm> <id_transaksi>   /komando   /replay <no>   /stress [hari]   /invarian
from __future__ import annotations
import hashlib
import asyncio
import json
import random
import sys
import time
from datetime import datetime, timedelta, timezone

#  dijalankan langsung: impor balik "vexra_v31_plus" harus memakai modul ini, bukan salinan kedua
if __name__ == "__main__":
    sys.modules.setdefault("vexra_v31_plus", sys.modules[__name__])

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi
from fastapi import HTTPException, Request

app = v.app
BANK_SECRET = v.E("BANK_WEBHOOK_SECRET", "")
v.sql(
    "CREATE TABLE IF NOT EXISTS bank_mutations(tenant_id TEXT, txid TEXT, amount NUMERIC(20,4), status TEXT, order_id TEXT DEFAULT '', created_at TEXT, PRIMARY KEY(tenant_id, txid))"
)
migrasi.naik(v._db, "006_mutasi_catatan")


async def alert(text: str) -> None:
    for a in v.ADMINS:
        await v.send_text(a, text)


#  1) MESIN KEBENARAN UANG: lunas karena UANG MASUK BANK, bukan karena screenshot
def id_mutasi(txid) -> str:
    """Id mutasi paling panjang 64 karakter. Id yang lebih panjang diringkas dengan hash, bukan dipotong,
    supaya dua transaksi yang hanya beda di ekor tidak saling menimpa."""
    t = str(txid).strip()
    return t if len(t) <= 64 else t[:39] + "-" + hashlib.sha256(t.encode()).hexdigest()[:24]


async def bank_mutation(tenant: str, amount: float, txid: str, note: str = "") -> str:
    txid = id_mutasi(txid)
    async with v.lock_for(f"mut:{tenant}:{txid}"):
        r = v.sql(
            "SELECT status FROM bank_mutations WHERE tenant_id=%s AND txid=%s", (tenant, txid)
        ).fetchone()
        #  proses lama terputus; pay_refs membuktikan sudah/belum tersimpan
        if r and r[0] == "NEW":
            if v.sql(
                "SELECT 1 FROM pay_refs WHERE tenant_id=%s AND ref=%s", (tenant, f"BANK:{txid}")
            ).fetchone():
                v.sql(
                    "UPDATE bank_mutations SET status='SETTLED' WHERE tenant_id=%s AND txid=%s",
                    (tenant, txid),
                )
                await alert(f"Mutasi {txid} sudah tercatat; cek apakah resit terkirim.")
                return "DUPLICATE"
            v.sql("DELETE FROM bank_mutations WHERE tenant_id=%s AND txid=%s", (tenant, txid))
        #  uang sudah masuk tapi belum dipakai: boleh dicoba lagi
        elif r and r[0] in ("UNMATCHED", "PANIC"):
            v.sql(
                "DELETE FROM bank_mutations WHERE tenant_id=%s AND txid=%s AND status=%s",
                (tenant, txid, r[0]),
            )
        return await _mutasi(tenant, amount, txid, str(note))


async def _mutasi(tenant: str, amount: float, txid: str, note: str) -> str:
    amount = v.r2(v.money(str(amount)))
    if amount <= 0 or not txid:
        return "INVALID"
    if (
        v.sql(
            "INSERT INTO bank_mutations (tenant_id,txid,amount,status,created_at,note) VALUES(%s,%s,%s,'NEW',%s,%s) ON CONFLICT DO NOTHING",
            (tenant, txid, amount, v.now(), note[:500]),
        ).rowcount
        == 0
    ):
        return "DUPLICATE"

    def mark(st: str, order: str = "") -> str:
        v.sql(
            "UPDATE bank_mutations SET status=%s, order_id=%s WHERE tenant_id=%s AND txid=%s",
            (st, order, tenant, txid),
        )
        return st

    v.expire_invoices()
    terbuka = v.sql(
        "SELECT * FROM invoices WHERE tenant_id=%s AND status IN ('OPEN','HELD')", (tenant,)
    ).fetchall()
    #  1) RUJUKAN invois (ISO 11649) pada berita transfer = bukti terkuat; nominal hanya diperiksa terhadap sisa invois
    peta = {r["pay_ref"]: r for r in terbuka if r["pay_ref"]}
    dari_ref = [peta[x] for x in v.rujukan.cari_rujukan(note, peta)]
    if len(dari_ref) > 1:
        await alert(f"Mutasi RM{amount:.2f} ({txid}): berita memuat {len(dari_ref)} rujukan invois. Semak manual.")
        return mark("UNMATCHED")
    if dari_ref:
        sisa = v.sisa_invois(dari_ref[0])
        if v.sen(amount) > sisa:
            await alert(
                f"Mutasi RM{amount:.2f} ({txid}) untuk {dari_ref[0]['order_id']}: LEBIH BAYAR (sisa RM{sisa / 100:.2f}). Semak dan kembalikan selisih secara manual."
            )
            return mark("UNMATCHED", dari_ref[0]["order_id"])
        hits = dari_ref
    else:
        #  2) tanpa rujukan: nominal HANYA bila tepat satu invois terbuka yang sisanya sama dan berita tidak menyebut pesanan lain
        hits = [r for r in terbuka if v.sisa_invois(r) == v.sen(amount)]
        words = set(note.split())
        named = {r["order_id"] for r in terbuka} & words
        hits = [r for r in hits if r["order_id"] in named] if named else hits
    if len(hits) != 1:
        await alert(f"Mutasi RM{amount:.2f} ({txid}): {len(hits)} invois cocok. Semak manual.")
        return mark("UNMATCHED")
    inv = hits[0]
    buyer = inv["buyer_id"]
    R, D, L = [], [], []
    if v.panic(tenant):
        await alert(
            f"MODE PANIK: mutasi RM{amount:.2f} cocok {buyer} tetapi tidak diproses otomatis."
        )
        return mark("PANIC", inv["order_id"])
    async with v.lock_for(f"{tenant}:{buyer}"):
        s = v.load(tenant, buyer)
        if s.order_id != inv["order_id"] or not v.get_invoice(s):
            await alert(
                f"Mutasi RM{amount:.2f}: pesanan {inv['order_id']} sudah berubah. Semak manual."
            )
            return mark("STALE", inv["order_id"])
        sisa_sebelum = v.sisa_invois(inv)
        err = v.settle(
            s, f"bank:{txid}", dict(risk=0.0, claimed=amount, ref=f"BANK:{txid}", tpl=""), R, D
        )
        if not err and not s.paid_verified and v.sen(amount) < sisa_sebelum:
            #  bayaran sebagian dengan rujukan benar: dicatat sebagai uang masuk, invois tetap terbuka untuk sisanya
            v.audit(s, "BANK_PARTIAL", {"txid": txid, "amount": amount, "sisa": sisa_sebelum - v.sen(amount)})
            v.save(s)
            mark("PARTIAL", inv["order_id"])
            await alert(
                f"BAYARAN SEBAGIAN RM{amount:.2f} {buyer} {inv['order_id']}; sisa RM{(sisa_sebelum - v.sen(amount)) / 100:.2f}"
            )
            return "PARTIAL"
        if err or not s.paid_verified:
            await alert(
                f"Mutasi RM{amount:.2f} gagal difinalisasi untuk {buyer}: {err or ' '.join(R)}"
            )
            return mark("FAILED", inv["order_id"])
        extra = v.after_payment(s, R, D, L)
        v.audit(s, "BANK_MATCH", {"txid": txid, "amount": amount})
        v.save(s)
    mark("SETTLED", inv["order_id"])
    await v.deliver(buyer, R + L)
    for d in D:
        await v.send_doc(buyer, d)
    await alert(
        f"LUNAS OTOMATIS RM{amount:.2f} {buyer} {inv['order_id']}" + (f"\n{extra}" if extra else "")
    )
    return "SETTLED"


@app.post("/bank/in")
async def bank_in(request: Request):
    if v.limited("bank:" + (request.client.host if request.client else "?"), 120):
        raise HTTPException(status_code=429, detail="Terlalu banyak permintaan")
    raw = await request.body()
    if not BANK_SECRET:
        raise HTTPException(status_code=404, detail="off")
    if len(raw) > 65536:
        raise HTTPException(status_code=413, detail="Ukuran permintaan terlalu besar")
    ts, sig = request.headers.get("x-vexra-ts", ""), request.headers.get("x-vexra-sig", "")
    try:
        fresh = abs(time.time() - int(ts)) <= 300
    except ValueError:
        fresh = False
    if not fresh or not v.eq(sig, v.hub_sig(BANK_SECRET, ts, raw)):
        raise HTTPException(status_code=401, detail="Tanda tangan tidak valid")
    try:
        d = json.loads(raw)
        tid = d["id"]
        if isinstance(tid, bool) or not isinstance(tid, (str, int)) or not str(tid).strip():
            raise ValueError("id mutasi wajib")
        st = await bank_mutation(v.TENANT, float(d["amount"]), tid, str(d.get("note", "")))
    except (ValueError, KeyError, TypeError) as err:
        raise HTTPException(status_code=400, detail="Muatan permintaan tidak valid") from err
    return {"status": st}


@app.post("/bank/camt053")
async def bank_camt053(request: Request):
    """Penyata bank ISO 20022 camt.053 (XML). Tanda tangan dan batas sama dengan /bank/in; hanya entri KREDIT bermata uang MYR
    (mata uang lain dilaporkan ke admin, tidak dicocokkan diam-diam)."""
    if v.limited("bank:" + (request.client.host if request.client else "?"), 30):
        raise HTTPException(status_code=429, detail="Terlalu banyak permintaan")
    raw = await request.body()
    if not BANK_SECRET:
        raise HTTPException(status_code=404, detail="off")
    if len(raw) > 2_000_000:
        raise HTTPException(status_code=413, detail="Ukuran permintaan terlalu besar")
    ts, sig = request.headers.get("x-vexra-ts", ""), request.headers.get("x-vexra-sig", "")
    try:
        fresh = abs(time.time() - int(ts)) <= 300
    except ValueError:
        fresh = False
    if not fresh or not v.eq(sig, v.hub_sig(BANK_SECRET, ts, raw)):
        raise HTTPException(status_code=401, detail="Tanda tangan tidak valid")
    try:
        entri = v.rujukan.camt053(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, v.rujukan.ET.ParseError) as err:
        raise HTTPException(status_code=400, detail="XML camt.053 tidak valid") from err
    hasil: dict = {}
    for e in entri:
        if e["ccy"] not in ("", "MYR"):
            await alert(f"camt.053 {e['txid']}: mata uang {e['ccy']} {e['amount']} tidak dicocokkan otomatis.")
            st = "CCY_DILEWATI"
        else:
            try:
                st = await bank_mutation(v.TENANT, float(e["amount"]), e["txid"], e["catatan"])
            except ValueError:
                await alert(f"camt.053 {e['txid']}: nominal RM{e['amount']} di luar batas MAKS_NILAI. Semak manual.")
                st = "DITOLAK"
        hasil[st] = hasil.get(st, 0) + 1
    return {"entri_kredit": len(entri), "hasil": hasil}


@v.cmd("/mutasi")
async def f_mutasi(t, p):
    if len(p) < 3:
        return "Pakai: /mutasi <rm> <id_transaksi_bank> [berita/rujukan transfer]"
    return "Mutasi: " + await bank_mutation(t, v.money(p[1]), p[2], " ".join(p[3:]))


#  2) PUSAT KOMANDO: tindakan hari ini, diurut menurut nilai uang
def command_center(t: str) -> str:
    items = []
    for r in v.sql(
        "SELECT buyer_id,total,status,expires FROM invoices WHERE tenant_id=%s AND status IN ('OPEN','HELD')",
        (t,),
    ).fetchall():
        if r["status"] == "HELD":
            items.append(
                (
                    r["total"] * 1.0,
                    f"Semak bukti {r['buyer_id']} RM{r['total']:.2f} -> /approve atau /reject",
                )
            )
        elif 0 < r["expires"] - time.time() < 3 * 3600:
            items.append(
                (
                    r["total"] * 0.6,
                    f"Invois {r['buyer_id']} RM{r['total']:.2f} hampir tamat -> hubungi",
                )
            )
    for r in v.sql(
        "SELECT buyer_id,lead FROM leads WHERE tenant_id=%s AND stage IN ('QUOTE','NEGOTIATE','HOLD') AND lead>=60",
        (t,),
    ).fetchall():
        s = v.load(t, r["buyer_id"])
        val = v.quote(s)["total"]
        items.append(
            (
                val * r["lead"] / 200,
                f"Lead {r['buyer_id']} skor {r['lead']} (RM{val:.2f}) -> /takeover",
            )
        )
    for x in v.stock_rows(t):
        if x["suggest"]:
            items.append(
                (
                    x["suggest"]
                    * (v.GRADES[x["grade"]]["price"] - v.GRADES[x["grade"]]["cogs"])
                    * 0.3,
                    f"Restock Gred {x['grade']} {x['suggest']} unit",
                )
            )
    items.sort(reverse=True)
    return (
        "\n".join(f"{i}. {txt}" for i, (_, txt) in enumerate(items[:10], 1))
        or "Tiada tindakan mendesak."
    )


@v.cmd("/komando")
def f_komando(t, p):
    return command_center(t)


#  3) KOTAK HITAM: putar ulang riwayat seorang pembeli dari rantai audit
@v.cmd("/replay")
def f_replay(t, p):
    if len(p) < 2:
        return "Pakai: /replay <no>"
    rs = v.sql(
        "SELECT id,order_id,event,created_at FROM audit_logs WHERE tenant_id=%s AND buyer_id=%s ORDER BY id DESC LIMIT 20",
        (t, p[1]),
    ).fetchall()
    return (
        "\n".join(
            f"#{r['id']} {datetime.fromisoformat(r['created_at']).astimezone(v.MYT):%d/%m %H:%M} {r['order_id']} {r['event']}"
            for r in reversed(rs)
        )
        or "Tiada jejak."
    )


#  4) UJI TEKANAN STOK: Monte Carlo (bootstrap penjualan harian 30 hari)
def stockout_risk(daily: list, stock: int, days: int, runs: int = 3000, seed: int = 7) -> float:
    if not daily or not any(daily):
        return 0.0
    r = random.Random(seed)
    return sum(sum(r.choices(daily, k=days)) > stock for _ in range(runs)) / runs


def daily_sales(t: str, grade: str) -> list:
    today = v.local().date()
    d = [0] * 30
    since = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    for r in v.sql(
        "SELECT qty,created_at FROM ledger WHERE tenant_id=%s AND grade=%s AND created_at>=%s",
        (t, grade, since),
    ).fetchall():
        age = (today - datetime.fromisoformat(r["created_at"]).astimezone(v.MYT).date()).days
        if 0 <= age < 30:
            d[age] += r["qty"]
    oldest = max((i for i, q in enumerate(d) if q), default=-1)
    #  toko baru: jangan encerkan dengan hari sebelum ada penjualan
    return d[: oldest + 1]


@v.cmd("/stress")
def f_stress(t, p):
    days = max(1, min(int(p[1]) if len(p) > 1 else v.F("LEAD_DAYS", 7).__int__(), 90))
    out = []
    for g in v.GRADES:
        d, left = daily_sales(t, g), v.available(t, g)
        note = " (data < 7 hari, kurang boleh dipercaya)" if len(d) < 7 else ""
        out.append(
            f"Gred {g}: stok {left}, risiko habis dalam {days} hari = {stockout_risk(d, left, days):.0%}{note}"
        )
    return "\n".join(out)


#  5) PENJAGA INVARIAN: uang dan stok harus selalu konsisten
def invariants(t: str) -> list:
    bad = list(v.drift(t))
    for r in v.sql(
        "SELECT i.order_id,i.total,i.quote,l.revenue,(SELECT COALESCE(SUM(amount),0) FROM bill_checks b WHERE b.tenant_id=i.tenant_id "
        "AND b.order_id=i.order_id AND b.status='VERIFIED') paid FROM invoices i JOIN ledger l ON l.tenant_id=i.tenant_id AND l.order_id=i.order_id "
        "WHERE i.tenant_id=%s AND i.status='PAID'",
        (t,),
    ).fetchall():
        if r["paid"] + 0.005 < r["total"]:
            bad.append(f"{r['order_id']}: lunas tetapi bayaran tercatat kurang")
        if abs(json.loads(r["quote"])["revenue"] - r["revenue"]) > 0.005:
            bad.append(f"{r['order_id']}: omzet ledger beda dari invois")
    if v.sql("SELECT 1 FROM stock WHERE tenant_id=%s AND qty<0", (t,)).fetchone():
        bad.append("stok negatif")
    return bad


@v.cmd("/invarian")
def f_inv(t, p):
    return "\n".join(invariants(t)[:15]) or "Semua invarian utuh."


@v.daftar("invarian")
async def t_invarian() -> None:
    for (t,) in v.sql("SELECT DISTINCT tenant_id FROM ledger").fetchall():
        bad = invariants(t)
        if (
            bad
            and v.sql(
                "INSERT INTO kv VALUES(%s,%s) ON CONFLICT DO NOTHING",
                (f"inv:{t}:{v.local():%Y%m%d}", "1"),
            ).rowcount
        ):
            await alert(f"INVARIAN DILANGGAR ({t}): " + "; ".join(bad[:5]))


#  SELF-TEST
def _selftest_plus() -> None:
    from unittest.mock import patch

    def ok(c, name) -> None:
        assert c, name
        print("PASS", name)

    sent = []

    async def fake_send(to, text):
        sent.append((to, text))
        return True

    async def fake_deliver(to, bubbles, *a, **k) -> None:
        sent.extend((to, b) for b in bubbles)

    pulihkan = (v.send_text.alihkan(fake_send), v.deliver.alihkan(fake_deliver))

    def order(buyer, grade="C", qty=2):
        s = v.Sess(buyer_id=buyer, tenant_id="t")
        v.cust("t", buyer)
        s.is_new_buyer = False
        s.grade, s.qty = grade, qty
        v.brain(s, "nak bayar", None, None)
        v.save(s)
        return s, v.get_invoice(s)

    async def run() -> None:
        s, inv = order("1")
        ok(
            await bank_mutation("t", inv["total"], "TX1") == "SETTLED"
            and v.load("t", "1").paid_verified,
            "mutasi bank melunasi invois tepat",
        )
        ok(
            await bank_mutation("t", inv["total"], "TX1") == "DUPLICATE",
            "mutasi yang sama tidak diproses dua kali",
        )
        ok(
            await bank_mutation("t", 12345.67, "TX2") == "UNMATCHED",
            "nominal tak cocok hanya diperingatkan",
        )
        ok(not invariants("t"), "invarian utuh setelah pelunasan")

        s, inv = order("2")
        v.brain(s, "gred c tu bila sampai?", None, None)
        ok(
            v.get_invoice(s) and v.get_invoice(s)["total"] == inv["total"],
            "menyebut gred sama tidak membatalkan invois",
        )
        ok(
            f"{inv['total']:.2f}" in v.fu_facts(s, "pay_reminder")[0],
            "peringatan bayar memakai nominal invois",
        )
        v.record_proof(s, "sha-part", "VERIFIED", dict(risk=0.0, claimed=10.0, ref="", tpl=""))
        v.sql("UPDATE invoices SET expires=0 WHERE buyer_id='2'")
        v.expire_invoices()
        ok(v.get_invoice(s) is not None, "invois berbayar sebagian tidak kedaluwarsa")
        ok(
            await bank_mutation("t", v.r2(inv["total"] - 10), "TX3") == "SETTLED",
            "mutasi melunasi sisa pembayaran",
        )

        s, inv = order("3")
        s.human_takeover = True
        v.save(s)
        await v.process("t", "3", "", "Transfer RM 1.00", "sha-to", "e1")
        ok(
            v.sql("SELECT 1 FROM bill_checks WHERE buyer_id='3' AND status='HELD'").fetchone()
            is not None,
            "bukti saat takeover tercatat",
        )

        for c in ("/komando", "/replay 1", "/stress 7", "/invarian"):
            o = (await v.admin_cmd("t", c))[0]
            ok(o and "gagal" not in o, c)
        ok(
            stockout_risk([5] * 10, 10, 7) == 1.0 and stockout_risk([1] * 10, 100, 7) == 0.0,
            "Monte Carlo batas atas/bawah",
        )

        #  regresi kotak keluar: gagal kirim HARUS masuk antrean
        class Down:
            def __init__(s, *a, **k) -> None:
                pass

            async def __aenter__(s):
                return s

            async def __aexit__(s, *a) -> None:
                pass

            async def post(s, *a, **k) -> None:
                raise v.httpx.HTTPError("down")

        async def nosleep(*_) -> None:
            return None

        with (
            patch.object(v.httpx, "AsyncClient", Down),
            patch.object(v, "WA_TOKEN", "x"),
            patch.object(v, "WA_PHONE", "y"),
            patch.object(asyncio, "sleep", nosleep),
        ):
            await v.wa_post({"to": "6012", "type": "text"})
            ok(
                v.sql("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1,
                "kotak keluar hidup: pesan gagal diantrekan",
            )
            await v.ob_flush()
            v.sql("UPDATE outbox SET due=0")
            await v.ob_flush()
            ok(
                v.sql("SELECT tries FROM outbox").fetchone()[0] >= 1,
                "ob_flush berjalan dengan wa_post asli",
            )

    try:
        asyncio.run(run())
    finally:
        for pulih in pulihkan:
            pulih()
    print("\n PLUS LULUS")


if __name__ == "__main__" and "--selftest" in sys.argv:
    _selftest_plus()

