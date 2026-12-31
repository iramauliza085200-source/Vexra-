"""Poin loyalti dan voucher bernilai, dengan akuntansi IFRS 15.

Poin = hak material (IFRS 15 B39-B43): sebagian harga jual ditangguhkan menurut harga jual berdiri sendiri relatif
(nilai tebus x perkiraan penebusan), lalu diakui sebanding poin yang ditebus terhadap total yang diperkirakan ditebus;
sisanya diakui saat kedaluwarsa (B44-B46). Voucher bernilai = liabilitas sampai dipakai; sisa diakui saat kedaluwarsa
(aturan klaim tak diambil setempat, B47, harus diperiksa pemilik). Kode voucher hanya disimpan sebagai hash.
Perkiraan penebusan, nilai poin, dan dasarnya diisi pemilik. Tes: python test_loyalti.py
"""

import hashlib
import re
import secrets
from datetime import date, timedelta
from decimal import Decimal as D, ROUND_HALF_UP

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS loy_atur(tenant_id TEXT PRIMARY KEY, sen_per_poin BIGINT, nilai_poin BIGINT, tebus_persen BIGINT,
 umur_hari BIGINT, dasar TEXT);
CREATE TABLE IF NOT EXISTS loy_anggota(tenant_id TEXT, telp TEXT, nama TEXT, setuju TEXT, PRIMARY KEY(tenant_id, telp));
CREATE TABLE IF NOT EXISTS loy_lot(id BIGSERIAL PRIMARY KEY, tenant_id TEXT, telp TEXT, nota TEXT, poin BIGINT, sisa BIGINT,
 tangguh BIGINT, lepas BIGINT DEFAULT 0, harap TEXT, kedaluwarsa TEXT);
CREATE TABLE IF NOT EXISTS loy_voucher(tenant_id TEXT, sidik TEXT, nilai BIGINT, sisa BIGINT, kedaluwarsa TEXT, oleh TEXT,
 PRIMARY KEY(tenant_id, sidik));
CREATE TABLE IF NOT EXISTS loy_tebus(tenant_id TEXT, nota TEXT, lot BIGINT, poin BIGINT, lepas BIGINT, PRIMARY KEY(tenant_id, nota, lot));
"""
METODE = {"TUNAI": "1050", "KARTU": "1020", "QR": "1020", "TRANSFER": "1020"}


def _bulat(x) -> int:
    return int(D(str(x)).to_integral_value(ROUND_HALF_UP))


def akun_metode(metode) -> str:
    akun = METODE.get(str(metode or "TUNAI").upper())
    if not akun:
        raise erp.Bad("metode bayar: TUNAI, KARTU, QR, atau TRANSFER")
    return akun


def atur() -> dict | None:
    r = v.sql("SELECT * FROM loy_atur WHERE tenant_id=%s", (erp.TENANT,)).fetchone()
    return dict(r) if r else None


def telp_sah(x) -> str:
    t = re.sub(r"[ +\-]", "", str(x or ""))
    if not re.fullmatch(r"\d{8,15}", t):
        raise erp.Bad("nomor telepon 8 sampai 15 angka")
    return t


def anggota(telp: str) -> dict | None:
    r = v.sql("SELECT * FROM loy_anggota WHERE tenant_id=%s AND telp=%s", (erp.TENANT, telp)).fetchone()
    return dict(r) if r else None


def saldo(telp: str) -> int:
    return int(v.sql("SELECT COALESCE(SUM(sisa),0) FROM loy_lot WHERE tenant_id=%s AND telp=%s AND kedaluwarsa>=%s",
                     (erp.TENANT, telp, erp.today())).fetchone()[0])


def _jurnal(memo: str, debit: str, kredit: str, sen: int, src: str, oleh: str) -> None:
    if sen:
        erp.post(erp.today(), memo, [(debit, sen, 0), (kredit, 0, sen)], src, oleh)


def tebus(telp: str, poin: int, nota: str, oleh: str) -> tuple:
    """(potongan harga sen, pendapatan tangguhan yang diakui sen). Dipanggil di dalam transaksi penjualan."""
    a = atur()
    if not a or not anggota(telp):
        raise erp.Bad("anggota atau program poin belum ada")
    if poin > saldo(telp):
        raise erp.Bad("poin tidak cukup")
    butuh, akui = poin, 0
    for lot in erp.all_("SELECT * FROM loy_lot WHERE tenant_id=%s AND telp=%s AND sisa>0 AND kedaluwarsa>=%s "
                        "ORDER BY kedaluwarsa, id FOR UPDATE", (erp.TENANT, telp, erp.today())):
        n = min(butuh, lot["sisa"])
        dipakai = lot["poin"] - lot["sisa"] + n
        harus = _bulat(lot["tangguh"] * min(D(1), D(dipakai) / D(lot["harap"])))
        akui += harus - lot["lepas"]
        v.sql("UPDATE loy_lot SET sisa=sisa-%s, lepas=%s WHERE id=%s", (n, harus, lot["id"]))
        v.sql("INSERT INTO loy_tebus VALUES(%s,%s,%s,%s,%s)", (erp.TENANT, nota, lot["id"], n, harus - lot["lepas"]))
        butuh -= n
        if not butuh:
            break
    _jurnal(f"Penebusan poin {nota}", "2420", "4000", akui, f"poin:{erp.TENANT}:{nota}:tebus", oleh)
    return poin * a["nilai_poin"], akui


def peroleh(telp: str, dasar: int, nota: str, oleh: str) -> int:
    """Beri poin atas nilai jual bersih (tanpa pajak) dan tangguhkan bagiannya."""
    a = atur()
    if not a or not anggota(telp):
        return 0
    poin = dasar // a["sen_per_poin"]
    if not poin:
        return 0
    harap = D(poin) * a["tebus_persen"] / 100
    ssp = harap * a["nilai_poin"]
    tangguh = _bulat(D(dasar) * ssp / (D(dasar) + ssp))
    v.sql("INSERT INTO loy_lot(tenant_id,telp,nota,poin,sisa,tangguh,harap,kedaluwarsa) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
          (erp.TENANT, telp, nota, poin, poin, tangguh, str(harap),
           (date.fromisoformat(erp.today()) + timedelta(a["umur_hari"])).isoformat()))
    _jurnal(f"Penangguhan poin {nota}", "4000", "2420", tangguh, f"poin:{erp.TENANT}:{nota}:peroleh", oleh)
    return poin


def batal(nota: str, oleh: str) -> None:
    """Balikkan poin sebuah nota di dalam transaksi void: poin ditebus kembali, poin diperoleh dicabut."""
    akui = 0
    for r in erp.all_("SELECT lot,poin,lepas FROM loy_tebus WHERE tenant_id=%s AND nota=%s", (erp.TENANT, nota)):
        v.sql("UPDATE loy_lot SET sisa=sisa+%s, lepas=lepas-%s WHERE id=%s", (r["poin"], r["lepas"], r["lot"]))
        akui += r["lepas"]
    v.sql("DELETE FROM loy_tebus WHERE tenant_id=%s AND nota=%s", (erp.TENANT, nota))
    _jurnal(f"Batal tebus poin {nota}", "4000", "2420", akui, f"poin:{erp.TENANT}:{nota}:batal-tebus", oleh)
    lot = v.sql("SELECT id,poin,sisa,tangguh,lepas FROM loy_lot WHERE tenant_id=%s AND nota=%s FOR UPDATE", (erp.TENANT, nota)).fetchone()
    if not lot:
        return
    if lot["sisa"] != lot["poin"]:
        raise erp.Bad("poin dari nota ini sudah dipakai atau hangus: selesaikan lewat retur (RMA)")
    _jurnal(f"Batal poin {nota}", "2420", "4000", lot["tangguh"] - lot["lepas"], f"poin:{erp.TENANT}:{nota}:batal-peroleh", oleh)
    v.sql("UPDATE loy_lot SET sisa=0, lepas=tangguh WHERE id=%s", (lot["id"],))


def kembalikan_voucher(sidik: str, sen: int) -> None:
    if not v.sql("UPDATE loy_voucher SET sisa=sisa+%s WHERE tenant_id=%s AND sidik=%s AND sisa+%s<=nilai",
                 (sen, erp.TENANT, sidik, sen)).rowcount:
        raise erp.Bad("voucher asal tidak bisa dipulihkan")


def _sidik(kode) -> str:
    return hashlib.sha256(str(kode or "").strip().upper().encode()).hexdigest()


def sisa_voucher(kode) -> int:
    r = v.sql("SELECT sisa FROM loy_voucher WHERE tenant_id=%s AND sidik=%s AND kedaluwarsa>=%s FOR UPDATE",
              (erp.TENANT, _sidik(kode), erp.today())).fetchone()
    if not r or not r[0]:
        raise erp.Bad("voucher tidak sah, habis, atau kedaluwarsa")
    return int(r[0])


def pakai_voucher(kode, sen: int) -> None:
    if not v.sql("UPDATE loy_voucher SET sisa=sisa-%s WHERE tenant_id=%s AND sidik=%s AND sisa>=%s",
                 (sen, erp.TENANT, _sidik(kode), sen)).rowcount:
        raise erp.Bad("saldo voucher tidak cukup")


def a_atur(d, u):
    per, nilai = erp.sen(d.get("belanja_per_poin")), erp.sen(d.get("nilai_poin"))
    persen, umur = erp.whole(d.get("tebus_persen"), 1, 100), erp.whole(d.get("umur_hari"), 30, 3650)
    dasar = str(d.get("dasar") or "").strip()[:300]
    if not per or not nilai or len(dasar) < 10:
        raise erp.Bad("belanja per poin dan nilai poin harus > 0; dasar perkiraan penebusan wajib")
    v.sql("INSERT INTO loy_atur VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id) DO UPDATE SET "
          "sen_per_poin=excluded.sen_per_poin, nilai_poin=excluded.nilai_poin, tebus_persen=excluded.tebus_persen, "
          "umur_hari=excluded.umur_hari, dasar=excluded.dasar", (erp.TENANT, per, nilai, persen, umur, dasar))
    return "program poin tersimpan"


def a_daftar_anggota(d, u):
    telp, nama = telp_sah(d.get("telp")), erp.text(d.get("nama"), 80)
    if str(d.get("persetujuan") or "").lower() != "ya":
        raise erp.Bad("persetujuan pelanggan atas penyimpanan datanya wajib (persetujuan=ya)")
    v.sql("INSERT INTO loy_anggota VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id,telp) DO UPDATE SET nama=excluded.nama",
          (erp.TENANT, telp, nama, erp.today()))
    return "anggota terdaftar"


def a_cek(d, u):
    telp = telp_sah(d.get("telp"))
    a = anggota(telp)
    if not a:
        raise erp.Bad("anggota tidak ditemukan")
    return {"nama": a["nama"], "poin": saldo(telp)}


def a_terbit(d, u):
    nilai, kedaluwarsa = erp.sen(d.get("nilai")), erp.day_of(d.get("kedaluwarsa"))
    akun = akun_metode(d.get("metode"))
    if not nilai or kedaluwarsa <= erp.today():
        raise erp.Bad("nilai harus > 0 dan kedaluwarsa di masa depan")
    with v.tx():
        kode = terbit_voucher(nilai, kedaluwarsa, u["name"])
        _jurnal("Voucher terjual", akun, "2430", nilai, f"voucher:{erp.TENANT}:{_sidik(kode)}", u["name"])
    return {"kode": kode, "nilai": erp.rm(nilai), "kedaluwarsa": kedaluwarsa}


def terbit_voucher(nilai: int, kedaluwarsa: str, oleh: str) -> str:
    """Satu-satunya pembuat voucher (hanya sidik yang disimpan). Jurnal lawannya dicatat pemanggil, dalam v.tx() yang sama."""
    kode = secrets.token_hex(8).upper()
    v.sql("INSERT INTO loy_voucher VALUES(%s,%s,%s,%s,%s,%s)", (erp.TENANT, _sidik(kode), nilai, nilai, kedaluwarsa, oleh))
    return kode


def a_hangus(d, u):
    """Akui sisa poin dan voucher yang sudah kedaluwarsa. Aman diulang."""
    poin = voucher = 0
    with v.tx():
        for lot in erp.all_("SELECT * FROM loy_lot WHERE tenant_id=%s AND kedaluwarsa<%s AND sisa>0 FOR UPDATE",
                            (erp.TENANT, erp.today())):
            sisa = lot["tangguh"] - lot["lepas"]
            _jurnal("Poin kedaluwarsa", "2420", "4000", sisa, f"poin:{erp.TENANT}:lot{lot['id']}:hangus", u["name"])
            v.sql("UPDATE loy_lot SET sisa=0, lepas=tangguh WHERE id=%s", (lot["id"],))
            poin += sisa
        for r in erp.all_("SELECT sidik,sisa FROM loy_voucher WHERE tenant_id=%s AND kedaluwarsa<%s AND sisa>0 FOR UPDATE",
                          (erp.TENANT, erp.today())):
            _jurnal("Voucher kedaluwarsa", "2430", "4400", r["sisa"], f"voucher:{erp.TENANT}:{r['sidik']}:hangus", u["name"])
            v.sql("UPDATE loy_voucher SET sisa=0 WHERE tenant_id=%s AND sidik=%s", (erp.TENANT, r["sidik"]))
            voucher += r["sisa"]
    return {"poin": erp.rm(poin), "voucher": erp.rm(voucher)}


def a_setor(d, u):
    """Dana kartu/QR/transfer masuk bank: pindahkan dari kliring, biaya pemrosesan dibebankan."""
    jumlah, biaya, ref = erp.sen(d.get("jumlah")), erp.sen(d.get("biaya", 0)), erp.text(d.get("ref"), 60)
    with v.tx():
        if not 0 <= biaya < jumlah or jumlah > erp.balances()["1020"]:
            raise erp.Bad("jumlah melebihi saldo kliring, atau biaya tidak sah")
        if not erp.post(erp.today(), f"Setoran non-tunai {ref}",
                        [("1000", jumlah - biaya, 0), ("5230", biaya, 0), ("1020", 0, jumlah)],
                        f"setor:{erp.TENANT}:{ref}", u["name"]):
            raise erp.Bad("ref setoran sudah dibukukan")
    return "setoran dibukukan"


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {"poin_atur": ("owner", a_atur), "anggota_daftar": ("inv", a_daftar_anggota), "poin_cek": ("inv", a_cek),
         "voucher_terbit": ("inv", a_terbit), "loyalti_hangus": ("gl", a_hangus), "pos_setor": ("gl", a_setor)},
        baca={"poin_cek"},
    )

