"""Modul 41-62: operasi (E) dan alur eksekusi (F)."""

from vexra_v31_dasar import *
import vexra_v31_outbox as O
from vexra_v31_ab import catat_suara, pemecah, laporan_laba, mediasi, pagar, PAGAR, MED, fit
from vexra_v31_cd import susun_pjb, simpan_versi, disetujui, boleh_kirim, hitung_tagihan


@m(
    41,
    ADMIN,
    False,
    {"stok": 100, "order": 500, "qty_maks": 3, "benih": 7, "pekerja": 8, "detik_per_order": 0.5},
)
def shadow_mode(c, p):
    sisa, terima, tolak, x = int(positif(p["stok"])), 0, 0, int(p["benih"])
    n = int(positif(p["order"]))
    if n > 100000:
        raise ValueError("maksimal 100000 order")
    for _ in range(n):
        x = (1103515245 * x + 12345) % 2147483648
        q = 1 + (x >> 16) % int(positif(p["qty_maks"]))
        if q <= sisa:
            sisa -= q
            terima += 1
        else:
            tolak += 1
    return {
        "status": "SIMULASI",
        "diterima": terima,
        "ditolak": tolak,
        "sisa_stok": sisa,
        "perkiraan_detik_antrean": U(D(n) * positif(p["detik_per_order"]) / positif(p["pekerja"])),
        "data_asli_diubah": False,
    }


@m(42, MANAGER, True, {"aktif": False})
def kill_switch(c, p):
    if not isinstance(p["aktif"], bool):
        raise ValueError("aktif: true/false")
    c.s.put("sistem", "safe", p["aktif"])
    return {"status": "SAFE_MODE_ON" if p["aktif"] else "NORMAL"}


def tanda_perintah(kunci, perintah, ts):
    return hmac.new(kunci, f"{perintah}|{int(ts)}".encode(), hashlib.sha256).hexdigest()[:16]


@m(43, ADMIN, True, {"perintah": "status", "ts": 0, "tanda": "contoh"})
def war_room(c, p):
    if not c.kunci:
        return {"status": "KUNCI_BELUM_DIATUR"}
    if p["perintah"] not in ("status", "profit", "safe_on"):
        return {"status": "PERINTAH_TIDAK_DIKENAL"}
    if abs(c.now - float(p["ts"])) > 300 or not hmac.compare_digest(
        tanda_perintah(c.kunci, p["perintah"], p["ts"]), str(p["tanda"])
    ):
        return {"status": "TIDAK_TERVERIFIKASI"}
    if c.s.get("nonce", p["tanda"]):
        return {"status": "SUDAH_DIPAKAI"}
    c.s.put("nonce", p["tanda"], True)
    if p["perintah"] == "safe_on":
        if LEVEL[c.role] < MANAGER:
            return {"status": "HANYA_MANAGER"}
        c.s.put("sistem", "safe", True)
        return {"status": "SAFE_MODE_ON"}
    if p["perintah"] == "profit":
        return {
            "status": "OK",
            "laba": {k: laporan_laba(v)["laba_bersih"] for k, v in c.s.items("deal")},
        }
    return {
        "status": "OK",
        "hold": [k for k, _ in c.s.items("hold")],
        "safe": c.s.get("sistem", "safe", False),
    }


PRESET = {
    "grosir": {"margin_min": 12, "diskon_maks": 10, "moda": "darat", "tempo": 14},
    "ekspor": {"margin_min": 18, "diskon_maks": 8, "moda": "laut", "tempo": 30},
    "makanan": {"margin_min": 22, "diskon_maks": 15, "moda": "darat", "tempo": 7},
}


@m(44, OWNER, True, {"industri": "ekspor", "ubah": {"tempo": 21}})
def bisnis_dalam_kotak(c, p):
    asing = set(p.get("ubah", {})) - set(PRESET[p["industri"]])
    if asing:
        raise ValueError(f"parameter tidak dikenal: {sorted(asing)}")
    k = PRESET[p["industri"]] | p.get("ubah", {})
    c.s.put("sistem", "preset", k)
    return {"status": "DITERAPKAN", "konfigurasi": k}


LANGKAH = ["profil_tim", "katalog_margin", "rute_tarif", "template_batas"]


@m(45, ADMIN, True, {"langkah": "profil_tim", "data": {"owner": "Ali"}})
def onboarding(c, p):
    v = c.s.get("sistem", "onboarding", {})
    if p.get("langkah"):
        i = LANGKAH.index(p["langkah"])
        if any(x not in v for x in LANGKAH[:i]):
            return {"status": "URUTAN_SALAH", "berikut": next(x for x in LANGKAH if x not in v)}
        if not p.get("data"):
            return {"status": "DATA_KOSONG"}
        v[p["langkah"]] = p["data"]
        c.s.put("sistem", "onboarding", v)
    kurang = [x for x in LANGKAH if x not in v]
    return {"status": "BELUM_LENGKAP" if kurang else "SIAP_GO_LIVE", "kurang": kurang}


@m(46, ADMIN, False, {"disk_bebas_persen": 40})
def cek_kesehatan(c, p):
    masalah = [] if c.rantai() else ["rantai audit rusak"]
    macet = [k for k, v in c.s.items("hold") if v["bangun"] < c.now - 3600]
    antre = sum(
        1
        for _, v in c.s.items("outbox")
        if not v["terkirim"]
        and (v["hari"] < c.tanggal.isoformat() or v.get("status") in ("MATI", "TAK_PASTI"))
    )
    if macet:
        masalah.append(f"hold lewat jadwal: {macet}")
    if antre:
        masalah.append(f"{antre} pesan tertunda")
    if D(p["disk_bebas_persen"]) < 10:
        masalah.append("disk hampir penuh")
    return {"status": "PERLU_TINDAKAN" if masalah else "SEHAT", "masalah": masalah}


@m(47, OWNER, True, {"id": "demo-1", "hari": 14, "kuota": 100, "nomor_uji": ["+60111111111"]})
def uji_coba(c, p):
    v = c.s.get("trial", p["id"])
    if not v:
        if positif(p["hari"]) > 30:
            raise ValueError("maksimal 30 hari")
        v = {
            "habis": c.now + float(p["hari"]) * 86400,
            "kuota": int(positif(p["kuota"])),
            "pakai": 0,
            "nomor": p["nomor_uji"],
        }
    if p.get("kirim_ke"):
        if p["kirim_ke"] not in v["nomor"]:
            return {"status": "NOMOR_BUKAN_UJI"}
        v["pakai"] += 1
    status = (
        "HABIS_MASA"
        if c.now > v["habis"]
        else "KUOTA_HABIS"
        if v["pakai"] > v["kuota"]
        else "AKTIF"
    )
    c.s.put("trial", p["id"], v)
    return {"status": status, "sisa_kuota": max(0, v["kuota"] - v["pakai"])}


@m(48, MANAGER, False, {"sesi": "pagi"})
def ringkasan_harian(c, p):
    if p["sesi"] not in ("pagi", "malam"):
        raise ValueError("sesi: pagi/malam")
    eksekusi = [k for k, _ in c.s.items("deal") if disetujui(c, k)]
    top = sorted(c.s.items("peluang"), key=lambda x: -D(x[1]["skor"]))[:3]
    return {
        "status": "OK",
        "sesi": p["sesi"],
        "dieksekusi": eksekusi,
        "hold": [k for k, _ in c.s.items("hold")],
        "peluang_teratas": [k for k, _ in top],
        "saldo": saldo(c),
    }


@m(
    49,
    STAFF,
    False,
    {
        "diskon": 30,
        "diskon_maks": 25,
        "termin": "TOP60",
        "diubah_setelah_sepakat": False,
        "sku": "KAIN",
    },
)
def red_flag(c, p):
    f = []
    if D(p["diskon"]) > D(p["diskon_maks"]):
        f.append("DISKON_LEWAT_BATAS")
    if p["termin"] == "TOP60":
        f.append("TERMIN_BERISIKO")
    if p["diubah_setelah_sepakat"]:
        f.append("DIUBAH_SETELAH_SEPAKAT")
    if p.get("sku") and tersedia(c, p["sku"]) < 0:
        f.append("STOK_MINUS")
    return {"status": "RED_FLAG" if f else "BERSIH", "tanda": f, "auto_pass": not f}


PAKET = {
    "dasar": ["peluang", "negosiasi", "kontrak"],
    "tumbuh": ["stok", "buyer", "operasi"],
    "korporat": ["sdm", "akuntansi", "procurement"],
}


@m(50, OWNER, True, {"paket": "korporat"})
def upgrade_bertahap(c, p):
    urut = list(PAKET)
    aktif = [x for k in urut[: urut.index(p["paket"]) + 1] for x in PAKET[k]]
    lama = c.s.get("sistem", "lisensi")
    if lama and urut.index(p["paket"]) < urut.index(lama["paket"]) and p.get("turun") is not True:
        return {"status": "TURUN_PAKET_DITOLAK", "paket": lama["paket"], "kelompok": lama["modul"]}
    c.s.put("sistem", "lisensi", {"paket": p["paket"], "modul": aktif})
    return {"status": "AKTIF", "paket": p["paket"], "kelompok": aktif}


def _order_dan_tagihan_dasar(c, p):
    if c.s.get("order", p["order"]):
        return {"status": "SUDAH_ADA"}
    t = hitung_tagihan(p)
    qty = sum(positif(x["qty"]) for x in p["items"])
    if qty > tersedia(c, p["sku"]):
        return {"status": "STOK_KURANG", "tersedia": U(tersedia(c, p["sku"]))}
    jenis = [["Piutang", "D", t["total"]], ["Pendapatan", "K", t["subtotal"]]]
    lain = D(t["total"]) - D(t["subtotal"])
    if lain:
        jenis.append(["Pendapatan:ongkir_kemasan", "K", str(lain)])
    if posting(c, f"INV-{p['order']}", jenis, p["order"]) != "DIPOSTING":
        return {"status": "JURNAL_BENTROK"}
    c.s.put(
        "order",
        p["order"],
        {
            "buyer": p["buyer"],
            "status": "DIBUAT",
            "total": t["total"],
            "kirim": {
                "alamat": p["alamat"],
                "moda": p["moda"],
                "kg": U(positif(p["kg"])),
                "resi": None,
            },
        },
    )
    c.s.put("invois", f"INV-{p['order']}", t | {"deal": p["order"], "ts": c.now})
    c.s.put(
        "reservasi",
        f"{p['sku']}|{p['order']}",
        {"sku": p["sku"], "qty": str(qty), "exp": c.now + 7 * 86400, "aktif": True},
    )
    return {"status": "DIBUAT", "invois": f"INV-{p['order']}", "total": t["total"]}


@m(
    51,
    ADMIN,
    True,
    {
        "order": "SO-1",
        "buyer": "PT Maju",
        "alamat": "Jakarta",
        "moda": "laut",
        "kg": 120,
        "sku": "KAIN",
        "items": [{"nama": "kain", "qty": 5, "harga": 100}],
        "ongkir": 80,
        "kemasan": 20,
    },
)
def order_dan_tagihan(c, p):
    from vexra_v31_pro import pro_order_dan_tagihan

    return pro_order_dan_tagihan(c, p, _order_dan_tagihan_dasar)


def _nego_buyer_dasar(c, p):
    v = c.s.get("nego", p["id"], {"state": "TERBUKA"})
    if v["state"] == "TERKUNCI":
        return {"status": "SUDAH_TERKUNCI", "harga": v["harga"]}
    margin, diskon, langgar = pagar(p | {"harga": p["tawaran"]})
    if positif(p["qty"]) < positif(p["qty_min"]):
        langgar.append("VOLUME_KURANG")
    if langgar:
        lantai = max(
            D(p["harga_min"]),
            D(p["biaya"]) / (1 - D(p["margin_min"]) / 100),
            D(p["daftar"]) * (1 - D(p["diskon_maks"]) / 100),
        )
        return {
            "status": "TAWARAN_BALIK",
            "harga": U((lantai + D(p["daftar"])) / 2),
            "pelanggaran": langgar,
        }
    c.s.put("nego", p["id"], {"state": "TERKUNCI", "harga": U(p["tawaran"]), "qty": U(p["qty"])})
    return {"status": "TERKUNCI", "harga": U(p["tawaran"]), "margin": U(margin)}


@m(52, STAFF, True, {"id": "D1", "tawaran": 95, "qty": 100, "qty_min": 50} | PAGAR)
def nego_buyer(c, p):
    from vexra_v31_pro import pro_nego_buyer

    return pro_nego_buyer(c, p, _nego_buyer_dasar)


@m(
    53,
    STAFF,
    True,
    {
        "id": "D1",
        "buyer": "PT Maju",
        "sku": "KAIN",
        "price": 100,
        "qty": 100,
        "cost": 70,
        "ongkir": 150,
        "kemasan": 50,
        "risk": 0.2,
        "tim_siap": True,
    },
)
def eskalasi(c, p):
    if c.s.get("deal", p["id"]):
        return {"status": "SUDAH_DIKIRIM"}
    risk = tak_negatif(p["risk"])
    if risk > 1:
        raise ValueError("risk 0..1")
    d = (
        {k: str(positif(p[k])) for k in ("price", "qty", "cost")}
        | {k: str(tak_negatif(p.get(k, 0))) for k in ("ongkir", "kemasan")}
        | {"buyer": p["buyer"], "sku": p["sku"], "risk": str(risk)}
    )
    lap = laporan_laba(d)
    d["profit"] = lap["laba_bersih"]
    c.s.put("deal", p["id"], d)
    return {
        "status": "MINTA_KEPUTUSAN",
        "kepada": ["ADMIN", "HR", "MANAGER"],
        "ringkasan": lap,
        "stok_cukup": tersedia(c, p["sku"]) >= D(d["qty"]),
        "tim_siap": bool(p["tim_siap"]),
        "pilihan": ["EXECUTE", "HOLD"],
    }


@m(54, ADMIN, True, {"id": "D1", "suara": "YES"})
def voting_dua(c, p):
    return catat_suara(c, "suara54", p, "EXECUTE")


@m(55, ADMIN, True, {"id": "D1", "tambahan": ["Barang diperiksa sebelum muat."]})
def pjb_syarat_ketat(c, p):
    if c.s.get("suara54", p["id"], {}).get("hasil") != "EXECUTE":
        return {"status": "BELUM_EXECUTE"}
    d = c.s.get("deal", p["id"])
    v = simpan_versi(
        c, p["id"], susun_pjb(d | {"id": p["id"]}, p.get("syarat", {}), p.get("tambahan", []))
    )
    return {"status": "PJB_TERSIMPAN", "versi": v["versi"], "hash": v["hash"][:16]}


@m(56, ADMIN, True, {"id": "D1", "target": 10000, "terbaru": 8500, "ambang_persen": 10})
def hold_beda_pendapatan(c, p):
    target = positif(p["target"])
    beda = D(p["terbaru"]) - target
    persen = abs(beda) / target * 100
    if persen <= tak_negatif(p["ambang_persen"]):
        return {"status": "LANJUT", "selisih": U(beda)}
    h = c.s.get("hold", p["id"])
    if not h:
        h = {"bangun": c.now + 86400, "laporan": {"selisih_vs_patokan": U(beda)}}
        c.s.put("hold", p["id"], h)
        c.jadwal(56, p["id"], h["bangun"])
    return {"status": "HOLD_24H", "selisih": U(beda), "persen": U(persen), "bangun": h["bangun"]}


@m(57, MANAGER, False, {"id": "D1"})
def laporan_setelah_24j(c, p):
    h, d = c.s.get("hold", p["id"]), c.s.get("deal", p["id"])
    if not h or not d:
        return {"status": "TIDAK_ADA_HOLD"}
    if c.now < h["bangun"]:
        return {"status": "MASIH_HOLD", "sisa_jam": round((h["bangun"] - c.now) / 3600, 1)}
    return {
        "status": "MINTA_KEPUTUSAN",
        "rincian": laporan_laba(d),
        "selisih": h["laporan"]["selisih_vs_patokan"],
    }


@m(58, STAFF, True, {"id": "D1", "catatan": {"admin": "setuju", "manager": "margin tipis"}})
def kasus_simpang_siur(c, p):
    h = c.s.get("hold", p["id"])
    if not h:
        return {"status": "TIDAK_ADA_HOLD"}
    if disetujui(c, p["id"]):
        return {"status": "SUDAH_DIPUTUS"}
    if c.now < h["bangun"]:
        return {"status": "BELUM_24_JAM"}
    log = c.s.get("kasus", p["id"], [])
    log.append(
        {
            "ts": c.now,
            "deal": c.s.get("deal", p["id"]),
            "suara": [c.s.get(r, p["id"]) for r in ("suara13", "suara54")],
            "catatan": p["catatan"],
        }
    )
    c.s.put("kasus", p["id"], log)
    return {"status": "DICATAT", "jumlah_catatan": len(log)}


@m(
    59,
    MANAGER,
    False,
    MED | {"kondisi": "CONFLICTED", "nilai": 90000, "ambang_nilai": 50000, "jumlah_item": 12},
)
def ai_penengah_besar(c, p):
    if p["kondisi"] != "CONFLICTED" or (
        D(p["nilai"]) < D(p["ambang_nilai"]) and D(p["jumlah_item"]) < 10
    ):
        return {"status": "TIDAK_PERLU_MEDIASI"}
    r = mediasi(c, p, p["nilai"])
    for o in r["opsi"]:
        o["risiko_margin"] = "TIPIS" if D(o["harga"]) < D(p["harga_lantai"]) * D("1.03") else "AMAN"
    return r


def laba_risiko(x):
    return D(x["laba"]) * (1 - min(D(1), tak_negatif(x["risiko"])))


def _kompas_profit_dasar(c, p):
    u = sorted(p["pilihan"], key=lambda x: -laba_risiko(x))
    return {
        "status": "OK",
        "urutan": [{"id": x["id"], "laba_disesuaikan": U(laba_risiko(x))} for x in u],
    }


@m(
    60,
    VIEWER,
    False,
    {
        "pilihan": [
            {"id": "A", "laba": 1000, "risiko": 0.5},
            {"id": "B", "laba": 700, "risiko": 0.1},
        ]
    },
)
def kompas_profit(c, p):
    from vexra_v31_finansial import kompas_deal

    return kompas_deal(_kompas_profit_dasar, c, p)


@m(
    61,
    ADMIN,
    True,
    {"kapasitas": 100, "porsi_repeat": 0.7, "repeat": ["B1", "B2"], "baru": ["N1", "N2", "N3"]},
)
def marketing_dua_arah(c, p):
    """Kampanye retensi + akuisisi: izin wajib, jeda frekuensi, grup kontrol, antre ke outbox (template), ukur hasil."""
    p = O.rapikan(p)
    aksi = p.get("aksi", "susun")
    if aksi == "optin":  # bukti izin: siapa, dari mana, kapan
        if not str(p.get("sumber", "")).strip():
            return {"status": "SUMBER_IZIN_WAJIB"}
        c.s.put(
            "optin", p["tujuan"], {"sumber": str(p["sumber"])[:200], "oleh": c.actor, "ts": c.now}
        )
        c.s.put("optout", p["tujuan"], False)
        return {"status": "IZIN_TERCATAT"}
    #  atribusi: sekali per kampanye, dalam 14 hari
    if aksi == "konversi":
        n, nilai = 0, tak_negatif(p.get("nilai", 0))
        for k, v in c.s.items("mkt_anggota"):
            if v["tujuan"] == p["tujuan"] and not v["konversi"] and c.now - v["ts"] <= 14 * 86400:
                v.update(konversi=True, nilai=U(nilai))
                c.s.put("mkt_anggota", k, v)
                n += 1
        return {"status": "DICATAT" if n else "TIDAK_ADA_KAMPANYE_AKTIF", "kampanye": n}
    if aksi == "laporan":  # intention-to-treat: kirim vs kontrol
        g = {x: {"n": 0, "konversi": 0, "nilai": D(0)} for x in ("kirim", "kontrol")}
        for _, v in c.s.items("mkt_anggota"):
            if v["kampanye"] != p["kampanye"]:
                continue
            r = g[v["grup"]]
            r["n"] += 1
            r["konversi"] += v["konversi"]
            r["nilai"] += D(v.get("nilai", 0))
        k, t = g["kirim"], g["kontrol"]
        cukup = min(k["n"], t["n"]) >= 30
        angkat = U((D(k["konversi"]) / k["n"] - D(t["konversi"]) / t["n"]) * 100) if cukup else None
        return {
            "status": "OK" if cukup else "DATA_KURANG",
            "grup": {x: r | {"nilai": U(r["nilai"])} for x, r in g.items()},
            "angkat_poin": angkat,
        }
    if aksi != "susun":
        raise ValueError("aksi: susun/optin/konversi/laporan")
    kap, porsi = int(positif(p["kapasitas"])), tak_negatif(p["porsi_repeat"])
    if porsi > 1:
        raise ValueError("porsi 0..1")
    kontrol = tak_negatif(p.get("kontrol_persen", 10))
    if kontrol > 50:
        raise ValueError("kontrol_persen 0..50")
    jeda, nama = (
        float(tak_negatif(p.get("jeda_hari", 7))) * 86400,
        str(p.get("kampanye") or c.tanggal.isoformat()),
    )
    lewati = {}

    def layak(daftar):
        hasil = []
        for t in dict.fromkeys(map(str, daftar)):
            sebab = (
                "OPT_OUT"
                if c.s.get("optout", t)
                else "TANPA_IZIN"
                if not c.s.get("optin", t)
                else "SUDAH_DI_KAMPANYE"
                if c.s.get("mkt_anggota", f"{nama}|{t}")
                else "BARU_DIHUBUNGI"
                if c.now - c.s.get("mkt_terakhir", t, -1e12) < jeda
                else None
            )
            if sebab:
                lewati[sebab] = lewati.get(sebab, 0) + 1
            else:
                hasil.append(t)
        return hasil

    r, b = layak(p["repeat"]), layak([x for x in p["baru"] if x not in p["repeat"]])
    nr = min(len(r), int(kap * porsi))
    nb = min(len(b), kap - nr)
    nr = min(len(r), kap - nb)  # sisa jatah dipakai segmen lain
    r, b = r[:nr], b[:nb]
    antre, ditahan, tolak = 0, 0, None
    for segmen, daftar in (("repeat", r), ("baru", b)):
        tpl = p.get("template_" + segmen)
        for t in daftar:
            if not tpl:
                continue  # tanpa template disetujui: hanya rencana
            grup = "kontrol" if int(sidik([nama, t])[:8], 16) % 100 < kontrol else "kirim"
            if grup == "kirim":
                tolak = boleh_kirim(c, t, p.get("jam_lokal", 10), p.get("maks_harian", 50))
                if tolak:
                    break
                c.s.put(
                    "outbox",
                    f"mkt-{nama}-{t}",
                    {
                        "tujuan": t,
                        "teks": "",
                        "template": {"nama": tpl, "bahasa": p.get("bahasa", "id")},
                        "hari": c.tanggal.isoformat(),
                        "terkirim": False,
                    },
                )
                antre += 1
                c.s.put("mkt_terakhir", t, c.now)
            else:
                ditahan += 1
            c.s.put(
                "mkt_anggota",
                f"{nama}|{t}",
                {
                    "kampanye": nama,
                    "tujuan": t,
                    "segmen": segmen,
                    "grup": grup,
                    "ts": c.now,
                    "konversi": False,
                },
            )
    status = "DIJADWALKAN" if antre or ditahan else tolak or "RENCANA_SAJA"
    return {
        "status": status,
        "kampanye": nama,
        "antre": antre,
        "kontrol": ditahan,
        "dilewati": lewati,
        "berhenti": tolak,
        "repeat_retention_job": r,
        "opportunity_hunter_job": b,
    }


@m(
    62,
    ADMIN,
    False,
    {
        "tender": [
            {
                "id": "X",
                "tujuan": "ID",
                "faktor": {"produk": 1, "rute": 1, "tenggat": 0.5, "margin": 0.8, "syarat": 1},
                "nilai": 20000,
                "biaya": 15000,
                "ongkir": 800,
                "kemasan": 200,
            }
        ],
        "asal": "MY",
        "min_skor": 60,
    },
)
def pemburu_tender(c, p):
    rute = {(r["asal"], r["tujuan"]) for _, r in c.s.items("rute")}
    lolos, gugur = [], []
    for t in p["tender"]:
        laba = D(t["nilai"]) - D(t["biaya"]) - D(t["ongkir"]) - D(t["kemasan"])
        skor = fit(c, t["faktor"])
        sebab = (
            "RUTE_BELUM_ADA"
            if (p["asal"], t["tujuan"]) not in rute
            else "RUGI"
            if laba <= 0
            else "SKOR_RENDAH"
            if skor < D(p["min_skor"])
            else None
        )
        if sebab:
            gugur.append({"id": t["id"], "sebab": sebab})
        else:
            lolos.append({"id": t["id"], "skor": U(skor), "laba": U(laba)})
    return {
        "status": "OK" if lolos else "TIDAK_ADA_YANG_LOLOS",
        "lolos": sorted(lolos, key=lambda x: -D(x["laba"])),
        "gugur": gugur,
    }

