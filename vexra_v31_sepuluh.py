"""VEXRA SEPULUH: 10 mesin hitung. Hanya stdlib + merkle/hantu. Hanya MENGUSULKAN, tidak mengirim atau memindahkan uang.
Dasar: Merkle RFC 6962, HMAC RFC 2104, skor Wilson (1927), nilai kini ekspektasi (PD x LGD).
Tes: python vexra_v31_sepuluh.py ; ujung ke ujung: python test_sepuluh.py"""

import hashlib
import hmac
import json
from decimal import Decimal as D

from vexra_v31_hantu import km, wilson
from vexra_v31_merkle import akar


def _b(x) -> bytes:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=str).encode()


#  1 PASPOR REKAM JEJAK: janji disegel sebelum hasil ada. garam = secrets.token_hex(16)
def segel(janji: dict, garam: str) -> str:
    return hashlib.sha256(_b([janji, garam])).hexdigest()


def paspor(catatan, sekarang):
    """catatan: {segel, janji{tenggat}, garam, tepat: True/False/None}. Lewat tenggat tanpa hasil = gagal (anti pilih-pilih)."""
    n = s = 0
    for c in catatan:
        if segel(c["janji"], c["garam"]) != c["segel"]:
            raise ValueError("janji diubah setelah disegel")
        if c["tepat"] is None and sekarang <= c["janji"]["tenggat"]:
            continue
        n += 1
        s += c["tepat"] is True
    #  akar ini yang dikirim ke saksi luar; tanpa saksi, catatan masih bisa dihapus
    return {"n": n, "tepat": s, "batas_bawah": wilson(s, n), "akar": akar([c["segel"].encode() for c in catatan]).hex()}


#  2 FRAUD FISIKA. Acuan: Hapag-Lloyd Container Specification (20ft: 32,8 m3, payload 27.780 kg); batas diberi toleransi
#  ke atas agar tidak salah tuduh. KMH adalah ASUMSI batas wajar. Pelat CSC unit asli tetap penentu.
KONTAINER = {"20ft": (33.5, 28300), "40ft": (68.0, 28900), "40hc": (76.5, 28900)}  # m3, kg
KMH = {"laut": 46, "darat": 100, "udara": 950}


def fraud_fisika(kg, m3, tipe, jumlah, asal, tujuan, jam, moda):
    if min(kg, m3, jumlah, jam) <= 0:
        raise ValueError("angka harus > 0")
    v, p = KONTAINER[tipe]
    salah = []
    if m3 > v * jumlah:
        salah.append("volume melebihi kontainer")
    if kg > p * jumlah:
        salah.append("berat melebihi payload")
    if km(asal, tujuan) / jam > KMH[moda]:  # garis lurus = jarak paling pendek
        salah.append("waktu tempuh mustahil")
    return salah


#  3 NILAI WAKTU KAS: nilai hari ini dari piutang yang belum pasti
def nilai_kini(jumlah, hari, pd, lgd, bunga):
    if not (0 <= pd <= 1 and 0 <= lgd <= 1 and hari >= 0 and bunga > -1):
        raise ValueError("input di luar batas")
    return jumlah * (1 - pd * lgd) / (1 + bunga) ** (hari / 365)


#  4 PEMUTUS UTANG MELINGKAR: satu mata uang; wajib persetujuan semua pihak (novasi)
def netting(utang):
    """utang: [(pembayar, penerima, jumlah)] -> daftar transfer yang jauh lebih sedikit."""
    net = {}
    for a, b, n in utang:
        n = D(str(n))
        if n <= 0:
            raise ValueError("jumlah harus > 0")
        net[a] = net.get(a, D(0)) - n
        net[b] = net.get(b, D(0)) + n
    bayar = sorted([-v, k] for k, v in net.items() if v < 0)
    terima = sorted([v, k] for k, v in net.items() if v > 0)
    hasil = []
    while bayar and terima:
        x = min(bayar[-1][0], terima[-1][0])
        hasil.append((bayar[-1][1], terima[-1][1], x))
        for sisi in (bayar, terima):
            sisi[-1][0] -= x
            if not sisi[-1][0]:
                sisi.pop()
    return hasil


#  5 HARGA DISKON BAYAR DINI: biaya tahunan diskon; ambil dana lain bila bunganya lebih murah
def biaya_diskon(diskon, hari_dipercepat):
    if not (0 < diskon < 1 and hari_dipercepat > 0):
        raise ValueError("diskon 0..1, hari > 0")
    return diskon / (1 - diskon) * 365 / hari_dipercepat


#  6 TITIK RAPUH: pemasok yang bila hilang membuat SKU tidak punya sumber
def titik_rapuh(pasok):
    """pasok: {sku: [pemasok]}"""
    r = {}
    for sku, p in pasok.items():
        if len(set(p)) == 1:
            r.setdefault(p[0], []).append(sku)
    return sorted(r.items(), key=lambda x: -len(x[1]))


#  7 DOMINO GAGAL BAYAR: asumsi pihak gagal tidak membayar sama sekali
def domino_kas(kas, utang, awal):
    gagal = set(awal)
    while True:
        baru = set()
        for p, k in kas.items():
            masuk = sum(n for a, b, n in utang if b == p and a not in gagal)
            keluar = sum(n for a, _, n in utang if a == p)
            if p not in gagal and k + masuk < keluar:
                baru.add(p)
        if not baru:
            return gagal - set(awal)
        gagal |= baru


#  8 MODE GELAP: transaksi offline berantai HMAC dengan kuota; diverifikasi saat online lagi
def _tanda(kunci: bytes, isi) -> str:
    return hmac.new(kunci, _b(isi), hashlib.sha256).hexdigest()


def catat_offline(rantai, kunci, nilai, ref, kuota):
    n = D(str(nilai))
    if n <= 0 or any(r["ref"] == ref for r in rantai):
        raise ValueError("nilai tidak sah atau ref ganda")
    if sum(D(r["nilai"]) for r in rantai) + n > D(str(kuota)):
        raise ValueError("kuota offline habis")
    isi = {"no": len(rantai), "ref": ref, "nilai": str(n), "sebelum": rantai[-1]["tanda"] if rantai else ""}
    rantai.append(isi | {"tanda": _tanda(kunci, isi)})


def rekonsiliasi(rantai, kunci, kepala):
    """kepala = (jumlah, tanda_terakhir) dicatat terpisah, supaya pemotongan ujung ketahuan."""
    sebelum = ""
    for i, r in enumerate(rantai):
        isi = {k: v for k, v in r.items() if k != "tanda"}
        if r["no"] != i or r["sebelum"] != sebelum or not hmac.compare_digest(r["tanda"], _tanda(kunci, isi)):
            return False
        sebelum = r["tanda"]
    return (len(rantai), sebelum) == tuple(kepala)


#  9 RAPOR ATURAN: berapa untung yang dibuang tiap aturan penolak (dari hasil yang benar-benar diketahui)
def rapor_aturan(tolakan):
    """tolakan: [(aturan, untung_seandainya_diterima)], negatif = kerugian yang dihindari."""
    r = {}
    for a, u in tolakan:
        x = r.setdefault(a, {"n": 0, "hilang": 0, "diselamatkan": 0})
        x["n"] += 1
        x["hilang" if u > 0 else "diselamatkan"] += abs(u)
    for x in r.values():
        x["vonis"] = "DATA_KURANG" if x["n"] < 30 else "TINJAU" if x["hilang"] > x["diselamatkan"] else "PERTAHANKAN"
    return r


#  10 KURS PEMBUNUH: kurs terendah (mata biaya per 1 mata jual) agar margin target tercapai
def kurs_pembunuh(pendapatan_asing, biaya_lokal, margin=0.0):
    if pendapatan_asing <= 0 or biaya_lokal <= 0 or not 0 <= margin < 1:
        raise ValueError("input tidak sah")
    return biaya_lokal / (pendapatan_asing * (1 - margin))


#  SAMBUNGAN KE SISTEM: semua aksi lewat /api/<aksi> (izin per peran, audit berantai)
SKEMA = """
CREATE TABLE IF NOT EXISTS sepuluh_janji(id TEXT PRIMARY KEY, janji TEXT, garam TEXT, segel TEXT, tepat BIGINT);
CREATE TABLE IF NOT EXISTS sepuluh_offline(ref TEXT PRIMARY KEY, no BIGINT, nilai TEXT, tanda TEXT);
CREATE TABLE IF NOT EXISTS sepuluh_tolakan(id TEXT PRIMARY KEY, aturan TEXT, untung TEXT);
"""


def attach(growth) -> None:
    if "sepuluh" in growth.TERPASANG:
        return
    import math
    import secrets

    import vexra_v31_enterprise as ent

    erp, v = growth.erp, growth.v
    Bad = erp.Bad
    v._db.executescript(SKEMA)

    def catat(u, event, d):
        v.audit(v.Sess(buyer_id=u["name"], tenant_id=erp.TENANT), event, d)

    def angka(d, k):
        try:
            x = float(d[k])
        except (KeyError, TypeError, ValueError) as err:
            raise Bad(k + " wajib angka") from err
        if not math.isfinite(x):
            raise Bad(k + " tidak sah")
        return x

    def janji_baru(d, u):
        j = {"isi": erp.text(d.get("isi"), 300), "tenggat": erp.day_of(d.get("tenggat"))}
        if j["tenggat"] < erp.today():
            raise Bad("tenggat sudah lewat")
        i, garam = secrets.token_hex(8), secrets.token_hex(16)
        h = segel(j, garam)
        with v.tx():
            v.sql("INSERT INTO sepuluh_janji VALUES(%s,%s,%s,%s,NULL)", (i, json.dumps(j), garam, h))
            catat(u, "PASPOR_SEGEL", {"id": i, "segel": h})
        return {"id": i, "segel": h}

    def janji_hasil(d, u):
        t, i = str(d.get("tepat")).lower(), str(d.get("id"))
        if t not in ("ya", "tidak"):
            raise Bad("tepat: ya/tidak")
        with v.tx():
            r = v.sql("SELECT janji FROM sepuluh_janji WHERE id=%s", (i,)).fetchone()
            if not r:
                raise Bad("janji tidak ada")
            if t == "ya" and erp.today() > json.loads(r[0])["tenggat"]:
                raise Bad("lewat tenggat: tidak bisa dicatat tepat")
            if not v.sql("UPDATE sepuluh_janji SET tepat=%s WHERE id=%s AND tepat IS NULL", (int(t == "ya"), i)).rowcount:
                raise Bad("hasil sudah dicatat")
            catat(u, "PASPOR_HASIL", {"id": i, "tepat": t})
        return "dicatat"

    def lihat_paspor(d, u):
        rows = erp.all_("SELECT * FROM sepuluh_janji ORDER BY id")
        ada = {r["segel"] for r in rows}
        hasil = {}
        for a in erp.all_("SELECT event, detail FROM audit_logs WHERE event IN ('PASPOR_SEGEL','PASPOR_HASIL')"):
            x = json.loads(a["detail"])
            if a["event"] == "PASPOR_HASIL":
                hasil[x["id"]] = x["tepat"] == "ya"
            elif x["segel"] not in ada:
                raise Bad("ada janji yang dihapus atau diubah")
        c = []
        for r in rows:
            tepat = None if r["tepat"] is None else bool(r["tepat"])
            if tepat != hasil.get(r["id"]):
                raise Bad("hasil janji diubah di luar sistem")
            c.append({"segel": r["segel"], "janji": json.loads(r["janji"]), "garam": r["garam"], "tepat": tepat})
        try:
            return paspor(c, erp.today())
        except ValueError as err:
            raise Bad(str(err)) from err

    def cek_kargo(k):
        try:
            return fraud_fisika(*(k[x] for x in ("kg", "m3", "tipe", "jumlah", "asal", "tujuan", "jam", "moda")))
        except (KeyError, TypeError, ValueError) as err:
            raise Bad("data kargo tidak lengkap/sah") from err

    def periksa_kargo(aksi, d, u):
        if d.get("kargo") and (salah := cek_kargo(d["kargo"])):
            catat(u, "FRAUD_FISIKA_TAHAN", {"po": d.get("id"), "alasan": salah})
            raise Bad("ditahan fraud fisika: " + ", ".join(salah))

    def utang_entitas():
        """Posisi antar-entitas dari jurnal intercompany, dalam mata uang dasar."""
        deal = {}
        for r in erp.all_(
            "SELECT e.src, e.day, t.entity, l.account, l.debit FROM gl_entries e JOIN gl_entity t ON t.entry_id=e.id "
            "JOIN gl_lines l ON l.entry_id=e.id WHERE e.src LIKE %s", ("ic:%",)):
            x = deal.setdefault(r["src"].rsplit(":", 1)[0], {})
            if r["account"] == "1300":
                n = D(int(r["debit"])) * ent.rate_of(ent.entity(r["entity"])["currency"], r["day"]) / 100
                x["beri"], x["nilai"] = r["entity"], n.quantize(D("0.01"))
            elif r["account"] == "1000" and r["debit"]:
                x["pinjam"] = r["entity"]
        return [(x["pinjam"], x["beri"], x["nilai"]) for x in deal.values() if len(x) == 3]

    def aksi_netting(d, u):
        utang = utang_entitas()
        if not utang:
            return {"status": "DATA_KURANG"}
        return {"status": "USULAN", "mata_uang": ent.BASE, "utang_awal": len(utang),
                "transfer": [[a, b, str(n)] for a, b, n in netting(utang)]}

    def aksi_domino(d, u):
        utang = utang_entitas()
        nama = {x for a, b, _ in utang for x in (a, b)}
        awal = str(d.get("gagal", "")).upper()
        if awal not in nama:
            raise Bad("gagal: isi kode entitas yang punya utang-piutang")
        kas = {e: D(erp.balances(entity=e)["1000"]) * ent.rate_of(ent.entity(e)["currency"], erp.today()) / 100 for e in nama}
        return {"asumsi": "semua utang jatuh tempo sekarang", "ikut_gagal": sorted(domino_kas(kas, utang, {awal}))}

    def aksi_rapuh(d, u):
        pasok = {}
        for r in erp.all_("SELECT grade, supplier FROM pos WHERE status IN ('RECEIVED','PAID')"):
            pasok.setdefault(r["grade"], []).append(r["supplier"].strip().lower())
        return titik_rapuh(pasok) if pasok else {"status": "DATA_KURANG"}

    def aksi_kurs(d, u):
        margin = angka(d, "margin") if "margin" in d else 0.0
        out = []
        for t in erp.all_("SELECT * FROM ent_tender"):
            try:
                batas = kurs_pembunuh(float(t["nilai"]), sum(float(t[k]) for k in ("biaya", "ongkir", "kemasan")), margin)
                kini = float(ent.rate_of(t["mata_uang"], erp.today()))
            except (ValueError, Bad) as err:
                out.append({"id": t["id"], "status": "DATA_KURANG", "sebab": str(err)})
                continue
            out.append({"id": t["id"], "kurs_kini": kini, "kurs_batas": batas,
                        "ruang_persen": round((kini - batas) / kini * 100, 2), "status": "AMAN" if kini >= batas else "DI_BAWAH_TARGET"})
        return out or {"status": "DATA_KURANG"}

    def aksi_nilai(d, u):
        try:
            return {"nilai_kini": round(nilai_kini(*(angka(d, k) for k in ("jumlah", "hari", "pd", "lgd", "bunga"))), 2)}
        except ValueError as err:
            raise Bad(str(err)) from err

    def aksi_diskon(d, u):
        try:
            b = biaya_diskon(angka(d, "diskon"), angka(d, "hari"))
        except ValueError as err:
            raise Bad(str(err)) from err
        return {"biaya_tahunan": round(b, 4), "saran": "TOLAK_DISKON_CARI_DANA_LAIN" if b > angka(d, "bunga") else "DISKON_LEBIH_MURAH"}

    def offline_sinkron(d, u):
        kunci, kuota = v.E("VEXRA_OFFLINE_KEY", "").encode(), v.E("VEXRA_OFFLINE_KUOTA", "")
        if len(kunci) < 24 or not kuota:
            raise Bad("VEXRA_OFFLINE_KEY (min 24) dan VEXRA_OFFLINE_KUOTA belum diisi")
        r, kepala = d.get("rantai"), d.get("kepala")
        try:
            sah = rekonsiliasi(r, kunci, kepala) and sum(D(x["nilai"]) for x in r) <= D(kuota)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            sah = False
        if not sah:
            raise Bad("rantai offline tidak sah atau melebihi kuota")
        with v.tx():
            v.sql("SELECT pg_advisory_xact_lock(hashtext('sepuluh_offline'))")
            lama = {x["ref"]: x["tanda"] for x in erp.all_("SELECT ref,tanda FROM sepuluh_offline")}
            masuk = {x["ref"]: x["tanda"] for x in r}
            if any(masuk.get(k) != t for k, t in lama.items()):
                raise Bad("transaksi yang sudah disinkron hilang atau berubah")
            n = 0
            for x in r:
                if x["ref"] not in lama:
                    v.sql("INSERT INTO sepuluh_offline VALUES(%s,%s,%s,%s)", (x["ref"], x["no"], x["nilai"], x["tanda"]))
                    n += 1
            catat(u, "OFFLINE_SINKRON", {"baru": n, "kepala": kepala})
        return {"baru": n}

    def tolakan_catat(d, u):
        n = v.sql("INSERT INTO sepuluh_tolakan VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
                  (erp.text(d.get("id"), 80), erp.text(d.get("aturan"), 80), str(angka(d, "untung")))).rowcount
        return "dicatat" if n else "sudah ada"

    def aksi_rapor(d, u):
        rows = erp.all_("SELECT aturan, untung FROM sepuluh_tolakan")
        return rapor_aturan([(r["aturan"], float(r["untung"])) for r in rows]) if rows else {"status": "DATA_KURANG"}

    baca = {"paspor": ("report", lihat_paspor), "netting": ("gl", aksi_netting), "domino_kas": ("gl", aksi_domino),
            "titik_rapuh": ("inv", aksi_rapuh), "kurs_pembunuh": ("mkt", aksi_kurs), "nilai_kini": ("report", aksi_nilai),
            "biaya_diskon": ("gl", aksi_diskon), "rapor_aturan": ("owner", aksi_rapor),
            "fraud_fisika": ("inv", lambda d, u: {"pelanggaran": cek_kargo(d)})}
    tulis = {"janji_baru": ("owner", janji_baru), "janji_hasil": ("owner", janji_hasil),
             "offline_sinkron": ("gl", offline_sinkron), "tolakan_catat": ("owner", tolakan_catat)}
    if bentrok := (baca.keys() | tulis.keys()) & erp.API.keys():
        raise RuntimeError(f"nama aksi bentrok: {bentrok}")
    erp.daftarkan_aksi(baca | tulis, baca=set(baca))
    erp.kait_aksi("periksa", "fraud_fisika", ("po_receive",), periksa_kargo)
    growth.TERPASANG.add("sepuluh")


def tes() -> None:
    j = {"tenggat": 5, "isi": "kirim"}
    c = {"segel": segel(j, "g"), "janji": j, "garam": "g", "tepat": None}
    assert paspor([c], 1)["n"] == 0 and paspor([c], 9)["n"] == 1
    try:
        paspor([c | {"janji": {"tenggat": 99}}], 1)
        raise SystemExit("segel bocor")
    except ValueError:
        pass
    assert fraud_fisika(500000, 30, "20ft", 1, (3.0, 101.4), (51.9, 4.5), 48, "laut") == ["berat melebihi payload", "waktu tempuh mustahil"]
    assert nilai_kini(100, 0, 0.5, 1, 0.1) == 50 and nilai_kini(100, 90, 0, 0, 0.1) < 100
    assert netting([("a", "b", 10), ("b", "c", 10), ("c", "a", 10)]) == []
    assert netting([("a", "b", 10), ("b", "c", 10)]) == [("a", "c", D(10))]
    assert abs(biaya_diskon(0.02, 20) - 0.3724) < 1e-4
    assert titik_rapuh({"x": ["S"], "y": ["S", "T"]}) == [("S", ["x"])]
    assert domino_kas({"a": 0, "b": 0, "c": 0}, [("a", "b", 5), ("b", "c", 5)], {"a"}) == {"b"}
    r = []
    catat_offline(r, b"k", 5, "r1", 10)
    kepala = (1, r[-1]["tanda"])
    assert rekonsiliasi(r, b"k", kepala) and not rekonsiliasi([], b"k", kepala)
    r[0]["nilai"] = "9"
    assert not rekonsiliasi(r, b"k", kepala)
    assert rapor_aturan([("m", 9)] * 30)["m"]["vonis"] == "TINJAU"
    assert kurs_pembunuh(100, 400) == 4
    print("SEPULUH TES LULUS")


if __name__ == "__main__":
    tes()

