"""VEXRA v31: PINTU WEB untuk /klaim, /flash, /cuci. Logika tetap satu (modul masing-masing); di sini hanya jalur web:
peran, pemisahan tugas, dan bentuk data untuk halaman "Klaim, Flash & Cuci".

Area per aksi (peran dari erp.ROLES):
  inv     klaim_radar, klaim_periksa, klaim_buka          (gudang yang menerima barang)
  gl      klaim_setuju, klaim_tolak, klaim_refund, cuci   (keuangan memutuskan; uang bergerak di sini)
  mkt     flash_daftar                                     (pemasaran melihat usulan)
  owner   flash_buat                                       (harga/promo adalah keputusan pemilik)
Pemisahan tugas: pembuka klaim tidak boleh menyetujui klaimnya sendiri kecuali peran owner.
Pendaftaran lewat g.daftarkan_aksi_async (satu titik ekstensi); nama aksi yang sudah dipakai ditolak, bukan ditimpa.
Pemasangan: vexra_v31_ops_web.pasang() oleh vexra_app.susun. Tes: python test_ops_web.py
"""

import asyncio

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_flash as F
import vexra_v31_growth as g
import vexra_v31_kas as K
import vexra_v31_klaim_pemasok as Q
import vexra_v31_netting as N

_terpasang: set = set()


async def _jalan(fn, *a):
    """Fungsi sinkron (DB) di luar event loop; ValueError modul menjadi pesan jelas, bukan 'input tidak sah'."""
    try:
        return await asyncio.to_thread(fn, *a)
    except ValueError as e:
        raise erp.Bad(str(e))


def _id(d, kunci="id") -> int:
    return erp.whole(d.get(kunci))


async def klaim_radar(d, u):
    return {"teks": await _jalan(Q.radar), "terbuka": await _jalan(Q.daftar_terbuka), "skor": await _jalan(Q.kartu_skor)}


async def klaim_periksa(d, u):
    return await _jalan(Q.periksa, _id(d, "po"), u["name"])


async def klaim_buka(d, u):
    jenis = str(d.get("jenis", "")).upper()
    potongan = K.baca_sen(str(d.get("potongan"))) if jenis == "MUTU" else 0
    cid = await _jalan(Q.buka, _id(d, "po"), jenis, _id(d, "qty"), potongan, str(d.get("ket", "")), u["name"])
    return f"klaim #{cid} dibuka; pembayaran PO tertahan sampai diputuskan"


async def klaim_setuju(d, u):
    cid = _id(d)
    c = await _jalan(lambda: v.sql("SELECT oleh FROM klaim_pemasok WHERE id=%s AND status='TERBUKA'", (cid,)).fetchone())
    if c and c["oleh"] == u["name"] and u["role"] != "owner":
        raise erp.Bad("pembuka klaim tidak boleh menyetujui klaimnya sendiri")
    return await _jalan(Q.setuju, cid, u["name"])


async def klaim_tolak(d, u):
    return await _jalan(Q.tolak, _id(d), str(d.get("alasan", "")), u["name"])


async def klaim_refund(d, u):
    return await _jalan(Q.refund, _id(d), u["name"])


async def flash_daftar(d, u):
    def isi():
        hasil = F.daftar(erp.TENANT)
        for k in hasil:
            k["modal_rm"] = K.rm(k["modal_tertahan_sen"])
            k["penerima"] = F.penerima(erp.TENANT, k["grade"])
        return hasil

    return await _jalan(isi)


async def flash_buat(d, u):
    pct = d.get("pct")
    return await _jalan(F.buat, erp.TENANT, str(d.get("grade", "")), int(pct) if str(pct or "").strip() else None, float(d.get("hari") or F.HARI_PROMO))


async def cuci(d, u):
    try:
        r = N.rencana(N.baca_utang(str(d.get("teks", ""))))
    except ValueError as e:
        raise erp.Bad(str(e))
    return {
        "utang_awal": r["utang_awal"],
        "minimum": r["minimum"],
        "net": [{"pihak": p, "arah": "terima" if x > 0 else "bayar", "rm": K.rm(abs(x))} for p, x in sorted(r["net"].items())],
        "transfer": [{"dari": a, "ke": b, "rm": K.rm(s)} for a, b, s in r["transfer"]],
    }


AKSI = {
    "klaim_radar": ("inv", klaim_radar),
    "klaim_periksa": ("inv", klaim_periksa),
    "klaim_buka": ("inv", klaim_buka),
    "klaim_setuju": ("gl", klaim_setuju),
    "klaim_tolak": ("gl", klaim_tolak),
    "klaim_refund": ("gl", klaim_refund),
    "flash_daftar": ("mkt", flash_daftar),
    "flash_buat": ("owner", flash_buat),
    "cuci": ("gl", cuci),
}


def pasang() -> None:
    """Dipanggil perakit aplikasi (vexra_app.susun). Idempoten; menolak menimpa aksi milik modul lain."""
    if id(v) in _terpasang:
        return
    bentrok = [n for n in AKSI if n in g.ASYNC_API or n in erp.API]
    if bentrok:
        raise RuntimeError(f"nama aksi web sudah dipakai: {bentrok}")
    for nama, (area, fn) in AKSI.items():
        g.daftarkan_aksi_async(nama, area, fn)
    _terpasang.add(id(v))

