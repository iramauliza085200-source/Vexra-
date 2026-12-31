"""MPS (jadwal induk mingguan) dengan ATP, dan penjadwalan maju berkapasitas terbatas.

Aturan MPS yang lazim (mis. Proud, Master Scheduling): di dalam demand time fence permintaan = pesanan pasti, di luarnya
max(ramalan, pesanan); saldo proyeksi = saldo lalu + pasokan - permintaan; ATP dihitung pada periode berpasokan.
Jadwal: urutan tenggat paling awal (EDD), satu operasi per pusat kerja pada satu waktu, operasi satu WO berurutan,
kapasitas = menit_hari pada hari kerja kalender; WO pemakai menunggu WO pemasok komponennya.
Permintaan dibaca dari pesanan penjualan (so_order), ramalan dan kalender diisi pemilik. Tes: python test_mps.py
"""

import math
from datetime import date, timedelta

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS mps_ramalan(tenant_id TEXT, grade TEXT, minggu TEXT, qty BIGINT CHECK(qty>=0), dasar TEXT, oleh TEXT,
 PRIMARY KEY(tenant_id, grade, minggu));
CREATE TABLE IF NOT EXISTS mps_tenggat(tenant_id TEXT, wo BIGINT, tanggal TEXT, PRIMARY KEY(tenant_id, wo));
CREATE TABLE IF NOT EXISTS mps_kalender(tenant_id TEXT PRIMARY KEY, hari_kerja TEXT, libur TEXT);
"""
TERBUKA = "('DIRENCANAKAN','DI_VENDOR')"


def _senin(h: date) -> date:
    return h - timedelta(days=h.weekday())


def _hari_ini() -> date:
    return date.fromisoformat(erp.today())


def a_ramalan(d, u):
    g, minggu = erp.grade_of(d.get("kode")), _senin(date.fromisoformat(erp.day_of(d.get("minggu")))).isoformat()
    dasar = str(d.get("dasar") or "").strip()[:200]
    if len(dasar) < 10:
        raise erp.Bad("dasar ramalan wajib diisi (min. 10 huruf)")
    v.sql(
        "INSERT INTO mps_ramalan VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,grade,minggu) "
        "DO UPDATE SET qty=excluded.qty, dasar=excluded.dasar, oleh=excluded.oleh",
        (erp.TENANT, g, minggu, erp.whole(d.get("qty"), 0, 10_000_000), dasar, u["name"]),
    )
    return f"ramalan {g} minggu {minggu} tersimpan"


def _wo_terbuka() -> list:
    return erp.all_(
        f"SELECT w.id, w.bom, w.qty, w.status, h.hasil, t.tanggal FROM mfg_work_orders w JOIN mfg_bom_headers h ON h.id=w.bom "
        f"LEFT JOIN mps_tenggat t ON t.tenant_id=w.tenant_id AND t.wo=w.id WHERE w.tenant_id=%s AND w.status IN {TERBUKA}",
        (erp.TENANT,),
    )


def _bebas(g: str) -> int:
    """Stok dikurangi tahanan non-pesanan (pesanan sudah dihitung sebagai permintaan)."""
    so = v.sql("SELECT COALESCE(SUM(qty),0) FROM so_reservasi WHERE tenant_id=%s AND grade=%s", (erp.TENANT, g)).fetchone()[0]
    return v.stock_of(erp.TENANT, g) - (v.reserved(erp.TENANT, g) - int(so))


def hitung(g: str, minggu: int, pagar: int, aman: int, lot: int) -> list:
    awal = _senin(_hari_ini())
    ember = [(awal + timedelta(weeks=i)).isoformat() for i in range(minggu)]

    def ke(tgl):
        if not tgl:
            return 0
        i = (_senin(date.fromisoformat(tgl[:10])) - awal).days // 7
        return max(i, 0) if i < minggu else None

    pesanan, pasokan = [0] * minggu, [0] * minggu
    for r in erp.all_(
        "SELECT o.janji, b.qty-b.terkirim n FROM so_order o JOIN so_baris b ON b.so_id=o.id "
        "WHERE o.tenant_id=%s AND b.grade=%s AND o.status IN ('DIKONFIRMASI','SEBAGIAN')", (erp.TENANT, g)
    ):
        if (i := ke(r["janji"])) is not None:
            pesanan[i] += int(r["n"])
    for w in _wo_terbuka():
        if w["hasil"] == g and (i := ke(w["tanggal"])) is not None:
            pasokan[i] += w["qty"]
    ramal = {
        r["minggu"]: r["qty"]
        for r in erp.all_("SELECT minggu,qty FROM mps_ramalan WHERE tenant_id=%s AND grade=%s", (erp.TENANT, g))
    }
    saldo, stok, out = _bebas(g), _bebas(g), []
    for i, m in enumerate(ember):
        minta = pesanan[i] if i < pagar else max(pesanan[i], ramal.get(m, 0))
        saldo += pasokan[i] - minta
        rencana = 0
        if i >= pagar and saldo < aman:
            rencana = math.ceil((aman - saldo) / lot) * lot
            saldo += rencana
        out.append({"minggu": m, "ramalan": ramal.get(m, 0), "pesanan": pesanan[i], "permintaan": minta,
                    "pasokan_wo": pasokan[i], "rencana": rencana, "saldo": saldo,
                    "kurang": max(0, -saldo), "atp": None})
    titik = [i for i, x in enumerate(out) if i == 0 or x["pasokan_wo"] + x["rencana"]]
    for n, i in enumerate(titik):
        akhir = titik[n + 1] if n + 1 < len(titik) else minggu
        pasok = out[i]["pasokan_wo"] + out[i]["rencana"] + (stok if i == 0 else 0)
        out[i]["atp"] = pasok - sum(pesanan[i:akhir])
    for n in range(len(titik) - 1, 0, -1):  # ATP negatif ditarik dari periode berpasokan sebelumnya
        i, sebelum = titik[n], titik[n - 1]
        if out[i]["atp"] < 0:
            out[sebelum]["atp"] += out[i]["atp"]
            out[i]["atp"] = 0
    return out


def _parameter(kode, minggu, pagar, aman, lot) -> tuple:
    return (erp.grade_of(kode), erp.whole(minggu or 8, 1, 52), erp.whole(pagar or 1, 0, 52),
            erp.whole(aman or 0, 0, 10_000_000), erp.whole(lot or 1, 1, 100_000))


def a_mps(d, u):
    return hitung(*_parameter(d.get("kode"), d.get("minggu"), d.get("pagar"), d.get("aman"), d.get("lot")))


def a_rilis(d, u):
    """Jadikan rencana satu minggu sebagai WO bertenggat; dihitung ulang di server."""
    p = _parameter(d.get("kode"), d.get("minggu"), d.get("pagar"), d.get("aman"), d.get("lot"))
    minggu = _senin(date.fromisoformat(erp.day_of(d.get("periode")))).isoformat()
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"mps:{erp.TENANT}:{p[0]}",))
        baris = next((x for x in hitung(*p) if x["minggu"] == minggu), None)
        if not baris or not baris["rencana"]:
            raise erp.Bad("tidak ada rencana pada minggu itu")
        b = v.sql("SELECT id FROM mfg_bom_headers WHERE tenant_id=%s AND hasil=%s ORDER BY id DESC LIMIT 1",
                  (erp.TENANT, p[0])).fetchone()
        if not b:
            raise erp.Bad("produk belum punya BOM")
        wo = v.sql("INSERT INTO mfg_work_orders(tenant_id,bom,qty,status) VALUES(%s,%s,%s,'DIRENCANAKAN') RETURNING id",
                   (erp.TENANT, b["id"], baris["rencana"])).fetchone()[0]
        v.sql("INSERT INTO mps_tenggat VALUES(%s,%s,%s)", (erp.TENANT, wo, minggu))
    return {"wo": wo, "qty": baris["rencana"], "tenggat": minggu}


def a_tenggat(d, u):
    wo, tgl = erp.whole(d.get("id"), 1, 2_000_000_000), erp.day_of(d.get("tanggal"))
    if not any(w["id"] == wo for w in _wo_terbuka()):
        raise erp.Bad("WO terbuka tidak ditemukan")
    v.sql("INSERT INTO mps_tenggat VALUES(%s,%s,%s) ON CONFLICT (tenant_id,wo) DO UPDATE SET tanggal=excluded.tanggal",
          (erp.TENANT, wo, tgl))
    return "tenggat tersimpan"


def a_kalender(d, u):
    try:
        kerja = sorted({int(x) for x in str(d.get("hari_kerja") or "").split(",")})
    except ValueError:
        raise erp.Bad("hari_kerja: angka 1 (Senin) sampai 7, pisahkan koma") from None
    if not kerja or kerja[0] < 1 or kerja[-1] > 7:
        raise erp.Bad("hari_kerja: angka 1 (Senin) sampai 7, pisahkan koma")
    libur = sorted({erp.day_of(x.strip()) for x in str(d.get("libur") or "").split(",") if x.strip()})
    v.sql("INSERT INTO mps_kalender VALUES(%s,%s,%s) ON CONFLICT (tenant_id) DO UPDATE SET "
          "hari_kerja=excluded.hari_kerja, libur=excluded.libur",
          (erp.TENANT, ",".join(map(str, kerja)), ",".join(libur)))
    return "kalender kerja tersimpan"


def _sisip(sibuk: list, siap: float, lama: float) -> float:
    """Celah paling awal >= siap pada satu pusat kerja; sibuk = daftar (mulai, selesai) terurut."""
    mulai = siap
    for a, b in sibuk:
        if mulai + lama <= a + 1e-9:
            break
        mulai = max(mulai, b)
    sibuk.append((mulai, mulai + lama))
    sibuk.sort()
    return mulai


def a_jadwal(d, u):
    k = v.sql("SELECT * FROM mps_kalender WHERE tenant_id=%s", (erp.TENANT,)).fetchone()
    if not k:
        raise erp.Bad("tetapkan dulu kalender kerja (kalender_set)")
    kerja, libur = {int(x) for x in k["hari_kerja"].split(",")}, set(filter(None, k["libur"].split(",")))
    hari, h = [], _hari_ini()

    def tanggal(i):
        nonlocal h
        while len(hari) <= i:
            if h.isoweekday() in kerja and h.isoformat() not in libur:
                hari.append(h.isoformat())
            h += timedelta(days=1)
        return hari[i]

    def indeks(tgl):
        i = 0
        while tanggal(i) < tgl:
            i += 1
        return i

    wos = sorted(_wo_terbuka(), key=lambda w: (w["tanggal"] or "9999", w["id"]))
    stok, sisa_hasil, sibuk, selesai, out = {}, {w["id"]: w["qty"] for w in wos}, {}, {}, []

    def jadwalkan(w, jalur):
        if w["id"] in selesai:
            return selesai[w["id"]]
        siap, kurang, ops = 0.0, {}, []
        if w["status"] == "DI_VENDOR":
            selesai[w["id"]] = indeks(w["tanggal"]) + 1.0 if w["tanggal"] else None
            out.append({"wo": w["id"], "produk": w["hasil"], "tenggat": w["tanggal"], "di_vendor": True, "operasi": []})
            return selesai[w["id"]]
        for c in erp.all_("SELECT kode,qty FROM mfg_bom_lines WHERE bom=%s ORDER BY kode", (w["bom"],)):
            g, butuh = c["kode"], c["qty"] * w["qty"]
            stok.setdefault(g, max(0, _bebas(g)))
            ambil = min(stok[g], butuh)
            stok[g], butuh = stok[g] - ambil, butuh - ambil
            for p in wos:
                if not butuh:
                    break
                if p["hasil"] == g and sisa_hasil[p["id"]] and p["id"] not in jalur:
                    t = jadwalkan(p, jalur | {w["id"]})
                    if t is None:
                        continue
                    n = min(sisa_hasil[p["id"]], butuh)
                    sisa_hasil[p["id"]] -= n
                    butuh, siap = butuh - n, max(siap, t)
            if butuh:
                kurang[g] = butuh
        akhir = siap
        for o in erp.all_(
            "SELECT o.urut,o.pusat,o.setup,o.per_unit,p.menit_hari FROM rute_operasi o JOIN rute_pusat p "
            "ON p.tenant_id=o.tenant_id AND p.kode=o.pusat WHERE o.tenant_id=%s AND o.bom=%s AND NOT EXISTS "
            "(SELECT 1 FROM rute_lapor l WHERE l.tenant_id=o.tenant_id AND l.wo=%s AND l.urut=o.urut) ORDER BY o.urut",
            (erp.TENANT, w["bom"], w["id"]),
        ):
            lama = (o["setup"] + o["per_unit"] * w["qty"]) / o["menit_hari"]
            mulai = _sisip(sibuk.setdefault(o["pusat"], []), akhir, lama)
            akhir = mulai + lama
            ops.append({"urut": o["urut"], "pusat": o["pusat"], "mulai": tanggal(int(mulai + 1e-9)),
                        "selesai": tanggal(max(0, math.ceil(akhir - 1e-9) - 1))})
        #  tanpa operasi tersisa: waktu selesai tidak diketahui dari data rute
        selesai[w["id"]] = akhir if ops else None
        tamat = ops[-1]["selesai"] if ops else None
        out.append({"wo": w["id"], "produk": w["hasil"], "tenggat": w["tanggal"], "selesai": tamat, "operasi": ops,
                    "terlambat_hari": (date.fromisoformat(tamat) - date.fromisoformat(w["tanggal"])).days
                    if tamat and w["tanggal"] and tamat > w["tanggal"] else 0,
                    "bahan_kurang": kurang, "tanpa_rute": not ops})
        return selesai[w["id"]]

    for w in wos:
        jadwalkan(w, frozenset())
    return out


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {"mps": ("inv", a_mps), "mps_ramalan": ("inv", a_ramalan), "mps_rilis": ("inv", a_rilis),
         "wo_tenggat": ("inv", a_tenggat), "kalender_set": ("inv", a_kalender), "jadwal_produksi": ("inv", a_jadwal)},
        baca={"mps", "jadwal_produksi"},
    )

