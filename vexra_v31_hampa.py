"""Ruang Hampa tahap 1: MODE AMATI. Mencatat jejak permintaan dan menilainya; tidak pernah memblokir atau mengalihkan.

Jalur panas hanya menambah ke penyangga memori; benang latar menulis ke PostgreSQL. Penilaian dihitung saat diminta.
Acuan: Adams & MacKay 2007, Bayesian Online Changepoint Detection (arXiv 0710.3742), model Beta-Bernoulli;
rasio percabangan Hawkes memakai vexra_v31_dinamika.hawkes_fit. Matikan: HAMPA=0.
"""

import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time

import numpy as np
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from scipy.stats import binomtest, false_discovery_control

import db as pg
import vexra_v31_merkle as MK
import vexra_v31_saksi as saksi
from vexra_v31_dinamika import hawkes_fit
from vexra_v31_mesin import hedge

BAHAYA, PANJANG, BARU = 1 / 60, 120, 15  # hazard, panjang run maksimum, "baru berubah" bila run <= 15
MINIMUM, AMBANG, SIMPAN_HARI, BATAS_PENYANGGA = 30, 0.5, 28, 5000
_penyangga: list = []
_kunci = threading.Lock()
_benang: list = []


def bocpd(x, bahaya=BAHAYA, panjang=PANJANG, baru=BARU):
    """x = deret 0/1. Mengembalikan P(run length <= baru) sesudah tiap pengamatan."""
    r, a, b, keluar = np.ones(1), np.ones(1), np.ones(1), []
    for v in x:
        pred = (a if v else b) / (a + b)
        tumbuh = r * pred * (1 - bahaya)
        r = np.concatenate([[(r * pred).sum() * bahaya], tumbuh])[:panjang + 1]
        r /= r.sum()
        a = np.concatenate([[1.0], a + v])[:panjang + 1]
        b = np.concatenate([[1.0], b + 1 - v])[:panjang + 1]
        keluar.append(float(r[:baru + 1].sum()))
    return keluar


def _alarm(p, gagal, m) -> bool:
    """Alarm pada posisi m (hanya memakai m pengamatan pertama; BOCPD kausal)."""
    ekor = max(p[max(MINIMUM, m - BARU):m], default=0.0)
    return bool(ekor >= AMBANG and np.mean(gagal[m - BARU:m]) > np.mean(gagal[:m - BARU]) + 0.2)


def laju_wajar(rasio) -> float:
    """Rasio gagal normal = median antar sumber, sehingga penyerang yang jumlahnya minoritas tidak menggesernya."""
    return float(np.clip(np.median([float(x) for x in rasio]), 0.01, 0.2)) if len(rasio) else 0.05


def skor_cusum(gagal, p0) -> float:
    """CUSUM Bernoulli satu sisi (Reynolds & Stoumbos 1999): puncak bukti bahwa rasio gagal naik dari p0 ke 4*p0."""
    p1 = min(4 * p0, 0.5)
    naik, turun, s, puncak = np.log(p1 / p0), np.log((1 - p1) / (1 - p0)), 0.0, 0.0
    for v in gagal:
        s = max(0.0, s + (naik if v else turun))
        puncak = max(puncak, s)
    return float(puncak)


def pelan(gagal, p0, h=np.log(1000)) -> bool:
    """Alarm kumulatif, termasuk kegagalan yang tersebar jarang."""
    return bool(skor_cusum(gagal, p0) >= h)


def gerbang(uji, kalibrasi, fdr=0.2) -> list:
    """Gerbang konformal: p = (1 + #{kalibrasi >= skor}) / (n + 1), lalu Benjamini-Hochberg antar sumber.
    Acuan: Bates dkk. 2023, Testing for outliers with conformal p-values (arXiv 2104.08279).
    Hasilnya saran; "verifikasi" = minta passkey ulang, tidak pernah balasan palsu."""
    if len(kalibrasi) < 99 or not uji:
        return [{"p": None, "gerbang": "belum_kalibrasi"} for _ in uji]
    k = np.sort(np.asarray(kalibrasi, float))
    p = (1 + len(k) - np.searchsorted(k, np.asarray(uji, float), side="left")) / (len(k) + 1)
    q = false_discovery_control(p, method="bh")
    return [{"p": round(float(x), 5), "gerbang": "verifikasi" if y <= fdr else "lolos"} for x, y in zip(p, q)]


#  skenario gladi: tebak sandi beruntun, dan 1 gagal di tiap 5 permintaan (MITRE ATT&CK T1110)
SKENARIO = {"beruntun": [1] * 12, "pelan": [0, 0, 0, 0, 1] * 30}


def gladi_nilai(deret, fp_maks=0.01, deteksi_min=0.8) -> dict:
    """Uji detektor gabungan: tiap sumber dicoba bersih, lalu disusupi tiap SKENARIO. Batas 95% Clopper-Pearson."""
    deret = [list(d) for d in deret if len(d) >= MINIMUM]
    n = len(deret)
    if not n:
        return {"sumber": 0, "vonis": "BELUM", "alasan": "belum ada sumber dengan cukup kejadian"}
    p0, palsu, kena = laju_wajar([sum(d) / len(d) for d in deret]), 0, dict.fromkeys(SKENARIO, 0)
    for d in deret:
        p = bocpd(d)
        palsu += pelan(d, p0) or any(_alarm(p, d, m) for m in range(MINIMUM, len(d) + 1))
        for nama, sisipan in SKENARIO.items():
            g = d + sisipan
            q = bocpd(g)
            kena[nama] += pelan(g, p0) or any(_alarm(q, g, m) for m in range(len(d) + 1, len(g) + 1))
    fp = binomtest(int(palsu), n).proportion_ci(method="exact").high
    bawah = {k: round(float(binomtest(int(v), n).proportion_ci(method="exact").low), 4) for k, v in kena.items()}
    return {"sumber": n, "laju_wajar": round(p0, 4), "alarm_palsu": int(palsu), "batas_atas_palsu": round(float(fp), 4),
            "batas_bawah_deteksi": bawah,
            "vonis": "SIAP" if fp <= fp_maks and min(bawah.values()) >= deteksi_min else "BELUM"}


def percabangan(waktu):
    """Rasio percabangan Hawkes (lonjakan yang memicu lonjakan) atas 500 kejadian terakhir."""
    t = np.asarray(waktu[-500:], float)
    if len(t) < MINIMUM or t[-1] <= t[0]:
        return None
    return round(float(hawkes_fit(t - t[0])["alpha"]), 3)


def nilai(gagal, p0=0.05) -> dict:
    """Nilai satu sumber. gagal = 1 bila status >= 400, terurut waktu."""
    n = len(gagal)
    hasil = {"n": n, "rasio_gagal": round(sum(gagal) / n, 3) if n else 0.0, "berubah": False, "pelan": False}
    if n >= MINIMUM:
        p = bocpd(gagal)
        hasil["berubah"] = _alarm(p, gagal, n)
        hasil["pelan"] = pelan(gagal, p0)
    return hasil


DETEKTOR = ("berubah", "pelan", "gerbang", "ranjau")
#  jalur yang tidak pernah dipakai VEXRA; yang memintanya sedang memindai (MITRE D3FEND: Decoy Object)
RANJAU = re.compile(r"/(\.env|\.git/|\.aws/|wp-login\.php|wp-admin|phpmyadmin|xmlrpc\.php|actuator/env)", re.I)


def kampanye(gagal_per_sumber: dict, mirip=0.8, jalur_min=3, anggota_min=3) -> dict:
    """Sumber dengan kumpulan jalur gagal yang hampir sama (Jaccard) = satu kampanye terkoordinasi antar IP."""
    calon = {s: j for s, j in gagal_per_sumber.items() if len(j) >= jalur_min}
    induk = {s: s for s in calon}

    def akar(s):
        while induk[s] != s:
            induk[s] = s = induk[induk[s]]
        return s

    nama = sorted(calon)
    for i, a in enumerate(nama):
        for b in nama[i + 1:]:
            if len(calon[a] & calon[b]) / len(calon[a] | calon[b]) >= mirip:
                induk[akar(b)] = akar(a)
    kelompok: dict = {}
    for s in nama:
        kelompok.setdefault(akar(s), []).append(s)
    return {s: k for k, anggota in kelompok.items() if len(anggota) >= anggota_min for s in anggota}


def bobot(riwayat) -> list:
    """Bobot Hedge (mesin.hedge) dari label manusia. riwayat = [(suara "0101", serangan 0/1)]."""
    if not riwayat:
        return [1 / len(DETEKTOR)] * len(DETEKTOR)
    rugi = [[abs(int(v) - y) for v in suara] for suara, y in riwayat]
    #  baris nol di akhir: ambil bobot SESUDAH label terakhir dihitung
    return [float(w) for w in hedge(rugi + [[0] * len(DETEKTOR)])["weights"][-1]]


def _sambung():
    db = pg.connect(os.getenv("VEXRA_DB") or "vexra_v31_base.db", check_same_thread=False, isolation_level=None)
    with db.tx():  # empat pekerja bisa menyala bersamaan
        _skema(db)
    return db


def _skema(db) -> None:
    db.execute("CREATE TABLE IF NOT EXISTS hampa_jejak(id BIGSERIAL PRIMARY KEY, ts DOUBLE PRECISION NOT NULL,"
               " sumber TEXT NOT NULL, jalur TEXT NOT NULL, status INT NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS hampa_jejak_ts ON hampa_jejak(ts)")
    db.execute("CREATE INDEX IF NOT EXISTS hampa_jejak_sumber ON hampa_jejak(sumber, ts)")
    db.execute("CREATE TABLE IF NOT EXISTS hampa_label(sumber TEXT PRIMARY KEY, ts DOUBLE PRECISION NOT NULL,"
               " serangan INT NOT NULL, suara TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS hampa_bukti(n BIGINT PRIMARY KEY, isi TEXT NOT NULL)")


def tulis(db) -> int:
    """Pindahkan penyangga ke database dan buang jejak yang lewat masa simpan."""
    with _kunci:
        baris, _penyangga[:] = _penyangga[:], []
    try:
        with db.tx():
            for b in baris:
                db.execute("INSERT INTO hampa_jejak(ts, sumber, jalur, status) VALUES(%s,%s,%s,%s)", b)
    except Exception:
        with _kunci:  # jejak tidak boleh hilang hanya karena database sesaat bermasalah
            _penyangga[:0] = baris[-(BATAS_PENYANGGA - len(_penyangga)):] if len(_penyangga) < BATAS_PENYANGGA else []
        raise
    db.execute("DELETE FROM hampa_jejak WHERE ts < %s", (time.time() - SIMPAN_HARI * 86400,))
    return len(baris)


def _putar() -> None:
    db, disegel = None, time.time()
    while True:
        time.sleep(5)
        try:
            db = db or _sambung()
            tulis(db)
            if time.time() - disegel >= 3600:
                segel()
                disegel = time.time()
        except Exception as e:  # telemetri tidak boleh menjatuhkan layanan
            logging.getLogger("vexra.hampa").warning("jejak gagal ditulis: %s", type(e).__name__)
            db = None


def catat(ip: str, jalur: str, status: int) -> None:
    if os.getenv("HAMPA", "1") == "0":
        return
    sumber = hmac.new(os.getenv("ADMIN_API_KEY", "vexra").encode(), ip.encode(), hashlib.sha256).hexdigest()[:24]
    with _kunci:
        if len(_penyangga) < BATAS_PENYANGGA:  # penuh: jejak dibuang, memori tetap terbatas
            _penyangga.append((time.time(), sumber, jalur, status))
        if not _benang:
            _benang.append(threading.Thread(target=_putar, daemon=True, name="hampa"))
            _benang[0].start()


def laporan(jam: float = 1.0, maks: int = 50, nilai_maks: int = 1000) -> list:
    """Menilai sampai `nilai_maks` sumber (yang paling banyak gagal dulu), mengembalikan `maks` berskor tertinggi."""
    db = _sambung()
    try:
        tulis(db)
        sejak = time.time() - jam * 3600
        atas = db.execute("SELECT sumber FROM hampa_jejak WHERE ts >= %s GROUP BY sumber"
                          " ORDER BY SUM(CASE WHEN status >= 400 THEN 1 ELSE 0 END) DESC, COUNT(*) DESC LIMIT %s",
                          (sejak, nilai_maks)).fetchall()
        data, gagal, ranjau = [], {}, {}
        for (s,) in atas:
            d = db.execute("SELECT ts, status, jalur FROM hampa_jejak WHERE sumber=%s AND ts >= %s ORDER BY ts DESC, id DESC"
                           " LIMIT 1000", (s, sejak)).fetchall()[::-1]
            data.append((s, [x[0] for x in d], [int(x[1] >= 400) for x in d]))
            gagal[s] = {x[2] for x in d if x[1] >= 400}
            ranjau[s] = any(RANJAU.search(x[2]) for x in d)
        #  laju normal dihitung dari SEMUA sumber, bukan hanya yang terpilih karena banyak gagal
        p0 = laju_wajar([x[0] for x in db.execute(
            "SELECT AVG(CASE WHEN status >= 400 THEN 1.0 ELSE 0.0 END) FROM hampa_jejak WHERE ts >= %s"
            " GROUP BY sumber HAVING COUNT(*) >= %s", (sejak, MINIMUM)).fetchall()])
        #  kalibrasi: satu blok MINIMUM kejadian terakhir per sumber, dari trafik SEBELUM jendela yang dinilai
        lama = db.execute("SELECT sumber, status FROM (SELECT sumber, status, ROW_NUMBER() OVER (PARTITION BY sumber"
                          " ORDER BY ts DESC, id DESC) AS urut FROM hampa_jejak WHERE ts < %s) x WHERE urut <= %s"
                          " ORDER BY sumber, urut DESC", (sejak, MINIMUM)).fetchall()
        blok: dict = {}
        for s, st in lama:
            blok.setdefault(s, []).append(int(st >= 400))
        kal = [skor_cusum(b, p0) for b in blok.values() if len(b) == MINIMUM]
        layak = [(s, skor_cusum(g[-MINIMUM:], p0)) for s, _, g in data if len(g) >= MINIMUM]
        putus = dict(zip([s for s, _ in layak], gerbang([x for _, x in layak], kal)))
        regu = kampanye(gagal)
        w = bobot([(x[0], x[1]) for x in db.execute("SELECT suara, serangan FROM hampa_label ORDER BY ts").fetchall()])
        keluar = []
        for s, t, g in data:
            h = {"sumber": s, **nilai(g, p0), **putus.get(s, {"p": None, "gerbang": "data_kurang"}),
                 "ranjau": ranjau[s], "kampanye": regu.get(s)}
            h["suara"] = "".join(str(int(h[k] == "verifikasi" if k == "gerbang" else h[k])) for k in DETEKTOR)
            h["skor"] = round(sum(a * int(v) for a, v in zip(w, h["suara"])), 3)
            keluar.append(h)
        keluar = sorted(keluar, key=lambda h: (-h["skor"], -h["rasio_gagal"]))[:maks]
        waktu = {s: t for s, t, _ in data}
        for h in keluar:
            #  fit Hawkes mahal (~0,4 dtk per sumber) dan tidak ikut memvonis: hanya untuk sumber yang menyala
            h["percabangan"] = percabangan(waktu[h["sumber"]]) if "1" in h["suara"] else None
        return keluar
    finally:
        db.close()


def tandai(sumber: str, serangan: bool) -> dict:
    """Label manusia atas satu sumber (24 jam terakhir); mengubah bobot detektor berikutnya."""
    h = next((x for x in laporan(24.0, 1000) if x["sumber"] == sumber), None)
    if not h:
        raise KeyError(sumber)
    db = _sambung()
    try:
        db.execute("INSERT INTO hampa_label(sumber, ts, serangan, suara) VALUES(%s,%s,%s,%s) ON CONFLICT(sumber)"
                   " DO UPDATE SET ts=EXCLUDED.ts, serangan=EXCLUDED.serangan, suara=EXCLUDED.suara",
                   (sumber, time.time(), int(serangan), h["suara"]))
        riwayat = db.execute("SELECT suara, serangan FROM hampa_label ORDER BY ts").fetchall()
        _tambah(db, [{"jenis": "label", "sumber": sumber, "serangan": bool(serangan), "suara": h["suara"]}])
        return {"bobot": dict(zip(DETEKTOR, (round(x, 3) for x in bobot([(r[0], r[1]) for r in riwayat]))))}
    finally:
        db.close()


def _daun(db) -> list:
    return [r[0].encode() for r in db.execute("SELECT isi FROM hampa_bukti ORDER BY n").fetchall()]


def _tambah(db, catatan: list) -> int:
    """Tambah ke Kotak Hitam. Vonis yang sama untuk sumber yang sama dicatat sekali per 24 jam."""
    tambah = 0
    with db.tx():
        daun = [json.loads(x) for x in _daun(db)]
        akhir = {x["sumber"]: x["suara"] for x in daun if x["jenis"] == "vonis" and x["ts"] > time.time() - 86400}
        for c in catatan:
            if c["jenis"] == "vonis" and akhir.get(c["sumber"]) == c["suara"]:
                continue
            db.execute("INSERT INTO hampa_bukti(n, isi) VALUES(%s,%s)",
                       (len(daun) + tambah, json.dumps({**c, "ts": time.time()}, sort_keys=True)))
            tambah += 1
    return tambah


def _kepala(daun: list) -> dict:
    """Titik periksa pohon; ditandatangani bila VEXRA_LOG_SEED dan VEXRA_LOG_ASAL diisi."""
    akar = MK.akar(daun)
    keluar = {"n": len(daun), "akar": akar.hex(), "catatan": None}
    seed, asal = os.getenv("VEXRA_LOG_SEED"), os.getenv("VEXRA_LOG_ASAL")
    if seed and asal:  # asal dibedakan: pohon ini bukan log audit utama
        keluar["catatan"] = saksi.tanda_log(Ed25519PrivateKey.from_private_bytes(bytes.fromhex(seed)),
                                            asal + "/hampa", len(daun), akar)
    return keluar


def segel() -> dict:
    """Kotak Hitam: kunci vonis yang menyala ke pohon Merkle RFC 6962. Hanya mencatat, tidak menindak."""
    vonis = [{"jenis": "vonis", **{k: h[k] for k in ("sumber", "suara", "skor", "p", "kampanye", "n")}}
             for h in laporan(24.0, 1000) if "1" in h["suara"]]
    db = _sambung()
    try:
        baru = _tambah(db, vonis)
        return {"baru": baru, **_kepala(_daun(db))}
    finally:
        db.close()


def bukti(indeks: int, n_lama: int = 0) -> dict:
    """Bukti inklusi satu catatan; n_lama > 0 menambah bukti konsistensi terhadap titik periksa lama."""
    db = _sambung()
    try:
        daun = _daun(db)
    finally:
        db.close()
    return {"isi": daun[indeks].decode() if 0 <= indeks < len(daun) else None,
            "inklusi": [x.hex() for x in MK.bukti_inklusi(daun, indeks)],
            "konsistensi": [x.hex() for x in MK.bukti_konsistensi(daun, n_lama)], **_kepala(daun)}


def gladi(hari: float = SIMPAN_HARI, maks: int = 1000) -> dict:
    """Gladi Perang atas jejak nyata; hanya membaca jejak, tidak mengubah perlakuan terhadap siapa pun."""
    db = _sambung()
    try:
        tulis(db)
        sejak = time.time() - hari * 86400
        atas = db.execute("SELECT sumber FROM hampa_jejak WHERE ts >= %s GROUP BY sumber HAVING COUNT(*) >= %s"
                          " ORDER BY COUNT(*) DESC LIMIT %s", (sejak, MINIMUM, maks)).fetchall()
        deret = []
        for (s,) in atas:
            d = db.execute("SELECT status FROM hampa_jejak WHERE sumber=%s AND ts >= %s ORDER BY ts DESC, id DESC"
                           " LIMIT 1000", (s, sejak)).fetchall()[::-1]
            deret.append([int(x[0] >= 400) for x in d])
        return gladi_nilai(deret)
    finally:
        db.close()

