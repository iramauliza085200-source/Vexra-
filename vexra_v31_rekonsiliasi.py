"""Rekonsiliasi bank: impor penyata SWIFT MT940 atau ISO 20022 camt.053, cocokkan dengan kas buku besar (akun 1000).

Rumus: saldo bank disesuaikan = saldo akhir penyata + setoran dalam perjalanan - pembayaran belum cair;
saldo buku disesuaikan = saldo kas buku + kredit bank belum dibukukan - debit bank belum dibukukan.
Selisih keduanya hanya boleh berasal dari saldo pembuka. Satu rekening per tenant (buku punya satu akun kas).
Format :60F:/:61:/:62F: mengikuti panduan MT940 bank (mis. NatWest, Nordea). Uang dalam sen.
Tes: python test_rekonsiliasi.py
"""

import re
from datetime import date, datetime, timedelta

import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
from vexra_v31_rujukan import camt053_penyata

SKEMA = """
CREATE TABLE IF NOT EXISTS rek_penyata(tenant_id TEXT NOT NULL, rekening TEXT NOT NULL, nomor TEXT NOT NULL,
 tgl_awal TEXT NOT NULL, saldo_awal BIGINT NOT NULL, tgl_akhir TEXT NOT NULL, saldo_akhir BIGINT NOT NULL,
 oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, nomor, tgl_akhir));
CREATE TABLE IF NOT EXISTS rek_mutasi(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, nomor TEXT NOT NULL,
 tgl_akhir TEXT NOT NULL, urut BIGINT NOT NULL, tanggal TEXT NOT NULL, sen BIGINT NOT NULL,
 ket TEXT NOT NULL, jurnal BIGINT, UNIQUE(tenant_id, nomor, tgl_akhir, urut), UNIQUE(tenant_id, jurnal));
"""
SALDO = re.compile(r"([CD])(\d{6})([A-Z]{3})(\d+,\d{0,2})")
BARIS = re.compile(r"(\d{6})(?:\d{4})?(R?[CD])[A-Z]?(\d+,\d{0,2})[A-Z][A-Z0-9]{3}(.*)")


def _sen(teks: str) -> int:
    utuh, _, pecahan = teks.partition(",")
    return int(utuh) * 100 + int(pecahan.ljust(2, "0") or 0)


def _tanggal(yymmdd: str) -> str:
    return datetime.strptime(yymmdd, "%y%m%d").date().isoformat()


def urai_mt940(isi: str) -> dict:
    """Satu penyata utuh. Ditolak bila saldo awal + mutasi != saldo akhir."""
    tag = re.findall(r"^:(\w{2,3}):(.*(?:\n(?![:\-}{]).*)*)", isi.replace("\r", ""), re.M)
    satu = {}
    for k in ("25", "28C", "60F", "62F"):
        ada = [nilai.strip() for t, nilai in tag if t == k]
        if len(ada) != 1:
            raise erp.Bad(f"MT940 harus berisi tepat satu tag :{k}: (penyata bersambung belum didukung)")
        satu[k] = ada[0]
    saldo = {}
    for k in ("60F", "62F"):
        m = SALDO.fullmatch(satu[k])
        if not m or m[3] != ent.BASE:
            raise erp.Bad(f"saldo :{k}: tidak sah atau bukan {ent.BASE}")
        saldo[k] = (_tanggal(m[2]), _sen(m[4]) * (1 if m[1] == "C" else -1))
    mutasi = []
    for i, (t, nilai) in enumerate(tag):
        if t != "61":
            continue
        m = BARIS.match(nilai)
        if not m:
            raise erp.Bad(f"baris :61: tidak dikenali: {nilai[:60]}")
        #  C dan RD (pembalikan debit) menambah saldo; D dan RC mengurangi
        tanda = 1 if m[2] in ("C", "RD") else -1
        ket = tag[i + 1][1] if i + 1 < len(tag) and tag[i + 1][0] == "86" else m[4]
        mutasi.append((_tanggal(m[1]), tanda * _sen(m[3]), " ".join(ket.split())[:300]))
    if saldo["60F"][1] + sum(x[1] for x in mutasi) != saldo["62F"][1]:
        raise erp.Bad("saldo awal + mutasi tidak sama dengan saldo akhir: berkas tidak lengkap")
    return {"rekening": satu["25"], "nomor": satu["28C"], "awal": saldo["60F"], "akhir": saldo["62F"], "mutasi": mutasi}


def urai_camt(isi: str) -> dict:
    try:
        p = camt053_penyata(isi)
        for k in ("awal", "akhir"):
            tgl, nilai, mu = p[k]
            if mu != ent.BASE:
                raise erp.Bad(f"mata uang penyata harus {ent.BASE}")
            p[k] = (date.fromisoformat(tgl).isoformat(), erp.sen(abs(nilai)) * (1 if nilai >= 0 else -1))
        p["mutasi"] = [
            (date.fromisoformat(t).isoformat(), erp.sen(abs(n)) * (1 if n > 0 else -1), c[:300]) for t, n, c in p["mutasi"]
        ]
    except (ValueError, SyntaxError) as e:
        raise erp.Bad(f"camt.053 tidak sah: {e}") from None
    if p["awal"][1] + sum(x[1] for x in p["mutasi"]) != p["akhir"][1]:
        raise erp.Bad("saldo awal + mutasi tidak sama dengan saldo akhir: berkas tidak lengkap")
    return p


def _kas_jurnal(dari: str, sampai: str) -> dict:
    """{id jurnal: (hari, netto akun kas)} untuk hari sesudah `dari` sampai `sampai`."""
    rows = v.sql(
        "SELECT e.id, e.day, SUM(l.debit-l.credit) FROM gl_entries e JOIN gl_lines l ON l.entry_id=e.id"
        " WHERE l.account='1000' AND e.day>%s AND e.day<=%s GROUP BY e.id, e.day HAVING SUM(l.debit-l.credit)<>0",
        (dari, sampai),
    ).fetchall()
    return {r[0]: (r[1], int(r[2])) for r in rows}


def _pembuka():
    return v.sql(
        "SELECT rekening, tgl_awal, saldo_awal FROM rek_penyata WHERE tenant_id=%s ORDER BY tgl_awal LIMIT 1",
        (erp.TENANT,),
    ).fetchone()


def cocokkan() -> int:
    """Cocok otomatis hanya bila kandidat tepat satu (nominal sama, selisih tanggal <= 3 hari)."""
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"rek:{erp.TENANT}",))
        buka = _pembuka()
        if not buka:
            return 0
        terpakai = {r[0] for r in v.sql("SELECT jurnal FROM rek_mutasi WHERE tenant_id=%s AND jurnal IS NOT NULL", (erp.TENANT,)).fetchall()}
        bebas = {k: x for k, x in _kas_jurnal(buka[1], "9999").items() if k not in terpakai}
        sisa = v.sql("SELECT id, tanggal, sen FROM rek_mutasi WHERE tenant_id=%s AND jurnal IS NULL", (erp.TENANT,)).fetchall()
        calon = {
            m[0]: [k for k, (hari, sen) in bebas.items() if sen == m[2] and abs((date.fromisoformat(hari) - date.fromisoformat(m[1])).days) <= 3]
            for m in sisa
        }
        rebutan = [k for daftar in calon.values() for k in daftar]
        n = 0
        for mid, daftar in calon.items():
            if len(daftar) == 1 and rebutan.count(daftar[0]) == 1:
                v.sql("UPDATE rek_mutasi SET jurnal=%s WHERE id=%s", (daftar[0], mid))
                n += 1
    return n


def a_impor(d, u):
    isi = str(d.get("isi") or "")
    if not 0 < len(isi) <= 500_000:
        raise erp.Bad("isi penyata wajib, maksimal 500 ribu karakter")
    p = urai_camt(isi.strip()) if isi.lstrip().startswith("<") else urai_mt940(isi)
    nomor, akhir = p["nomor"], p["akhir"][0]
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"rek:{erp.TENANT}",))
        buka = _pembuka()
        if buka and buka[0] != p["rekening"]:
            raise erp.Bad("rekening berbeda dari penyata sebelumnya")
        if v.sql("SELECT 1 FROM rek_penyata WHERE tenant_id=%s AND nomor=%s AND tgl_akhir=%s", (erp.TENANT, nomor, akhir)).fetchone():
            raise erp.Bad("penyata ini sudah diimpor")
        akhir_lama = v.sql("SELECT tgl_akhir, saldo_akhir FROM rek_penyata WHERE tenant_id=%s ORDER BY tgl_akhir DESC LIMIT 1", (erp.TENANT,)).fetchone()
        if akhir_lama and (akhir <= akhir_lama[0] or p["awal"][1] != akhir_lama[1]):
            raise erp.Bad("penyata harus berurutan: saldo awal = saldo akhir penyata terakhir")
        v.sql(
            "INSERT INTO rek_penyata VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
            (erp.TENANT, p["rekening"], nomor, p["awal"][0], p["awal"][1], akhir, p["akhir"][1], u["name"]),
        )
        for i, (tgl, sen, ket) in enumerate(p["mutasi"]):
            v.sql(
                "INSERT INTO rek_mutasi(tenant_id,nomor,tgl_akhir,urut,tanggal,sen,ket) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (erp.TENANT, nomor, akhir, i, tgl, sen, ket),
            )
    return {"mutasi": len(p["mutasi"]), "cocok_otomatis": cocokkan()}


def a_cocok_manual(d, u):
    mid = erp.whole(d.get("mutasi"), 1, 2_000_000_000)
    jid = erp.whole(d.get("jurnal"), 1, 2_000_000_000)
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"rek:{erp.TENANT}",))
        m = v.sql("SELECT sen FROM rek_mutasi WHERE id=%s AND tenant_id=%s AND jurnal IS NULL FOR UPDATE", (mid, erp.TENANT)).fetchone()
        buka = _pembuka()
        kas = _kas_jurnal(buka[1], "9999") if buka else {}
        if not m or jid not in kas or kas[jid][1] != m[0]:
            raise erp.Bad("mutasi terbuka dan jurnal kas dengan nominal sama tidak ditemukan")
        if v.sql("SELECT 1 FROM rek_mutasi WHERE tenant_id=%s AND jurnal=%s", (erp.TENANT, jid)).fetchone():
            raise erp.Bad("jurnal sudah dicocokkan")
        v.sql("UPDATE rek_mutasi SET jurnal=%s WHERE id=%s", (jid, mid))
    return "dicocokkan"


def laporan() -> dict:
    cocokkan()
    buka = _pembuka()
    if not buka:
        raise erp.Bad("belum ada penyata diimpor")
    akhir, saldo_bank = v.sql(
        "SELECT tgl_akhir, saldo_akhir FROM rek_penyata WHERE tenant_id=%s ORDER BY tgl_akhir DESC LIMIT 1", (erp.TENANT,)
    ).fetchone()
    kas = _kas_jurnal(buka[1], akhir)
    mutasi = v.sql("SELECT id, tanggal, sen, ket, jurnal FROM rek_mutasi WHERE tenant_id=%s AND tgl_akhir<=%s ORDER BY id", (erp.TENANT, akhir)).fetchall()
    sudah = {m[4] for m in mutasi if m[4] in kas}
    jalan = {k: x for k, x in kas.items() if k not in sudah}
    belum = [m for m in mutasi if m[4] not in kas]
    bank = saldo_bank + sum(s for _, s in jalan.values())
    buku = erp.balances(to=akhir).get("1000", 0) + sum(m[2] for m in belum)
    return {
        "per": akhir,
        "bank_disesuaikan": erp.rm(bank),
        "buku_disesuaikan": erp.rm(buku),
        "selisih": erp.rm(bank - buku),
        "seimbang": bank == buku,
        "buku_belum_di_bank": [{"jurnal": k, "tanggal": h, "jumlah": erp.rm(s)} for k, (h, s) in jalan.items()],
        "bank_belum_di_buku": [{"mutasi": m[0], "tanggal": m[1], "jumlah": erp.rm(m[2]), "ket": m[3]} for m in belum],
    }


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {
            "rek_impor": ("gl", a_impor),
            "rek_cocok": ("gl", a_cocok_manual),
            "rek_laporan": ("report", lambda d, u: laporan()),
        },
        baca={"rek_laporan"},
    )

