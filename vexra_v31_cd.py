"""Modul 21-40: kontrak & uang (C), stok, SDM, buyer (D)."""

from vexra_v31_dasar import *
import vexra_v31_outbox as O
from vexra_v31_ab import laporan_laba

KLAUSUL = {
    "batas_bayar": "Pembayaran wajib lunas paling lambat {tempo} hari sejak invois.",
    "klaim": "Klaim/retur sah hanya dengan video buka kemasan dan foto, diajukan maksimal {klaim} hari sejak diterima.",
    "alih_risiko": "Risiko beralih kepada Pembeli sesuai Incoterm {incoterm}.",
    "penalti": "Wanprestasi dikenai denda {denda}% per minggu dari nilai tertunggak.",
    "pembatalan": "Pembatalan setelah produksi atau pengemasan membebankan biaya nyata kepada pihak yang membatalkan.",
}
SYARAT = {"tempo": 30, "klaim": 3, "incoterm": "FOB", "denda": 1}


def susun_pjb(d, syarat, tambahan=()):
    s = SYARAT | {k: v for k, v in syarat.items() if k in SYARAT}
    baris = [
        f"PERJANJIAN JUAL BELI {d['id']}",
        f"Pembeli: {d['buyer']}",
        f"Barang: {d.get('sku', '-')} x {d['qty']} @ {U(d['price'])}",
        f"Ongkir {U(d.get('ongkir', 0))}, kemasan {U(d.get('kemasan', 0))}",
    ]
    baris += [f"{i}. {t.format(**s)}" for i, t in enumerate(KLAUSUL.values(), 1)] + [
        f"Tambahan: {x}" for x in tambahan
    ]
    return "\n".join(baris)


def simpan_versi(c, deal_id, teks):
    v = c.s.get("kontrak", deal_id, [])
    h = hashlib.sha256(teks.encode()).hexdigest()
    if v and v[-1]["hash"] == h:
        return v[-1]
    v.append({"versi": len(v) + 1, "hash": h, "teks": teks, "oleh": c.actor, "ts": c.now})
    c.s.put("kontrak", deal_id, v)
    return v[-1]


def disetujui(c, deal_id):
    return any(
        c.s.get(r, deal_id, {}).get("hasil") in ("APPROVED", "EXECUTE")
        for r in ("suara13", "suara54")
    )


@m(21, ADMIN, True, {"id": "D1"})
def pjb_otomatis(c, p):
    d = c.s.get("deal", p["id"])
    if not d:
        return {"status": "DEAL_TIDAK_ADA"}
    if not disetujui(c, p["id"]):
        return {"status": "BELUM_DISETUJUI"}
    v = simpan_versi(c, p["id"], susun_pjb(d | {"id": p["id"]}, p.get("syarat", {})))
    return {"status": "DRAF_DIBUAT", "versi": v["versi"], "teks": v["teks"]}


def _perisai_klausul_dasar(c, p):
    hilang = [k for k, t in KLAUSUL.items() if t.split("{")[0].strip() not in p["teks"]]
    return {"status": "DITOLAK_KLAUSUL_HILANG" if hilang else "LENGKAP", "hilang": hilang}


@m(22, STAFF, False, {"teks": "Pembayaran wajib lunas paling lambat 30 hari sejak invois."})
def perisai_klausul(c, p):
    from vexra_v31_pro import pro_perisai_klausul

    return pro_perisai_klausul(c, p, _perisai_klausul_dasar)


@m(23, ADMIN, True, {"id": "D1", "teks": "PJB revisi: harga tetap."})
def versi_kontrak(c, p):
    if p.get("teks"):
        simpan_versi(c, p["id"], p["teks"])
    v = c.s.get("kontrak", p["id"], [])
    utuh = all(x["hash"] == hashlib.sha256(x["teks"].encode()).hexdigest() for x in v)
    return {
        "status": "OK" if utuh else "DOKUMEN_BERUBAH",
        "versi": [[x["versi"], x["hash"][:12]] for x in v],
    }


ALUR_BAYAR = {
    "PENDING_PAYMENT": ["DOCS_SUBMITTED"],
    "DOCS_SUBMITTED": ["BANK_CLEARING"],
    "BANK_CLEARING": ["SETTLED", "DISPUTED"],
    "DISPUTED": ["BANK_CLEARING"],
    "SETTLED": [],
}


@m(24, STAFF, True, {"id": "D1", "ke": "DOCS_SUBMITTED", "bukti": "BL-001"})
def status_bayar(c, p):
    v = c.s.get("bayar", p["id"], {"state": "PENDING_PAYMENT", "riwayat": []})
    ke = p.get("ke")
    if ke:
        if ke not in ALUR_BAYAR[v["state"]]:
            return {"status": "TRANSISI_DITOLAK", "dari": v["state"], "ke": ke}
        if not p.get("bukti"):
            return {"status": "BUKTI_WAJIB"}
        if ke == "SETTLED" and LEVEL[c.role] < MANAGER:
            return {"status": "HANYA_MANAGER"}
        v["riwayat"].append([v["state"], ke, p["bukti"], c.actor])
        v["state"] = ke
        c.s.put("bayar", p["id"], v)
    return {"status": v["state"], "dana_masuk": v["state"] == "SETTLED"}


@m(
    25,
    ADMIN,
    True,
    {"ref": "J1", "deal": "D1", "baris": [["Piutang", "D", 10000], ["Pendapatan", "K", 10000]]},
)
def buku_besar(c, p):
    return {
        "status": posting(c, p["ref"], p["baris"], p.get("deal"), p.get("rute")),
        "saldo": saldo(c),
    }


@m(
    26,
    ADMIN,
    False,
    {
        "estimasi": {"pendapatan": 10000, "biaya": 8000},
        "aktual": {"pendapatan": 10000, "biaya": 8600},
        "toleransi_poin": 2,
    },
)
def bocor_margin(c, p):
    def mg(x):
        return (positif(x["pendapatan"]) - tak_negatif(x["biaya"])) / D(x["pendapatan"]) * 100

    e, a = mg(p["estimasi"]), mg(p["aktual"])
    return {
        "status": "KEBOCORAN" if e - a > tak_negatif(p["toleransi_poin"]) else "AMAN",
        "estimasi": U(e),
        "aktual": U(a),
        "selisih_poin": U(a - e),
    }


@m(27, ADMIN, True, {"id": "D1", "invois": 10000, "diterima": 9900, "toleransi": 5})
def rekonsiliasi(c, p):
    selisih = tak_negatif(p["diterima"]) - positif(p["invois"])
    cocok = abs(selisih) <= tak_negatif(p.get("toleransi", 0))
    c.s.put("rekon", p["id"], {"cocok": cocok, "selisih": U(selisih)})
    return {
        "status": "COCOK" if cocok else "MISMATCH_REVIEW",
        "selisih": U(selisih),
        "barang_boleh_lepas": cocok,
    }


def hitung_tagihan(p):
    baris = [[x["nama"], UM(positif(x["qty"]) * positif(x["harga"]))] for x in p["items"]]
    sub = sum(D(v) for _, v in baris)
    extra = {k: D(UM(tak_negatif(p.get(k, 0)))) for k in ("kemasan", "ongkir", "tambahan")}
    pajak = D(UM((sub + sum(extra.values())) * tak_negatif(p.get("pajak_persen", 0)) / 100))
    return {
        "baris": baris,
        "subtotal": UM(sub),
        **{k: UM(v) for k, v in extra.items()},
        "pajak": UM(pajak),
        "total": UM(sub + sum(extra.values()) + pajak),
    }


@m(
    28,
    ADMIN,
    True,
    {
        "nomor": "INV-1",
        "deal": "D1",
        "items": [{"nama": "kain", "qty": 3, "harga": "33.335"}],
        "ongkir": 15,
        "kemasan": 5,
        "pajak_persen": 0,
    },
)
def invois(c, p):
    t = hitung_tagihan(p)
    lama = c.s.get("invois", p["nomor"])
    if lama:
        return {"status": "SUDAH_ADA" if lama["total"] == t["total"] else "NOMOR_BENTROK", **lama}
    c.s.put("invois", p["nomor"], t | {"deal": p.get("deal"), "ts": c.now})
    return {"status": "DIBUAT", **t}


@m(29, VIEWER, False, {})
def laba_rugi(c, p):
    pendapatan, biaya = (
        ("Pendapatan",),
        ("HPP", "Beban", "Ongkir", "Kemasan", "Komisi", "Penyusutan", "Gaji"),
    )
    per = {}
    for _, j in c.s.items("jurnal"):
        for kunci in (("deal", j["deal"]), ("rute", j["rute"])):
            if not kunci[1]:
                continue
            for a, s, x in j["baris"]:
                tanda = D(x) if s == "K" else -D(x)
                if a.split(":")[0] in pendapatan + biaya:
                    per[kunci] = per.get(kunci, D(0)) + tanda
    return {
        "status": "OK",
        "per_deal": {k: U(v) for (j, k), v in per.items() if j == "deal"},
        "per_rute": {k: U(v) for (j, k), v in per.items() if j == "rute"},
    }


@m(30, VIEWER, False, {})
def audit_anti_ubah(c, p):
    ok = c.rantai()
    return {"status": "RANTAI_VALID" if ok else "RANTAI_RUSAK"}


@m(31, STAFF, True, {"sku": "KAIN", "qty": 5, "ref": "D1", "jam": 24, "aksi": "tahan"})
def soft_lock(c, p):
    kunci = f"{p['sku']}|{p['ref']}"
    v = c.s.get("reservasi", kunci)
    if p.get("aksi") == "lepas":
        if v:
            v["aktif"] = False
            c.s.put("reservasi", kunci, v)
        return {"status": "DILEPAS", "tersedia": U(tersedia(c, p["sku"]))}
    if v and v["aktif"] and v["exp"] > c.now:
        return {"status": "SUDAH_DITAHAN", "tersedia": U(tersedia(c, p["sku"]))}
    qty = positif(p["qty"])
    if qty > tersedia(c, p["sku"]):
        return {"status": "STOK_KURANG", "tersedia": U(tersedia(c, p["sku"]))}
    c.s.put(
        "reservasi",
        kunci,
        {
            "sku": p["sku"],
            "qty": str(qty),
            "exp": c.now + float(positif(p.get("jam", 24))) * 3600,
            "aktif": True,
        },
    )
    return {"status": "DITAHAN", "tersedia": U(tersedia(c, p["sku"]))}


def _titik_pesan_ulang_dasar(c, p):
    laju = tak_negatif(p["terjual"]) / positif(p["periode_hari"])
    rop = laju * positif(p["lead_hari"]) + tak_negatif(p.get("stok_aman", 0))
    ada = tersedia(c, p["sku"])
    return {
        "status": "PESAN_ULANG" if ada <= rop else "CUKUP",
        "tersedia": U(ada),
        "titik_pesan": U(rop),
        "cukup_hari": U(ada / laju) if laju else None,
    }


@m(
    32,
    STAFF,
    False,
    {"sku": "KAIN", "terjual": 300, "periode_hari": 30, "lead_hari": 14, "stok_aman": 20},
)
def titik_pesan_ulang(c, p):
    from vexra_v31_pro import pro_titik_pesan_ulang

    return pro_titik_pesan_ulang(c, p, _titik_pesan_ulang_dasar)


def mutasi(c, kunci, sku, jenis, qty):
    tanda = {"IN": 1, "RETURN": 1, "OUT": -1, "ADJUSTMENT": 1}[jenis]
    q = D(qty) if jenis == "ADJUSTMENT" else positif(qty)
    q *= tanda
    lama = c.s.get("mutasi", kunci)
    if lama:
        return (
            "DUPLIKAT_DIABAIKAN" if (lama["sku"], D(lama["qty"])) == (sku, q) else "KUNCI_BENTROK"
        )
    if onhand(c, sku) + q < 0 or (jenis == "OUT" and -q > tersedia(c, sku)):
        return "STOK_KURANG"
    c.s.put(
        "mutasi", kunci, {"sku": sku, "qty": str(q), "jenis": jenis, "oleh": c.actor, "ts": c.now}
    )
    return "TERCATAT"


@m(33, STAFF, True, {"kunci": "GRN-0", "sku": "KAIN", "jenis": "IN", "qty": 100})
def mutasi_stok(c, p):
    if p["jenis"] == "ADJUSTMENT" and LEVEL[c.role] < MANAGER:
        return {"status": "HANYA_MANAGER"}
    return {
        "status": mutasi(c, p["kunci"], p["sku"], p["jenis"], p["qty"]),
        "saldo": U(onhand(c, p["sku"])),
    }


@m(
    34,
    STAFF,
    True,
    {
        "tugas": {
            "id": "TG1",
            "jenis": "packing",
            "petugas": "Ani",
            "tenggat": "2099-01-01",
            "selesai": False,
        }
    },
)
def tugas_staf(c, p):
    if p.get("tugas"):
        t = p["tugas"]
        hari(t["tenggat"])
        c.s.put("tugas", t["id"], t)
    semua = [v for _, v in c.s.items("tugas")]
    return {
        "status": "OK",
        "terbuka": [t["id"] for t in semua if not t["selesai"]],
        "terlambat": [
            t["id"] for t in semua if not t["selesai"] and hari(t["tenggat"]) < c.tanggal
        ],
    }


@m(
    35,
    MANAGER,
    False,
    {
        "deal": "D1",
        "laba_bersih_terealisasi": 2000,
        "persen": 5,
        "lunas": True,
        "hari_sejak_kirim": 20,
        "masa_klaim_hari": 7,
    },
)
def komisi(c, p):
    if not p["lunas"]:
        return {"status": "BELUM_LUNAS", "komisi": "0.00"}
    if D(p["hari_sejak_kirim"]) < D(p["masa_klaim_hari"]):
        return {"status": "MASIH_MASA_KLAIM", "komisi": "0.00"}
    pct = tak_negatif(p["persen"])
    if pct > 50:
        raise ValueError("persen komisi tidak wajar")
    return {"status": "LAYAK", "komisi": U(max(D(0), D(p["laba_bersih_terealisasi"])) * pct / 100)}


HAK = {
    "EXECUTE": MANAGER,
    "UBAH_HARGA_DASAR": OWNER,
    "LIHAT_HR": MANAGER,
    "LIHAT_KEUANGAN": ADMIN,
    "UBAH_KONFIGURASI": OWNER,
    "LIHAT_STOK": VIEWER,
}


@m(36, VIEWER, False, {"peran": "ADMIN", "aksi": "EXECUTE"})
def hak_akses(c, p):
    boleh = LEVEL.get(p["peran"], 0) >= HAK[p["aksi"]]
    return {
        "status": "BOLEH" if boleh else "DITOLAK_RBAC",
        "aksi_diizinkan": sorted(a for a, l in HAK.items() if LEVEL.get(p["peran"], 0) >= l),
    }


def _repeat_buyer_dasar(c, p):
    t = sorted(hari(x) for x in p["tanggal_order"])
    if len(t) < 2:
        return {"status": "DATA_KURANG"}
    rata = (t[-1] - t[0]).days / (len(t) - 1)
    berikut = t[-1] + timedelta(days=round(rata))
    ingat = berikut - timedelta(days=int(p["ingatkan_sebelum"]))
    return {
        "status": "TAWARKAN_SEKARANG" if c.tanggal >= ingat else "JADWALKAN",
        "rata_hari": round(rata, 1),
        "order_berikut": berikut.isoformat(),
        "ingatkan": ingat.isoformat(),
    }


@m(
    37,
    STAFF,
    False,
    {
        "buyer": "B1",
        "tanggal_order": ["2026-01-01", "2026-01-31", "2026-03-02"],
        "ingatkan_sebelum": 5,
    },
)
def repeat_buyer(c, p):
    from vexra_v31_pro import pro_repeat_buyer

    return pro_repeat_buyer(c, p, _repeat_buyer_dasar)


@m(
    38,
    STAFF,
    True,
    {
        "buyer": "B1",
        "jumlah_order": 8,
        "bayar_tepat": 7,
        "total_nilai": 60000,
        "retur": 1,
        "nilai_acuan": 100000,
    },
)
def kesehatan_buyer(c, p):
    n = positif(p["jumlah_order"])
    skor = (
        min(D(1), n / 12) * 25
        + min(D(1), tak_negatif(p["bayar_tepat"]) / n) * 35
        + min(D(1), tak_negatif(p["total_nilai"]) / positif(p["nilai_acuan"])) * 25
        + max(D(0), 1 - tak_negatif(p["retur"]) / n * 4) * 15
    )
    kelas = "PRIORITAS" if skor >= 70 else "NORMAL" if skor >= 40 else "PERLU_PERHATIAN"
    c.s.put("buyer", p["buyer"], {"skor": U(skor), "kelas": kelas})
    return {"status": kelas, "skor": U(skor)}


def _silang_jual_dasar(c, p):
    hit, total = {}, 0
    for k in p["keranjang"]:
        if p["beli"] in k:
            total += 1
            for x in set(k) - {p["beli"]}:
                hit[x] = hit.get(x, 0) + 1
    saran = [
        {"produk": x, "keyakinan": round(v / total, 2)}
        for x, v in sorted(hit.items(), key=lambda a: -a[1])
        if v >= 2 and D(p["margin"].get(x, 0)) >= D(p["min_margin"])
    ]
    return {"status": "ADA_SARAN" if saran else "BELUM_ADA", "saran": saran}


@m(
    39,
    STAFF,
    False,
    {
        "keranjang": [["kain", "benang"], ["kain", "benang"], ["kain", "kancing"]],
        "beli": "kain",
        "margin": {"benang": 30, "kancing": 5},
        "min_margin": 15,
    },
)
def silang_jual(c, p):
    from vexra_v31_pro import pro_silang_jual

    return pro_silang_jual(c, p, _silang_jual_dasar)


def boleh_kirim(c, tujuan, jam_lokal, maks_harian):
    if c.s.get("sistem", "safe", False):
        return "SAFE_MODE"
    if c.s.get("optout", tujuan):
        return "OPT_OUT"
    if not 8 <= int(jam_lokal) < 20:
        return "JAM_TENANG"
    if sum(1 for _, v in c.s.items("outbox") if v["hari"] == c.tanggal.isoformat()) >= int(
        maks_harian
    ):
        return "BATAS_HARIAN"
    return None


@m(
    40,
    ADMIN,
    True,
    {
        "id": "msg-1",
        "tujuan": "+60100000000",
        "teks": "Halo, stok tersedia.",
        "jam_lokal": 10,
        "maks_harian": 50,
    },
)
def outbox(c, p):
    p = O.rapikan(p)
    aksi = p.get("aksi", "antre")
    if aksi == "klaim":
        return {"status": "OK", "pesan": O.klaim(c, int(positif(p.get("maks", 10))))}
    if aksi == "hasil":
        return {"status": O.catat(c, p["id"], p["hasil"], p.get("galat", ""))}
    if aksi == "ringkas":
        return {"status": "OK", "jumlah": O.ringkas(c)}
    if aksi == "ulang":  # keputusan manusia untuk MATI/TAK_PASTI
        v = c.s.get("outbox", p["id"])
        if LEVEL[c.role] < MANAGER:
            return {"status": "HANYA_MANAGER"}
        if not v or O.status(v) not in ("MATI", "TAK_PASTI"):
            return {"status": "TIDAK_BISA_DIULANG"}
        v.update(status="ANTRE", coba=0, lagi=0, oleh=c.actor)
        c.s.put("outbox", p["id"], v)
        return {"status": "ANTRE"}
    if aksi != "antre":
        raise ValueError("aksi: antre/klaim/hasil/ulang/ringkas")
    if p.get("optout"):
        c.s.put("optout", p["tujuan"], True)
        return {"status": "DICATAT_OPT_OUT"}
    if c.s.get("outbox", p["id"]):
        return {"status": "SUDAH_ANTRE"}
    tolak = boleh_kirim(c, p["tujuan"], p["jam_lokal"], p["maks_harian"])
    if tolak:
        return {"status": tolak}
    c.s.put(
        "outbox",
        p["id"],
        {
            "tujuan": p["tujuan"],
            "teks": p["teks"][:1000],
            "hari": c.tanggal.isoformat(),
            "terkirim": False,
        },
    )
    return {"status": "ANTRE"}

