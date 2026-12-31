"""Aksi `wargame` dari ujung ke ujung: PostgreSQL asli (tender, kurs ent_fx, buku besar) -> kalibrasi -> Monte Carlo -> hasil API.
Butuh DATABASE_URL dan VEXRA_DEV=1 seperti tes enterprise. Satu-satunya tiruan: seri PortWatch (tidak ada jaringan di CI), diganti baris berbentuk sama.
Data kurs dan selat di sini bangkitan uji; sistem produksi memakai ent_fx perusahaan dan PortWatch sungguhan."""

import calendar
import datetime
import os
import time
import numpy as np

os.environ.setdefault("VEXRA_DEV", "1")
import vexra_v31_growth as growth
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_komando as K

K.attach()
v = ent.v
erp.user_set("uji_wg", "kata-sandi-wg-01", "owner")
T = erp.dispatch("login", {"name": "uji_wg", "password": "kata-sandi-wg-01", "otp": ""}, "")[1][
    "token"
]


def call(a, d=None):
    c, b = erp.dispatch(a, d or {}, T)
    return c, b.get("result", b.get("error"))


hari_ini = datetime.date.fromisoformat(erp.today())
rng = np.random.default_rng(42)
tgl = [hari_ini - datetime.timedelta(days=i) for i in range(1095, -1, -1)]
kerja = [d for d in tgl if d.weekday() < 5]
usd = 4.2 * np.exp(np.cumsum(rng.standard_t(4, len(kerja)) * 0.003))
for d, r in zip(kerja, usd):
    v.sql(
        "INSERT INTO ent_fx VALUES(%s,'USD',%s,'uji:wargame') ON CONFLICT (day,currency) DO UPDATE SET rate=excluded.rate, src=excluded.src",
        (d.isoformat(), repr(float(r))),
    )
v.sql(
    "INSERT INTO ent_fx VALUES(%s,'USD',%s,'uji:wargame') ON CONFLICT (day,currency) DO UPDATE SET rate=excluded.rate",
    (hari_ini.isoformat(), repr(float(usd[-1]))),
)

call("journal", {"amount": "900", "debit": "1000", "credit": "3000", "memo": "modal uji wargame"})
for i, (tj, nilai) in enumerate((("NL", "20000"), ("DE", "12000"))):
    c, m = call(
        "tender_add",
        {
            "id": "UJI-WG-%d" % i,
            "tujuan": tj,
            "buyer": "Pembeli Uji %d" % i,
            "nilai": nilai,
            "mata_uang": "USD",
            "biaya": "9000",
            "ongkir": "800",
            "kemasan": "100",
            "tenggat": (hari_ini + datetime.timedelta(days=30)).isoformat(),
        },
    )
    assert c == 200, m
aktif = [t for t in call("tenders")[1] if t["id"].startswith("UJI-WG-")]
assert len(aktif) == 2 and all(t["status"] != "GUGUR" for t in aktif), [
    (t["id"], t["status"], t["sebab"]) for t in aktif
]

#  PortWatch tiruan berbentuk asli {portname, date (ms UTC), n_total}: dasar 2025 + sampai hari ini, ada episode tutup
awal = datetime.date(2025, 1, 1)
baris = {}
for k, nama in K.SELAT_NAMA.items():
    isi = []
    for i in range((hari_ini - awal).days + 1):
        d = awal + datetime.timedelta(days=i)
        n = max(0.0, 80 + rng.normal(0, 6)) * (0.1 if k == "HRM" and 400 <= i < 450 else 1.0)
        isi.append(
            {
                "portname": "Selat " + nama,
                "date": calendar.timegm(d.timetuple()) * 1000,
                "n_total": float(n),
            }
        )
    baris[k] = isi
K.selat_harian = lambda buka=None: (baris, {})

c, lap = call(
    "wargame",
    {
        "n": 2000,
        "horizon": 90,
        "seed": 5,
        "jalur": {"UJI-WG-0": {"HRM": None, "SUZ": 11.0}, "UJI-WG-1": {"SUZ": 11.0, "GOO": None}},
    },
)
assert c == 200, lap
r = lap["risiko"]
assert (
    r["n_lintasan"] == 2000
    and r["cvar"] >= r["var"]
    and 0 <= r["peluang_kas_negatif"] <= 1
    and lap["kedaluwarsa"] is False
)
assert lap["kalibrasi"]["mata_uang"] == ["USD"] and set(lap["kalibrasi"]["selat"]) == {
    "HRM",
    "BAM",
    "SUZ",
    "MLC",
}
#  lewat Hormuz tanpa jalur pengganti: paling rapuh
assert lap["kontrak_rapuh"] and lap["kontrak_rapuh"][0]["id"] == "UJI-WG-0", lap["kontrak_rapuh"]
assert any("GOO" in x for x in lap["catatan"]), (
    "selat tanpa seri PortWatch dicatat, tidak diam-diam diabaikan"
)
assert (
    lap["sumber"]["mata_uang_dasar"] == ent.BASE
    and "ent_fx" in lap["sumber"]["kurs"]
    and "PortWatch" in lap["sumber"]["selat"]
)
semua = [
    t for t in call("tenders")[1] if t["status"] != "GUGUR" and t.get("nilai_basis") is not None
]
kas = K.ringkas(ent.consolidate(v.period())["saldo"], {a: k for a, (_, k) in erp.ACCOUNTS.items()})[
    "kas"
]
assert (
    abs(
        lap["risiko"]["kas_rencana"]
        - (
            kas
            + sum(
                float(t["nilai_basis"])
                - float(t["biaya"])
                - float(t["ongkir"])
                - float(t["kemasan"])
                for t in semua
            )
        )
    )
    < 0.02
), "kas awal dan rencana dari buku besar dan tender nyata"
assert len(lap["sensitivitas"]) == 9 and lap["asumsi"]["hari_bayar"] == 60 and lap["sidik"]
c2, lap2 = call(
    "wargame",
    {
        "n": 2000,
        "horizon": 90,
        "seed": 5,
        "jalur": {"UJI-WG-0": {"HRM": None, "SUZ": 11.0}, "UJI-WG-1": {"SUZ": 11.0, "GOO": None}},
    },
)
assert lap2["risiko"] == lap["risiko"] and lap2["sidik"] == lap["sidik"], (
    "masukan dan seed sama: hasil sama"
)
c3, lap3 = call(
    "wargame",
    {
        "n": 2000,
        "horizon": 90,
        "seed": 5,
        "kejutan": {"batal": {"UJI-WG-0": "sanksi"}, "kurs": {"USD": -0.15}},
        "biaya_lindung": {"USD": 1.0},
        "jalur": {"UJI-WG-0": {"HRM": None, "SUZ": 11.0}},
    },
)
assert (
    c3 == 200
    and lap3["risiko"]["cvar"] != lap["risiko"]["cvar"]
    and any(t["tindakan"] == "lindung_kurs" for t in lap3["tindakan"])
)

#  masukan salah dan data kurang = galat terbaca (400), bukan angka karangan
assert call("wargame", {"n": 10})[0] == 400 and call("wargame", {"ambang_tutup": 5})[0] == 400
v.sql(
    "DELETE FROM ent_fx WHERE src='uji:wargame' AND day < %s",
    ((hari_ini - datetime.timedelta(days=60)).isoformat(),),
)
c4, m4 = call("wargame", {"n": 2000})
assert c4 == 400 and "data tidak cukup" in m4, (c4, m4)
print("TES WARGAME DB OK")

