"""Pindai kebocoran grup dari berkas ekspor sistem apa pun (CSV atau .xlsx). Hanya membaca; tidak menyimpan apa pun.

pembayaran : pembayaran dobel, juga lintas anak usaha; nomor invoice yang dibedakan tanda baca atau huruf O/angka 0
rekening   : rekening pemasok yang sama dengan karyawan, dan satu rekening dipakai beberapa pemasok
utang      : potensi netting antar anak usaha per mata uang (mesin vexra_v31_netting)
Temuan adalah petunjuk untuk diperiksa, bukan vonis. Tes: python test_pindai.py
"""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

import vexra_v31_erp as erp
import vexra_v31_impor_data as impor
import vexra_v31_netting as netting

KOLOM = {
    "pembayaran": (("entitas", "pemasok", "invoice", "tanggal", "jumlah", "mata_uang"), ()),
    "rekening": (("pihak", "nama", "rekening"), ()),
    "utang": (("debitur", "kreditur", "jumlah", "mata_uang"), ()),
}
MAKS = 10_000
JARAK_HARI = 7
BENTUK = re.compile(r"\b(sdn|bhd|berhad|pt|cv|tbk|pte|ltd|limited|inc|llc|plc|gmbh|co|corp)\b")
ANGKA = re.compile(r"(\d{1,3}(,\d{3})+|\d+)(\.\d{1,2})?")


def _sen(x: str, no: int) -> int:
    if not ANGKA.fullmatch(x):
        raise erp.Bad(f"baris {no}: jumlah harus seperti 1234.50 atau 1,234.50")
    sen = int(Decimal(x.replace(",", "")) * 100)
    if sen <= 0:
        raise erp.Bad(f"baris {no}: jumlah harus lebih dari 0")
    return sen


def _nama(x: str) -> str:
    bersih = re.sub(r"[^\w ]", " ", x.casefold())
    return " ".join(BENTUK.sub(" ", bersih).split()) or " ".join(bersih.split())


def _invoice(x: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", x.upper()).replace("O", "0")


def _temuan(jenis, rincian, mata_uang="", sen=None, tindakan="") -> dict:
    return {"jenis": jenis, "rincian": rincian, "mata_uang": mata_uang,
            "nilai": "" if sen is None else erp.rm(sen), "tindakan": tindakan}


def pindai_pembayaran(baris: list) -> list:
    sama = defaultdict(list)
    for no, x in baris:
        sama[_nama(x["pemasok"]), x["mata_uang"].upper(), _sen(x["jumlah"], no)].append(
            (date.fromisoformat(erp.day_of(x["tanggal"])), _invoice(x["invoice"]), x["entitas"], x["invoice"], no))
    hasil = []
    for (_, mu, sen), daftar in sama.items():
        per_invoice = defaultdict(list)
        for t in daftar:
            per_invoice[t[1]].append(t)
        for kelompok in per_invoice.values():
            if len(kelompok) > 1:
                di = ", ".join(f"{t[2]} {t[3]} {t[0]} (baris {t[4]})" for t in sorted(kelompok))
                hasil.append(_temuan("DOBEL_INVOICE", di, mu, sen * (len(kelompok) - 1), "minta bukti; tagih balik kelebihan"))
        tunggal = sorted(k[0] for k in per_invoice.values() if len(k) == 1)
        for a, b in zip(tunggal, tunggal[1:]):
            if (b[0] - a[0]).days <= JARAK_HARI:
                hasil.append(_temuan("PERLU_CEK", f"{a[3]} (baris {a[4]}) dan {b[3]} (baris {b[4]}): nilai sama, "
                                     f"selisih {(b[0] - a[0]).days} hari", mu, sen, "pastikan dua tagihan berbeda"))
    return hasil


def pindai_rekening(baris: list) -> list:
    peta = defaultdict(lambda: defaultdict(dict))
    for no, x in baris:
        pihak = x["pihak"].upper()
        rek = re.sub(r"[^A-Z0-9]", "", x["rekening"].upper())
        if pihak not in ("PEMASOK", "KARYAWAN") or len(rek) < 5:
            raise erp.Bad(f"baris {no}: pihak harus PEMASOK atau KARYAWAN dengan rekening sah")
        peta[rek][pihak][_nama(x["nama"])] = x["nama"]
    hasil = []
    for rek, p in peta.items():
        samar = "****" + rek[-4:]  # nomor penuh tidak pernah dikembalikan
        pemasok, karyawan = sorted(p["PEMASOK"].values()), sorted(p["KARYAWAN"].values())
        if pemasok and karyawan:
            hasil.append(_temuan("PEMASOK_SEREKENING_KARYAWAN", f"{samar}: {', '.join(pemasok)} dan {', '.join(karyawan)}",
                                 tindakan="tahan pembayaran, periksa benturan kepentingan"))
        if len(pemasok) > 1:
            hasil.append(_temuan("SATU_REKENING_BANYAK_PEMASOK", f"{samar}: {', '.join(pemasok)}",
                                 tindakan="verifikasi pemilik rekening ke bank"))
    return hasil


def pindai_utang(baris: list) -> list:
    per_mata_uang = defaultdict(list)
    for no, x in baris:
        if _nama(x["debitur"]) == _nama(x["kreditur"]):
            raise erp.Bad(f"baris {no}: debitur sama dengan kreditur")
        per_mata_uang[x["mata_uang"].upper()].append((x["debitur"], x["kreditur"], _sen(x["jumlah"], no)))
    hasil = []
    for mu, utang in sorted(per_mata_uang.items()):
        r = netting.rencana(utang)
        kotor, bersih = sum(u[2] for u in utang), sum(t[2] for t in r["transfer"])
        hasil.append(_temuan("POTENSI_NETTING", f"{len(utang)} utang menjadi {len(r['transfer'])} transfer; "
                             f"kotor {erp.rm(kotor):,.2f}, perlu ditransfer {erp.rm(bersih):,.2f}", mu, kotor - bersih,
                             "sepakati perjanjian netting"))
        hasil += [_temuan("TRANSFER", f"{a} bayar {b}", mu, s) for a, b, s in r["transfer"]]
    return hasil


PINDAI = {"pembayaran": pindai_pembayaran, "rekening": pindai_rekening, "utang": pindai_utang}


def a_pindai(d, u):
    """jenis: pembayaran, rekening, utang. Isi csv atau xlsx (base64); tanggal berupa teks YYYY-MM-DD."""
    jenis = str(d.get("jenis", "")).strip().lower()
    if jenis not in PINDAI:
        raise erp.Bad("jenis: " + ", ".join(PINDAI))
    xlsx = d.get("xlsx")
    teks = impor._xlsx_ke_csv(erp.text(xlsx, 1_300_000)) if xlsx else erp.text(d.get("csv"), 1_300_000)
    baris = impor.baca_csv(teks, *KOLOM[jenis], MAKS)
    for no, x in baris:
        kosong = [k for k in KOLOM[jenis][0] if k not in x]
        if kosong:
            raise erp.Bad(f"baris {no}: kosong: {', '.join(kosong)}")
    temuan = PINDAI[jenis](baris)
    nilai = defaultdict(int)
    for t in temuan:
        if t["jenis"] in ("DOBEL_INVOICE", "POTENSI_NETTING"):
            nilai[t["mata_uang"]] += erp.sen(t["nilai"])
    ringkas = [_temuan("RINGKASAN", f"{len(baris)} baris diperiksa, {len(temuan)} catatan")]
    ringkas += [_temuan("TOTAL", "nilai dobel atau transfer yang bisa dihindari", mu, s) for mu, s in sorted(nilai.items())]
    return {"baris": ringkas + temuan}


def pasang() -> None:
    erp.daftarkan_aksi({"pindai_grup": ("owner", a_pindai)}, baca={"pindai_grup"})

