"""Uji regresi jawaban: rekam keluaran bot sebelum perubahan, bandingkan sesudahnya.
Pakai database uji KOSONG (nama mengandung 'tes'), buat ulang sebelum tiap jalan.
  python rekam_emas.py --rekam   (kode lama)      python rekam_emas.py   (kode baru)"""

import os
import re
import sys
import json
import random
import pathlib
from urllib.parse import urlsplit

if "tes" not in urlsplit(os.environ.get("DATABASE_URL", "")).path:
    sys.exit("TOLAK: DATABASE_URL harus database uji (nama mengandung 'tes')")
os.environ.update(VEXRA_DEV="1", BANK_ACCOUNT_NUMBER="1234567890")
for k in ("NVIDIA_API_KEY", "WA_ACCESS_TOKEN"):
    os.environ.pop(k, None)
import vexra_app  # merakit SEMUA lapisan, sama seperti produksi
import vexra_v31_base as v

if v.sql("SELECT COUNT(*) FROM customers").fetchone()[0]:
    sys.exit("TOLAK: database tidak kosong")
SKENARIO = {
    "beli": [
        "hai",
        "berapa harga",
        "gred c 2 unit",
        "mahal lah",
        "boleh kurang lagi?",
        "nak bayar",
    ],
    "nego": ["gred b 12 unit", "bajet saya rm50", "rm80 boleh?", "last price?", "ok deal"],
    "ragu": ["gred a ada stok?", "nanti dulu", "takut kena tipu", "nak jumpa staf"],
    "rekening": ["gred c 1", "transfer ke 5555 6666 7777 ya"],
}


def rapikan(x):
    t = json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)
    return re.sub(
        r"\d{4}-\d\d-\d\d[T ]?[\d:.+]*|\b\d\d/\d\d/\d{4}\b|\b\d\d:\d\d\b|VX-[0-9A-F]+", "~", t
    )


hasil = {}
for i, (nama, pesan) in enumerate(SKENARIO.items()):
    random.seed(7)
    uid = f"60100{i}"
    s = v.Sess(buyer_id=uid, tenant_id="emas")
    v.cust("emas", uid)
    for n, p in enumerate(pesan):
        s.msg_count += 1
        o = v.brain(s, p, None, None)
        v.save(s)
        hasil[f"{nama}#{n} {p}"] = rapikan([o, s.stage, s.grade, s.qty])
berkas = pathlib.Path(__file__).with_name("emas.json")
if "--rekam" in sys.argv:
    berkas.write_text(json.dumps(hasil, ensure_ascii=False, indent=1), encoding="utf-8")
    print("DIREKAM", len(hasil))
else:
    lama = json.loads(berkas.read_text(encoding="utf-8"))
    beda = [k for k in lama.keys() | hasil.keys() if lama.get(k) != hasil.get(k)]
    for k in sorted(beda):
        print("BEDA", k, "\n  lama:", lama.get(k), "\n  baru:", hasil.get(k))
    print("LULUS emas" if not beda else f"GAGAL: {len(beda)} jawaban berubah")
    sys.exit(bool(beda))

