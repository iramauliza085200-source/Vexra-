"""Modul 63-88: kecerdasan (G), korporasi (H), perluasan (I)."""

import os
from vexra_v31_dasar import *
import vexra_v31_outbox as O
from vexra_v31_ab import pagar, PAGAR, pemecah, laporan_laba
from vexra_v31_cd import disetujui


@m(63, STAFF, True, {"lapis": "jangka_panjang", "kunci": "buyer:B1", "nilai": {"suka": "bayar DP"}})
def memori_konteks(c, p):
    if p["lapis"] not in ("jangka_pendek", "deal", "jangka_panjang"):
        raise ValueError("lapis tidak dikenal")
    ns = "memori_" + p["lapis"]
    if "nilai" in p:
        c.s.put(
            ns,
            p["kunci"],
            {"v": p["nilai"], "exp": c.now + 86400 if p["lapis"] == "jangka_pendek" else None},
        )
    v = c.s.get(ns, p["kunci"])
    if not v or (v["exp"] and v["exp"] < c.now):
        return {"status": "KOSONG"}
    return {"status": "OK", "nilai": v["v"]}


def _guardrail_dasar(c, p):
    import re

    margin, _, langgar = pagar(p)
    angka = {D(x) for x in re.findall(r"\d+(?:\.\d+)?", p.get("teks_llm", ""))}
    ditawar = set()  # angka yang jelas disebut sebagai harga, serendah apa pun
    for x in re.findall(
        r"(?:\b(?:rp|rm|usd|idr|myr|harga|seharga)\b\.?|[$@])\s*(\d[\d.,]*)",
        p.get("teks_llm", ""),
        re.I,
    ):
        x = x.rstrip(".,")
        ribuan = re.fullmatch(r"\d{1,3}([.,]\d{3})+", x)
        ditawar.add(D(re.sub(r"[.,]", "", x) if ribuan else x.replace(",", ".")))
    angka = {a for a in angka if D(p["biaya"]) / 2 < a} | ditawar
    liar = sorted(str(a) for a in angka if a < D(p["harga_min"]))
    if liar:
        langgar.append("LLM_MENYEBUT_HARGA_DI_BAWAH_BATAS")
    return {
        "status": "DIBLOKIR" if langgar else "LOLOS",
        "pelanggaran": langgar,
        "angka_bermasalah": liar,
    }


@m(64, STAFF, False, PAGAR | {"teks_llm": "Kami bisa jual di harga 100."})
def guardrail(c, p):
    from vexra_v31_pro import pro_guardrail

    return pro_guardrail(c, p, _guardrail_dasar)


@m(
    65,
    STAFF,
    False,
    {
        "data": {"ongkir": 100, "kurs": 3.5},
        "wajib": ["ongkir", "kurs", "rute"],
        "mutu": {"ongkir": 0.9, "kurs": 0.8},
        "ambang": 0.6,
    },
)
def skor_keyakinan(c, p):
    wajib = p["wajib"]
    if not wajib:
        raise ValueError("wajib kosong")
    y = sum(
        min(D(1), tak_negatif(p["mutu"].get(k, 0))) for k in wajib if p["data"].get(k) is not None
    ) / len(wajib)
    kurang = [k for k in wajib if p["data"].get(k) is None]
    return {
        "status": "NEED_CLARIFICATION" if y < D(p["ambang"]) else "CUKUP_YAKIN",
        "keyakinan": U(y),
        "tanyakan": kurang,
    }


@m(
    66,
    STAFF,
    False,
    {
        "data": [{"nama": "ongkir", "diambil": 0, "ttl_jam": 24, "lama": 100, "baru": 112}],
        "toleransi_persen": 5,
    },
)
def data_basi(c, p):
    hasil = []
    for x in p["data"]:
        basi = c.now - float(x["diambil"]) > float(x["ttl_jam"]) * 3600
        geser = abs(D(x["baru"]) - D(x["lama"])) / positif(x["lama"]) * 100
        if basi or geser > D(p["toleransi_persen"]):
            hasil.append({"nama": x["nama"], "basi": basi, "geser_persen": U(geser)})
    return {"status": "HITUNG_ULANG" if hasil else "SEGAR", "masalah": hasil}


PRIO = {"HOLD_WAKE": 1, "EXECUTE": 2, "REPEAT": 3, "HUNTER": 4}


def antre(c, nama, data, prio):
    seq = c.s.get("sistem", "seq", 0) + 1
    c.s.put("sistem", "seq", seq)
    c.s.put(
        nama, f"{seq:09d}", {"prio": prio, "data": data, "coba": 0, "siap": c.now, "selesai": False}
    )
    return f"{seq:09d}"


def ambil(c, nama):
    siap = sorted(
        (v["prio"], k, v) for k, v in c.s.items(nama) if not v["selesai"] and v["siap"] <= c.now
    )
    return (siap[0][1], siap[0][2]) if siap else (None, None)


def gagal(c, nama, kunci, maks):
    v = c.s.get(nama, kunci)
    v["coba"] += 1
    if v["coba"] >= maks:
        v["selesai"] = True
        c.s.put("dlq", f"{nama}:{kunci}", v)
        status = "DEAD_LETTER"
    else:
        v["siap"] = c.now + 2 ** v["coba"] * 30
        status = "ULANGI_NANTI"
    c.s.put(nama, kunci, v)
    return status


@m(67, STAFF, True, {"aksi": "masuk", "jenis": "EXECUTE", "data": {"deal": "D1"}, "batas": 1000})
def antrean_prioritas(c, p):
    if p["aksi"] == "masuk":
        if sum(1 for _, v in c.s.items("antrean") if not v["selesai"]) >= int(p["batas"]):
            return {"status": "BACKPRESSURE"}
        return {"status": "ANTRE", "id": antre(c, "antrean", p["data"], PRIO[p["jenis"]])}
    if p["aksi"] == "ambil":
        k, v = ambil(c, "antrean")
        if not k:
            return {"status": "KOSONG"}
        v["siap"] = c.now + 300
        c.s.put("antrean", k, v)
        return {"status": "DIAMBIL", "id": k, "data": v["data"]}  # sewa 5 menit
    if p["aksi"] == "selesai":
        v = c.s.get("antrean", p["id"])
        v["selesai"] = True
        c.s.put("antrean", p["id"], v)
        return {"status": "SELESAI"}
    if p["aksi"] == "gagal":
        return {"status": gagal(c, "antrean", p["id"], 5)}
    raise ValueError("aksi: masuk/ambil/selesai/gagal")


SKEMA = {"deal_id": str, "currency": str, "amount": str, "risk_score": (int, float), "status": str}


@m(
    68,
    VIEWER,
    False,
    {
        "event": {
            "deal_id": "D1",
            "currency": "MYR",
            "amount": "100.00",
            "risk_score": 0.2,
            "status": "BARU",
        }
    },
)
def kontrak_event(c, p):
    e = p["event"]
    salah = [k for k, t in SKEMA.items() if not isinstance(e.get(k), t)]
    if "amount" not in salah:
        try:
            D(e["amount"])
        except Exception:
            salah.append("amount")
    return {"status": "DITOLAK_SKEMA" if salah else "SAH", "field_salah": salah}


@m(
    69,
    MANAGER,
    True,
    {"deal": "D1", "proyeksi_laba": 2800, "realisasi_laba": 2500, "klaim": False, "repeat": True},
)
def evaluasi_pasca(c, p):
    pr, re_ = D(p["proyeksi_laba"]), D(p["realisasi_laba"])
    c.s.put(
        "evaluasi",
        p["deal"],
        {
            "proyeksi": U(pr),
            "realisasi": U(re_),
            "klaim": bool(p["klaim"]),
            "repeat": bool(p["repeat"]),
        },
    )
    semua = [v for _, v in c.s.items("evaluasi")]
    bias = sum(D(v["realisasi"]) - D(v["proyeksi"]) for v in semua) / len(semua)
    return {
        "status": "MELESET" if abs(re_ - pr) > abs(pr) / 10 else "SESUAI",
        "selisih": U(re_ - pr),
        "bias_rata": U(bias),
        "sampel": len(semua),
    }


@m(
    70,
    ADMIN,
    True,
    {"tugas": "hunter", "token": 1500, "batas_token": 20000, "panggilan": 1, "batas_panggilan": 50},
)
def anggaran_ai(c, p):
    k = f"{p['tugas']}|{c.tanggal.isoformat()}"
    v = c.s.get("anggaran", k, {"token": 0, "panggilan": 0})
    batas = c.s.get("sistem", "batas_ai", {"token": 20000, "panggilan": 50})
    if p.get("atur"):
        if c.role != "OWNER":
            return {"status": "HANYA_OWNER"}
        batas = {
            "token": int(positif(p["batas_token"])),
            "panggilan": int(positif(p["batas_panggilan"])),
        }
        c.s.put("sistem", "batas_ai", batas)
    #  permintaan hanya boleh memperketat
    maks_t = min(batas["token"], int(p.get("batas_token", batas["token"])))
    maks_n = min(batas["panggilan"], int(p.get("batas_panggilan", batas["panggilan"])))
    t, n = (
        v["token"] + int(tak_negatif(p["token"])),
        v["panggilan"] + int(tak_negatif(p["panggilan"])),
    )
    if t > maks_t or n > maks_n:
        return {"status": "PAKAI_ATURAN_RINGAN", "terpakai": v}
    c.s.put("anggaran", k, {"token": t, "panggilan": n})
    return {"status": "BOLEH", "terpakai": {"token": t, "panggilan": n}}


@m(
    71,
    OWNER,
    False,
    {
        "mode": "staging",
        "db": "vexra_staging",
        "db_produksi": "vexra",
        "tujuan": "+60111111111",
        "nomor_uji": ["+60111111111"],
    },
)
def pisah_lingkungan(c, p):
    if p.get("aksi") == "periksa":
        salah = O.periksa_lingkungan()
        return {"status": "DITOLAK_BERCAMPUR" if salah else "AMAN", "masalah": salah}
    salah = []
    if p["mode"] not in ("sandbox", "staging", "live"):
        raise ValueError("mode tidak dikenal")
    if p["mode"] != "live":
        if p["db"] == p["db_produksi"]:
            salah.append("memakai DB produksi")
        if p["tujuan"] not in p["nomor_uji"]:
            salah.append("tujuan bukan nomor uji")
    return {"status": "DITOLAK_BERCAMPUR" if salah else "AMAN", "masalah": salah}


BUTUH = {
    "eksekusi": ["db", "stok", "tarif"],
    "pencatatan": ["db"],
    "notifikasi": ["db", "wa"],
    "riset": ["db", "llm"],
}


@m(72, VIEWER, False, {"mati": ["wa", "tarif"]})
def degradasi_anggun(c, p):
    if p.get("aksi") in ("lapor", "reset"):
        if LEVEL[c.role] < ADMIN:
            return {"status": "HANYA_ADMIN"}
        sukses = True if p["aksi"] == "reset" else p["sukses"]
        if not isinstance(sukses, bool):
            raise ValueError("sukses: true/false")
        return {"status": O.lapor(c, p["layanan"], sukses)}
    mati, sekring = set(p.get("mati", [])), {}
    if p.get("periksa"):  # kondisi nyata, bukan isian
        try:
            c.s.put("sistem", "detak", c.now)
            if c.s.get("sistem", "detak") != c.now:
                mati.add("db")
        except Exception:
            mati.add("db")
        if not c.ask:
            mati.add("llm")
        if not (os.getenv("WA_ACCESS_TOKEN") and os.getenv("WA_PHONE_NUMBER_ID")):
            mati.add("wa")
    for nama in {n for v in BUTUH.values() for n in v}:
        keadaan = O.sekring(c, nama)[0]
        if keadaan != "TERTUTUP":
            sekring[nama] = keadaan
        if keadaan == "TERBUKA":
            mati.add(nama)
    hidup = sorted(k for k, v in BUTUH.items() if not mati & set(v))
    return {
        "status": "NORMAL" if len(hidup) == len(BUTUH) else "TERDEGRADASI",
        "jalan": hidup,
        "ditahan": sorted(set(BUTUH) - set(hidup)),
        "mati": sorted(mati),
        "sekring": sekring,
    }


@m(
    73,
    MANAGER,
    False,
    {
        "pokok": 3000,
        "jam_lembur": 10,
        "tarif_lembur": 20,
        "hari_absen": 1,
        "hari_kerja": 26,
        "tunjangan": 200,
        "komisi": 100,
        "potongan_persen": {"EPF": 11},
    },
)
def payroll(c, p):
    pokok = positif(p["pokok"])
    absen = pokok / positif(p["hari_kerja"]) * tak_negatif(p["hari_absen"])
    kotor = (
        pokok
        + tak_negatif(p["jam_lembur"]) * tak_negatif(p["tarif_lembur"])
        + tak_negatif(p["tunjangan"])
        + tak_negatif(p["komisi"])
        - absen
    )
    potong = {k: D(U(pokok * tak_negatif(v) / 100)) for k, v in p["potongan_persen"].items()}
    return {
        "status": "DIHITUNG",
        "kotor": U(kotor),
        "potongan": {k: U(v) for k, v in potong.items()},
        "bersih": U(D(U(kotor)) - sum(potong.values())),
        "catatan": "tarif potongan resmi wajib diperiksa akuntan",
    }


@m(
    74,
    MANAGER,
    False,
    {
        "staf": "Ani",
        "kontrak_berakhir": "2099-01-01",
        "cuti_hak": 14,
        "cuti_terpakai": 3,
        "cuti_diminta": 2,
        "jam_minggu": 44,
        "batas_jam": 45,
    },
)
def kepatuhan_kerja(c, p):
    m_ = []
    sisa = (hari(p["kontrak_berakhir"]) - c.tanggal).days
    if sisa < 0:
        m_.append("KONTRAK_HABIS")
    elif sisa <= 60:
        m_.append("KONTRAK_SEGERA_HABIS")
    saldo_cuti = D(p["cuti_hak"]) - D(p["cuti_terpakai"])
    if D(p["cuti_diminta"]) > saldo_cuti:
        m_.append("CUTI_TIDAK_CUKUP")
    if D(p["jam_minggu"]) > D(p["batas_jam"]):
        m_.append("JAM_BERLEBIH")
    return {"status": "PELANGGARAN" if m_ else "PATUH", "masalah": m_, "saldo_cuti": U(saldo_cuti)}


@m(
    75,
    OWNER,
    True,
    {"company": "HQ", "cabang": "KL", "gudang": "G1", "pendapatan": 5000, "biaya": 3000},
)
def multi_perusahaan(c, p):
    c.s.put(
        "unit",
        f"{p['company']}/{p['cabang']}/{p['gudang']}",
        {"pendapatan": U(p["pendapatan"]), "biaya": U(p["biaya"])},
    )
    k = {}
    for key, v in c.s.items("unit"):
        co = key.split("/")[0]
        k[co] = k.get(co, D(0)) + D(v["pendapatan"]) - D(v["biaya"])
    return {
        "status": "OK",
        "laba_per_company": {a: U(b) for a, b in k.items()},
        "konsolidasi": U(sum(k.values())),
    }


def tingkat(nilai, risiko):
    if D(nilai) >= 100000 or D(risiko) >= D("0.7"):
        return OWNER
    if D(nilai) >= 10000 or D(risiko) >= D("0.4"):
        return MANAGER
    return ADMIN


@m(76, ADMIN, True, {"id": "APR-1", "nilai": 5000, "risiko": 0.1})
def matriks_otorisasi(c, p):
    v = c.s.get("otorisasi", p["id"])
    if not v:
        v = {
            "butuh": tingkat(p["nilai"], p["risiko"]),
            "nilai": U(p["nilai"]),
            "oleh": None,
            "pengaju": c.actor,
        }
    elif D(v["nilai"]) != D(U(p["nilai"])):
        return {"status": "NILAI_BERUBAH_AJUKAN_BARU"}
    nama = {ADMIN: "ADMIN", MANAGER: "MANAGER", OWNER: "OWNER"}[v["butuh"]]
    #  risiko naik = syarat ikut naik
    v["butuh"] = max(v["butuh"], tingkat(p["nilai"], p["risiko"]))
    if v["oleh"] is None and LEVEL[c.role] >= v["butuh"] and c.actor != v.get("pengaju"):
        v["oleh"] = c.actor
    c.s.put("otorisasi", p["id"], v)
    return {"status": "DISETUJUI" if v["oleh"] else "MENUNGGU_" + nama, "level_wajib": nama}


@m(
    77,
    ADMIN,
    False,
    {
        "limit": 20000,
        "pesanan_baru": 3000,
        "tagihan": [{"jumlah": 5000, "jatuh_tempo": "2099-01-01"}],
    },
)
def piutang(c, p):
    ember = {"belum": D(0), "1-30": D(0), "31-60": D(0), ">60": D(0)}
    for t in p["tagihan"]:
        lewat = (c.tanggal - hari(t["jatuh_tempo"])).days
        ember[
            "belum" if lewat <= 0 else "1-30" if lewat <= 30 else "31-60" if lewat <= 60 else ">60"
        ] += tak_negatif(t["jumlah"])
    total = sum(ember.values())
    status = (
        "BLOKIR_MENUNGGAK"
        if total - ember["belum"] > 0
        else "BLOKIR_PLAFON"
        if total + positif(p["pesanan_baru"]) > positif(p["limit"])
        else "BOLEH"
    )
    return {
        "status": status,
        "total_piutang": U(total),
        "umur": {k: U(v) for k, v in ember.items()},
    }


PETA = {
    "jual": ("Piutang", "Pendapatan"),
    "terima": ("Bank", "Piutang"),
    "beli_stok": ("Persediaan", "Utang"),
    "bayar_utang": ("Utang", "Bank"),
    "hpp": ("HPP", "Persediaan"),
    "ongkir": ("Ongkir", "Bank"),
    "kemasan": ("Kemasan", "Bank"),
    "komisi": ("Komisi", "UtangKomisi"),
}


@m(78, ADMIN, True, {"ref": "EV-1", "peristiwa": "terima", "jumlah": 10000, "deal": "D1"})
def jurnal_korporasi(c, p):
    d, k = PETA[p["peristiwa"]]
    status = posting(c, p["ref"], [[d, "D", p["jumlah"]], [k, "K", p["jumlah"]]], p.get("deal"))
    s = saldo(c)
    return {"status": status, "saldo": s, "neraca_seimbang": sum(D(v) for v in s.values()) == 0}


@m(
    79,
    MANAGER,
    False,
    {
        "staf": "Ani",
        "respons_menit": 20,
        "sla_menit": 30,
        "kirim_tepat": 48,
        "kirim_total": 50,
        "salah_dokumen": 1,
        "target": 100000,
        "capaian": 90000,
    },
)
def kpi_sla(c, p):
    n = positif(p["kirim_total"])
    skor = (
        min(D(1), positif(p["sla_menit"]) / positif(p["respons_menit"])) * 25
        + min(D(1), tak_negatif(p["kirim_tepat"]) / n) * 35
        + max(D(0), 1 - tak_negatif(p["salah_dokumen"]) / n * 5) * 20
        + min(D(1), tak_negatif(p["capaian"]) / positif(p["target"])) * 20
    )
    return {"status": "MEMENUHI" if skor >= 80 else "PERLU_PEMBINAAN", "skor": U(skor)}


RUANG_CADANG = ("jurnal", "mutasi", "deal", "kontrak", "order", "invois")


@m(80, OWNER, False, {})
def cadangan(c, p):
    """Snapshot bertanda-tangan + uji pulih di memori. ENKRIPSI dan penyimpanan di lokasi lain harus disiapkan di server."""
    if not c.kunci:
        return {"status": "KUNCI_BELUM_DIATUR"}
    snap = {ns: c.s.items(ns) for ns in RUANG_CADANG}
    teks = json.dumps(snap, sort_keys=True)
    tanda = hmac.new(c.kunci, teks.encode(), hashlib.sha256).hexdigest()
    pulih = Memori()
    for ns, isi in json.loads(teks).items():
        for k, v in isi:
            pulih.put(ns, k, v)
    cocok = all(
        json.dumps(pulih.items(ns), sort_keys=True) == json.dumps(c.s.items(ns), sort_keys=True)
        for ns in RUANG_CADANG
    )
    folder, berkas = os.environ.get("VEXRA_BACKUP_DIR"), None
    #  simpan sungguhan: tulis atomik, baca ulang, cocokkan tanda
    if cocok and folder:
        os.makedirs(folder, exist_ok=True)
        berkas = os.path.join(folder, f"vexra-{int(c.now)}-{tanda[:12]}.json")
        with open(berkas + ".tmp", "w", encoding="utf-8") as f:
            f.write(teks)
            f.flush()
            os.fsync(f.fileno())
        os.replace(berkas + ".tmp", berkas)
        with open(berkas, encoding="utf-8") as f:
            cocok = hmac.compare_digest(
                hmac.new(c.kunci, f.read().encode(), hashlib.sha256).hexdigest(), tanda
            )
    return {
        "status": "UJI_PULIH_LULUS" if cocok else "UJI_PULIH_GAGAL",
        "berkas": berkas,
        "ukuran_byte": len(teks),
        "tanda": tanda[:32],
        "terenkripsi": False,
    }


@m(
    81,
    ADMIN,
    True,
    {
        "aksi": "terima",
        "po": "PO-1",
        "sku": "KAIN",
        "qty": 40,
        "penawaran": [
            {"nama": "S1", "harga": 60, "moq": 20, "lead": 14},
            {"nama": "S2", "harga": 58, "moq": 100, "lead": 10},
        ],
    },
)
def procurement(c, p):
    po = c.s.get("po", p["po"])
    if not po:
        qty = positif(p["qty"])
        cocok = [s for s in p["penawaran"] if D(s["moq"]) <= qty]
        if not cocok:
            return {"status": "TIDAK_ADA_PEMASOK"}
        s = min(cocok, key=lambda x: (D(x["harga"]), D(x["lead"])))
        po = {
            "pemasok": s["nama"],
            "sku": p["sku"],
            "qty": str(qty),
            "harga": str(positif(s["harga"])),
            "diterima": False,
        }
        c.s.put("po", p["po"], po)
    if p["aksi"] == "pesan":
        return {"status": "PO_DIBUAT", "pemasok": po["pemasok"]}
    if p["aksi"] != "terima":
        raise ValueError("aksi: pesan/terima")
    if po["diterima"]:
        return {"status": "SUDAH_DITERIMA"}
    total = U(D(po["qty"]) * D(po["harga"]))
    if (
        mutasi_masuk(c, p["po"], po) != "TERCATAT"
        or posting(c, f"GRN-{p['po']}", [["Persediaan", "D", total], ["Utang", "K", total]])
        != "DIPOSTING"
    ):
        raise ValueError("penerimaan bentrok")
    po["diterima"] = True
    c.s.put("po", p["po"], po)
    return {"status": "DITERIMA", "pemasok": po["pemasok"], "nilai": total}


def mutasi_masuk(c, nomor, po):
    from vexra_v31_cd import mutasi

    return mutasi(c, f"GRN-{nomor}", po["sku"], "IN", po["qty"])


@m(
    82,
    ADMIN,
    True,
    {
        "aset": "M1",
        "harga": 12000,
        "sisa": 2000,
        "umur_bulan": 60,
        "periode": "2026-12",
        "servis_terakhir": "2026-01-01",
        "interval_hari": 180,
    },
)
def aset_tetap(c, p):
    susut = (positif(p["harga"]) - tak_negatif(p["sisa"])) / positif(p["umur_bulan"])
    sudah = sum(
        D(j["baris"][0][2]) for k, j in c.s.items("jurnal") if k.startswith(f"SUSUT-{p['aset']}-")
    )
    susut = min(susut, D(p["harga"]) - D(p["sisa"]) - sudah)
    status = (
        posting(
            c,
            f"SUSUT-{p['aset']}-{p['periode']}",
            [["Penyusutan", "D", U(susut)], ["AkumulasiPenyusutan", "K", U(susut)]],
        )
        if susut > 0
        else "HABIS_DISUSUTKAN"
    )
    servis = hari(p["servis_terakhir"]) + timedelta(days=int(p["interval_hari"]))
    return {
        "status": status,
        "penyusutan": U(max(susut, D(0))),
        "servis_berikut": servis.isoformat(),
        "servis_terlambat": c.tanggal > servis,
    }


@m(83, VIEWER, False, {"order": "SO-1", "buyer": "PT Maju"})
def portal_buyer(c, p):
    o = c.s.get("order", p["order"])
    if not o or o["buyer"] != p["buyer"]:
        return {"status": "TIDAK_DITEMUKAN"}  # buyer lain tidak boleh tahu
    inv = c.s.get("invois", f"INV-{p['order']}")
    return {
        "status": o["status"],
        "total": o["total"],
        "pembayaran": c.s.get("bayar", p["order"], {}).get("state", "PENDING_PAYMENT"),
        "resi": o["kirim"]["resi"],
        "invois": inv["total"] if inv else None,
    }


def _retur_klaim_dasar(c, p):
    if c.s.get("klaim", p["klaim"]):
        return {"status": "SUDAH_DIPROSES"}
    if not c.s.get("order", p["order"]):
        return {"status": "ORDER_TIDAK_ADA"}
    if not {"video", "foto"} <= set(p["bukti"]) or D(p["hari_sejak_terima"]) > 3:
        hasil = "DITOLAK_SYARAT_PJB"
    else:
        from vexra_v31_cd import mutasi

        qty = positif(p["qty_rusak"])
        hasil = {"ganti": "GANTI_BARANG", "potong": "POTONG_TAGIHAN", "tolak": "DITOLAK"}[
            p["keputusan"]
        ]
        if hasil == "GANTI_BARANG" and mutasi(c, p["klaim"], p["sku"], "OUT", qty) != "TERCATAT":
            return {"status": "STOK_KURANG"}
        if hasil == "POTONG_TAGIHAN":
            posting(
                c,
                p["klaim"],
                [
                    ["Pendapatan:retur", "D", U(qty * positif(p["harga"]))],
                    ["Piutang", "K", U(qty * D(p["harga"]))],
                ],
                p["order"],
            )
    c.s.put("klaim", p["klaim"], {"order": p["order"], "hasil": hasil, "ts": c.now})
    return {"status": hasil}


@m(
    84,
    MANAGER,
    True,
    {
        "klaim": "KL-1",
        "order": "SO-1",
        "sku": "KAIN",
        "qty_rusak": 1,
        "harga": 100,
        "bukti": ["video", "foto"],
        "hari_sejak_terima": 2,
        "keputusan": "ganti",
    },
)
def retur_klaim(c, p):
    from vexra_v31_pro import pro_retur_klaim

    return pro_retur_klaim(c, p, _retur_klaim_dasar)


@m(
    85,
    ADMIN,
    True,
    {
        "dokumen": {"id": "IZIN-1", "berakhir": "2027-01-01", "pj": "Ali"},
        "risiko": {"id": "R1", "peluang": 3, "dampak": 4, "pj": "Ali", "mitigasi": "asuransi"},
        "ingatkan_hari": 30,
    },
)
def pusat_kepatuhan(c, p):
    if p.get("dokumen"):
        hari(p["dokumen"]["berakhir"])
        c.s.put("dokumen", p["dokumen"]["id"], p["dokumen"])
    if p.get("risiko"):
        r = p["risiko"]
        if not (
            1 <= int(r["peluang"]) <= 5
            and 1 <= int(r["dampak"]) <= 5
            and r.get("pj")
            and r.get("mitigasi")
        ):
            raise ValueError("risiko: peluang/dampak 1..5, pj dan mitigasi wajib")
        c.s.put("risiko", r["id"], r | {"skor": int(r["peluang"]) * int(r["dampak"])})
    segera = [
        k
        for k, v in c.s.items("dokumen")
        if (hari(v["berakhir"]) - c.tanggal).days <= int(p.get("ingatkan_hari", 30))
    ]
    return {
        "status": "ADA_YANG_SEGERA_HABIS" if segera else "AMAN",
        "segera": segera,
        "risiko_tinggi": [k for k, v in c.s.items("risiko") if v["skor"] >= 12],
    }


@m(86, ADMIN, True, {"aksi": "keluar", "tujuan": "akuntansi", "data": {"x": 1}})
def gerbang_integrasi(c, p):
    if p["aksi"] == "keluar":
        return {"status": "ANTRE", "id": antre_w(c, p["tujuan"], p["data"])}
    if p["aksi"] == "gagal":
        return {"status": gagal(c, "webhook", p["id"], 3)}
    if p["aksi"] == "masuk":
        if not c.kunci:
            return {"status": "KUNCI_BELUM_DIATUR"}
        if abs(c.now - float(p["ts"])) > 300 or not hmac.compare_digest(
            hmac.new(c.kunci, f"{int(p['ts'])}.{p['badan']}".encode(), hashlib.sha256).hexdigest(),
            str(p["tanda"]),
        ):
            return {"status": "TANDA_TANGAN_SALAH"}
        if c.s.get("webhook_masuk", p["tanda"]):
            return {"status": "DUPLIKAT_DIABAIKAN"}
        c.s.put("webhook_masuk", p["tanda"], p["badan"])
        return {"status": "DITERIMA"}
    raise ValueError("aksi: keluar/masuk/gagal")


def antre_w(c, tujuan, data):
    return antre(c, "webhook", {"tujuan": tujuan, "data": data}, 3)


@m(
    87,
    MANAGER,
    False,
    {
        "kas": 20000,
        "arus": [
            {"hari": 10, "jumlah": 15000, "peluang": 0.9},
            {"hari": 5, "jumlah": -18000, "peluang": 1},
            {"hari": 40, "jumlah": -25000, "peluang": 1},
        ],
    },
)
def prediksi_kas(c, p):
    sk = {"optimis": (D("1.1"), D("0.95")), "dasar": (D(1), D(1)), "ketat": (D("0.7"), D("1.1"))}
    hasil = {}
    for nama, (masuk, keluar) in sk.items():
        kas = D(p["kas"])
        rendah = kas
        kapan = 0
        for a in sorted(p["arus"], key=lambda x: (x["hari"], D(x["jumlah"]))):
            j = D(a["jumlah"])
            peluang = min(D(1), tak_negatif(a.get("peluang", 1)))
            kas += min(D(1), peluang * masuk) * j if j > 0 else j * keluar
            if kas < rendah:
                rendah, kapan = kas, a["hari"]
        hasil[nama] = {"akhir": U(kas), "terendah": U(rendah), "hari": kapan}
    return {
        "status": "KAS_MINUS" if D(hasil["ketat"]["terendah"]) < 0 else "AMAN",
        "skenario": hasil,
    }


@m(88, MANAGER, False, {})
def paket_audit(c, p):
    isi = {
        "saldo": saldo(c),
        "jurnal": c.s.items("jurnal"),
        "kontrak": [[k, [[x["versi"], x["hash"]] for x in v]] for k, v in c.s.items("kontrak")],
        "keputusan": c.s.items("suara54") + c.s.items("suara13"),
        "risiko": c.s.items("risiko"),
    }
    return {
        "status": "SIAP" if c.rantai() else "RANTAI_RUSAK",
        "sidik_paket": sidik(isi),
        "paket": isi,
    }

