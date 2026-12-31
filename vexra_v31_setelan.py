"""vexra_v31_setelan.py - Setelan toko dari web: nama perusahaan, alamat kedai, WhatsApp, Telegram, bank, kurir, diskon volume,
lantai margin. SATU sumber: env hanya nilai awal; yang diisi di web menang. Diterapkan oleh vexra_v31_portal.terapkan (bukan tambalan).
Kosong = pertahankan nilai tersimpan; 'HAPUS' = kembali ke nilai awal (env). Rahasia tidak pernah dikirim balik ke browser.
Tes: python test_setelan.py"""

import re

TEKS = {"nama_perusahaan": 80, "nama_agen": 30, "alamat_kedai": 200, "telepon_kedai": 20, "bank_nama": 40, "bank_pemilik": 80}
RAHASIA = ("wa_token", "tg_token", "tg_secret")
TRACK = {"walk_in": "WALK_IN", "jnt": "LONG_HAUL_JNT", "lalamove": "SHORT_LALAMOVE"}
_AWAL: dict = {}


def urai_tier(t):
    """'10:3,25:6,50:9' -> ((50, .09), (25, .06), (10, .03)); jumlah dan persen harus naik, persen 0-30."""
    out = []
    for x in re.split(r"[,;\n]+", str(t or "")):
        if not x.strip():
            continue
        m = re.fullmatch(r"\s*(\d{1,6})\s*[:=]\s*(\d{1,2}(?:[.,]\d+)?)\s*%?\s*", x)
        if not m:
            raise ValueError(f"tier tidak valid: {x.strip()!r} (format 10:3,25:6)")
        out.append((int(m.group(1)), float(m.group(2).replace(",", ".")) / 100))
    out.sort()
    if any(q < 2 or p <= 0 or p > 0.30 for q, p in out) or any(b[0] <= a[0] or b[1] <= a[1] for a, b in zip(out, out[1:])):
        raise ValueError("diskon volume: jumlah dan persen harus naik, persen 1-30")
    return tuple(sorted(out, reverse=True))


def _angka(x, lo, hi, nama):
    try:
        y = float(str(x).replace(",", "."))
    except ValueError:
        raise ValueError(f"{nama} harus angka") from None
    if not lo <= y <= hi:
        raise ValueError(f"{nama} harus {lo}..{hi}")
    return y


def _daftar_id(x, nama):
    out = [p for p in re.split(r"[,\s]+", str(x)) if p]
    if any(not p.isdigit() or len(p) > 20 for p in out):
        raise ValueError(f"{nama}: hanya angka, pisahkan dengan koma")
    return out


def bersih(d, lama=None):
    """Validasi masukan web lalu gabungkan dengan nilai lama. Melempar ValueError dengan pesan yang bisa dibaca pemilik."""
    s = dict(lama or {})
    for k, v in (d or {}).items():
        v = "" if v is None else str(v).strip()
        if v == "":
            continue
        hapus = v.upper() == "HAPUS"
        if hapus:
            s.pop(k, None)
            continue
        if k in TEKS:
            if len(v) > TEKS[k]:
                raise ValueError(f"{k} maksimal {TEKS[k]} karakter")
            s[k] = v
        elif k == "bank_rekening":
            if not re.fullmatch(r"\d{5,20}", re.sub(r"[ -]", "", v)):
                raise ValueError("nomor rekening 5-20 angka")
            s[k] = re.sub(r"[ -]", "", v)
        elif k == "wa_phone_id":
            if not re.fullmatch(r"\d{5,30}", v):
                raise ValueError("WhatsApp Phone Number ID: 5-30 angka")
            s[k] = v
        elif k in ("wa_admin", "tg_admin"):
            s[k] = _daftar_id(v, k)
        elif k == "wa_token":
            if len(v) < 20 or re.search(r"\s", v):
                raise ValueError("token WhatsApp tidak valid")
            s[k] = v
        elif k == "tg_token":
            if not re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{20,}", v):
                raise ValueError("token Telegram: format 123456:ABC...")
            s[k] = v
        elif k == "tg_secret":
            if not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", v):
                raise ValueError("webhook secret 16-256 karakter A-Z a-z 0-9 _ -")
            s[k] = v
        elif k in ("ongkir_walkin", "ongkir_jnt", "ongkir_lalamove"):
            import vexra_v31_lokal as lk

            s[k] = _angka(v, 0, 1_000_000 * lk.SKALA.get(lk.mata_uang(), 1), k)
        elif k == "kurir_aktif":
            p = [x for x in re.split(r"[,\s]+", v.lower()) if x]
            if not p or any(x not in TRACK for x in p):
                raise ValueError("kurir_aktif: pilih dari walk_in, jnt, lalamove")
            s[k] = sorted(set(p))
        elif k == "tier":
            s[k] = [list(x) for x in urai_tier(v)]
        elif k == "lantai_pct":
            s[k] = _angka(v, 0, 50, "lantai margin (%)") / 100
        #  kunci tak dikenal diabaikan, bukan disimpan
    return s


def topeng(s):
    """Bentuk untuk ditampilkan di web: rahasia disamarkan."""
    o = {k: s.get(k, "") for k in (*TEKS, "bank_rekening", "wa_phone_id", "ongkir_walkin", "ongkir_jnt", "ongkir_lalamove")}
    o["wa_admin"], o["tg_admin"] = ",".join(s.get("wa_admin", [])), ",".join(s.get("tg_admin", []))
    o["kurir_aktif"] = ",".join(s.get("kurir_aktif", []))
    o["tier"] = ",".join(f"{q}:{round(p * 100, 2):g}" for q, p in sorted(s.get("tier", [])))
    o["lantai_pct"] = round(s["lantai_pct"] * 100, 2) if "lantai_pct" in s else ""
    for k in RAHASIA:
        o[k] = f"tersimpan (...{s[k][-4:]})" if s.get(k) else "belum diisi"
    return o


def terapkan(v, s):
    """Samakan nilai konfigurasi bot dengan setelan web (dipanggil tiap giliran AI dan saat simpan)."""
    if not _AWAL:
        _AWAL.update(admins=set(v.ADMINS), tiers=v.TIERS, company=v.COMPANY, agent=v.AGENT, walkin=v.WALKIN,
                     bank=(v.BANK_ACCT, v.BANK_NAME, v.BANK_HOLDER), wa=(v.WA_PHONE, v.WA_TOKEN))
    A = _AWAL
    company = s.get("nama_perusahaan") or A["company"]
    bank = (s.get("bank_rekening") or A["bank"][0], s.get("bank_nama") or A["bank"][1],
            s.get("bank_pemilik") or (A["bank"][2] if A["bank"][2] != A["company"] else company))
    wa = (s.get("wa_phone_id") or A["wa"][0], s.get("wa_token") or A["wa"][1])
    kunci = {k: "ongkir_" + k.replace("_", "") for k in TRACK}
    v.pasang_setelan(
        company=company, agent=s.get("nama_agen") or A["agent"], walkin=s.get("alamat_kedai") or A["walkin"],
        bank_acct=bank[0], bank_name=bank[1], bank_holder=bank[2], wa_phone=wa[0], wa_token=wa[1],
        tiers=tuple((int(q), float(p)) for q, p in sorted(s["tier"], reverse=True)) if s.get("tier") else A["tiers"],
        kurir_ongkir={TRACK[k]: float(s[kunci[k]]) for k in TRACK if kunci[k] in s},
        kurir_nonaktif={TRACK[k] for k in TRACK if "kurir_aktif" in s and k not in s["kurir_aktif"]},
    )
    v.ADMINS.clear()
    v.ADMINS.update(A["admins"] | set(s.get("wa_admin", [])) | {v.TG.AWALAN + x for x in s.get("tg_admin", [])})
    o = v.TG.OVERRIDE
    o.clear()
    for k, dst in (("tg_token", "token"), ("tg_secret", "rahasia")):
        if s.get(k):
            o[dst] = s[k]
    if s.get("tg_admin"):
        o["admin"] = s["tg_admin"]

