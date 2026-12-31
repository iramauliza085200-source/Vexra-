"""VEXRA v31: katalog, WMS/TMS, produksi (BOM/WO), EAM, proyek, servis/RMA, rekrutmen.

Uang dalam sen; semua pembukuan lewat erp.post, semua perubahan stok lewat erp.move. Tes: python test_operasi.py
"""

import os
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

from graphlib import CycleError, TopologicalSorter

import vexra_v31_tutup_valas as tutup_valas
import vexra_v31_enterprise as ent
import vexra_v31_loyalti as loyalti
import vexra_v31_base as v
import vexra_v31_biaya_produksi as biaya
import vexra_v31_mps as mps
import vexra_v31_migrasi as migrasi
import vexra_v31_erp as erp
import vexra_v31_fondasi as fondasi
import vexra_v31_gudang as gudang
import vexra_v31_mutu as mutu
import vexra_v31_lapangan as lapangan
import vexra_v31_rute as rute
import vexra_v31_seri as seri
import vexra_v31_survei as survei

SLA_JAM = {"TINGGI": 8, "SEDANG": 24, "RENDAH": 72}
TAHAP = {"BARU": ("WAWANCARA", "DITOLAK"), "WAWANCARA": ("TAWARAN", "DITOLAK"), "TAWARAN": ("DITERIMA", "DITOLAK")}

_T = "id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, "
_TABEL = {
    "prod_items": "sku TEXT NOT NULL, nama TEXT NOT NULL, kode TEXT NOT NULL, satuan TEXT NOT NULL, varian TEXT NOT NULL, foto_url TEXT NOT NULL, UNIQUE(tenant_id, sku)",
    "wms_locations": "lokasi TEXT NOT NULL, cabang TEXT NOT NULL, UNIQUE(tenant_id, lokasi)",
    "wms_bins": "lokasi TEXT NOT NULL, kode TEXT NOT NULL, qty BIGINT NOT NULL CHECK(qty>=0), UNIQUE(tenant_id, lokasi, kode)",
    "wms_picking_waves": "lokasi TEXT NOT NULL, kode TEXT NOT NULL, qty BIGINT NOT NULL, status TEXT NOT NULL",
    "mfg_bom_headers": "hasil TEXT NOT NULL",
    "mfg_bom_lines": "bom BIGINT NOT NULL, kode TEXT NOT NULL, qty BIGINT NOT NULL",
    "mfg_work_orders": "bom BIGINT NOT NULL, qty BIGINT NOT NULL, status TEXT NOT NULL",
    "eam_schedules": "aset BIGINT NOT NULL, tugas TEXT NOT NULL, interval_hari BIGINT NOT NULL, berikut TEXT NOT NULL",
    "eam_work_requests": "aset BIGINT NOT NULL, jadwal BIGINT, uraian TEXT NOT NULL, biaya BIGINT NOT NULL DEFAULT 0, downtime_jam BIGINT NOT NULL DEFAULT 0, status TEXT NOT NULL",
    "prj_projects": "nama TEXT NOT NULL, oleh TEXT NOT NULL",
    "prj_milestones": "proyek BIGINT NOT NULL, nama TEXT NOT NULL, nilai BIGINT NOT NULL, status TEXT NOT NULL",
    "prj_timesheets": "proyek BIGINT NOT NULL, emp BIGINT NOT NULL, hari TEXT NOT NULL, jam BIGINT NOT NULL, UNIQUE(tenant_id, proyek, emp, hari)",
    "srv_tickets": "judul TEXT NOT NULL, prioritas TEXT NOT NULL, dibuat DOUBLE PRECISION NOT NULL, tenggat DOUBLE PRECISION NOT NULL, status TEXT NOT NULL, lewat_sla BIGINT NOT NULL DEFAULT 0",
    "srv_kalender": "buka BIGINT NOT NULL, tutup BIGINT NOT NULL, hari_kerja TEXT NOT NULL, UNIQUE(tenant_id)",
    "srv_libur": "hari TEXT NOT NULL, nama TEXT NOT NULL, UNIQUE(tenant_id, hari)",
    "srv_rma_claims": "tiket BIGINT NOT NULL, kode TEXT NOT NULL, qty BIGINT NOT NULL, status TEXT NOT NULL, oleh TEXT NOT NULL",
    "hr_job_openings": "posisi TEXT NOT NULL, negara TEXT NOT NULL, gaji BIGINT NOT NULL, status TEXT NOT NULL",
    "hr_candidates": "lowongan BIGINT NOT NULL, nama TEXT NOT NULL, tahap TEXT NOT NULL, emp BIGINT",
    "hr_onboarding": "emp BIGINT NOT NULL, tugas TEXT NOT NULL, selesai BIGINT NOT NULL DEFAULT 0",
}
v._db.executescript("".join(f"CREATE TABLE IF NOT EXISTS {t}({_T}{k});\n" for t, k in _TABEL.items()))


def _id(x):
    return erp.whole(x, 1, 2_000_000_000)


def _tambah(tabel, **kol):
    kol = {"tenant_id": erp.TENANT, **kol}
    q = f"INSERT INTO {tabel}({','.join(kol)}) VALUES({','.join(['%s'] * len(kol))}) RETURNING id"
    return v.sql(q, tuple(kol.values())).fetchone()[0]


def _ambil(tabel, iid, status=None):
    r = v.sql(f"SELECT * FROM {tabel} WHERE id=%s AND tenant_id=%s FOR UPDATE", (_id(iid), erp.TENANT)).fetchone()
    if not r or (status and r["status"] != status):
        raise erp.Bad(f"data tidak ditemukan atau bukan berstatus {status or 'apa pun'}")
    return r


def _ubah(tabel, iid, **kol):
    v.sql(f"UPDATE {tabel} SET {','.join(k + '=%s' for k in kol)} WHERE id=%s", (*kol.values(), iid))


#  KATALOG
def a_produk(d, u):
    foto = str(d.get("foto_url") or "").strip()[:500]
    if foto and not foto.startswith("https://"):
        raise erp.Bad("foto_url harus https")
    with v.tx():
        sku = erp.text(d.get("sku"), 40).upper()
        if v.sql("SELECT 1 FROM prod_items WHERE tenant_id=%s AND sku=%s", (erp.TENANT, sku)).fetchone():
            raise erp.Bad("SKU sudah ada")
        return {"id": _tambah("prod_items", sku=sku, nama=erp.text(d.get("nama")), kode=erp.grade_of(d.get("kode")), satuan=erp.text(d.get("satuan") or "pcs", 10), varian=str(d.get("varian") or "")[:80], foto_url=foto)}


#  PRODUKSI
def a_bom(d, u):
    """komponen: "A:2,B:1" """
    hasil = erp.grade_of(d.get("hasil"))
    komp = {}
    for bagian in erp.text(d.get("komponen"), 200).split(","):
        k, _, q = bagian.partition(":")
        komp[erp.grade_of(k.strip())] = erp.whole(q.strip())
    if hasil in komp:
        raise erp.Bad("hasil tidak boleh menjadi komponennya sendiri")
    with v.tx():
        bid = _tambah("mfg_bom_headers", hasil=hasil)
        for k, q in komp.items():
            _tambah("mfg_bom_lines", bom=bid, kode=k, qty=q)
    return {"id": bid}


def a_wo(d, u):
    with v.tx():
        b = _ambil("mfg_bom_headers", d.get("bom"))
        return {"id": _tambah("mfg_work_orders", bom=b["id"], qty=erp.whole(d.get("qty"), 1, 100000), status="DIRENCANAKAN",
                              cabang=fondasi.cabang_dokumen(d.get("cabang"), u["name"]))}


def a_wo_selesai(d, u):
    with v.tx():
        w = v.sql("SELECT * FROM mfg_work_orders WHERE id=%s AND tenant_id=%s AND status IN ('DIRENCANAKAN','DI_VENDOR') FOR UPDATE",
                  (_id(d.get("id")), erp.TENANT)).fetchone()
        if not w:
            raise erp.Bad("WO terbuka tidak ditemukan")
        b = _ambil("mfg_bom_headers", w["bom"])
        #  IAS 2 par. 12-13: biaya konversi masuk nilai barang jadi; susut dianggap normal (dibebankan ke unit baik)
        baik = erp.whole(d.get("baik", w["qty"]), 1, w["qty"])
        tenaga, overhead, jasa = erp.sen(d.get("tenaga", 0)), erp.sen(d.get("overhead", 0)), erp.sen(d.get("jasa", 0))
        maklon = w["status"] == "DI_VENDOR"
        lokasi = str(d.get("lokasi") or "").strip().upper()  # bin penerima hasil, sampingan, dan sisa
        if jasa and not maklon:
            raise erp.Bad("jasa maklon hanya untuk WO yang bahannya di vendor")
        route = None if maklon else rute.tenaga_wo(w["id"], b["id"])
        if route is not None:
            if "tenaga" in d:
                raise erp.Bad("WO ber-rute: biaya tenaga dihitung dari laporan operasi")
            tenaga = route
        rencana = {c["kode"]: c["qty"] * w["qty"] for c in erp.all_("SELECT kode,qty FROM mfg_bom_lines WHERE bom=%s", (b["id"],))}
        nyata = biaya.daftar_qty(d.get("pakai"))
        if set(nyata) - set(rencana):
            raise erp.Bad("pemakaian hanya boleh untuk komponen BOM")
        pakai = []  # (kode, qty nyata, biaya satuan)
        if maklon:
            vendor = ""
            for t in biaya.titipan(w["id"]):
                vendor, n = t["vendor"], nyata.get(t["kode"], t["qty"])
                if n > t["qty"]:
                    raise erp.Bad(f"pemakaian {t['kode']} melebihi yang dititipkan")
                if n < t["qty"]:
                    biaya.kembalikan(w, t["kode"], t["qty"] - n, t["biaya"], u["name"], lokasi)
                pakai.append((t["kode"], n, t["biaya"]))
        else:
            for kode in sorted(rencana):
                n = nyata.get(kode, rencana[kode])
                pakai.append((kode, n, erp.hpp(kode, w["cabang"])))
                if n:
                    erp.move(kode, -n, f"WO#{w['id']} bahan", u["name"], w["cabang"])
        #  nilai bahan tetap di akun 1200; tenaga dan overhead direklasifikasi dari beban (tanpa kas keluar kedua)
        total = sum(n * c for _, n, c in pakai) + tenaga + overhead + jasa
        if tenaga + overhead:
            erp.post(
                erp.today(),
                f"Konversi WO#{w['id']}",
                [("1200", tenaga + overhead, 0), ("5300", 0, tenaga), ("5200", 0, overhead)],
                f"wo:{erp.TENANT}:{w['id']}",
                u["name"],
                cabang=w["cabang"],
            )
        if maklon:
            biaya.catat_jasa(w["id"], vendor, jasa, u["name"])
        total -= biaya.terima_samping(w, baik, d.get("sampingan"), total, u["name"], lokasi)
        s = biaya.standar(b["hasil"])
        if s:
            #  jasa maklon diperlakukan sebagai biaya konversi pengganti tenaga
            biaya.catat_selisih(w, s, pakai, baik, tenaga + jasa, overhead, total, u["name"])
            satuan = s["bahan"] + s["tenaga"] + s["overhead"]
        else:
            satuan = total / baik
        erp.terima_hpp(b["hasil"], baik, satuan, w["cabang"], lokasi)
        erp.move(b["hasil"], baik, f"WO#{w['id']} hasil", u["name"], w["cabang"], lokasi)
        _ubah("mfg_work_orders", w["id"], status="SELESAI")
    return {"nilai": float(satuan * baik) / 100}


def a_mrp(d, u):
    """Kebutuhan bersih bertingkat: max(0, kebutuhan - tersedia - akan datang + stok aman). aman: "A:5,B:2"."""
    aman = {}
    for bagian in filter(None, str(d.get("aman") or "").split(",")):
        k, _, q = bagian.partition(":")
        aman[erp.grade_of(k.strip())] = erp.whole(q.strip(), 0)
    bom = {}
    for r in erp.all_(
        "SELECT h.hasil,h.id,l.kode,l.qty FROM mfg_bom_headers h JOIN mfg_bom_lines l ON l.bom=h.id "
        "WHERE h.tenant_id=%s ORDER BY h.id",
        (erp.TENANT,),
    ):
        versi = bom.setdefault(r["hasil"], (r["id"], {}))
        if versi[0] != r["id"]:  # BOM terbaru yang berlaku
            versi = bom[r["hasil"]] = (r["id"], {})
        versi[1][r["kode"]] = r["qty"]
    kotor, datang = defaultdict(int), defaultdict(int)
    for r in erp.all_(
        "SELECT l.kode, SUM(l.qty*w.qty) n FROM mfg_work_orders w JOIN mfg_bom_lines l ON l.bom=w.bom "
        "WHERE w.tenant_id=%s AND w.status='DIRENCANAKAN' GROUP BY l.kode",
        (erp.TENANT,),
    ):
        kotor[r["kode"]] += int(r["n"])
    for r in erp.all_(
        "SELECT h.hasil kode, SUM(w.qty) n FROM mfg_work_orders w JOIN mfg_bom_headers h ON h.id=w.bom "
        "WHERE w.tenant_id=%s AND w.status IN ('DIRENCANAKAN','DI_VENDOR') GROUP BY h.hasil",
        (erp.TENANT,),
    ):
        datang[r["kode"]] += int(r["n"])
    for r in erp.all_("SELECT grade, SUM(qty) n FROM pos WHERE status='ORDERED' GROUP BY grade"):
        datang[r["grade"]] += int(r["n"])
    #  induk diproses sebelum komponennya
    urutan = TopologicalSorter()
    for hasil, (_, komp) in bom.items():
        urutan.add(hasil)
        for k in komp:
            urutan.add(k, hasil)
    for k in set(kotor) | set(aman):
        urutan.add(k)
    try:
        daftar = list(urutan.static_order())
    except CycleError:
        raise erp.Bad("BOM melingkar; perbaiki dulu") from None
    hasil_akhir = []
    for k in daftar:
        ada = v.available(erp.TENANT, k)
        kurang = max(0, kotor[k] - ada - datang[k] + aman.get(k, 0))
        if kurang and k in bom:
            for anak, q in bom[k][1].items():
                kotor[anak] += kurang * q
        hasil_akhir.append(
            dict(kode=k, kebutuhan=kotor[k], tersedia=ada, akan_datang=datang[k], kurang=kurang,
                 cara="produksi" if k in bom else "beli")
        )
    return hasil_akhir


def a_yield(d, u):
    """Yield per WO selesai = unit baik / unit direncanakan; unit baik dibaca dari mutasi stok "WO#n hasil"."""
    return [
        dict(wo=r["id"], produk=r["hasil"], rencana=r["qty"], baik=int(r["baik"]), susut=r["qty"] - int(r["baik"]),
             yield_pct=round(100 * int(r["baik"]) / r["qty"], 2))
        for r in erp.all_(
            "SELECT w.id, h.hasil, w.qty, SUM(m.qty) baik FROM mfg_work_orders w JOIN mfg_bom_headers h ON h.id=w.bom "
            "JOIN stock_moves m ON m.tenant_id=w.tenant_id AND m.reason='WO#'||w.id||' hasil' "
            "WHERE w.tenant_id=%s AND w.status='SELESAI' GROUP BY w.id, h.hasil, w.qty ORDER BY w.id DESC LIMIT 100",
            (erp.TENANT,),
        )
    ]


#  EAM
def _aset(x):
    a = v.sql("SELECT id FROM fa_assets WHERE id=%s AND tenant_id=%s AND status='AKTIF'", (_id(x), erp.TENANT)).fetchone()
    if not a:
        raise erp.Bad("aset aktif tidak ditemukan")
    return a[0]


def a_jadwal(d, u):
    with v.tx():
        return {"id": _tambah("eam_schedules", aset=_aset(d.get("aset")), tugas=erp.text(d.get("tugas")), interval_hari=erp.whole(d.get("interval_hari"), 1, 3650), berikut=erp.day_of(d.get("mulai") or erp.today()))}


def a_minta_servis(d, u):
    with v.tx():
        j = _ambil("eam_schedules", d["jadwal"]) if d.get("jadwal") else None
        aset = j["aset"] if j else _aset(d.get("aset"))
        return {"id": _tambah("eam_work_requests", aset=aset, jadwal=j["id"] if j else None, uraian=erp.text(d.get("uraian") or (j and j["tugas"])), status="TERBUKA")}


def a_servis_selesai(d, u):
    biaya, jam = erp.sen(d.get("biaya", 0)), erp.whole(d.get("downtime_jam", 0), 0, 10000)
    with v.tx():
        w = _ambil("eam_work_requests", d.get("id"), "TERBUKA")
        if biaya:
            erp.post(erp.today(), f"Servis aset #{w['aset']}", [("5200", biaya, 0), ("1000", 0, biaya)], f"eam:{erp.TENANT}:{w['id']}", u["name"])
        _ubah("eam_work_requests", w["id"], biaya=biaya, downtime_jam=jam, status="SELESAI")
        if w["jadwal"]:
            j = _ambil("eam_schedules", w["jadwal"])
            _ubah("eam_schedules", j["id"], berikut=(date.fromisoformat(erp.today()) + timedelta(j["interval_hari"])).isoformat())
    return "selesai"


#  PROYEK
def a_proyek(d, u):
    return {"id": _tambah("prj_projects", nama=erp.text(d.get("nama")), oleh=u["name"])}


def a_termin(d, u):
    nilai = erp.sen(d.get("nilai"))
    if not nilai:
        raise erp.Bad("nilai harus lebih dari 0")
    with v.tx():
        p = _ambil("prj_projects", d.get("proyek"))
        return {"id": _tambah("prj_milestones", proyek=p["id"], nama=erp.text(d.get("nama")), nilai=nilai, status="BELUM")}


def a_jam(d, u):
    with v.tx():
        p = _ambil("prj_projects", d.get("proyek"))
        if not v.sql("SELECT 1 FROM employees WHERE id=%s AND active=1", (_id(d.get("emp")),)).fetchone():
            raise erp.Bad("karyawan tidak ditemukan")
        v.sql(
            "INSERT INTO prj_timesheets(tenant_id,proyek,emp,hari,jam) VALUES(%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,proyek,emp,hari) DO UPDATE SET jam=excluded.jam",
            (erp.TENANT, p["id"], _id(d.get("emp")), erp.day_of(d.get("hari") or erp.today()), erp.whole(d.get("jam"), 1, 24)),
        )
    return "dicatat"


def a_tagih(d, u):
    with v.tx():
        m = _ambil("prj_milestones", d.get("id"), "BELUM")
        if _ambil("prj_projects", m["proyek"])["oleh"] == u["name"]:
            raise erp.Bad("pembuat proyek tidak boleh menagih terminnya sendiri")
        erp.post(erp.today(), f"Tagih termin #{m['id']}", [("1150", m["nilai"], 0), ("4300", 0, m["nilai"])], f"prj:{erp.TENANT}:{m['id']}", u["name"])
        _ubah("prj_milestones", m["id"], status="DITAGIH")
    return "ditagih"


def a_termin_lunas(d, u):
    with v.tx():
        m = _ambil("prj_milestones", d.get("id"), "DITAGIH")
        erp.post(erp.today(), f"Terima termin #{m['id']}", [("1000", m["nilai"], 0), ("1150", 0, m["nilai"])], f"prjpay:{erp.TENANT}:{m['id']}", u["name"])
        _ubah("prj_milestones", m["id"], status="LUNAS")
    return "lunas"


#  SERVIS / RMA
def tenggat_sla(mulai: datetime, jam: int, buka: int, tutup: int, hari_kerja: set, libur: set) -> datetime:
    """Tambahkan `jam` jam KERJA ke `mulai` (waktu lokal). hari_kerja: 1=Senin .. 7=Minggu."""
    sisa, t = timedelta(hours=jam), mulai
    for _ in range(3660):
        awal = t.replace(hour=0, minute=0, second=0, microsecond=0)
        if t.isoweekday() in hari_kerja and t.date().isoformat() not in libur:
            t = max(t, awal + timedelta(hours=buka))
            tersedia = awal + timedelta(hours=tutup) - t
            if tersedia >= sisa:
                return t + sisa
            sisa -= max(tersedia, timedelta())
        t = awal + timedelta(days=1)
    raise erp.Bad("kalender SLA tidak punya cukup hari kerja")


def _tenggat(prioritas: str) -> float:
    """Tanpa kalender: jam kalender 24/7. Dengan kalender: hanya jam kerja, libur dilewati."""
    k = v.sql("SELECT buka,tutup,hari_kerja FROM srv_kalender WHERE tenant_id=%s", (erp.TENANT,)).fetchone()
    if not k:
        return time.time() + SLA_JAM[prioritas] * 3600
    libur = {r[0] for r in v.sql("SELECT hari FROM srv_libur WHERE tenant_id=%s", (erp.TENANT,)).fetchall()}
    return tenggat_sla(v.local(), SLA_JAM[prioritas], k["buka"], k["tutup"], {int(x) for x in k["hari_kerja"]}, libur).timestamp()


def a_kalender(d, u):
    buka, tutup = erp.whole(d.get("buka", 9), 0, 23), erp.whole(d.get("tutup", 18), 1, 24)
    hari = "".join(sorted(set(str(d.get("hari_kerja") or "12345"))))
    if tutup <= buka or not hari or set(hari) - set("1234567"):
        raise erp.Bad("jam atau hari kerja tidak sah (hari: 1=Senin .. 7=Minggu)")
    v.sql("INSERT INTO srv_kalender(tenant_id,buka,tutup,hari_kerja) VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id) "
          "DO UPDATE SET buka=excluded.buka, tutup=excluded.tutup, hari_kerja=excluded.hari_kerja", (erp.TENANT, buka, tutup, hari))
    return "kalender SLA tersimpan"


def a_libur(d, u):
    v.sql("INSERT INTO srv_libur(tenant_id,hari,nama) VALUES(%s,%s,%s) ON CONFLICT (tenant_id,hari) DO UPDATE SET nama=excluded.nama",
          (erp.TENANT, erp.day_of(d.get("hari")), erp.text(d.get("nama"), 80)))
    return "libur tersimpan"


def a_tiket(d, u):
    p = str(d.get("prioritas") or "SEDANG").upper()
    if p not in SLA_JAM:
        raise erp.Bad("prioritas: TINGGI, SEDANG, RENDAH")
    tenggat = _tenggat(p)
    with v.tx():
        tiket = _tambah("srv_tickets", judul=erp.text(d.get("judul")), prioritas=p, dibuat=time.time(), tenggat=tenggat, status="TERBUKA")
        survei.simpan_kontak(tiket, d.get("kontak"))
    return {"id": tiket, "tenggat": datetime.fromtimestamp(tenggat, v.MYT).isoformat(timespec="minutes")}


def a_tiket_selesai(d, u):
    with v.tx():
        t = _ambil("srv_tickets", d.get("id"), "TERBUKA")
        lapangan.tiket_bebas(t["id"])
        lewat = int(time.time() > t["tenggat"])
        _ubah("srv_tickets", t["id"], status="SELESAI", lewat_sla=lewat)
        tautan = survei.terbit(t["id"])
        kirim = survei.antre(t["id"], tautan)
    return {"lewat_sla": bool(lewat), "survei": tautan, "kirim": kirim}


def a_rma(d, u):
    with v.tx():
        t = _ambil("srv_tickets", d.get("tiket"))
        kode, qty = erp.grade_of(d.get("kode")), erp.whole(d.get("qty"))
        erp.hpp(kode)
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"rma:{erp.TENANT}:{kode}",))  # klaim ganda serentak antre
        import vexra_v31_varian as varian
        return {"id": _tambah("srv_rma_claims", sku=varian.wajib(erp.TENANT, kode, d.get("sku")), tiket=t["id"], kode=kode, qty=qty, status="DIAJUKAN", oleh=u["name"],
                              cabang=fondasi.cabang_dokumen(d.get("cabang"), u["name"]),
                              serial=seri.retur_periksa(kode, qty, d.get("serial")))}


def a_rma_putus(d, u):
    """DITERIMA: barang masuk lagi pada HPP, lalu langsung karantina QC. Pengembalian uang dicatat terpisah."""
    k = str(d.get("keputusan", "")).upper()
    if k not in ("DITERIMA", "DITOLAK"):
        raise erp.Bad("keputusan: DITERIMA atau DITOLAK")
    with v.tx():
        r = _ambil("srv_rma_claims", d.get("id"), "DIAJUKAN")
        if r["oleh"] == u["name"]:
            raise erp.Bad("pengaju tidak boleh memutuskan sendiri")
        if k == "DITERIMA":
            biaya = erp.hpp(r["kode"], r["cabang"])
            nilai = round(r["qty"] * biaya)
            ref = f"jual:{erp.text(d['pesanan'], 80)}" if d.get("pesanan") else ""
            if ref:
                jual = v.sql(
                    "SELECT COALESCE(SUM(p.sisa),0) FROM stok_lot_pakai p JOIN stok_lot l ON l.id=p.lot_id "
                    "WHERE p.tenant_id=%s AND p.ref=%s AND l.grade=%s", (erp.TENANT, ref, r["kode"])
                ).fetchone()[0]
                if r["qty"] > jual:
                    raise erp.Bad("jumlah retur melebihi yang tercatat keluar pada pesanan itu")
            lokasi = str(d.get("lokasi") or "").strip().upper()
            erp.terima_hpp(r["kode"], r["qty"], biaya, r["cabang"], lokasi)
            v.sql("SELECT set_config('vexra.ref', %s, true)", (ref,))
            erp.move(r["kode"], r["qty"], f"RMA#{r['id']}", u["name"], r["cabang"], lokasi)
            erp.post(erp.today(), f"Retur RMA #{r['id']}", [("1200", nilai, 0), ("5000", 0, nilai)], f"rma:{erp.TENANT}:{r['id']}", u["name"], cabang=r["cabang"])
            v.sql("SELECT set_config('vexra.dari', %s, true)", (ref,))  # karantina mengambil lot retur itu
            inspeksi, _ = mutu.catat({"kode": r["kode"], "qty": r["qty"], "batch": f"RMA-{r['id']}", "mutu": "C",
                                      "status": "KARANTINA", "cabang": r["cabang"] or "-"}, u)
            seri.retur_terima(r["kode"], r["serial"], inspeksi, r["id"], u["name"])
        _ubah("srv_rma_claims", r["id"], status=k)
    return k


#  REKRUTMEN / ONBOARDING
def a_lowongan(d, u):
    return {"id": _tambah("hr_job_openings", posisi=erp.text(d.get("posisi")), negara=erp.text(d.get("negara"), 2).upper(), gaji=erp.sen(d.get("gaji")), status="BUKA")}


def a_pelamar(d, u):
    with v.tx():
        lw = _ambil("hr_job_openings", d.get("lowongan"), "BUKA")
        return {"id": _tambah("hr_candidates", lowongan=lw["id"], nama=erp.text(d.get("nama")), tahap="BARU")}


def a_tahap(d, u):
    baru = str(d.get("tahap", "")).upper()
    with v.tx():
        c = _ambil("hr_candidates", d.get("id"))
        if baru not in TAHAP.get(c["tahap"], ()):
            raise erp.Bad(f"dari {c['tahap']} hanya bisa ke {TAHAP.get(c['tahap'], '-')}")
        emp = None
        if baru == "DITERIMA":
            lw = _ambil("hr_job_openings", c["lowongan"], "BUKA")
            emp = erp.a_emp_add({"name": c["nama"], "role": lw["posisi"], "country": lw["negara"], "salary": erp.rm(lw["gaji"])}, u)["id"]
            for tugas in ("Kontrak kerja ditandatangani", "Dokumen identitas", "Rekening gaji", "Akun dan akses"):
                _tambah("hr_onboarding", emp=emp, tugas=tugas)
            _ubah("hr_job_openings", lw["id"], status="TERISI")
        _ubah("hr_candidates", c["id"], tahap=baru, emp=emp)
    return {"tahap": baru, "emp": emp}


def a_onboard(d, u):
    with v.tx():
        _ubah("hr_onboarding", _ambil("hr_onboarding", d.get("id"))["id"], selesai=1)
    return "selesai"


def a_daftar(d, u):
    """Isi satu tabel operasi (maks 100 baris terbaru), sesuai area peran."""
    t = str(d.get("tabel"))
    if t not in _TABEL:
        raise erp.Bad("tabel: " + ", ".join(_TABEL))
    area = "hr" if t.startswith("hr_") else "inv"
    if u["role"] != "owner" and area not in (erp.ROLES.get(u["role"]) or set()):
        raise erp.Bad("peran anda tidak dibenarkan")
    return erp.all_(f"SELECT * FROM {t} WHERE tenant_id=%s ORDER BY id DESC LIMIT 100", (erp.TENANT,))


def a_rma_ganti(d, u):
    """Menuntaskan uang untuk RMA DITERIMA: nota kredit (potong piutang) atau kredit toko (bagian yang sudah dibayar).
    Acuan: IFRS 15 B20-B27 (retur mengurangi pendapatan; pengembalian berupa potongan utang atau kredit).
    Batas hari: env VEXRA_RETUR_HARI (bawaan 14), dihitung dari pengiriman terakhir sampai hari penyelesaian."""
    cara = str(d.get("cara", "")).upper()
    if cara not in ("NOTA_KREDIT", "KREDIT_TOKO"):
        raise erp.Bad("cara: NOTA_KREDIT atau KREDIT_TOKO")
    nomor = erp.text(d.get("nomor"), 60)
    with v.tx():
        r = _ambil("srv_rma_claims", d.get("id"), "DITERIMA")
        if r["oleh"] == u["name"]:
            raise erp.Bad("pengaju tidak boleh menyelesaikan sendiri")
        if v.sql("SELECT 1 FROM rma_ganti WHERE tenant_id=%s AND rma=%s", (erp.TENANT, r["id"])).fetchone():
            raise erp.Bad("RMA ini sudah diselesaikan")
        b = v.sql("SELECT b.id, b.harga, b.terkirim, o.id so, o.ppn FROM so_order o JOIN so_baris b ON b.so_id=o.id "
                  "WHERE o.tenant_id=%s AND o.nomor=%s AND b.grade=%s FOR UPDATE", (erp.TENANT, nomor, r["kode"])).fetchone()
        if not b:
            raise erp.Bad("barang itu tidak ada pada sales order tersebut")
        sudah = v.sql("SELECT COALESCE(SUM(qty),0) FROM rma_ganti WHERE tenant_id=%s AND baris=%s", (erp.TENANT, b["id"])).fetchone()[0]
        if r["qty"] + sudah > b["terkirim"]:
            raise erp.Bad("jumlah retur melebihi yang terkirim pada order itu")
        kirim = v.sql("SELECT faktur, tanggal FROM so_kirim WHERE tenant_id=%s AND baris=%s ORDER BY tanggal DESC, ref DESC",
                      (erp.TENANT, b["id"])).fetchall()
        if not kirim:
            raise erp.Bad("belum ada pengiriman untuk barang ini")
        batas = int(os.getenv("VEXRA_RETUR_HARI", "14"))
        if (date.fromisoformat(erp.today()) - date.fromisoformat(kirim[0]["tanggal"])).days > batas:
            raise erp.Bad(f"lewat batas retur {batas} hari")
        dasar = r["qty"] * b["harga"]
        pajak = erp.pajak_sen(dasar, b["ppn"])
        total, kode, faktur = dasar + pajak, "", ""
        for k in kirim:
            f = v.sql("SELECT id, asing, sisa_asing, mata_uang FROM ar_faktur WHERE tenant_id=%s AND nomor=%s FOR UPDATE",
                      (erp.TENANT, k["faktur"])).fetchone()
            if not f or f["mata_uang"] != ent.BASE:
                continue
            if cara == "NOTA_KREDIT":
                ruang = f["sisa_asing"]
            else:  # hanya uang yang benar-benar sudah dibayar dan belum pernah dikembalikan
                pakai = v.sql("SELECT (SELECT COALESCE(SUM(asing),0) FROM ar_nota WHERE tenant_id=%s AND faktur=%s) + "
                              "(SELECT COALESCE(SUM(nilai),0) FROM rma_ganti WHERE tenant_id=%s AND faktur=%s AND cara='KREDIT_TOKO')",
                              (erp.TENANT, f["id"], erp.TENANT, k["faktur"])).fetchone()[0]
                ruang = f["asing"] - f["sisa_asing"] - pakai
            if ruang >= total:
                faktur = k["faktur"]
                break
        if not faktur:
            raise erp.Bad("tidak ada faktur yang cukup: " + ("sisa piutang" if cara == "NOTA_KREDIT" else "pembayaran") + " kurang dari nilai retur")
        if cara == "NOTA_KREDIT":
            tutup_valas.nota_kredit(faktur, f"rma:{r['id']}", total, f"Retur RMA #{r['id']}", u["name"])
        else:
            kode = loyalti.terbit_voucher(total, (date.fromisoformat(erp.today()) + timedelta(365)).isoformat(), u["name"])
            erp.post(erp.today(), f"Kredit toko RMA #{r['id']}", [("4000", dasar, 0), ("2200", pajak, 0), ("2430", 0, total)],
                     f"rmaganti:{erp.TENANT}:{r['id']}", u["name"], cabang=r["cabang"])
        v.sql("INSERT INTO rma_ganti VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
              (erp.TENANT, r["id"], b["id"], r["qty"], total, cara, faktur, u["name"]))
    return {"nilai": erp.rm(total), "cara": cara, "faktur": faktur, "kode": kode}


#  aksi: (area, fungsi)
AKSI = {
    "sku_simpan": ("inv", a_produk),
    "bom_buat": ("inv", a_bom), "wo_buat": ("inv", a_wo), "wo_selesai": ("inv", a_wo_selesai), "mrp": ("inv", a_mrp), "produksi_yield": ("inv", a_yield),
    "jadwal_buat": ("inv", a_jadwal), "servis_minta": ("inv", a_minta_servis), "servis_selesai": ("gl", a_servis_selesai),
    "proyek_buat": ("gl", a_proyek), "termin_buat": ("gl", a_termin), "jam_catat": ("hr", a_jam),
    "termin_tagih": ("gl", a_tagih), "termin_lunas": ("gl", a_termin_lunas),
    "tiket_buat": ("mkt", a_tiket), "tiket_selesai": ("mkt", a_tiket_selesai),
    "sla_kalender": ("owner", a_kalender), "sla_libur": ("owner", a_libur),
    "rma_ajukan": ("mkt", a_rma), "rma_putus": ("inv", a_rma_putus), "rma_ganti": ("gl", a_rma_ganti),
    "lowongan_buat": ("hr", a_lowongan), "pelamar_tambah": ("hr", a_pelamar), "pelamar_tahap": ("hr", a_tahap), "onboard_selesai": ("hr", a_onboard),
    "operasi_daftar": ("self", a_daftar),
}


def pasang() -> None:
    v._db.executescript("""CREATE TABLE IF NOT EXISTS rma_ganti(tenant_id TEXT NOT NULL, rma BIGINT NOT NULL, baris BIGINT NOT NULL,
 qty BIGINT NOT NULL, nilai BIGINT NOT NULL, cara TEXT NOT NULL, faktur TEXT NOT NULL, oleh TEXT NOT NULL, PRIMARY KEY(tenant_id, rma));""")
    gudang.pasang()  # stok per gudang/bin, reservasi per bin, pindah antar gudang
    migrasi.naik(v._db, "024_produksi_rma_cabang")
    migrasi.naik(v._db, "032_rma_varian")
    biaya.pasang()
    mps.pasang()
    erp.reklas("1100", "1150", ("prj:", "prjpay:"))  # dulu merusak rekonsiliasi piutang dagang
    erp.reklas("4200", "4300", ("prj:",))  # dulu tercampur laba selisih kurs
    erp.daftarkan_aksi(AKSI, baca={"operasi_daftar", "mrp", "produksi_yield"})

