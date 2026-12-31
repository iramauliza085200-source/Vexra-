"""Potongan wajib gaji Malaysia 2026-2027: KWSP (EPF), PERKESO (SOCSO, EIS, SKBBK), dan PCB (MTD).

Sumber: kwsp.gov.my (kadar Jadual Ketiga), perkeso.gov.my (kadar dan plafon RM6,000; SKBBK 0.75% sejak
1 Juni 2026), LHDN "Specification for MTD Calculations Using Computerized Calculation 2026".
Jalur upah: KWSP band RM20 (sampai RM5,000) dan RM100 (sampai RM20,000) dari batas ATAS, dibulatkan ke
ringgit ke atas; PERKESO dari titik TENGAH band RM100, dibulatkan ke 5 sen ke atas. Cocokkan dengan jadual
resmi sebelum dipakai. Asumsi: lembur tidak kena KWSP; bonus tidak kena PERKESO; bonus = remunerasi tambahan PCB.
PCB 2027 (Budget 2027): relief individu RM12,000 dan Jadual 1 baru menurut spesifikasi PCB 2027 LHDN; angkanya
diambil dari gajicalculator.com/guides/budget-2027/ yang merujuk PDF itu (PDF LHDN belum diperiksa langsung).
KWSP dan PERKESO 2027 memakai tabel yang sama dengan 2026. Tahun lain DITOLAK sampai tabelnya diperbarui. Semua uang dalam sen.
File teks CP39 (e-Data PCB): tata letak Exhibit 5 spesifikasi PCB LHDN (salinan 2024). CP38 tidak dipotong sistem ini,
jadi dilaporkan nol. Kode negara paspor tidak ada di spesifikasi: diisi pemakai (2 huruf).
Tidak dihitung: TP1/TP3 otomatis, REP/C-suite, anak dengan relief khusus, upah di bawah RM200.
"""

import re
from datetime import date
from decimal import Decimal, ROUND_DOWN

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi
import vexra_v31_erp as erp
import vexra_v31_gaji_sandi as gaji

WARGA = ("WARGA", "PR", "ASING")
PLAFON_PERKESO = 600_000
#  Jadual 1 LHDN: (M ringgit, tarif %, B kategori 1&3, B kategori 2)
_BAWAH = ((5000, 1, -400, -800), (20000, 3, -250, -650), (35000, 6, 600, 600), (50000, 11, 1500, 1500))
#  tahun pajak -> (relief individu, Jadual 1)
PAJAK = {
    2026: (9000, _BAWAH + ((70000, 19, 3700, 3700), (100000, 25, 9400, 9400), (400000, 26, 84400, 84400),
                           (600000, 28, 136400, 136400), (2000000, 30, 528400, 528400))),
    2027: (12000, _BAWAH + ((70000, 18, 3700, 3700), (100000, 24, 9100, 9100), (150000, 25, 21100, 21100),
                            (400000, 26, 83600, 83600), (600000, 28, 135600, 135600), (1000000, 30, 247600, 247600))),
}

SKEMA = """
CREATE TABLE IF NOT EXISTS hr_profil_pajak(tenant_id TEXT NOT NULL, emp BIGINT NOT NULL, lahir TEXT NOT NULL, warga TEXT NOT NULL,
 residen BIGINT NOT NULL, kategori BIGINT NOT NULL, anak BIGINT NOT NULL, difabel BIGINT NOT NULL, pasangan_difabel BIGINT NOT NULL,
 skbbk BIGINT NOT NULL, zakat BIGINT NOT NULL, PRIMARY KEY(tenant_id, emp));
CREATE TABLE IF NOT EXISTS hr_statutori(tenant_id TEXT NOT NULL, period TEXT NOT NULL, emp BIGINT NOT NULL, upah BIGINT NOT NULL,
 bonus BIGINT NOT NULL, epf_pekerja BIGINT NOT NULL, epf_majikan BIGINT NOT NULL, socso_pekerja BIGINT NOT NULL,
 socso_majikan BIGINT NOT NULL, eis_pekerja BIGINT NOT NULL, eis_majikan BIGINT NOT NULL, skbbk BIGINT NOT NULL,
 pcb BIGINT NOT NULL, zakat BIGINT NOT NULL, PRIMARY KEY(tenant_id, period, emp));
CREATE TABLE IF NOT EXISTS hr_id_pajak(tenant_id TEXT NOT NULL, emp BIGINT NOT NULL, no_cukai TEXT, kode_istri TEXT, ic_lama TEXT,
 ic_baru TEXT, paspor TEXT, negara TEXT, no_pekerja TEXT, rahasia TEXT, PRIMARY KEY(tenant_id, emp));
"""


def _atas(n: int, kelipatan: int) -> int:
    return -(-n // kelipatan) * kelipatan


def epf(upah: int, umur: int, warga: str) -> tuple:
    """(pekerja, majikan) sen."""
    if upah <= 1000:
        return 0, 0
    if warga == "ASING":
        if umur >= 75:
            return 0, 0
        return _atas(upah * 2 // 100, 100), _atas(upah * 2 // 100, 100)
    if upah > 2_000_000:
        batas = upah
    else:
        batas = _atas(upah, 2000 if upah <= 500_000 else 10000)
    kecil = batas <= 500_000
    if umur < 60:
        p, m = Decimal("11"), Decimal("13" if kecil else "12")
    elif warga == "PR":
        p, m = Decimal("5.5"), Decimal("6.5" if kecil else "6")
    else:
        p, m = Decimal(0), Decimal(4)
    return tuple(_atas(int((batas * t / 100).to_integral_value(rounding="ROUND_CEILING")), 100) for t in (p, m))


def _perkeso(upah: int, tarif: str) -> int:
    """Jumlah band: titik tengah band RM100 x tarif, dibulatkan ke 5 sen ke atas."""
    if not upah:
        return 0
    if upah < 20000:
        raise erp.Bad("upah di bawah RM200 memakai band khusus PERKESO: isi manual")
    tengah = _atas(min(upah, PLAFON_PERKESO), 10000) - 5000
    nilai = int((tengah * Decimal(tarif) / 100).to_integral_value(rounding="ROUND_CEILING"))
    return _atas(nilai, 5)


def perkeso(upah: int, umur: int, warga: str, skbbk: bool, periode: str) -> dict:
    tua = umur >= 60
    eis = 0 if warga == "ASING" or not 18 <= umur < 60 else _perkeso(upah, "0.2")
    return {
        "socso_pekerja": 0 if tua else _perkeso(upah, "0.5"),
        "socso_majikan": _perkeso(upah, "1.25" if tua else "1.75"),
        "eis_pekerja": eis,
        "eis_majikan": eis,
        "skbbk": _perkeso(upah, "0.75") if periode >= "2026-06" and (skbbk or warga == "ASING") else 0,
    }


def _cukai(p: Decimal, kategori: int, jadual: tuple) -> Decimal:
    """(P - M) x R + B, dalam ringgit."""
    if p <= 5000:
        return Decimal(0)
    m, r, b13, b2 = [x for x in jadual if p > x[0]][-1]
    return (p - m) * r / 100 + (b2 if kategori == 2 else b13)


def _potong2(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), ROUND_DOWN)


def pcb(bulan: int, biasa: int, tambahan: int, k1: int, kt: int, lalu_y: int, lalu_k: int, lalu_x: int, lalu_z: int,
        zakat: int, profil: dict, tahun: int) -> int:
    """PCB bulan ini (sen), metode komputer. biasa/tambahan = remunerasi; k1/kt = KWSP atas masing-masing."""
    if not profil["residen"]:
        return int((Decimal(biasa + tambahan) * 30 / 100).to_integral_value(rounding="ROUND_CEILING"))
    rm = lambda s: Decimal(s) / 100
    n, kat, cap = 12 - bulan, profil["kategori"], Decimal(4000)
    y1, z = rm(biasa), rm(lalu_z)
    k, k1r = min(rm(lalu_k), cap), rm(k1)
    k1r = min(k1r, cap - k)
    individu, jadual = PAJAK[tahun]
    relief = Decimal(individu)
    relief += 7000 if profil["difabel"] else 0
    if kat == 2:
        relief += 4000 + (6000 if profil["pasangan_difabel"] else 0)
    if kat in (2, 3):
        relief += 2000 * profil["anak"]

    def kena(yt, ktr):
        sisa = cap - k - k1r - ktr
        k2 = min(_potong2(sisa / n), k1r) if n else Decimal(0)
        return _potong2(rm(lalu_y) - k + y1 - k1r + (y1 - k2) * n + yt - ktr - relief)

    x = rm(lalu_x)
    mtd = max(Decimal(0), _potong2((_cukai(kena(Decimal(0), Decimal(0)), kat, jadual) - (z + x)) / (n + 1)))
    tambah = Decimal(0)
    if tambahan:
        ktr = min(rm(kt), cap - k - k1r)
        setahun = _cukai(kena(rm(tambahan), ktr), kat, jadual)
        tambah = max(Decimal(0), _potong2(setahun - z - (x + mtd * (n + 1))))
    total = mtd + tambah
    if total < 10:
        return 0
    bersih = max(Decimal(0), total - rm(zakat))
    return _atas(int((bersih * 100).to_integral_value(rounding="ROUND_CEILING")), 5)


def _umur(lahir: str, periode: str) -> int:
    l, awal = date.fromisoformat(lahir), date.fromisoformat(periode + "-01")
    return awal.year - l.year - ((awal.month, awal.day) < (l.month, l.day))


def potong(emp: int, periode: str, upah_biasa: int, lembur: int, bonus: int):
    """Dipanggil erp.payroll. None bila karyawan belum punya profil (potongan manual tetap berlaku).
    upah_biasa = gaji dan tunjangan bulan ini (tanpa lembur dan bonus). Mengembalikan (potongan pekerja, beban majikan)."""
    r = next(iter(gaji.baca("hr_profil_pajak", "WHERE tenant_id=%s AND emp=%s", (erp.TENANT, emp))), None)
    if not r:
        return None
    tahun = int(periode[:4])
    if tahun not in PAJAK:
        raise erp.Bad(f"tarif statutori hanya untuk {', '.join(map(str, PAJAK))}; perbarui vexra_v31_statutori untuk {tahun}")
    umur = _umur(r["lahir"], periode)
    e_p, e_m = epf(upah_biasa + bonus, umur, r["warga"])
    k1 = epf(upah_biasa, umur, r["warga"])[0]
    s = perkeso(upah_biasa + lembur, umur, r["warga"], bool(r["skbbk"]), periode)
    lalu = gaji.baca("hr_statutori", "WHERE tenant_id=%s AND emp=%s AND period>=%s AND period<%s",
                     (erp.TENANT, emp, periode[:4] + "-01", periode))
    l = [sum(x["upah"] + x["bonus"] for x in lalu)] + [sum(x[k] for x in lalu) for k in ("epf_pekerja", "pcb", "zakat")]
    cukai = pcb(int(periode[5:7]), upah_biasa + lembur, bonus, k1, max(0, e_p - k1), int(l[0]), int(l[1]), int(l[2]), int(l[3]),
                r["zakat"], dict(r), tahun)
    gaji.tulis("hr_statutori", {
        "tenant_id": erp.TENANT, "period": periode, "emp": emp, "upah": upah_biasa + lembur, "bonus": bonus,
        "epf_pekerja": e_p, "epf_majikan": e_m, "socso_pekerja": s["socso_pekerja"], "socso_majikan": s["socso_majikan"],
        "eis_pekerja": s["eis_pekerja"], "eis_majikan": s["eis_majikan"], "skbbk": s["skbbk"], "pcb": cukai,
        "zakat": r["zakat"]})
    pekerja = e_p + s["socso_pekerja"] + s["eis_pekerja"] + s["skbbk"] + cukai + r["zakat"]
    return pekerja, e_m + s["socso_majikan"] + s["eis_majikan"]


def a_profil(d, u):
    emp = erp.whole(d.get("emp"), 1, 2_000_000_000)
    if not v.sql("SELECT 1 FROM employees WHERE id=%s", (emp,)).fetchone():
        raise erp.Bad("karyawan tidak ditemukan")
    warga = str(d.get("warga") or "WARGA").upper()
    if warga not in WARGA:
        raise erp.Bad("warga: WARGA, PR, atau ASING")
    ya = lambda k, awal="tidak": int(str(d.get(k) or awal).lower() in ("1", "ya", "true"))
    kat, anak = erp.whole(d.get("kategori") or 1, 1, 3), erp.whole(d.get("anak") or 0, 0, 20)
    if kat == 1 and anak:
        raise erp.Bad("kategori 1 (lajang) tanpa anak; orang tua tunggal memakai kategori 3")
    baris = (erp.TENANT, emp, erp.day_of(d.get("lahir")), warga, ya("residen", "ya"), kat, anak, ya("difabel"),
             ya("pasangan_difabel"), ya("skbbk", "ya"), erp.sen(d.get("zakat") or 0))
    with v.tx():
        v.sql("DELETE FROM hr_profil_pajak WHERE tenant_id=%s AND emp=%s", (erp.TENANT, emp))
        gaji.tulis("hr_profil_pajak", dict(zip(("tenant_id", "emp") + gaji.TABEL["hr_profil_pajak"][1], baris)))
    return "profil tersimpan; kosongkan potongan/beban manual karyawan bila sudah berisi KWSP/PERKESO/PCB"


def a_rincian(d, u):
    periode = str(d.get("periode") or erp.today()[:7])
    nama = {r["id"]: r["name"] for r in erp.all_("SELECT id,name FROM employees")}
    rows = [{**r, "name": nama[r["emp"]]} for r in gaji.baca(
        "hr_statutori", "WHERE tenant_id=%s AND period=%s ORDER BY emp", (erp.TENANT, periode)) if r["emp"] in nama]
    teks = ("tenant_id", "period", "emp", "name")
    return [{k: (x if k in teks else erp.rm(x)) for k, x in r.items() if k != "tenant_id"} for r in rows]


def _isi(d, k: str, pola: str, pesan: str) -> str:
    s = str(d.get(k) or "").strip().upper()
    if s and not re.fullmatch(pola, s):
        raise erp.Bad(pesan)
    return s


def a_id_pajak(d, u):
    emp = erp.whole(d.get("emp"), 1, 2_000_000_000)
    if not v.sql("SELECT 1 FROM employees WHERE id=%s", (emp,)).fetchone():
        raise erp.Bad("karyawan tidak ditemukan")
    x = {"no_cukai": _isi(d, "no_cukai", r"\d{1,10}", "no_cukai: maksimal 10 angka, tanpa SG/OG"),
         "kode_istri": _isi(d, "kode_istri", r"\d", "kode_istri: satu angka 0-9") or "0",
         "ic_lama": _isi(d, "ic_lama", r"[A-Z0-9]{1,12}", "ic_lama: huruf/angka, maksimal 12"),
         "ic_baru": _isi(d, "ic_baru", r"\d{12}", "ic_baru: 12 angka tanpa '-'"),
         "paspor": _isi(d, "paspor", r"[A-Z0-9]{1,12}", "paspor: huruf/angka, maksimal 12"),
         "negara": _isi(d, "negara", r"[A-Z]{2}", "negara: kode 2 huruf"),
         "no_pekerja": _isi(d, "no_pekerja", r"[A-Z0-9]{1,10}", "no_pekerja: huruf/angka, maksimal 10")}
    if not (x["no_cukai"] or x["ic_lama"] or x["ic_baru"] or x["paspor"]):
        raise erp.Bad("isi minimal satu: no_cukai, ic_lama, ic_baru, atau paspor")
    if x["paspor"] and not x["negara"]:
        raise erp.Bad("paspor memerlukan kode negara")
    with v.tx():
        v.sql("DELETE FROM hr_id_pajak WHERE tenant_id=%s AND emp=%s", (erp.TENANT, emp))
        gaji.tulis("hr_id_pajak", {"tenant_id": erp.TENANT, "emp": emp, **x})
    return "identitas pajak tersimpan"


def _angka(n: int, lebar: int) -> str:
    s = str(n).zfill(lebar)
    if n < 0 or len(s) > lebar:
        raise erp.Bad("jumlah melebihi lebar kolom CP39")
    return s


def a_cp39(d, u):
    """File teks PCB bulanan dari angka yang sudah dihitung payroll (hr_statutori), bukan diketik ulang."""
    periode = str(d.get("periode") or "")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", periode):
        raise erp.Bad("periode: YYYY-MM")
    nomor = []
    for k in ("majikan_hq", "majikan"):
        s = str(d.get(k) or "").strip()
        if not re.fullmatch(r"\d{1,10}", s):
            raise erp.Bad(f"{k}: nomor majikan E, maksimal 10 angka tanpa huruf E")
        nomor.append(s.zfill(10))
    nama = {r["id"]: r["name"] for r in erp.all_("SELECT id,name FROM employees")}
    ident = {r["emp"]: r for r in gaji.baca("hr_id_pajak", "WHERE tenant_id=%s", (erp.TENANT,))}
    baris, total, kurang = [], 0, []
    for r in gaji.baca("hr_statutori", "WHERE tenant_id=%s AND period=%s ORDER BY emp", (erp.TENANT, periode)):
        pcb_sen = int(r["pcb"])
        if not pcb_sen:
            continue
        i = ident.get(r["emp"])
        orang = str(nama.get(r["emp"], "")).strip().upper()
        if not i or not orang or len(orang) > 60 or not orang.isascii() or not orang.isprintable():
            kurang.append(f"#{r['emp']}")
            continue
        total += pcb_sen
        baris.append("D" + i["no_cukai"].zfill(10) + i["kode_istri"] + orang.ljust(60) + i["ic_lama"].ljust(12)
                     + i["ic_baru"].ljust(12) + i["paspor"].ljust(12) + (i["negara"] if i["paspor"] else "").ljust(2)
                     + _angka(pcb_sen, 8) + _angka(0, 8) + i["no_pekerja"].ljust(10))
    if kurang:
        raise erp.Bad("lengkapi identitas pajak atau nama (ASCII, maks. 60) untuk karyawan " + ", ".join(kurang))
    if not baris:
        raise erp.Bad("tidak ada PCB pada periode ini")
    tahun, bulan = periode.split("-")
    kepala = "H" + "".join(nomor) + tahun + bulan + _angka(total, 10) + _angka(len(baris), 5) + _angka(0, 10) + _angka(0, 5)
    return {"nama": f"{nomor[1]}{bulan}_{tahun}.txt", "teks": "\r\n".join([kepala, *baris]) + "\r\n",
            "jumlah": len(baris), "total_pcb": erp.rm(total)}


#  Kode kotak formulir EA (C.P.8A). SENGAJA KOSONG: isi dari formulir resmi LHDN tahun berjalan, jangan ditebak.
#  Selama masih ada yang kosong, keluaran ditandai DRAF dan bukan pengganti C.P.8A.
KODE_EA = dict.fromkeys((
    "no_majikan", "nama", "no_cukai", "ic", "no_pekerja", "bulan", "gaji", "lembur", "bonus", "tunjangan",
    "jumlah_kasar", "pcb", "cp38", "zakat", "kwsp_pekerja", "perkeso_pekerja", "bebas_pajak"), "")


def a_ea(d, u):
    """Angka setahun per karyawan untuk EA, dijumlah dari slip gaji dan potongan yang benar-benar dibukukan."""
    tahun = str(erp.whole(d.get("tahun"), 2000, 2100))
    no_e = str(d.get("majikan") or "").strip()
    if not re.fullmatch(r"\d{1,10}", no_e):
        raise erp.Bad("majikan: nomor E, maksimal 10 angka tanpa huruf E")
    satu = erp.whole(d.get("emp"), 1, 2_000_000_000) if d.get("emp") else None
    rentang = (tahun + "-01", tahun + "-12")
    slip, potong, tambah = {}, {}, {}
    for r in gaji.baca("payslips", "WHERE period BETWEEN %s AND %s ORDER BY emp,period", rentang):
        if satu in (None, r["emp"]):
            slip.setdefault(r["emp"], []).append(r)
    if not slip:
        raise erp.Bad("tidak ada slip gaji pada tahun itu")
    for r in gaji.baca("hr_statutori", "WHERE tenant_id=%s AND period BETWEEN %s AND %s", (erp.TENANT, *rentang)):
        potong.setdefault(r["emp"], []).append(r)
    for r in gaji.baca("hr_gaji_tambahan", "WHERE period BETWEEN %s AND %s", rentang):
        #  tambahan hanya dihitung bila bulannya benar-benar sudah digaji
        if any(s["period"] == r["period"] for s in slip.get(r["emp"], [])):
            tambah.setdefault((r["emp"], r["jenis"]), []).append(int(r["sen"]))
    nama = {r["id"]: r["name"] for r in erp.all_("SELECT id,name FROM employees")}
    ident = {r["emp"]: r for r in gaji.baca("hr_id_pajak", "WHERE tenant_id=%s", (erp.TENANT,))}
    karyawan = []
    for emp, baris in slip.items():
        i, p = ident.get(emp) or {}, potong.get(emp, [])
        jumlah = lambda *k: erp.rm(sum(int(x[a]) for x in p for a in k)) if p else ""
        kasar = sum(int(x["gross"]) for x in baris)
        t = {j: sum(tambah.get((emp, j), [])) for j in ("LEMBUR", "BONUS", "TUNJANGAN")}
        nilai = {
            "no_majikan": no_e, "nama": nama.get(emp, ""), "no_cukai": i.get("no_cukai") or "",
            "ic": i.get("ic_baru") or i.get("ic_lama") or i.get("paspor") or "", "no_pekerja": i.get("no_pekerja") or "",
            "bulan": len(baris), "gaji": erp.rm(kasar - sum(t.values())), "lembur": erp.rm(t["LEMBUR"]),
            "bonus": erp.rm(t["BONUS"]), "tunjangan": erp.rm(t["TUNJANGAN"]), "jumlah_kasar": erp.rm(kasar),
            "pcb": jumlah("pcb"), "cp38": "", "zakat": jumlah("zakat"), "kwsp_pekerja": jumlah("epf_pekerja"),
            "perkeso_pekerja": jumlah("socso_pekerja", "eis_pekerja", "skbbk"), "bebas_pajak": "",  # tidak dicatat sistem
        }
        kurang = [k for k in ("no_cukai", "ic") if not nilai[k]]
        if len(p) != len(baris):
            kurang.append(f"potongan statutori hanya {len(p)} dari {len(baris)} bulan")
        karyawan.append({"emp": emp, **nilai, "perlu_diperiksa": kurang})
    belum = [k for k, kode in KODE_EA.items() if not kode]
    teks = [("DRAF DATA EA, BUKAN C.P.8A" if belum else "DATA EA") + f" TAHUN {tahun}"]
    for x in karyawan:
        teks.append("")
        teks += [f"[{KODE_EA[k]}] {k}: {x[k]}" for k in KODE_EA]
        if x["perlu_diperiksa"]:
            teks.append("PERIKSA: " + "; ".join(x["perlu_diperiksa"]))
    return {"nama": f"draf_ea_{tahun}.txt", "teks": "\n".join(teks) + "\n", "draf": bool(belum), "karyawan": karyawan}


def pasang() -> None:
    v._db.executescript(SKEMA)
    migrasi.naik(v._db, "013_statutori_sandi")
    gaji.segel_lama()  # baris polos lama disandikan saat FIELD_KEY pertama diisi
    erp.daftarkan_aksi({"gaji_profil": ("hr", a_profil), "statutori_rincian": ("hr", a_rincian),
                        "gaji_id_pajak": ("hr", a_id_pajak), "pcb_cp39": ("hr", a_cp39),
                        "gaji_ea": ("hr", a_ea)}, baca={"statutori_rincian", "pcb_cp39", "gaji_ea"})

