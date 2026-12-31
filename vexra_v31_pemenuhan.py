"""Smart order routing: memilih gudang pengirim untuk satu sales order (satu-satunya perencana alokasi).

Urutan penilaian (leksikografis, tanpa bobot karangan):
  1. jangan memakai gudang yang sudah penuh kapasitas, selama order masih bisa dipenuhi tanpanya
  2. jumlah gudang (= jumlah paket) paling sedikit
  3. total jarak ke tujuan (haversine); gudang atau order tanpa koordinat kalah dari yang punya
  4. prioritas gudang (angka kecil didahulukan), lalu nama
Stok yang tidak cukup direncanakan sebanyak yang ada dan sisanya dilaporkan sebagai kurang.
Kolam stok mengikuti cabang order (vexra_v31_gudang); modul ini tidak memindah stok dan tidak menjurnal.
Acuan: Xu, Allgor & Graves 2009, M&SOM (menekan jumlah paket, evaluasi ulang sebelum dikirim);
Acimovic & Graves 2015, M&SOM 17(1); SAP Order Management "sourcing strategy" (paket per order, kapasitas terpakai).
Tes: python test_pemenuhan.py
"""

from itertools import combinations
from math import asin, cos, radians, sin, sqrt

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_gudang as gudang

#  pencarian tepat sampai sekian gudang per order; di atas itu memakai pilihan serakah
MAKS_EKSAK = 4

SKEMA = """
CREATE TABLE IF NOT EXISTS dom_titik(tenant_id TEXT NOT NULL, gudang TEXT NOT NULL, lat DOUBLE PRECISION, lon DOUBLE PRECISION,
 prioritas BIGINT NOT NULL DEFAULT 100 CHECK(prioritas>0), kapasitas BIGINT NOT NULL DEFAULT 0 CHECK(kapasitas>=0),
 ambil BIGINT NOT NULL DEFAULT 0 CHECK(ambil IN (0,1)), PRIMARY KEY(tenant_id, gudang));
CREATE TABLE IF NOT EXISTS dom_tujuan(tenant_id TEXT NOT NULL, so_id BIGINT NOT NULL, lat DOUBLE PRECISION NOT NULL,
 lon DOUBLE PRECISION NOT NULL, PRIMARY KEY(tenant_id, so_id));
CREATE TABLE IF NOT EXISTS dom_ambil(tenant_id TEXT NOT NULL, so_id BIGINT NOT NULL, gudang TEXT NOT NULL, sidik TEXT NOT NULL,
 coba BIGINT NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'MENUNGGU', PRIMARY KEY(tenant_id, so_id));
"""


def koordinat(lat, lon):
    """(lat, lon) dalam derajat, atau None bila keduanya kosong."""
    if lat in (None, "") and lon in (None, ""):
        return None
    try:
        a, b = float(lat), float(lon)
    except (TypeError, ValueError) as err:
        raise erp.Bad("lat dan lon harus angka, diisi berdua") from err
    if not (-90 <= a <= 90 and -180 <= b <= 180):
        raise erp.Bad("lat -90..90, lon -180..180")
    return a, b


def jarak_km(a: tuple, b: tuple) -> float:
    """Jarak lingkaran besar (haversine), jari-jari bumi rata-rata 6371,0088 km (IUGG)."""
    la1, lo1, la2, lo2 = map(radians, (*a, *b))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0088 * asin(sqrt(h))


def rencana(butuh: dict, stok: dict, nilai: dict) -> tuple:
    """Fungsi murni. butuh {barang: n}; stok {gudang: {barang: bebas}}; nilai {gudang: (penuh, tanpa_jarak, km, prioritas)}.
    Kembalikan ([(gudang, {barang: n})], {barang: kurang})."""
    total = {k: sum(s.get(k, 0) for s in stok.values()) for k in butuh}
    target = {k: min(n, total[k]) for k, n in butuh.items() if min(n, total[k]) > 0}
    kurang = {k: n - target.get(k, 0) for k, n in butuh.items() if n > target.get(k, 0)}
    if not target:
        return [], kurang
    urut = sorted((g for g, s in stok.items() if any(s.get(k, 0) > 0 for k in target)), key=lambda g: (nilai[g], g))

    def cukup(pilih):
        return all(sum(stok[g].get(k, 0) for g in pilih) >= n for k, n in target.items())

    def biaya(pilih):
        return (*(sum(nilai[g][i] for g in pilih) for i in range(4)), pilih)

    def cari(kolam):
        if not cukup(kolam):
            return None
        for n in range(1, min(len(kolam), MAKS_EKSAK) + 1):
            sah = [p for p in combinations(kolam, n) if cukup(p)]
            if sah:
                return min(sah, key=biaya)
        pilih, sisa = [], dict(target)
        while sisa:
            g = max((g for g in kolam if g not in pilih),
                    key=lambda g: sum(min(n, stok[g].get(k, 0)) for k, n in sisa.items()))
            pilih.append(g)
            sisa = {k: n - stok[g].get(k, 0) for k, n in sisa.items() if n > stok[g].get(k, 0)}
        return tuple(pilih)

    pilih = cari([g for g in urut if not nilai[g][0]]) or cari(urut)
    sisa, paket = dict(target), []
    for g in sorted(pilih, key=lambda g: (nilai[g], g)):
        isi = {k: min(n, stok[g].get(k, 0)) for k, n in sisa.items() if stok[g].get(k, 0) > 0}
        if isi:
            paket.append((g, isi))
            sisa = {k: n - isi.get(k, 0) for k, n in sisa.items() if n > isi.get(k, 0)}
    return paket, kurang


def _nilai(so_id: int, daftar) -> dict:
    titik = {r["gudang"]: r for r in v.sql("SELECT * FROM dom_titik WHERE tenant_id=%s", (erp.TENANT,)).fetchall()}
    t = v.sql("SELECT lat,lon FROM dom_tujuan WHERE tenant_id=%s AND so_id=%s", (erp.TENANT, so_id)).fetchone()
    muatan = gudang.order_per_gudang(so_id)
    hasil = {}
    for g in daftar:
        r = titik.get(g)
        jauh = None
        if t and r and r["lat"] is not None:
            jauh = jarak_km((t["lat"], t["lon"]), (r["lat"], r["lon"]))
        penuh = int(bool(r and r["kapasitas"] and muatan.get(g, 0) >= r["kapasitas"]))
        hasil[g] = (penuh, int(jauh is None), round(jauh or 0.0, 3), r["prioritas"] if r else 100)
    return hasil


def alokasikan_order(o, asal: str = "") -> dict:
    """Alokasi bin untuk semua reservasi order yang belum punya bin. asal != "" membatasi ke satu gudang.
    Kembalikan {barang: jumlah yang belum dapat bin}. Panggil di dalam transaksi."""
    perlu = {}
    for r in v.sql("SELECT grade,qty FROM so_reservasi WHERE so_id=%s ORDER BY grade", (o["id"],)).fetchall():
        gudang.kunci(r["grade"])
        belum = r["qty"] - gudang.teralokasi(o["id"], r["grade"])
        if belum > 0:
            perlu[r["grade"]] = belum
    if not perlu:
        return {}
    stok = gudang.bebas_per_gudang(list(perlu), o["cabang"])
    if asal:
        stok = {g: s for g, s in stok.items() if g == asal}
    paket, kurang = rencana(perlu, stok, _nilai(o["id"], stok))
    for g, isi in paket:
        for grade, n in isi.items():
            gagal = gudang.alokasikan(o["id"], grade, gudang.teralokasi(o["id"], grade) + n, g, o["cabang"])
            if gagal:
                kurang[grade] = kurang.get(grade, 0) + gagal
    return kurang


def gudang_ambil(so_id: int):
    """Data ambil-di-toko sebuah order, atau None."""
    return v.sql("SELECT * FROM dom_ambil WHERE tenant_id=%s AND so_id=%s", (erp.TENANT, so_id)).fetchone()


def paket_order(so_id: int) -> list:
    """Daftar ambil per gudang dari alokasi yang berlaku."""
    hasil: dict = {}
    for r in gudang.alokasi_order(so_id):
        hasil.setdefault(r["gudang"], []).append({"barang": r["grade"], "lokasi": r["lokasi"], "qty": r["qty"]})
    return [{"gudang": g, "isi": isi} for g, isi in sorted(hasil.items())]


def a_alokasi(d, u):
    """Alokasi bin order aktif. ulang=ya membuang alokasi lama dan merencanakan lagi (stok sudah berubah)."""
    nomor, asal = erp.text(d.get("nomor"), 30).upper(), str(d.get("gudang") or "").strip().upper()[:30]
    with v.tx():
        o = v.sql("SELECT id,cabang FROM so_order WHERE tenant_id=%s AND nomor=%s AND status IN ('DIKONFIRMASI','SEBAGIAN') FOR UPDATE",
                  (erp.TENANT, nomor)).fetchone()
        if not o:
            raise erp.Bad("sales order aktif tidak ditemukan")
        ambil = gudang_ambil(o["id"])
        if ambil:
            if asal and asal != ambil["gudang"]:
                raise erp.Bad(f"order ini diambil di {ambil['gudang']}")
            asal = ambil["gudang"]
        if str(d.get("ulang") or "").lower() in ("ya", "1", "true"):
            gudang.lepas(o["id"])
        kurang = alokasikan_order(o, asal)
        rinci = erp.all_("SELECT grade,lokasi,qty FROM so_alokasi WHERE so_id=%s ORDER BY grade,lokasi", (o["id"],))
    return {"nomor": nomor, "alokasi": rinci, "belum_dapat_bin": kurang, "paket": paket_order(o["id"])}


def a_rencana(d, u):
    nomor = erp.text(d.get("nomor"), 30).upper()
    o = v.sql("SELECT id,status FROM so_order WHERE tenant_id=%s AND nomor=%s", (erp.TENANT, nomor)).fetchone()
    if not o:
        raise erp.Bad("sales order tidak ditemukan")
    return {"nomor": nomor, "status": o["status"], "paket": paket_order(o["id"])}


def a_titik_simpan(d, u):
    nama = erp.text(d.get("gudang"), 30).upper()
    if nama not in gudang.daftar_gudang():
        raise erp.Bad(f"gudang {nama} belum punya lokasi (lokasi_buat)")
    k = koordinat(d.get("lat"), d.get("lon")) or (None, None)
    ambil = str(d.get("ambil") or "").strip().lower() in ("ya", "1", "true")
    v.sql(
        "INSERT INTO dom_titik VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(tenant_id,gudang) DO UPDATE SET "
        "lat=excluded.lat, lon=excluded.lon, prioritas=excluded.prioritas, kapasitas=excluded.kapasitas, ambil=excluded.ambil",
        (erp.TENANT, nama, *k, erp.whole(d.get("prioritas") or 100), erp.whole(d.get("kapasitas") or 0, 0), int(ambil)),
    )
    return "titik kirim disimpan"


def a_titik_daftar(d, u):
    return erp.all_("SELECT gudang,lat,lon,prioritas,kapasitas,ambil FROM dom_titik WHERE tenant_id=%s ORDER BY prioritas,gudang",
                    (erp.TENANT,))


AKSI = {
    "so_alokasi": ("inv", a_alokasi), "so_rencana": ("inv", a_rencana),
    "titik_simpan": ("owner", a_titik_simpan), "titik_daftar": ("inv", a_titik_daftar),
}


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(AKSI, baca={"so_rencana", "titik_daftar"})

