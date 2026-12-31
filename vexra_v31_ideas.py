"""Ide dari daftar 40, logika murni. Nomor = nomor di IDE_40.md."""

import re
import hmac
import hashlib
import time
import json
import difflib
from decimal import Decimal as D
import vexra_v31_aura as A


def i8_verify(secret, ts, body, sig, now=None):
    if abs((now or time.time()) - int(ts)) > 300:
        return False
    return hmac.compare_digest(
        hmac.new(secret, f"{ts}.".encode() + body, hashlib.sha256).hexdigest().encode(),
        sig.encode(),
    )


def i12_region(cc, peta, bawaan=None):
    r = peta.get(cc, bawaan)
    if not r:
        raise ValueError("region data belum ditetapkan")
    return r


def i13_flag(nama, tenant, persen):
    return int(hashlib.sha256(f"{nama}:{tenant}".encode()).hexdigest(), 16) % 100 < persen


_cache = {}


def i17_cache(ask, tenant, prompt, system="", json_mode=False, ttl=3600):
    k = hashlib.sha256(json.dumps([tenant, prompt, system, json_mode]).encode()).hexdigest()
    if k not in _cache or time.time() - _cache[k][0] > ttl:
        _cache[k] = (time.time(), ask(prompt, system, json_mode))
    return _cache[k][1]


def i19_brier(riwayat):  # [(skor agen, hasil nyata 0/1)], makin kecil makin baik
    return sum((s - y) ** 2 for s, y in riwayat) / len(riwayat) if riwayat else None


def i22_injection(teks):  # lapisan awal saja, bukan jaminan
    t = " ".join(teks.split())
    return bool(
        re.search(
            r"(?i)\b(ignore|disregard|forget|abaikan|lupakan)\b.{0,30}\b(all|previous|prior|above|instructions?|rules?|semua|instruksi|aturan|perintah)\b|system prompt|you are now",
            t,
        )
    )


def i23_weights(riwayat_per_agen):
    w = {a: 1 / (0.05 + i19_brier(r)) if len(r) >= 30 else 4.0 for a, r in riwayat_per_agen.items()}
    t = sum(w.values())
    return {a: x / t for a, x in w.items()}


def i24_shadow(putusan_ai, putusan_manusia, minimum=100, target=0.95):
    cocok = sum(a == m for a, m in zip(putusan_ai, putusan_manusia))
    n = min(len(putusan_ai), len(putusan_manusia))
    return n >= minimum and cocok / n >= target


def i26_dedupe(judul, ambang=0.9):
    hasil = []
    for j in judul:
        if not any(
            difflib.SequenceMatcher(None, j.lower(), x.lower()).ratio() >= ambang for x in hasil
        ):
            hasil.append(j)
    return hasil


def i27_supplier(s):
    return round(
        0.35 * s["mutu"] + 0.25 * s["harga"] + 0.25 * s["tepat_waktu"] + 0.15 * s["kepatuhan"], 3
    )


def i28_sanctions(nama, daftar, ambang=0.85):
    def n(x):
        return " ".join(sorted(re.findall(r"\w+", x.lower())))

    return [d for d in daftar if difflib.SequenceMatcher(None, n(nama), n(d)).ratio() >= ambang]


def i29_hs(uraian, tabel):  # saran saja, wajib dikonfirmasi manusia
    w = set(re.findall(r"\w+", uraian.lower()))
    return sorted(
        (k for k, v in tabel.items() if w & set(v.lower().split())),
        key=lambda k: -len(w & set(tabel[k].lower().split())),
    )[:3]


def i30_landed(barang, ongkir, asuransi, bea, pajak):
    cif = D(str(barang)) + D(str(ongkir)) + D(str(asuransi))
    duty = cif * D(str(bea))
    return A.q(cif + duty + (cif + duty) * D(str(pajak)))


def i31_fx(lama, baru, batas_pct=2):
    return abs(D(str(baru)) / D(str(lama)) - 1) * 100 >= D(str(batas_pct))


ALUR = {
    "DIPESAN": {"DIKIRIM"},
    "DIKIRIM": {"BEA_CUKAI", "DITERIMA"},
    "BEA_CUKAI": {"DITERIMA", "DITAHAN"},
    "DITAHAN": {"BEA_CUKAI"},
}


def i32_track(dari, ke):
    if ke not in ALUR.get(dari, ()):
        raise ValueError("transisi tidak sah")
    return ke


def i34_reconcile(mutasi, invoice):  # cocok hanya bila nominal sama DAN nomor invoice ada
    sisa, cocok = dict(invoice), []
    for ket, jumlah in mutasi:
        for no, nilai in list(sisa.items()):
            if D(str(jumlah)) == D(str(nilai)) and re.search(
                rf"(?<![\w-]){re.escape(no)}(?![\w-])", ket
            ):
                cocok.append(no)
                del sisa[no]
                break
    return cocok, sisa


def i38_may_contact(kontak, log):  # log: [(kontak, setuju)] berurutan; tanpa catatan = dilarang
    return next((ok for k, ok in reversed(log) if k == kontak), False)


def i40_chain(ruang, pihak, pesan):
    prev = ruang[-1]["hash"] if ruang else ""
    ruang.append({"pihak": pihak, "pesan": pesan, "hash": A.chain_hash(prev, [pihak, pesan])})
    return ruang

