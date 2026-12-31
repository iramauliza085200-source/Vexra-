"""VEXRA v31: Aset Tetap (garis lurus atau saldo menurun ganda, IAS 16 par. 62) dan Anggaran pembelian per bulan.

Semua uang dalam sen. Perolehan, penyusutan, dan pelepasan dibukukan lewat erp.post (jurnal seimbang,
idempoten, menolak periode tertutup). Anggaran memeriksa SETIAP PO, termasuk PO dari usulan.
Batas diperiksa di dalam erp.po_create. Bulan tanpa anggaran tidak dibatasi. Tes: python test_aset.py
"""

import calendar

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi
import vexra_v31_erp as erp

v._db.executescript("""
CREATE TABLE IF NOT EXISTS fa_assets(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, nama TEXT NOT NULL, biaya BIGINT NOT NULL CHECK(biaya>0), residu BIGINT NOT NULL CHECK(residu>=0), umur BIGINT NOT NULL CHECK(umur>0), tanggal TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'AKTIF', oleh TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fa_depreciation(asset_id BIGINT NOT NULL, period TEXT NOT NULL, sen BIGINT NOT NULL, PRIMARY KEY(asset_id, period));
""")
migrasi.naik(v._db, "011_aset_metode")


def _periode(x) -> str:
    return erp.day_of(f"{x}-01")[:7]


def _geser(period: str, n: int) -> str:
    y, m = divmod(int(period[:4]) * 12 + int(period[5:7]) - 1 + n, 12)
    return f"{y:04d}-{m + 1:02d}"


def _akumulasi(aid: int) -> int:
    return int(v.sql("SELECT COALESCE(SUM(sen),0) FROM fa_depreciation WHERE asset_id=%s", (aid,)).fetchone()[0]) + int(
        v.sql("SELECT COALESCE(SUM(sen),0) FROM fa_impairment WHERE asset_id=%s", (aid,)).fetchone()[0])


def susut_bulan(metode: str, biaya: int, residu: int, umur: int, k: int) -> int:
    """Penyusutan (sen) bulan ke-k, 1..umur. Jumlah seluruh bulan tepat biaya - residu.

    SMG: tarif tahunan 2/umur_tahun atas nilai buku awal tahun, pindah ke garis lurus saat itu lebih besar.
    """
    if metode == "GL":
        dasar = biaya - residu
        return dasar * k // umur - dasar * (k - 1) // umur
    tahun, buku = umur // 12, biaya
    for t in range((k - 1) // 12 + 1):
        ganda = (4 * buku + tahun) // (2 * tahun)
        lurus = -(-(buku - residu) // (tahun - t))
        setahun = min(max(ganda, lurus), buku - residu)
        buku -= setahun
    b = (k - 1) % 12 + 1
    return setahun * b // 12 - setahun * (b - 1) // 12


def a_aset_tambah(d, u):
    nama, biaya = erp.text(d.get("nama")), erp.sen(d.get("biaya"))
    residu, umur = erp.sen(d.get("residu", 0)), erp.whole(d.get("umur_bulan"), 1, 600)
    tanggal = erp.day_of(d.get("tanggal") or erp.today())
    if not biaya or residu >= biaya or tanggal > erp.today():
        raise erp.Bad("biaya harus > residu dan tanggal tidak boleh di masa depan")
    bayar = str(d.get("bayar", "tunai")).lower()
    if bayar not in ("tunai", "hutang"):
        raise erp.Bad("bayar: tunai atau hutang")
    metode = str(d.get("metode", "GL")).upper()
    if metode not in ("GL", "SMG") or (metode == "SMG" and umur % 12):
        raise erp.Bad("metode: GL atau SMG (SMG perlu umur kelipatan 12 bulan)")
    with v.tx():
        aid = v.sql(
            "INSERT INTO fa_assets(tenant_id,nama,biaya,residu,umur,tanggal,oleh,metode) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (erp.TENANT, nama, biaya, residu, umur, tanggal, u["name"], metode),
        ).fetchone()[0]
        lawan = "1000" if bayar == "tunai" else "2000"
        erp.post(tanggal, f"Perolehan aset #{aid} {nama}", [("1600", biaya, 0), (lawan, 0, biaya)], f"fa:{erp.TENANT}:{aid}", u["name"])
    return {"id": aid}


def a_aset_susut(d, u):
    """Membukukan semua bulan yang belum disusutkan sampai `periode`. Mulai bulan SETELAH perolehan."""
    sampai = _periode(d.get("periode") or erp.today()[:7])
    if sampai > erp.today()[:7]:
        raise erp.Bad("periode di masa depan")
    total = 0
    with v.tx():
        aset = v.sql("SELECT * FROM fa_assets WHERE tenant_id=%s AND status='AKTIF' ORDER BY id FOR UPDATE", (erp.TENANT,)).fetchall()
        for a in aset:
            umur = a["umur"]
            for k in range(1, umur + 1):
                p = _geser(a["tanggal"][:7], k)
                if p > sampai:
                    break
                if v.sql("SELECT 1 FROM fa_depreciation WHERE asset_id=%s AND period=%s", (a["id"], p)).fetchone():
                    continue
                nilai = min(susut_bulan(a["metode"], a["biaya"], a["residu"], umur, k), max(0, a["biaya"] - a["residu"] - _akumulasi(a["id"])))
                akhir = f"{p}-{calendar.monthrange(int(p[:4]), int(p[5:]))[1]:02d}"
                v.sql("INSERT INTO fa_depreciation VALUES(%s,%s,%s)", (a["id"], p, nilai))
                if nilai:
                    erp.post(min(akhir, erp.today()), f"Penyusutan #{a['id']} {p}", [("5600", nilai, 0), ("1590", 0, nilai)], f"fadep:{erp.TENANT}:{a['id']}:{p}", u["name"])
                total += nilai
    return {"periode": sampai, "dibukukan": erp.rm(total)}


def a_aset_lepas(d, u):
    aid, harga = erp.whole(d.get("id"), 1, 2_000_000_000), erp.sen(d.get("harga", 0))
    with v.tx():
        a = v.sql("SELECT * FROM fa_assets WHERE id=%s AND tenant_id=%s AND status='AKTIF' FOR UPDATE", (aid, erp.TENANT)).fetchone()
        if not a:
            raise erp.Bad("aset aktif tidak ditemukan")
        if a["oleh"] == u["name"] and u["role"] != "owner":
            raise erp.Bad("pencatat aset tidak boleh melepasnya sendiri")
        akum = _akumulasi(aid)
        selisih = harga - (a["biaya"] - akum)
        erp.post(
            erp.today(),
            f"Pelepasan aset #{aid}",
            [("1000", harga, 0), ("1590", akum, 0), ("5950", max(-selisih, 0), 0), ("1600", 0, a["biaya"]), ("4900", 0, max(selisih, 0))],
            f"fadisp:{erp.TENANT}:{aid}",
            u["name"],
        )
        v.sql("UPDATE fa_assets SET status='DILEPAS' WHERE id=%s", (aid,))
    return {"laba_rugi": selisih / 100}


def a_aset_turun(d, u):
    """IAS 36 par. 59-60: nilai tercatat diturunkan ke jumlah terpulihkan; rugi masuk laba rugi."""
    aid, pulih = erp.whole(d.get("id"), 1, 2_000_000_000), erp.sen(d.get("nilai_terpulihkan"))
    alasan = erp.text(d.get("alasan"), 200)
    with v.tx():
        a = v.sql("SELECT * FROM fa_assets WHERE id=%s AND tenant_id=%s AND status='AKTIF' FOR UPDATE", (aid, erp.TENANT)).fetchone()
        if not a:
            raise erp.Bad("aset aktif tidak ditemukan")
        rugi = a["biaya"] - _akumulasi(aid) - pulih
        if rugi <= 0:
            raise erp.Bad("jumlah terpulihkan tidak di bawah nilai buku")
        iid = v.sql("INSERT INTO fa_impairment(tenant_id,asset_id,sen,alasan,oleh) VALUES(%s,%s,%s,%s,%s) RETURNING id",
                    (erp.TENANT, aid, rugi, alasan, u["name"])).fetchone()[0]
        erp.post(erp.today(), f"Penurunan nilai aset #{aid}", [("5960", rugi, 0), ("1590", 0, rugi)], f"faimp:{erp.TENANT}:{iid}", u["name"])
    return {"rugi": erp.rm(rugi)}


def a_aset_daftar(d, u):
    baris = erp.all_("SELECT id,nama,biaya,residu,umur,tanggal,status,metode FROM fa_assets WHERE tenant_id=%s ORDER BY id DESC LIMIT 200", (erp.TENANT,))
    for r in baris:
        akum = _akumulasi(r["id"])
        r.update(biaya=erp.rm(r["biaya"]), residu=erp.rm(r["residu"]), akumulasi=erp.rm(akum), nilai_buku=erp.rm(r["biaya"] - akum) if r["status"] == "AKTIF" else 0)
    return baris


def a_anggaran_set(d, u):
    p, nilai = _periode(d.get("periode")), erp.sen(d.get("jumlah"))
    v.sql(
        "INSERT INTO epm_budgets VALUES(%s,%s,%s) ON CONFLICT (tenant_id,period) DO UPDATE SET sen=excluded.sen",
        (erp.TENANT, p, nilai),
    )
    return f"anggaran pembelian {p}: {erp.rm(nilai):.2f}"


def a_anggaran_lihat(d, u):
    p = _periode(d.get("periode") or erp.today()[:7])
    b = v.sql("SELECT sen FROM epm_budgets WHERE tenant_id=%s AND period=%s", (erp.TENANT, p)).fetchone()
    pakai = erp.anggaran_terpakai(p)
    return {"periode": p, "anggaran": erp.rm(b[0]) if b else None, "terpakai": erp.rm(pakai), "sisa": erp.rm(b[0] - pakai) if b else None,
            "varians_persen": round((pakai - b[0]) * 100 / b[0], 2) if b and b[0] else None}


def pasang() -> None:
    v._db.executescript("CREATE TABLE IF NOT EXISTS fa_impairment(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, asset_id BIGINT NOT NULL, sen BIGINT NOT NULL CHECK(sen>0), alasan TEXT NOT NULL, oleh TEXT NOT NULL);")
    erp.reklas("1500", "1600", ("fa:", "fadisp:"))  # dulu menumpang di PPN masukan
    erp.reklas("5500", "5600", ("fadep:",))  # dulu menumpang di rugi selisih kurs
    if "aset_tambah" in erp.API:
        return
    erp.daftarkan_aksi(
        {
            "aset_tambah": ("gl", a_aset_tambah),
            "aset_susut": ("gl", a_aset_susut),
            "aset_lepas": ("gl", a_aset_lepas),
            "aset_turun": ("gl", a_aset_turun),
            "aset_daftar": ("report", a_aset_daftar),
            "anggaran_set": ("gl", a_anggaran_set),
            "anggaran_lihat": ("report", a_anggaran_lihat),
        },
        baca={"aset_daftar", "anggaran_lihat"},
    )

