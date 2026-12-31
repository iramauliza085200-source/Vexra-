"""VEXRA v31: SEGEL BUKU BESAR. Jurnal dirantai SHA-256; "cap" disimpan pemilik di luar server.

Acuan pola: Microsoft SQL Server / Azure SQL Ledger (hash chain + database digest di penyimpanan luar).
Tidak mengubah erp.post: jurnal disegel setelah tersimpan, jadi tidak ada fungsi ganda atau tambalan.
Batas: segel membuktikan perubahan, tidak mencegahnya; jurnal baru terlindung setelah /segel kunci.

Perintah admin: /segel kunci | cek [cap] | audit
Tes: python test_segel.py
"""

import hashlib
import json

import vexra_v31_base as v
import vexra_v31_migrasi as migrasi

TABEL = "CREATE TABLE IF NOT EXISTS gl_segel(n BIGINT PRIMARY KEY, entry_id BIGINT NOT NULL UNIQUE, hash TEXT NOT NULL, versi INT NOT NULL DEFAULT 1)"
AWAL = "0" * 64
_terpasang: set = set()


def sidik(sebelum: str, isi: list) -> str:
    teks = json.dumps(isi, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256((sebelum + teks).encode()).hexdigest()


def _isi(eid: int, versi: int):
    """Bentuk baku satu jurnal; None bila kepala jurnal sudah hilang. Versi 2 ikut mengikat cabang."""
    e = v.sql("SELECT day,memo,src,by_user,cabang FROM gl_entries WHERE id=%s", (eid,)).fetchone()
    if not e:
        return None
    baris = v.sql("SELECT account,debit,credit FROM gl_lines WHERE entry_id=%s", (eid,)).fetchall()
    ent = v.sql("SELECT entity FROM gl_entity WHERE entry_id=%s", (eid,)).fetchone()
    isi = [eid, e[0], e[1], e[2], e[3], ent[0] if ent else "", sorted([r[0], int(r[1]), int(r[2])] for r in baris)]
    return isi if versi == 1 else [*isi, e[4]]


def kunci_buku() -> str:
    """Segel semua jurnal yang belum tersegel. Ditolak bila rantai lama sudah rusak."""
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext('gl_segel'))")
        rusak, n, kepala = periksa()
        if rusak:
            return "DITOLAK, rantai rusak: " + "; ".join(rusak[:3])
        baru = v.sql(
            "SELECT e.id FROM gl_entries e LEFT JOIN gl_segel s ON s.entry_id=e.id WHERE s.n IS NULL ORDER BY e.id"
        ).fetchall()
        for r in baru:
            n += 1
            kepala = sidik(kepala, _isi(r[0], 2))
            v.sql("INSERT INTO gl_segel(n,entry_id,hash,versi) VALUES(%s,%s,%s,2)", (n, r[0], kepala))
    return f"{len(baru)} jurnal disegel. Simpan cap ini di luar server:\n{n}:{kepala}"


def periksa(cap: str = ""):
    """(daftar kerusakan, jumlah tersegel, hash kepala). cap = 'n:hash' yang disimpan pemilik."""
    rusak, n, kepala = [], 0, AWAL
    simpan_n, _, simpan_h = cap.strip().partition(":")
    cocok = not cap
    for r in v.sql("SELECT n,entry_id,hash,versi FROM gl_segel ORDER BY n").fetchall():
        n += 1
        isi = _isi(r[1], r[3])
        if r[0] != n:
            rusak.append(f"urutan segel putus di nomor {n}")
        if isi is None:
            rusak.append(f"jurnal #{r[1]} dihapus")
        elif sidik(kepala, isi) != r[2]:
            rusak.append(f"jurnal #{r[1]} atau segelnya diubah")
        kepala = r[2]
        if str(n) == simpan_n and kepala == simpan_h:
            cocok = True
    if not cocok:
        rusak.append("cap pemilik tidak cocok: riwayat ditulis ulang atau dipotong")
    return rusak, n, kepala


def audit() -> str:
    """Invarian harian (blueprint bagian 7) atas buku besar."""
    timpang = v.sql(
        "SELECT e.id FROM gl_entries e LEFT JOIN gl_lines l ON l.entry_id=e.id GROUP BY e.id "
        "HAVING COUNT(l.entry_id)=0 OR SUM(l.debit)<>SUM(l.credit) ORDER BY e.id LIMIT 10"
    ).fetchall()
    buku = v.sql("SELECT COALESCE(SUM(credit)-SUM(debit),0) FROM gl_lines WHERE account='2000'").fetchone()[0]
    po = v.sql("SELECT COALESCE(SUM(qty*unit_cost),0) FROM pos WHERE status='RECEIVED'").fetchone()[0]
    klaim = v.sql(
        "SELECT COALESCE(SUM(c.nilai),0) FROM klaim_pemasok c JOIN pos p ON p.id=c.po_id "
        "WHERE p.status='RECEIVED' AND c.status='DISETUJUI' AND c.piutang=0"
    ).fetchone()[0]
    retur = v.sql(
        "SELECT COALESCE(SUM(r.nilai),0) FROM retur_beli r JOIN pos p ON p.id=r.po_id "
        "WHERE p.status='RECEIVED' AND r.status='DISETUJUI' AND r.piutang=0"
    ).fetchone()[0]
    selisih = int(buku) - (int(po) - int(klaim) - int(retur))
    rusak, n, _ = periksa()
    belum = v.sql(
        "SELECT COUNT(*) FROM gl_entries e LEFT JOIN gl_segel s ON s.entry_id=e.id WHERE s.n IS NULL"
    ).fetchone()[0]
    return "\n".join(
        [
            "Jurnal timpang: " + (", ".join(f"#{r[0]}" for r in timpang) if timpang else "tidak ada"),
            "Hutang 2000 vs PO terbuka: " + ("cocok" if not selisih else f"selisih {selisih / 100:.2f}, periksa jurnal manual"),
            f"Segel: {n} jurnal, {'RUSAK: ' + rusak[0] if rusak else 'utuh'}; {belum} belum disegel",
        ]
    )


def f_segel(t, p):
    if t != v.TENANT:
        return "Segel: hanya untuk perusahaan pemilik buku ini."
    sub = p[1].lower() if len(p) > 1 else "audit"
    if sub == "kunci":
        return kunci_buku()
    if sub == "cek":
        rusak, n, _ = periksa(p[2] if len(p) > 2 else "")
        return "RUSAK: " + "; ".join(rusak[:5]) if rusak else f"Utuh: {n} jurnal tersegel."
    if sub == "audit":
        return audit()
    return "Pakai: /segel kunci | cek [cap] | audit"


def pasang() -> None:
    """Dipanggil vexra_app.susun. Idempoten."""
    if id(v) in _terpasang:
        return
    v.sql(TABEL)
    migrasi.naik(v._db, "020_segel_versi")
    v.cmd("/segel")(f_segel)
    _terpasang.add(id(v))

