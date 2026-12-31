"""Kepemilikan grup: akuisisi entitas anak, goodwill, kepentingan non-pengendali (NCI), dan hilangnya kendali.

Dipakai langsung oleh vexra_v31_enterprise.consolidate(); tidak berdiri sendiri. Entitas yang tidak didaftarkan
di sini tetap diperlakukan sebagai cabang milik penuh (perilaku lama).

Acuan: IFRS 3 par. 19 (NCI proporsional atau nilai wajar), 32 (goodwill), 34-36 (pembelian dengan diskon);
IFRS 10 par. B86 (eliminasi investasi dan ekuitas pra-akuisisi), B94 (atribusi laba, NCI boleh defisit),
B98 (hilang kendali); IAS 21 par. 41 (selisih translasi porsi NCI), 47 (goodwill kurs penutup),
48 dan 48B (porsi induk direklasifikasi ke laba rugi, porsi NCI tidak).

Aturan data: aset neto saat akuisisi dibaca dari buku entitas pada tanggal akuisisi. Penyesuaian nilai wajar
(IFRS 3 par. 18) harus sudah dijurnal di buku entitas bertanggal paling lambat tanggal itu.
DITOLAK (belum didukung, supaya tidak menghasilkan angka salah): perubahan porsi tanpa hilang kendali,
akuisisi bertahap, induk bertingkat, modal/prive/dividen sesudah akuisisi pada anak yang tidak 100%.
BELUM: penurunan nilai goodwill (IAS 36), pengukuran lanjutan sisa kepentingan.
"""

from decimal import Decimal as D, ROUND_HALF_UP

INVESTASI, GOODWILL, SISA = "1700", "1710", "1720"
NCI, NCI_LABA = "3300", "3310"
UNTUNG, RUGI = "4950", "5970"
AKSI_UANG = ("anak_akuisisi", "anak_lepas", "anak_batal")

SKEMA = """
CREATE TABLE IF NOT EXISTS ent_milik(code TEXT PRIMARY KEY, persen TEXT NOT NULL, tanggal TEXT NOT NULL,
 imbalan BIGINT NOT NULL CHECK(imbalan>0), aset_neto BIGINT NOT NULL, metode TEXT NOT NULL CHECK(metode IN ('PROPORSI','WAJAR')),
 nci_wajar BIGINT NOT NULL DEFAULT 0, lepas_tanggal TEXT, lepas_hasil BIGINT NOT NULL DEFAULT 0,
 lepas_sisa BIGINT NOT NULL DEFAULT 0, oleh TEXT NOT NULL);
"""

erp = v = rate_of = entity = None


def _bulat(x: D) -> D:
    return x.to_integral_value(ROUND_HALF_UP)


def _aset_neto(kode: str, sampai: str) -> int:
    """Aset dikurangi liabilitas menurut buku entitas (sen, mata uang entitas)."""
    return sum(n for a, n in erp.balances(to=sampai, entity=kode).items() if erp.ACCOUNTS[a][1] in "AL")


def _mutasi(kode: str, sesudah: str, sampai: str) -> list:
    """Baris bukan aset/liabilitas sesudah tanggal akuisisi: [(hari, akun, debit-kredit)], tanpa jurnal penutup."""
    return [
        (r["d"], r["a"], int(r["n"]))
        for r in erp.all_(
            "SELECT e.day d, l.account a, SUM(l.debit-l.credit) n FROM gl_lines l JOIN gl_entries e ON e.id=l.entry_id "
            "JOIN gl_entity t ON t.entry_id=e.id WHERE t.entity=%s AND e.day>%s AND e.day<=%s "
            "AND COALESCE(e.src,'') NOT LIKE 'tutup_tahun:%%' GROUP BY e.day,l.account",
            (kode, sesudah, sampai),
        )
        if erp.ACCOUNTS[r["a"]][1] not in "AL"
    ]


def milik(kode: str) -> dict | None:
    r = v.sql("SELECT * FROM ent_milik WHERE code=%s", (kode,)).fetchone()
    return dict(r) if r else None


def posisi(m: dict, mata_uang: str, sampai: str) -> dict:
    """Seluruh angka satu anak per tanggal `sampai` (sen mata uang dasar kecuali berakhiran _f)."""
    kode, p = m["code"], D(m["persen"]) / 100
    if _aset_neto(kode, m["tanggal"]) != m["aset_neto"]:
        raise erp.Bad(f"buku {kode} sebelum {m['tanggal']} berubah sejak akuisisi; batalkan dan catat ulang")
    mutasi = _mutasi(kode, m["tanggal"], sampai)
    if p < 1 and any(n and erp.ACCOUNTS[a][1] == "E" for _, a, n in mutasi):
        raise erp.Bad(f"{kode}: modal/prive sesudah akuisisi pada anak tidak 100% belum didukung")
    r0 = rate_of(mata_uang, m["tanggal"])
    r1 = rate_of(mata_uang, sampai)
    na0 = D(m["aset_neto"])
    nci0 = D(m["nci_wajar"]) if m["metode"] == "WAJAR" else _bulat((1 - p) * na0)
    goodwill_f = _bulat(D(m["imbalan"]) / r0) + nci0 - na0
    #  laba rugi (kredit = untung) pada kurs tanggal transaksi, pembulatan sama dengan consolidate()
    laba = -sum((_bulat(D(n) * rate_of(mata_uang, d)) for d, a, n in mutasi if erp.ACCOUNTS[a][1] in "RX"), D(0))
    delta_f = D(_aset_neto(kode, sampai)) - na0
    nci_laba = _bulat((1 - p) * laba)
    #  NCI = (saldo awal + porsi perubahan aset neto) pada kurs penutup: sudah memuat porsi selisih translasi
    nci = _bulat((nci0 + (1 - p) * delta_f) * r1)
    diskon = D(0)
    if goodwill_f < 0:  # IFRS 3.34: keuntungan sekali, pada kurs akuisisi
        diskon, goodwill_f = _bulat(-goodwill_f * r0), D(0)
    return {
        "laba": laba, "nci_laba": nci_laba, "nci": nci, "goodwill": _bulat(goodwill_f * r1),
        "diskon": diskon, "porsi": p,
    }


def _pindah(total: dict, akun: str, n) -> None:
    total[akun] += D(n)


def terapkan(total: dict, unit: dict, akhir: str) -> tuple:
    """Terapkan kepemilikan satu entitas pada neraca saldo konsolidasi.

    Mengembalikan (termasuk_neraca, sesudah, sampai, info):
      None  -> entitas bukan anak terdaftar: consolidate() memakai perilaku lama;
      termasuk_neraca=False -> aset/liabilitasnya tidak digabung (sebelum akuisisi atau sesudah dilepas);
      (sesudah, sampai] -> rentang laba rugi/ekuitas entitas yang boleh digabung.
    """
    m = milik(unit["code"])
    if not m:
        return None
    lepas = m["lepas_tanggal"] if m["lepas_tanggal"] and m["lepas_tanggal"] <= akhir else None
    if akhir < m["tanggal"]:
        return False, m["tanggal"], m["tanggal"], None
    x = posisi(m, unit["currency"], lepas or akhir)
    info = eliminasi(total, m, x, lepas)
    return not lepas, m["tanggal"], lepas or akhir, info


def posisi_hiper(m: dict, mata_uang: str, sampai: str, angka: dict, ringkas: dict) -> dict:
    """Sama dengan posisi(), tetapi aset neto dan goodwill memakai unit pengukuran IAS 29 (IAS 21.43, 47)."""
    p = D(m["persen"]) / 100
    r0, r1 = rate_of(mata_uang, m["tanggal"]), rate_of(mata_uang, sampai)
    na0, f = D(m["aset_neto"]), ringkas["faktor_akuisisi"]
    nci0 = D(m["nci_wajar"]) if m["metode"] == "WAJAR" else _bulat((1 - p) * na0)
    goodwill_f = _bulat(D(m["imbalan"]) / r0) + nci0 - na0
    laba = -sum((n for a, n in angka.items() if erp.ACCOUNTS[a][1] in "RX"), D(0))
    nci = _bulat((nci0 * f + (1 - p) * (ringkas["aset_neto"] - ringkas["aset_neto_akuisisi"])) * r1)
    diskon = D(0)
    if goodwill_f < 0:
        diskon, goodwill_f = _bulat(-goodwill_f * r0), D(0)
    return {"laba": laba, "nci_laba": _bulat((1 - p) * laba), "nci": nci,
            "goodwill": _bulat(goodwill_f * f * r1), "diskon": diskon, "porsi": p}


def eliminasi(total: dict, m: dict, x: dict, lepas: str | None) -> dict:
    _pindah(total, NCI_LABA, x["nci_laba"])
    info = {"entitas": m["code"], "persen": m["persen"], "laba_nci": float(x["nci_laba"] / 100)}
    if not lepas:
        _pindah(total, INVESTASI, -m["imbalan"])
        _pindah(total, GOODWILL, x["goodwill"])
        _pindah(total, NCI, -x["nci"])
        _pindah(total, UNTUNG, -x["diskon"])
        info.update(goodwill=float(x["goodwill"] / 100), nci=float(x["nci"] / 100), status="DIKENDALIKAN")
    else:
        #  buku induk sudah membukukan hasil - biaya perolehan; laba porsi induk dan diskon pernah diakui grup,
        #  jadi dikeluarkan dari keuntungan pelepasan (IFRS 10 B98). Selisih translasi porsi induk ikut
        #  terdaur ulang dengan sendirinya (IAS 21.48); porsi NCI dihapus bersama NCI (IAS 21.48B).
        _pindah(total, UNTUNG, x["laba"] - x["nci_laba"])
        untung = D(m["lepas_hasil"] + m["lepas_sisa"] - m["imbalan"]) - (x["laba"] - x["nci_laba"]) - x["diskon"]
        info.update(status="DILEPAS", tanggal_lepas=lepas, untung_pelepasan=float(untung / 100))
    return info


def rapikan(total: dict) -> None:
    """Untung dan rugi pelepasan disajikan satu arah."""
    bersih = total[UNTUNG] + total[RUGI]
    total[UNTUNG], total[RUGI] = (bersih, D(0)) if bersih < 0 else (D(0), bersih)


def _tanggal(x) -> str:
    hari = erp.day_of(x or erp.today())
    if hari > erp.today():
        raise erp.Bad("tanggal tidak boleh di masa depan")
    return hari


def a_akuisisi(d, u):
    """Catat akuisisi: jurnal induk Dr 1700 / Cr 1000 dan daftar kepemilikan, atomik."""
    e = entity(d.get("entity"))
    kode, hari, imbalan = e["code"], _tanggal(d.get("tanggal")), erp.sen(d.get("imbalan"))
    persen = D(str(d.get("persen") or "0").replace(",", "."))
    metode = str(d.get("metode") or "PROPORSI").upper()
    if not imbalan or not (0 < persen <= 100) or metode not in ("PROPORSI", "WAJAR"):
        raise erp.Bad("isi imbalan > 0, persen 0-100, metode PROPORSI atau WAJAR")
    if persen <= 50 and str(d.get("pengendalian", "")).lower() != "ya":
        raise erp.Bad("porsi 50% atau kurang: isi pengendalian=ya bila kendali memang ada (IFRS 10 par. 6)")
    nci_wajar = erp.sen(d.get("nci_wajar")) if metode == "WAJAR" and persen < 100 else 0
    if metode == "WAJAR" and persen < 100 and not nci_wajar:
        raise erp.Bad("metode WAJAR: isi nci_wajar (mata uang entitas)")
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"grup:{kode}",))
        if milik(kode):
            raise erp.Bad("entitas ini sudah terdaftar; perubahan porsi belum didukung")
        neto = _aset_neto(kode, hari)
        if not v.sql("SELECT 1 FROM gl_entries e JOIN gl_entity t ON t.entry_id=e.id WHERE t.entity=%s AND e.day<=%s LIMIT 1",
                     (kode, hari)).fetchone():
            raise erp.Bad("catat dulu saldo awal entitas (ent_journal) bertanggal paling lambat tanggal akuisisi")
        r0 = rate_of(e["currency"], hari)
        nci0 = D(nci_wajar) if nci_wajar else _bulat((1 - persen / 100) * neto)
        if _bulat(D(imbalan) / r0) + nci0 - neto < 0 and str(d.get("sudah_dinilai_ulang", "")).lower() != "ya":
            raise erp.Bad("imbalan di bawah aset neto: nilai ulang dulu (IFRS 3 par. 36), lalu isi sudah_dinilai_ulang=ya")
        if not erp.post(hari, f"Akuisisi {persen}% {kode}", [(INVESTASI, imbalan, 0), ("1000", 0, imbalan)],
                        f"akuisisi:{kode}:{v.now()}", u["name"]):
            raise erp.Bad("jurnal akuisisi sudah ada")
        v.sql("INSERT INTO ent_milik(code,persen,tanggal,imbalan,aset_neto,metode,nci_wajar,oleh) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
              (kode, str(persen), hari, imbalan, neto, metode, nci_wajar, u["name"]))
    return f"akuisisi {kode} dicatat"


def a_lepas(d, u):
    """Hilang kendali penuh: jurnal induk dan status kepemilikan, atomik."""
    e = entity(d.get("entity"))
    kode, hari = e["code"], _tanggal(d.get("tanggal"))
    hasil, sisa = erp.sen(d.get("hasil")), erp.sen(d.get("nilai_wajar_sisa") or 0)
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"grup:{kode}",))
        m = milik(kode)
        if not m or m["lepas_tanggal"]:
            raise erp.Bad("entitas bukan anak yang masih dikendalikan")
        if hari <= m["tanggal"]:
            raise erp.Bad("tanggal pelepasan harus sesudah akuisisi")
        if not hasil and not sisa:
            raise erp.Bad("isi hasil penjualan dan/atau nilai_wajar_sisa")
        buku = erp.balances(to=hari, entity=kode)
        if buku["1300"] or buku["2300"]:
            raise erp.Bad("selesaikan dulu saldo antar-entitas anak ini (netting_antar_entitas)")
        posisi(m, e["currency"], hari)  # gagal di sini bila kurs atau data tidak sah
        untung = hasil + sisa - m["imbalan"]
        baris = [("1000", hasil, 0), (SISA, sisa, 0), (INVESTASI, 0, m["imbalan"]),
                 (UNTUNG, 0, untung) if untung >= 0 else (RUGI, -untung, 0)]
        if not erp.post(hari, f"Pelepasan {kode}", baris, f"lepas:{kode}:{v.now()}", u["name"]):
            raise erp.Bad("jurnal pelepasan sudah ada")
        v.sql("UPDATE ent_milik SET lepas_tanggal=%s, lepas_hasil=%s, lepas_sisa=%s, oleh=%s WHERE code=%s",
              (hari, hasil, sisa, u["name"], kode))
    return f"kendali atas {kode} dilepas"


def a_batal(d, u):
    """Koreksi salah input: balik jurnal terakhir (pelepasan, atau akuisisi) selama periodenya masih terbuka."""
    kode = entity(d.get("entity"))["code"]
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"grup:{kode}",))
        m = milik(kode)
        if not m:
            raise erp.Bad("entitas tidak terdaftar sebagai anak")
        jenis, hari = ("lepas", m["lepas_tanggal"]) if m["lepas_tanggal"] else ("akuisisi", m["tanggal"])
        e = v.sql("SELECT id FROM gl_entries WHERE src LIKE %s ORDER BY id DESC LIMIT 1", (f"{jenis}:{kode}:%",)).fetchone()
        if not e:
            raise erp.Bad("jurnal asal tidak ditemukan")
        baris = [(r["account"], r["credit"], r["debit"], None, (r["cost_center"], r["profit_center"], r["segment"]))
                 for r in erp.all_("SELECT * FROM gl_lines WHERE entry_id=%s", (e[0],))]
        erp.post(hari, f"Batal {jenis} {kode}", baris, f"batal:{e[0]}", u["name"])
        if jenis == "lepas":
            v.sql("UPDATE ent_milik SET lepas_tanggal=NULL, lepas_hasil=0, lepas_sisa=0 WHERE code=%s", (kode,))
        else:
            v.sql("DELETE FROM ent_milik WHERE code=%s", (kode,))
    return f"{jenis} {kode} dibatalkan"


def a_daftar(d, u):
    return [
        {"entitas": r["code"], "persen": r["persen"], "tanggal": r["tanggal"], "imbalan": erp.rm(r["imbalan"]),
         "metode": r["metode"], "dilepas": r["lepas_tanggal"] or ""}
        for r in erp.all_("SELECT * FROM ent_milik ORDER BY code")
    ]


def nilai(action: str, d: dict) -> int:
    """Nilai uang untuk persetujuan dua orang (sen mata uang dasar)."""
    if action == "anak_akuisisi":
        return erp.sen(d.get("imbalan"))
    if action == "anak_lepas":
        return erp.sen(d.get("hasil") or 0) + erp.sen(d.get("nilai_wajar_sisa") or 0)
    m = milik(entity(d.get("entity"))["code"])
    return (m["lepas_hasil"] + m["lepas_sisa"] or m["imbalan"]) if m else 0


def pasang(erp_, base_, kurs, entitas) -> None:
    global erp, v, rate_of, entity
    erp, v, rate_of, entity = erp_, base_, kurs, entitas
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {"anak_akuisisi": ("owner", a_akuisisi), "anak_lepas": ("owner", a_lepas),
         "anak_batal": ("owner", a_batal), "anak_daftar": ("report", a_daftar)},
        baca={"anak_daftar"},
    )

