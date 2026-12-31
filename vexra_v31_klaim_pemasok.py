"""VEXRA v31: RADAR KLAIM PEMASOK. Barang kurang/rusak/bermutu rendah dari supplier tidak boleh lolos karena lupa.

Masalah: PO diterima penuh di buku (`po_receive`) walau fisik kurang, lalu dibayar penuh. Klaim sering gugur karena
batas waktu lewat atau tidak ada yang mencatat. Modul ini:
  - hitung mundur batas klaim (KLAIM_HARI sejak tanggal terima menurut jurnal `po:<id>`) dan menandai PO yang belum
    diperiksa; `/klaim periksa` mencatat PO aman, `/klaim radar` menampilkan yang akan kedaluwarsa;
  - mencatat klaim KURANG / RUSAK / MUTU tanpa pernah melampaui jumlah dan nilai PO;
  - klaim TERBUKA menahan pembayaran PO (guard di erp.po_pay); klaim hanya dibukukan saat pemasok MENYETUJUI
    (setara nota kredit; sebelum itu tidak ada jurnal): utang terbuka -> Dr 2000 / Cr 1200, sudah dibayar -> Dr 1400 / Cr 1200
    (piutang klaim), `/klaim refund` -> Dr 1000 / Cr 1400. Stok dikurangi untuk KURANG dan RUSAK lewat erp.move;
  - po_pay membayar nilai BERSIH setelah klaim disetujui, sehingga akun 2000 selalu berakhir nol;
  - kartu skor pemasok: nilai klaim disetujui / nilai PO, ditandai bila >= AMBANG_PCT.
Semua jurnal lewat erp.post (satu-satunya penulis buku besar), kunci unik per klaim: tidak bisa dibukukan dua kali.
Batas: pemasok yang menolak atau bersengketa tidak diselesaikan di sini; modul hanya mencatat keputusan Anda.

Perintah admin: /klaim radar | periksa <PO#> | buka <PO#> KURANG|RUSAK <qty> [ket] | buka <PO#> MUTU <qty> <RM-potongan> [ket]
                setuju <id> | tolak <id> [alasan] | refund <id>
Pemasangan: vexra_v31_klaim_pemasok.pasang() oleh vexra_app.susun. Tes: python test_klaim_pemasok.py
"""

from datetime import date, timedelta

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_kas as K

KLAIM_HARI = 7
AMBANG_PCT = 5
JENIS = ("KURANG", "RUSAK", "MUTU")
_terpasang: set = set()


def _catatan(x, n: int) -> str:
    """Catatan opsional: boleh kosong, spasi dirapikan, dibatasi panjangnya."""
    return " ".join(str(x).split())[:n]


def _po(pid: int):
    p = v.sql("SELECT * FROM pos WHERE id=%s", (pid,)).fetchone()
    if not p or p["status"] not in ("RECEIVED", "PAID"):
        raise erp.Bad("PO tidak ada atau belum diterima")
    return p


def batas_klaim(pid: int) -> str:
    """Tanggal terakhir klaim = tanggal terima menurut jurnal + KLAIM_HARI."""
    r = v.sql("SELECT day FROM gl_entries WHERE src=%s", (f"po:{pid}",)).fetchone()
    if not r:
        raise erp.Bad("tanggal terima PO tidak ditemukan di buku besar")
    return (date.fromisoformat(r["day"]) + timedelta(days=KLAIM_HARI)).isoformat()


def periksa(pid: int, by: str) -> str:
    _po(pid)
    v.sql(
        "INSERT INTO klaim_periksa(po_id,oleh,waktu) VALUES(%s,%s,%s) ON CONFLICT (po_id) DO NOTHING",
        (pid, by, v.now()),
    )
    return f"PO#{pid} dicatat sudah diperiksa, tanpa klaim."


def buka(pid: int, jenis: str, qty: int, nilai_sen, ket: str, by: str) -> int:
    jenis = jenis.upper()
    if jenis not in JENIS:
        raise erp.Bad("jenis klaim: KURANG, RUSAK, atau MUTU")
    with v.tx():
        p = _po(pid)
        batas = batas_klaim(pid)
        if erp.today() > batas:
            raise erp.Bad(f"melewati batas klaim PO#{pid} ({batas})")
        total = p["qty"] * p["unit_cost"]
        if jenis == "MUTU":
            nilai = nilai_sen
            if not 0 < qty <= p["qty"] or not 0 < nilai <= qty * p["unit_cost"]:
                raise erp.Bad("MUTU: qty 1..qty PO dan potongan tidak lebih dari qty x harga satuan")
        else:
            nilai = qty * p["unit_cost"]
            dipakai = v.sql(
                "SELECT COALESCE(SUM(qty),0) FROM klaim_pemasok WHERE po_id=%s AND jenis IN ('KURANG','RUSAK') AND status<>'DITOLAK'",
                (pid,),
            ).fetchone()[0]
            dipakai += v.sql("SELECT COALESCE(SUM(qty),0) FROM retur_beli WHERE po_id=%s AND status<>'DITOLAK'", (pid,)).fetchone()[0]
            if qty < 1 or dipakai + qty > p["qty"]:
                raise erp.Bad(f"unit yang bisa diklaim tinggal {p['qty'] - dipakai}")
        diklaim = v.sql(
            "SELECT COALESCE(SUM(nilai),0) FROM klaim_pemasok WHERE po_id=%s AND status<>'DITOLAK'", (pid,)
        ).fetchone()[0]
        diklaim += v.sql("SELECT COALESCE(SUM(nilai),0) FROM retur_beli WHERE po_id=%s AND status<>'DITOLAK'", (pid,)).fetchone()[0]
        if diklaim + nilai > total:
            raise erp.Bad("total klaim melebihi nilai PO")
        cid = v.sql(
            "INSERT INTO klaim_pemasok(po_id,jenis,qty,nilai,batas,ket,dibuat,oleh) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (pid, jenis, qty, nilai, batas, _catatan(ket, 200), v.now(), by),
        ).fetchone()[0]
        v.audit(v.Sess(buyer_id="KLAIM", tenant_id=erp.TENANT), "KLAIM_BUKA", {"id": cid, "po": pid, "jenis": jenis, "nilai": nilai})
    return cid


def _klaim(cid: int, status: str):
    c = v.sql("SELECT * FROM klaim_pemasok WHERE id=%s AND status=%s", (cid, status)).fetchone()
    if not c:
        raise erp.Bad(f"klaim #{cid} tidak ada atau bukan berstatus {status}")
    return c


def setuju(cid: int, by: str) -> str:
    """Pemasok menyetujui: baru sekarang dibukukan. Atomik: stok, jurnal, dan status bersama atau tidak sama sekali."""
    with v.tx():
        c = _klaim(cid, "TERBUKA")
        p = v.sql("SELECT * FROM pos WHERE id=%s", (c["po_id"],)).fetchone()
        piutang = 1 if p["status"] == "PAID" else 0
        keluar = c["qty"] if c["jenis"] in ("KURANG", "RUSAK") else 0
        erp.koreksi_hpp(p["grade"], keluar, c["nilai"], p["cabang"])
        if keluar:
            erp.move(p["grade"], -c["qty"], f"Klaim#{cid} {c['jenis']} PO#{p['id']}", by, p["cabang"])
        erp.post(
            erp.today(),
            f"Klaim pembekal #{cid} PO#{p['id']} {c['jenis']}",
            [("1400" if piutang else "2000", c["nilai"], 0), ("1200", 0, c["nilai"])],
            f"klaim:{cid}",
            by,
            cabang=p["cabang"],
        )
        v.sql(
            "UPDATE klaim_pemasok SET status='DISETUJUI', piutang=%s, selesai=%s WHERE id=%s", (piutang, v.now(), cid)
        )
        v.audit(v.Sess(buyer_id="KLAIM", tenant_id=erp.TENANT), "KLAIM_SETUJU", {"id": cid, "nilai": c["nilai"], "piutang": piutang})
    return (
        f"Klaim #{cid} disetujui: RM{K.rm(c['nilai'])} "
        + ("menjadi piutang ke pemasok (PO sudah dibayar); catat dengan /klaim refund saat uang kembali." if piutang else "mengurangi hutang PO.")
    )


def tolak(cid: int, alasan: str, by: str) -> str:
    with v.tx():
        _klaim(cid, "TERBUKA")
        v.sql(
            "UPDATE klaim_pemasok SET status='DITOLAK', selesai=%s, ket=ket||%s WHERE id=%s",
            (v.now(), " | ditolak: " + _catatan(alasan, 100), cid),
        )
        v.audit(v.Sess(buyer_id="KLAIM", tenant_id=erp.TENANT), "KLAIM_TOLAK", {"id": cid})
    return f"Klaim #{cid} ditolak. Pembayaran PO tidak lagi tertahan oleh klaim ini."


def refund(cid: int, by: str) -> str:
    with v.tx():
        c = _klaim(cid, "DISETUJUI")
        if not c["piutang"]:
            raise erp.Bad("klaim ini sudah mengurangi hutang; tidak ada uang yang perlu kembali")
        erp.post(erp.today(), f"Refund klaim #{cid}", [("1000", c["nilai"], 0), ("1400", 0, c["nilai"])], f"klaimrefund:{cid}", by,
                 cabang=erp.cabang_po(c["po_id"]))
        v.sql("UPDATE klaim_pemasok SET status='DITERIMA', selesai=%s WHERE id=%s", (v.now(), cid))
        v.audit(v.Sess(buyer_id="KLAIM", tenant_id=erp.TENANT), "KLAIM_REFUND", {"id": cid, "nilai": c["nilai"]})
    return f"Refund klaim #{cid} RM{K.rm(c['nilai'])} tercatat masuk bank."


def daftar_terbuka() -> list:
    """Klaim TERBUKA untuk tampilan web (nilai sudah berformat RM)."""
    return [
        dict(id=c["id"], po_id=c["po_id"], pemasok=c["supplier"], jenis=c["jenis"], qty=c["qty"], nilai_rm=K.rm(c["nilai"]), ket=c["ket"], oleh=c["oleh"], batas=c["batas"])
        for c in v.sql(
            "SELECT c.*, p.supplier FROM klaim_pemasok c JOIN pos p ON p.id=c.po_id WHERE c.status='TERBUKA' ORDER BY c.id"
        ).fetchall()
    ]


def kartu_skor() -> list:
    """Per pemasok: nilai PO, nilai klaim disetujui, persen (dua desimal, bilangan bulat), ditandai >= AMBANG_PCT."""
    baris = []
    for r in v.sql(
        "SELECT p.supplier, COUNT(*) AS n, SUM(p.qty*p.unit_cost) AS total, "
        "COALESCE(SUM((SELECT SUM(c.nilai) FROM klaim_pemasok c WHERE c.po_id=p.id AND c.status IN ('DISETUJUI','DITERIMA'))),0) AS klaim "
        "FROM pos p WHERE p.status IN ('RECEIVED','PAID') GROUP BY p.supplier ORDER BY p.supplier"
    ).fetchall():
        bp = (r["klaim"] * 10000) // r["total"] if r["total"] else 0
        baris.append(dict(pemasok=r["supplier"], po=r["n"], total=r["total"], klaim=r["klaim"], persen=bp / 100, merah=bp >= AMBANG_PCT * 100))
    return baris


def radar() -> str:
    hari_ini = erp.today()
    out = []
    belum = []
    for r in v.sql(
        "SELECT p.id, p.supplier, p.grade, p.qty, g.day FROM pos p JOIN gl_entries g ON g.src='po:'||p.id::text "
        "WHERE p.status IN ('RECEIVED','PAID') AND NOT EXISTS(SELECT 1 FROM klaim_periksa k WHERE k.po_id=p.id) "
        "AND NOT EXISTS(SELECT 1 FROM klaim_pemasok c WHERE c.po_id=p.id)"
    ).fetchall():
        batas = (date.fromisoformat(r["day"]) + timedelta(days=KLAIM_HARI)).isoformat()
        if batas >= hari_ini:
            sisa = (date.fromisoformat(batas) - date.fromisoformat(hari_ini)).days
            belum.append((sisa, r["id"], f"PO#{r['id']} {r['supplier']} gred {r['grade']} x{r['qty']}: " + ("batas klaim HARI INI" if sisa == 0 else f"sisa {sisa} hari")))
    if belum:
        out.append("Belum diperiksa (batas klaim mendekat):")
        out += ["- " + t for _, _, t in sorted(belum)]
    terbuka = daftar_terbuka()
    if terbuka:
        out.append("Klaim terbuka (menahan pembayaran PO):")
        out += [f"- #{c['id']} PO#{c['po_id']} {c['pemasok']} {c['jenis']} x{c['qty']} RM{c['nilai_rm']}" for c in terbuka]
    for k in kartu_skor():
        if k["merah"]:
            out.append(f"MERAH pemasok {k['pemasok']}: klaim disetujui {k['persen']:.2f}% dari nilai PO (RM{K.rm(k['klaim'])} dari RM{K.rm(k['total'])}).")
    return "\n".join(out) or "Radar klaim: tidak ada PO yang perlu diperiksa dan tidak ada klaim terbuka."


def jawab(t: str, p: list) -> str:
    by = "admin"
    try:
        s = (p[1] if len(p) > 1 else "radar").lower()
        if s == "radar":
            return radar()
        if s == "periksa":
            return periksa(int(p[2]), by)
        if s == "buka" and len(p) >= 5:
            pid, jenis, qty = int(p[2]), p[3].upper(), int(p[4])
            if jenis == "MUTU":
                cid = buka(pid, jenis, qty, K.baca_sen(p[5]), " ".join(p[6:]), by)
            else:
                cid = buka(pid, jenis, qty, 0, " ".join(p[5:]), by)
            return f"Klaim #{cid} dibuka. Pembayaran PO#{pid} tertahan sampai Anda /klaim setuju {cid} atau tolak {cid}. Tidak ada yang dibukukan sebelum pemasok menyetujui."
        if s == "setuju":
            return setuju(int(p[2]), by)
        if s == "tolak":
            return tolak(int(p[2]), " ".join(p[3:]), by)
        if s == "refund":
            return refund(int(p[2]), by)
        return "Klaim: /klaim radar | periksa <PO#> | buka <PO#> KURANG|RUSAK <qty> | buka <PO#> MUTU <qty> <RM> | setuju|tolak|refund <id>"
    except (erp.Bad, ValueError, IndexError) as e:
        return f"Klaim: {e}"


def f_klaim(t, p):
    return jawab(t, p)


def pasang() -> None:
    """Dipanggil perakit aplikasi (vexra_app.susun). Idempoten."""
    if id(v) in _terpasang:
        return
    v.cmd("/klaim")(f_klaim)
    _terpasang.add(id(v))

