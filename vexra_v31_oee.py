"""OEE, enam kerugian besar (diringkas tiga), MTBF/MTTR, dan nilai uang kerugian per pusat kerja.

OEE = Availability x Performance x Quality (Nakajima, TPM). Waktu henti terencana tidak masuk menit rencana.
Availability = jalan/rencana; Performance = siklus ideal x total / jalan; Quality = baik / total.
Nilai kerugian = menit hilang x tarif pusat kerja (rute_pusat). Itu biaya kapasitas, bukan laba hilang, dan tidak dijurnal.
Peluang gangguan = 1 - exp(-t/MTBF): ASUMSI laju gagal konstan, hanya dihitung bila ada minimal 5 gangguan.
"""
import math
from datetime import date, timedelta

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS oee_log(tenant_id TEXT NOT NULL, pusat TEXT NOT NULL, hari TEXT NOT NULL, shift BIGINT NOT NULL,
 rencana BIGINT NOT NULL CHECK(rencana>0), rusak BIGINT NOT NULL CHECK(rusak>=0), setup BIGINT NOT NULL CHECK(setup>=0),
 gagal BIGINT NOT NULL CHECK(gagal>=0), siklus_ms BIGINT NOT NULL CHECK(siklus_ms>0), total BIGINT NOT NULL CHECK(total>=0),
 baik BIGINT NOT NULL CHECK(baik>=0 AND baik<=total), oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, pusat, hari, shift));
"""
MIN_GANGGUAN = 5


def hitung(rencana, rusak, setup, gagal, ideal_ms, ideal_baik_ms):
    """Murni. Menit untuk waktu; ideal_ms = jumlah siklus x total, ideal_baik_ms = jumlah siklus x baik."""
    jalan = rencana - rusak - setup
    ideal, baik = ideal_ms / 60000, ideal_baik_ms / 60000
    a = jalan / rencana
    p = ideal / jalan if jalan else 0.0
    q = baik / ideal if ideal else 0.0
    return {"availability": a, "performance": p, "quality": q, "oee": a * p * q,
            "hilang": {"henti": rusak + setup, "lambat": jalan - ideal, "cacat": ideal - baik},
            "mtbf": jalan / gagal if gagal else None, "mttr": rusak / gagal if gagal else None}


def a_catat(d, u):
    pusat = erp.text(d.get("pusat"), 20).upper()
    try:
        hari = date.fromisoformat(str(d.get("hari"))).isoformat()
    except ValueError:
        raise erp.Bad("tanggal harus YYYY-MM-DD")
    shift = erp.whole(d.get("shift"), 1, 4)
    rencana = erp.whole(d.get("rencana"), 1, 1440)
    rusak, setup = erp.whole(d.get("rusak", 0), 0, 1440), erp.whole(d.get("setup", 0), 0, 1440)
    gagal = erp.whole(d.get("gagal", 0), 0, 1000)
    siklus = erp.whole(d.get("siklus_ms"), 1, 86_400_000)
    total = erp.whole(d.get("total"), 0, 100_000_000)
    baik = erp.whole(d.get("baik"), 0, total)
    jalan = rencana - rusak - setup
    if jalan < 0:
        raise erp.Bad("henti melebihi menit rencana")
    if (rusak > 0) != (gagal > 0):
        raise erp.Bad("menit rusak dan jumlah gangguan harus diisi berpasangan")
    if siklus * total > jalan * 60000:
        raise erp.Bad("performance di atas 100%: periksa siklus ideal atau jumlah unit")
    with v.tx():
        if not v.sql("SELECT 1 FROM rute_pusat WHERE tenant_id=%s AND kode=%s FOR UPDATE", (erp.TENANT, pusat)).fetchone():
            raise erp.Bad("pusat kerja tidak ditemukan")
        if v.sql("SELECT 1 FROM oee_log WHERE tenant_id=%s AND pusat=%s AND hari=%s AND shift=%s",
                 (erp.TENANT, pusat, hari, shift)).fetchone():
            raise erp.Bad("shift ini sudah dicatat")
        v.sql("INSERT INTO oee_log VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
              (erp.TENANT, pusat, hari, shift, rencana, rusak, setup, gagal, siklus, total, baik, u["name"]))
    return {"pusat": pusat, "hari": hari, "shift": shift}


def a_ringkas(d, u):
    """Per pusat kerja, 30 hari (bisa diubah), diurutkan dari kerugian uang terbesar."""
    hari = erp.whole(d.get("hari") or 30, 1, 366)
    sejak = (date.fromisoformat(str(erp.today())) - timedelta(days=hari - 1)).isoformat()
    baris = v.sql(
        "SELECT l.pusat, p.tarif_jam, SUM(l.rencana), SUM(l.rusak), SUM(l.setup), SUM(l.gagal), SUM(l.siklus_ms*l.total), "
        "SUM(l.siklus_ms*l.baik), COUNT(*) FROM oee_log l JOIN rute_pusat p ON p.tenant_id=l.tenant_id AND p.kode=l.pusat "
        "WHERE l.tenant_id=%s AND l.hari>=%s GROUP BY l.pusat, p.tarif_jam", (erp.TENANT, sejak)).fetchall()
    hasil = []
    for r in baris:
        pusat, tarif = r[0], int(r[1])
        rencana, rusak, setup, gagal, ideal, baik, shift = (int(x) for x in tuple(r)[2:9])
        h = hitung(rencana, rusak, setup, gagal, ideal, baik)
        rugi = {k: round(m * tarif / 60) / 100 for k, m in h["hilang"].items()}
        peluang = None
        if gagal >= MIN_GANGGUAN and h["mtbf"]:
            peluang = round(100 * (1 - math.exp(-(rencana / shift) / h["mtbf"])), 1)
        hasil.append({"pusat": pusat, "shift": shift,
                      **{k + "_pct": round(100 * h[k], 1) for k in ("availability", "performance", "quality", "oee")},
                      "mtbf_menit": h["mtbf"] and round(h["mtbf"], 1), "mttr_menit": h["mttr"] and round(h["mttr"], 1),
                      **{"rugi_" + k: x for k, x in rugi.items()}, "rugi_total": round(sum(rugi.values()), 2),
                      "serang_dulu": max(rugi, key=rugi.get) if any(rugi.values()) else "-",
                      "peluang_gangguan_shift_depan_pct": peluang})
    return sorted(hasil, key=lambda x: -x["rugi_total"])


def a_daftar(d, u):
    kolom = ("pusat", "hari", "shift", "rencana", "rusak", "setup", "gagal", "siklus_ms", "total", "baik", "oleh")
    return [dict(zip(kolom, tuple(r))) for r in v.sql(
        f"SELECT {','.join(kolom)} FROM oee_log WHERE tenant_id=%s ORDER BY hari DESC, pusat, shift LIMIT 200",
        (erp.TENANT,)).fetchall()]


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"oee_catat": ("inv", a_catat), "oee_ringkas": ("inv", a_ringkas), "oee_daftar": ("inv", a_daftar)},
                       baca={"oee_ringkas", "oee_daftar"})

