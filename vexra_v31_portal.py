"""Portal enterprise: kategori produk diisi dari web, portal cabang, dan pusat arahan (manusia <-> AI).
Akses ditolak secara bawaan; hak diperiksa di server pada setiap permintaan."""

import os
import re
import json
import base64
import time
import uuid
from vexra_v31_dasar import D


def toko():
    import vexra_v31_core as core

    return core, core.Toko(os.environ.get("V26_COMPANY", "HQ"))


def bos(i):
    return i[2] == "*" and i[0] in ("OWNER", "ADMIN")


def wajib_bos(i) -> None:
    if not bos(i):
        raise PermissionError("HANYA_BOS_ADMIN_PUSAT")


def catat(i, aksi, data) -> None:
    core, t = toko()
    with core.LOCK:
        core.audit(t.co, 0, i[1], {"aksi": aksi, **data})


#  Kategori (katalog produk): SATU-SATUNYA tempat produk diisi, dari web oleh OWNER/ADMIN pusat. Berkas lama
#  VEXRA_KATALOG hanya diimpor sekali (impor_berkas), bukan jalur kedua.
KODE_RE = re.compile(r"[A-Z0-9_]{1,20}")
BATAS_STOK = 1_000_000
_WEB: set = set()  # kode yang diterapkan dari web oleh proses ini, agar yang dihapus ikut dicabut


def kategori():
    return {k: v for k, v in toko()[1].items("kategori") if not v.get("dihapus")}


def terapkan(v) -> None:
    """Samakan katalog bot dengan isian web. Kategori nonaktif atau dihapus tidak dijual."""
    data = kategori()
    for k in _WEB - set(data):  # dihapus dari web (mungkin oleh worker lain)
        v.GRADES.pop(k, None)
        _WEB.discard(k)
    for k, x in data.items():
        if x["aktif"]:
            v.GRADES[k] = {f: x[f] for f in ("nama", "price", "cogs", "stock", "honesty", "pitch")} | {"punya_gambar": bool(x.get("gambar"))}
            _WEB.add(k)
        else:
            v.GRADES.pop(k, None)
            _WEB.discard(k)
    import vexra_v31_setelan as ST

    ST.terapkan(v, setelan())


def setelan():
    from vexra_v31_rahasia import buka
    from vexra_v31_setelan import RAHASIA

    s = toko()[1].get("setelan", "toko") or {}
    return {k: buka(x) if k in RAHASIA else x for k, x in s.items()}


def kurs_usd():
    """Kurs acuan MYR->USD dari ECB (via Frankfurter, katalog FEEDS 'fx_ecb'). None bila tidak terjangkau: tidak pernah dikarang."""
    try:
        import vexra_v31 as V

        d = V.fetch("fx_ecb", {"base": "MYR"}, retries=0)["data"]
        return float(d["rates"]["USD"]), str(d["date"])
    except Exception:
        return None


def bobot_produk(x, kurs=None, margin_min=0.20, lantai_net=10.0, lantai_pct=0.05) -> dict:
    """Bobot satu produk dari angkanya sendiri dan acuan resmi; setiap angka menyebut sumbernya.

    margin_min = MIN_MARGIN yang sama dengan pemutus promosi bot. ``kurs`` (opsional) memberi (kurs, tanggal) ECB.
    """
    harga, modal = float(x["price"]), float(x["cogs"])
    margin = (harga - modal) / harga
    out = {
        "laba_unit": round(harga - modal, 2),
        "margin": round(margin, 4),
        "margin_min": margin_min,
        "lolos_margin": margin >= margin_min,
        "harga_dasar_nego": round(modal / (1 - margin_min), 2),  # batas PROMO (MIN_MARGIN), bukan lantai nego bot
        "harga_lantai_bot_1unit": round(modal + lantai_net + lantai_pct * harga, 2),  # sama dengan room() di bot
        "sumber": "harga dan modal yang diisi pemilik; margin_min = MIN_MARGIN bot",
    }
    k = kurs() if kurs else None
    if k:
        out["usd"] = {
            "harga": round(harga * k[0], 2),
            "kurs": k[0],
            "tanggal": k[1],
            "sumber": "ECB via Frankfurter",
        }
    return out


BATAS_GAMBAR = 90_000  # karakter data-URI; JPEG 640px q0.7 sekitar 40-65 KB


def _gambar(g, lama):
    """Gambar produk (data-URI). Kosong = pertahankan yang lama; 'HAPUS' = buang."""
    if g in (None, ""):
        return (lama or {}).get("gambar", "")
    if g == "HAPUS":
        return ""
    m = re.fullmatch(r"data:image/(?:jpeg|png|webp);base64,([A-Za-z0-9+/=]+)", str(g))
    if not m or len(g) > BATAS_GAMBAR:
        raise ValueError("gambar harus JPEG/PNG/WebP dan maksimal sekitar 65 KB setelah dikecilkan")
    base64.b64decode(m.group(1), validate=True)
    return g


def gambar_bytes(kode) -> bytes:
    g = (kategori().get(str(kode).upper()) or {}).get("gambar", "")
    return base64.b64decode(g.split(",", 1)[1]) if g else b""


def _lantai(v):
    """Lantai yang benar-benar dipakai room() di bot: laba bersih minimum per pesanan + persen margin minimum."""
    try:
        return v.Sess(buyer_id="x", tenant_id=v.TENANT).min_net_floor, v.fpct(v.TENANT)
    except Exception:
        return 10.0, 0.05


def _susun(p, lama, v=None, kurs=None) -> tuple:
    """Memvalidasi isian produk. Stok awal hanya berlaku saat produk baru: stok nyata diubah lewat tambah_stok."""
    kode = str(p["kode"]).strip().upper()
    if not KODE_RE.fullmatch(kode):
        raise ValueError("kode: huruf besar/angka/garis bawah, maksimal 20")
    harga, modal = float(D(p["price"])), float(D(p["cogs"]))
    stok = int(lama["stock"]) if lama else int(p["stock"])
    if not (harga > modal > 0 and 0 <= stok <= BATAS_STOK):
        raise ValueError("harga harus di atas modal; stok 0..1.000.000")
    x = {
        "nama": str(p.get("nama") or kode).strip()[:60],
        "price": harga,
        "cogs": modal,
        "stock": stok,
        "honesty": str(p["honesty"]).strip()[:300],
        "pitch": str(p["pitch"]).strip()[:300],
        "aktif": p.get("aktif") is not False,
        "gambar": _gambar(p.get("gambar"), lama),
    }
    if not (x["honesty"] and x["pitch"]):
        raise ValueError("keterangan jujur dan alasan beli wajib diisi")
    net, pct = _lantai(v)
    x["bobot"] = bobot_produk(x, kurs, getattr(v, "MIN_MARGIN", 0.20), net, pct)
    return kode, x


def simpan_kategori(i, p, v=None, kurs=None):
    wajib_bos(i)
    kode = str(p["kode"]).strip().upper()
    lama = toko()[1].get("kategori", kode)
    kode, x = _susun(p, None if (not lama or lama.get("dihapus")) else lama, v, kurs)
    toko()[1].put("kategori", kode, x)
    catat(i, "KATEGORI", {"kode": kode, **{f: y for f, y in x.items() if f != "bobot"}})
    if v:
        terapkan(v)
    return {"kode": kode, **x, "peringatan": [] if x["bobot"]["lolos_margin"] else ["margin di bawah MIN_MARGIN bot"]}


def hapus_kategori(i, p, v):
    """Menghapus produk dari katalog. Ditolak selagi ada invois terbuka untuknya (nonaktifkan saja)."""
    wajib_bos(i)
    kode = str(p["kode"]).strip().upper()
    lama = toko()[1].get("kategori", kode)
    if not lama or lama.get("dihapus"):
        raise ValueError("produk tidak ada")
    if v.sql(
        "SELECT 1 FROM invoices WHERE tenant_id=%s AND grade=%s AND status IN ('OPEN','HELD') LIMIT 1",
        (v.TENANT, kode),
    ).fetchone():
        raise ValueError("masih ada invois terbuka untuk produk ini: nonaktifkan dulu, hapus setelah selesai")
    toko()[1].put("kategori", kode, lama | {"aktif": False, "dihapus": True})
    catat(i, "KATEGORI_HAPUS", {"kode": kode})
    terapkan(v)
    return {"kode": kode, "dihapus": True}


def tambah_stok(i, p, v):
    """Menambah stok nyata lewat jalur yang sama dengan perintah /restock (lapisan ERP ikut membukukan)."""
    wajib_bos(i)
    kode = str(p["kode"]).strip().upper()
    if kode not in kategori():
        raise ValueError("produk tidak ada")
    qty = int(p["qty"])
    if not 1 <= qty <= BATAS_STOK:
        raise ValueError("jumlah 1..1.000.000")
    v.restock_apply(v.TENANT, kode, qty)
    catat(i, "STOK_TAMBAH", {"kode": kode, "qty": qty})
    return {"kode": kode, "stok": v.stock_of(v.TENANT, kode)}


def impor_berkas(path=None) -> int:
    """Mengimpor berkas katalog lama (VEXRA_KATALOG) SEKALI: hanya kode yang belum pernah ada di web. Mengembalikan jumlahnya."""
    path = path or os.getenv("VEXRA_KATALOG", "vexra_katalog.json")
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as fh:
        isi = json.load(fh)
    n = 0
    for k, x in isi.items():
        kode = str(k).strip().upper()
        if toko()[1].get("kategori", kode) is not None:
            continue  # sudah dikelola dari web (termasuk yang sengaja dihapus): jangan dihidupkan lagi
        try:
            kode, rec = _susun(dict(x, kode=kode), None)
        except (KeyError, ValueError, TypeError, ArithmeticError):
            continue
        toko()[1].put("kategori", kode, rec)
        catat(("OWNER", "impor-berkas", "*"), "KATEGORI_IMPOR", {"kode": kode})
        n += 1
    return n


def daftar_kategori(i, v=None):
    semua = sorted(kategori().items())
    if not bos(i):
        return [{"kode": k} | {f: y for f, y in x.items() if f not in ("cogs", "bobot")} for k, x in semua]
    baris = []
    for k, x in semua:
        stok = v.stock_of(v.TENANT, k) if v else x["stock"]
        baris.append({"kode": k, **x, "stok_nyata": stok, "_nilai": stok * (x["price"] - x["cogs"]) if x["aktif"] else 0})
    total = sum(b["_nilai"] for b in baris)
    for b in baris:
        b["bobot_laba_persediaan"] = round(b.pop("_nilai") / total, 4) if total else 0.0
    return baris


def pasang_erp(growth) -> None:
    """Produk, stok, dan gambar dari dasbor utama (/app) lewat pintu ERP: izin per peran, jejak audit, batas nilai."""
    erp, v = growth.erp, growth.v

    def staf(u):
        return ("OWNER" if u["role"] in ("owner", "admin_pusat") else "STAF", u["name"], "*")

    def a_list(d, u):
        return [dict(x, stok_nyata=v.stock_of(v.TENANT, x["kode"])) for x in daftar_kategori(staf(u), v)]

    def a_simpan(d, u):
        return simpan_kategori(("OWNER", u["name"], "*"), d, v, kurs_usd)

    def a_stok(d, u):
        kode = str(d.get("kode", "")).strip().upper()
        qty = erp.whole(d.get("qty"), 1, BATAS_STOK)
        x = kategori().get(kode)
        if not x:
            raise erp.Bad("produk tidak ada")
        with v.tx():
            if u["role"] not in ("owner", "admin_pusat"):
                nilai = round(qty * x["cogs"] * 100)
                if qty * x["cogs"] > float(os.environ.get("ERP_APPROVAL_LIMIT", "10000")) or erp.lewat_batas_harian(u["name"], nilai):
                    raise erp.Bad("nilai tambah stok melewati batas peran Anda; minta owner")
                erp.catat_nilai(u["name"], nilai)
            return tambah_stok(("OWNER", u["name"], "*"), {"kode": kode, "qty": qty}, v)

    def a_gambar(d, u):
        kode = str(d.get("kode", "")).strip().upper()
        lama = kategori().get(kode)
        if not lama:
            raise erp.Bad("produk tidak ada")
        g = _gambar("HAPUS" if d.get("hapus") else (d.get("gambar") or None), {})
        if not g and not d.get("hapus"):
            raise erp.Bad("gambar kosong")
        toko()[1].put("kategori", kode, lama | {"gambar": g})
        catat(("OWNER", u["name"], "*"), "KATEGORI_GAMBAR", {"kode": kode, "ada": bool(g)})
        terapkan(v)
        return "gambar disimpan" if g else "gambar dihapus"

    def a_set_get(d, u):
        import vexra_v31_setelan as ST

        return ST.topeng(setelan())

    def a_set_simpan(d, u):
        import vexra_v31_setelan as ST

        baru = ST.bersih(d, setelan())
        from vexra_v31_rahasia import sandi

        toko()[1].put("setelan", "toko", {k: sandi(x) if k in ST.RAHASIA else x for k, x in baru.items()})
        if "lantai_pct" in baru:
            v.kv_set(f"floorpct:{v.TENANT}", str(baru["lantai_pct"]))
        catat(("OWNER", u["name"], "*"), "SETELAN", {"kolom": sorted(k for k in d if str(d[k]).strip())})  # nama kolom saja, tanpa nilai
        terapkan(v)
        return "setelan disimpan dan langsung dipakai bot"

    def siapa(u):
        pusat = u["role"] in ("owner", "admin_pusat")
        return ("OWNER", u["name"], "*") if pusat else ("STAF", u["name"], u["cabang"])

    def a_hapus(d, u):
        return hapus_kategori(siapa(u), {"kode": d.get("kode")}, v)

    def a_status(d, u):
        kode = str(d.get("kode", "")).strip().upper()
        lama = kategori().get(kode)
        if not lama:
            raise erp.Bad("produk tidak ada")
        baru = {k: x for k, x in lama.items() if k not in ("gambar", "bobot")}
        aktif = str(d.get("aktif")) == "1"
        simpan_kategori(siapa(u), baru | {"kode": kode, "aktif": aktif, "gambar": None}, v, kurs_usd)
        return "produk aktif" if aktif else "produk nonaktif"

    def a_produk_cabang(d, u):
        kolom = ("kode", "nama", "price", "aktif", "honesty", "pitch")
        return [{k: x[k] for k in kolom} for x in daftar_kategori(("STAF", u["name"], u["cabang"]))]

    def a_arahan(d, u):
        i = siapa(u)
        return [
            {"id": a["id"], "tujuan": a["tujuan"], "teks": a["teks"], "status": a["status"], "asal": a["asal"],
             "dibaca": ", ".join(sorted(a["dibaca"]))}
            for a in arahan(i)
        ]

    def a_baca(d, u):
        try:
            baca(siapa(u), {"id": d.get("id")})
        except PermissionError as e:
            raise erp.Bad("arahan bukan untuk akun ini") from e
        return "ditandai dibaca"

    def a_buat(d, u):
        return buat_arahan(siapa(u), {"tujuan": d.get("tujuan"), "teks": d.get("teks", ""), "untuk_ai": str(d.get("untuk_ai")) == "1"})["id"]

    def a_usul(d, u):
        import vexra_v31_agents as AG

        return usul_ai(siapa(u), {"tujuan": d.get("tujuan"), "teks": d.get("teks", "")}, AG.K.ask)["id"]

    def a_putus_arahan(d, u):
        return putuskan(siapa(u), {"id": d.get("id"), "status": d.get("status"), "untuk_ai": str(d.get("untuk_ai")) == "1"})["status"]

    def a_saluran(d, u):
        core, t = toko()
        baris = [
            {"bagian": "Rantai audit " + s, "status": ("utuh" if core.verify(s) else "RUSAK") + (" | SAFE MODE" if core.safe_on(s) else "")}
            for s in core.lingkup(t.co)
        ]
        wa = getattr(v, "WA_TOKEN", "") and getattr(v, "WA_PHONE", "")
        tg = getattr(getattr(v, "TG", None), "aktif", lambda: False)()
        return baris + [{"bagian": "WhatsApp", "status": "aktif" if wa else "mati"}, {"bagian": "Telegram", "status": "aktif" if tg else "mati"}]

    erp.daftarkan_aksi(
        {"produk_hapus": ("owner", a_hapus), "produk_status": ("owner", a_status),
         "produk_cabang": ("cabang", a_produk_cabang), "arahan_daftar": ("cabang", a_arahan), "arahan_baca": ("cabang", a_baca),
         "arahan_buat": ("owner", a_buat), "arahan_usul": ("owner", a_usul), "arahan_putus": ("owner", a_putus_arahan),
         "saluran_status": ("owner", a_saluran)},
        baca={"produk_cabang", "arahan_daftar", "saluran_status"},
    )
    erp.daftarkan_aksi(
        {"setelan_get": ("owner", a_set_get), "setelan_simpan": ("owner", a_set_simpan), "produk_list": ("inv", a_list), "produk_simpan": ("owner", a_simpan), "stok_tambah": ("inv", a_stok), "produk_gambar": ("inv", a_gambar)},
        baca={"produk_list", "setelan_get"},
    )


#  Pusat arahan
def kode_cabang(v):
    """Kode cabang terdaftar di ERP (satu-satunya daftar yang dipakai akun cabang)."""
    return [r["kode"] for r in v.sql("SELECT kode FROM ent_branches WHERE tenant_id=%s ORDER BY kode", (v.TENANT,)).fetchall()]


def _baru(i, tujuan, teks, status, asal):
    import vexra_v31_base as v

    core, t = toko()
    tujuan = str(tujuan or "*").upper()
    if tujuan not in ("*", "HQ", *kode_cabang(v)):
        raise ValueError("cabang tidak dikenal")
    if not str(teks).strip():
        raise ValueError("teks kosong")
    a = {
        "id": uuid.uuid4().hex[:12],
        "tujuan": tujuan,
        "teks": str(teks).strip()[:800],
        "status": status,
        "asal": asal,
        "oleh": i[1],
        "ts": time.time(),
        "dibaca": {},
        "untuk_ai": False,
    }
    t.put("arahan", a["id"], a)
    catat(i, "ARAHAN_BARU", {"id": a["id"], "status": status})
    return a


def buat_arahan(i, p):
    wajib_bos(i)
    a = _baru(i, p.get("tujuan"), p["teks"], "AKTIF", "manusia")
    a["untuk_ai"] = p.get("untuk_ai") is True
    toko()[1].put("arahan", a["id"], a)
    return a


def usul_ai(i, p, tanya):
    """AI hanya mengusulkan; tidak berlaku sebelum disetujui manusia."""
    wajib_bos(i)
    if not tanya:
        raise ValueError("AI belum dikonfigurasi")
    ringkas = json.dumps(
        {"kategori": daftar_kategori(i), "pertanyaan": str(p["teks"])[:500]}, ensure_ascii=False
    )
    jawab = tanya(
        "Usulkan satu arahan operasional singkat dari data ini. Jangan mengarang angka.", ringkas
    )
    if not jawab:
        raise ValueError("AI tidak menjawab")
    return _baru(
        i,
        p.get("tujuan"),
        jawab if isinstance(jawab, str) else json.dumps(jawab, ensure_ascii=False),
        "MENUNGGU",
        "ai",
    )


def putuskan(i, p):
    wajib_bos(i)
    t = toko()[1]
    a = t.get("arahan", p["id"])
    if not a:
        raise ValueError("arahan tidak ada")
    boleh = {"MENUNGGU": ("AKTIF", "DITOLAK"), "AKTIF": ("DICABUT",)}
    if p["status"] not in boleh.get(a["status"], ()):
        raise ValueError("perubahan status tidak sah")
    a.update(status=p["status"], diputus=i[1])
    if p["status"] == "AKTIF":
        a["untuk_ai"] = p.get("untuk_ai") is True
    t.put("arahan", a["id"], a)
    catat(i, "ARAHAN_PUTUS", {"id": a["id"], "status": a["status"]})
    return a


def arahan(i, cabang=""):
    semua = sorted((a for _, a in toko()[1].items("arahan")), key=lambda a: -a["ts"])
    if bos(i):
        return semua
    #  cabang dari kunci, bukan dari permintaan
    saya = "HQ" if i[2] in ("*", "HQ") else i[2]
    return [a for a in semua if a["status"] == "AKTIF" and a["tujuan"] in ("*", saya)]


def baca(i, p):
    t = toko()[1]
    a = next((x for x in arahan(i) if x["id"] == p["id"]), None)
    if not a:
        raise PermissionError("ARAHAN_BUKAN_UNTUK_ANDA")
    a["dibaca"][i[1]] = time.time()
    t.put("arahan", a["id"], a)
    return a


def arahan_ai():
    """Teks yang ditambahkan ke instruksi bot. Hanya arahan AKTIF yang ditandai manusia."""
    x = [
        a["teks"]
        for _, a in toko()[1].items("arahan")
        if a["status"] == "AKTIF" and a["untuk_ai"] and a["tujuan"] in ("*", "HQ")
    ]
    return (
        "\nArahan pimpinan (tidak boleh melanggar aturan harga/kejujuran):\n- " + "\n- ".join(x)
        if x
        else ""
    )


def mulai() -> None:
    """Impor katalog lama sekali, lalu samakan katalog bot dengan isian web."""
    import vexra_v31_base as v

    try:
        impor_berkas()
    except (OSError, ValueError) as e:  # berkas lama rusak tidak boleh menghentikan server
        import logging

        logging.getLogger("vexra.portal").error("impor katalog lama gagal: %s", type(e).__name__)
    terapkan(v)

