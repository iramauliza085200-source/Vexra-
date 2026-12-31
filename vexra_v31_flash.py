"""VEXRA v31: FLASH STOK MATI. Stok yang lama tidak laku diubah menjadi promo kilat yang TIDAK PERNAH menembus lantai margin.

Masalah: modal tertahan di gred yang berhenti terjual, lalu diskon asal-asalan memakan margin. Modul ini:
  - menandai gred yang stoknya > 0 dan tidak ada invois LUNAS dalam HARI_DIAM hari (atau tidak pernah terjual);
  - menghitung RUANG diskon dari lantai margin yang sudah dipakai sistem (v.fpct: margin per unit >= fpct x harga);
  - mengusulkan diskon bertangga menurut lamanya diam (kelipatan ambang: 10/20/30%), dipotong oleh ruang dan MAKS_PCT;
  - menghitung penerima sah: pembeli yang pernah LUNAS di gred itu, opt-in aktif dan tidak opt-out.
Menulis promo hanya lewat v.promo_simpan (penulis tunggal tabel promos). Modul ini TIDAK mengirim pesan:
penyiaran ke penerima tetap lewat jalur kampanye ERP yang butuh persetujuan owner.
Catatan data: tabel invoices tidak menyimpan waktu terbit; kolom `expires` (terbit + masa berlaku, jam) dipakai sebagai
penanda waktu penjualan terakhir. Selisih jam itu diabaikan terhadap ambang berhitung hari.

Perintah admin: /flash                      daftar stok mati + usulan
                /flash buat <GRED> [pct] [hari]   promo FLASH<GRED> (pct bawaan = usulan; hari bawaan 2; kuota = stok)
Pemasangan: vexra_v31_flash.pasang() oleh vexra_app.susun. Tes: python test_flash.py
"""

import time
from decimal import ROUND_FLOOR, Decimal

import vexra_v31_base as v
import vexra_v31_kas as K

HARI_DIAM = 45
MAKS_PCT = 50
TANGGA = ((3, 30), (2, 20), (1, 10))  # (kelipatan ambang, diskon %) dari yang paling lama
HARI_PROMO = 2
_terpasang: set = set()


def ruang_pct(harga, modal, fpct) -> int:
    """Diskon terbesar (% bulat ke bawah) yang masih menyisakan margin per unit >= fpct x harga. 0 bila tidak ada ruang."""
    h, m, f = Decimal(str(harga)), Decimal(str(modal)), Decimal(str(fpct))
    if h <= 0:
        return 0
    sisa = h - m - f * h
    if sisa <= 0:
        return 0
    return min(MAKS_PCT, int((sisa / h * 100).to_integral_value(rounding=ROUND_FLOOR)))


def usulan_pct(hari_diam, ruang: int, ambang: int = HARI_DIAM) -> int:
    """Diskon bertangga menurut lama diam (None = tidak pernah terjual = tangga tertinggi), dipotong oleh ruang."""
    kali = 10**9 if hari_diam is None else int(hari_diam // ambang)
    for batas, pct in TANGGA:
        if kali >= batas:
            return min(pct, ruang)
    return 0


def kandidat(stok: dict, terakhir: dict, grades: dict, fpct: float, sekarang: float, ambang: int = HARI_DIAM) -> list:
    """Murni: stok {gred: qty}, terakhir {gred: epoch|None}, grades {gred: {price, cogs}} -> usulan, modal tertahan terbesar dahulu."""
    hasil = []
    for g, qty in stok.items():
        if qty <= 0 or g not in grades:
            continue
        akhir = terakhir.get(g)
        diam = None if akhir is None else max(0.0, (sekarang - akhir) / 86400)
        if diam is not None and diam < ambang:
            continue
        harga, modal = grades[g]["price"], grades[g]["cogs"]
        ruang = ruang_pct(harga, modal, fpct)
        pct = usulan_pct(diam, ruang, ambang)
        hasil.append(
            dict(
                grade=g,
                qty=int(qty),
                hari_diam=None if diam is None else int(diam),
                modal_tertahan_sen=int((Decimal(str(modal)) * 100).to_integral_value()) * int(qty),
                ruang_pct=ruang,
                usulan_pct=pct,
                harga_usul=float((Decimal(str(harga)) * (100 - pct) / 100).quantize(Decimal("0.01"))),
                margin_unit=float((Decimal(str(harga)) * (100 - pct) / 100 - Decimal(str(modal))).quantize(Decimal("0.01"))),
            )
        )
    return sorted(hasil, key=lambda x: (-x["modal_tertahan_sen"], x["grade"]))


def _stok(t: str) -> dict:
    return {r[0]: r[1] for r in v.sql("SELECT grade, qty FROM stock WHERE tenant_id=%s AND qty>0", (t,)).fetchall()}


def _terakhir(t: str) -> dict:
    return {
        r[0]: float(r[1])
        for r in v.sql(
            "SELECT grade, MAX(expires) FROM invoices WHERE tenant_id=%s AND status='PAID' GROUP BY grade", (t,)
        ).fetchall()
    }


def penerima(t: str, grade: str) -> int:
    """Pembeli yang pernah LUNAS di gred ini, opt-in aktif, tidak opt-out."""
    return v.sql(
        "SELECT COUNT(DISTINCT i.buyer_id) FROM invoices i JOIN customers c ON c.tenant_id=i.tenant_id AND c.buyer_id=i.buyer_id "
        "WHERE i.tenant_id=%s AND i.grade=%s AND i.status='PAID' AND c.optin=1 AND c.optout=0",
        (t, grade),
    ).fetchone()[0]


def daftar(t: str) -> list:
    return kandidat(_stok(t), _terakhir(t), v.GRADES, v.fpct(t), time.time())


def buat(t: str, grade: str, pct=None, hari=HARI_PROMO) -> str:
    grade = grade.upper()
    k = next((x for x in daftar(t) if x["grade"] == grade), None)
    if k is None:
        raise ValueError(f"{grade} bukan stok mati (ada stok dan sudah lama tidak laku)")
    if pct is None:
        pct = k["usulan_pct"]
    if not 1 <= pct <= k["ruang_pct"]:
        raise ValueError(f"pct {pct} di luar ruang lantai margin: boleh 1 sampai {k['ruang_pct']}")
    v.promo_simpan(t, "FLASH" + grade, grade, pct / 100, 1, k["qty"], hari)
    v.audit(v.Sess(buyer_id="FLASH", tenant_id=t), "FLASH_PROMO", {"grade": grade, "pct": pct, "kuota": k["qty"], "hari": hari})
    n = penerima(t, grade)
    harga = (Decimal(str(v.GRADES[grade]["price"])) * (100 - pct) / 100).quantize(Decimal("0.01"))
    return (
        f"Promo FLASH{grade} aktif: diskon {pct}% (harga RM{harga}), kuota {k['qty']}, {hari:g} hari. "
        f"Penerima sah: {n} pembeli lama (opt-in). Penyiaran lewat kampanye ERP dengan persetujuan owner; "
        "tidak ada pesan yang dikirim otomatis."
    )


def jawab(t: str, p: list) -> str:
    try:
        if len(p) >= 3 and p[1].lower() == "buat":
            return buat(t, p[2], int(p[3]) if len(p) > 3 else None, float(p[4]) if len(p) > 4 else HARI_PROMO)
    except (ValueError, IndexError) as e:
        return f"Flash: {e}"
    hasil = daftar(t)
    if not hasil:
        return f"Flash: tidak ada stok mati (ambang {HARI_DIAM} hari tanpa penjualan lunas)."
    baris = [f"Stok mati: {len(hasil)} gred (ambang {HARI_DIAM} hari)."]
    for k in hasil:
        diam = "belum pernah terjual" if k["hari_diam"] is None else f"diam {k['hari_diam']} hari"
        baris.append(
            f"- {k['grade']}: {k['qty']} unit, {diam}, modal tertahan RM{K.rm(k['modal_tertahan_sen'])}; "
            + (
                f"usulan diskon {k['usulan_pct']}% (maks {k['ruang_pct']}%), margin RM{k['margin_unit']}/unit, penerima {penerima(t, k['grade'])}"
                if k["ruang_pct"]
                else "tidak ada ruang diskon di atas lantai margin"
            )
        )
    baris.append("Aktifkan: /flash buat <GRED> [pct] [hari]")
    return "\n".join(baris)


def f_flash(t, p):
    return jawab(t, p)


def pasang() -> None:
    """Dipanggil perakit aplikasi (vexra_app.susun). Idempoten."""
    if id(v) in _terpasang:
        return
    v.cmd("/flash")(f_flash)
    _terpasang.add(id(v))

