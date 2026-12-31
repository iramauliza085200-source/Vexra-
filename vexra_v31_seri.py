"""Nomor seri per unit dan penarikan produk (recall).

Kosakata peristiwa mengikuti GS1 EPCIS 2.0 / CBV (commissioning, shipping); bukan antarmuka EPCIS penuh.
Jumlah seri di gudang tidak boleh melebihi stok; seri hanya keluar sebanyak yang benar-benar dikirim per SO.
Barang karantina diputus: dimusnahkan (di sini) atau diretur ke pemasok (vexra_v31_retur_beli).
Penarikan lot mengarantina unit di gudang dan memasang legal hold pada pelanggan terdampak, satu transaksi.
Keluar dari karantina (retur ke pemasok: shipping/returned; musnah: destroying) dicatat per unit.
Retur (RMA): seri wajib bila barang itu punya seri di tangan pelanggan; unit diterima (receiving/returned) masuk
KARANTINA dan baru bisa dijual lagi setelah QC lulus. Unit yang ditarik tidak pernah bisa diluluskan.
"""

import vexra_v31_arsip as arsip
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_migrasi as migrasi

SKEMA = """
CREATE TABLE IF NOT EXISTS seri_unit(tenant_id TEXT NOT NULL, grade TEXT NOT NULL, serial TEXT NOT NULL, lot TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('DI_GUDANG','TERKIRIM','KARANTINA','DITARIK')), so TEXT, pelanggan TEXT, PRIMARY KEY(tenant_id, grade, serial));
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='seri_unit'::regclass AND conname='seri_unit_status_check'
                AND pg_get_constraintdef(oid) LIKE '%KARANTINA%') THEN
  ALTER TABLE seri_unit DROP CONSTRAINT IF EXISTS seri_unit_status_check;
  ALTER TABLE seri_unit ADD CONSTRAINT seri_unit_status_check CHECK(status IN ('DI_GUDANG','TERKIRIM','KARANTINA','DITARIK'));
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS seri_karantina(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, grade TEXT NOT NULL, lot TEXT NOT NULL,
 cabang TEXT NOT NULL, qty INT NOT NULL CHECK(qty>0), nilai BIGINT NOT NULL CHECK(nilai>=0), alasan TEXT NOT NULL, waktu TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'DITAHAN' CHECK(status IN ('DITAHAN','DIMUSNAHKAN','DIRETUR')), diputus_oleh TEXT, bukti TEXT);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='seri_karantina'::regclass AND conname='seri_karantina_status_check'
                AND pg_get_constraintdef(oid) LIKE '%DIRETUR%') THEN
  ALTER TABLE seri_karantina DROP CONSTRAINT IF EXISTS seri_karantina_status_check;
  ALTER TABLE seri_karantina ADD CONSTRAINT seri_karantina_status_check CHECK(status IN ('DITAHAN','DIMUSNAHKAN','DIRETUR'));
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS seri_peristiwa(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, grade TEXT NOT NULL, serial TEXT NOT NULL,
 langkah TEXT NOT NULL, disposisi TEXT NOT NULL, rujukan TEXT NOT NULL, oleh TEXT NOT NULL, waktu TEXT NOT NULL);
CREATE OR REPLACE FUNCTION seri_tetap() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'riwayat seri tidak bisa diubah'; END $$;
DROP TRIGGER IF EXISTS seri_tetap ON seri_peristiwa;
CREATE TRIGGER seri_tetap BEFORE UPDATE OR DELETE ON seri_peristiwa FOR EACH ROW EXECUTE FUNCTION seri_tetap();
"""


def _daftar_seri(x) -> list:
    s = [b.strip().upper() for b in erp.text(x, 4000).split(",") if b.strip()]
    if not 0 < len(s) <= 500 or len(set(s)) != len(s) or any(len(b) > 40 for b in s):
        raise erp.Bad("1-500 nomor seri unik, masing-masing maksimal 40 karakter")
    return s


def _peristiwa(grade, serial, langkah, disposisi, rujukan, oleh) -> None:
    v.sql("INSERT INTO seri_peristiwa(tenant_id,grade,serial,langkah,disposisi,rujukan,oleh,waktu) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
          (erp.TENANT, grade, serial, langkah, disposisi, rujukan, oleh, v.now()))


def a_daftarkan(d, u):
    g, lot, baru = erp.grade_of(d.get("grade")), erp.text(d.get("lot"), 60).upper(), _daftar_seri(d.get("serial"))
    with v.tx():
        if v.sql("SELECT 1 FROM seri_unit WHERE tenant_id=%s AND grade=%s AND lot=%s AND status='DITARIK' LIMIT 1",
                 (erp.TENANT, g, lot)).fetchone():
            raise erp.Bad("lot ini sedang ditarik")
        ada = v.sql("SELECT COUNT(*) FROM seri_unit WHERE tenant_id=%s AND grade=%s AND status='DI_GUDANG'", (erp.TENANT, g)).fetchone()[0]
        if ada + len(baru) > v.stock_of(erp.TENANT, g):
            raise erp.Bad("jumlah seri melebihi stok fisik")
        for s in baru:
            if not v.sql("INSERT INTO seri_unit(tenant_id,grade,serial,lot,status) VALUES(%s,%s,%s,%s,'DI_GUDANG') "
                         "ON CONFLICT DO NOTHING RETURNING serial", (erp.TENANT, g, s, lot)).fetchone():
                raise erp.Bad(f"seri {s} sudah terdaftar")
            _peristiwa(g, s, "commissioning", "active", f"lot:{lot}", u["name"])
    return {"terdaftar": len(baru)}


def a_kirim(d, u):
    g, so, pilih = erp.grade_of(d.get("grade")), erp.text(d.get("nomor"), 30).upper(), _daftar_seri(d.get("serial"))
    with v.tx():
        o = v.sql("SELECT id,pelanggan FROM so_order WHERE tenant_id=%s AND nomor=%s FOR UPDATE", (erp.TENANT, so)).fetchone()
        if not o:
            raise erp.Bad("sales order tidak ditemukan")
        kirim = v.sql("SELECT COALESCE(SUM(terkirim),0) FROM so_baris WHERE so_id=%s AND grade=%s", (o["id"], g)).fetchone()[0]
        sudah = v.sql("SELECT COUNT(*) FROM seri_peristiwa WHERE tenant_id=%s AND grade=%s AND langkah='shipping' AND rujukan=%s",
                      (erp.TENANT, g, so)).fetchone()[0]
        if sudah + len(pilih) > kirim:
            raise erp.Bad("seri melebihi jumlah yang sudah dikirim pada SO ini")
        for s in pilih:
            if not v.sql("UPDATE seri_unit SET status='TERKIRIM', so=%s, pelanggan=%s WHERE tenant_id=%s AND grade=%s AND serial=%s "
                         "AND status='DI_GUDANG' RETURNING serial", (so, o["pelanggan"], erp.TENANT, g, s)).fetchone():
                raise erp.Bad(f"seri {s} tidak ada di gudang")
            _peristiwa(g, s, "shipping", "in_transit", so, u["name"])
    return {"terkirim": len(pilih)}


#  unit yang masih di tangan pelanggan (termasuk yang sudah di-recall)
_DI_PELANGGAN = "(status='TERKIRIM' OR (status='DITARIK' AND pelanggan IS NOT NULL))"


def _unit_pelanggan(grade: str, serial: str):
    r = v.sql(f"SELECT status,pelanggan FROM seri_unit WHERE tenant_id=%s AND grade=%s AND serial=%s AND {_DI_PELANGGAN} "  # nosec B608
              "FOR UPDATE", (erp.TENANT, grade, serial)).fetchone()
    if not r:
        raise erp.Bad(f"seri {serial} tidak sedang di tangan pelanggan")
    return r


def retur_periksa(grade: str, qty: int, x) -> str:
    """Seri untuk klaim retur baru. Wajib bila barang itu punya unit berseri di tangan pelanggan.
    Panggil di dalam transaksi."""
    if not str(x or "").strip():
        if v.sql(f"SELECT 1 FROM seri_unit WHERE tenant_id=%s AND grade=%s AND {_DI_PELANGGAN} LIMIT 1",  # nosec B608
                 (erp.TENANT, grade)).fetchone():
            raise erp.Bad("barang ini berseri: isi nomor seri yang diretur")
        return ""
    pilih = sorted(_daftar_seri(x))
    if len(pilih) != qty:
        raise erp.Bad("jumlah nomor seri harus sama dengan qty retur")
    unit = [_unit_pelanggan(grade, s) for s in pilih]
    if len({r["pelanggan"] for r in unit}) > 1:
        raise erp.Bad("satu klaim hanya untuk satu pelanggan")
    if len({r["status"] for r in unit}) > 1:
        raise erp.Bad("pisahkan unit recall dan bukan recall ke klaim berbeda")
    for r in v.sql("SELECT serial FROM srv_rma_claims WHERE tenant_id=%s AND kode=%s AND status='DIAJUKAN'",
                   (erp.TENANT, grade)).fetchall():
        ganda = set(pilih) & set(r["serial"].split(","))
        if ganda:
            raise erp.Bad(f"seri {min(ganda)} sudah ada di klaim retur lain")
    return ",".join(pilih)


def retur_terima(grade: str, serial: str, inspeksi: int, klaim: int, oleh: str) -> None:
    """Unit retur masuk karantina di bawah inspeksi QC. Panggil di dalam transaksi."""
    for s in filter(None, serial.split(",")):
        r = _unit_pelanggan(grade, s)
        status = "DITARIK" if r["status"] == "DITARIK" else "KARANTINA"
        v.sql("UPDATE seri_unit SET status=%s, so=NULL, pelanggan=NULL, qc=%s WHERE tenant_id=%s AND grade=%s AND serial=%s",
              (status, inspeksi, erp.TENANT, grade, s))
        _peristiwa(grade, s, "receiving", "returned", f"rma:{klaim}", oleh)


def qc_putus(inspeksi: int, lulus: bool, oleh: str) -> None:
    """Keputusan QC diteruskan ke unit berseri pada inspeksi itu. Panggil di dalam transaksi, sebelum stok berubah."""
    unit = v.sql("SELECT grade,serial,status FROM seri_unit WHERE tenant_id=%s AND qc=%s ORDER BY serial FOR UPDATE",
                 (erp.TENANT, inspeksi)).fetchall()
    if lulus and any(r["status"] == "DITARIK" for r in unit):
        raise erp.Bad("inspeksi memuat unit yang di-recall: hanya bisa DITOLAK")
    for r in unit:
        v.sql("UPDATE seri_unit SET status=%s, qc=NULL WHERE tenant_id=%s AND grade=%s AND serial=%s",
              ("DI_GUDANG" if lulus else "DITARIK", erp.TENANT, r["grade"], r["serial"]))
        _peristiwa(r["grade"], r["serial"], "inspecting", "sellable_accessible" if lulus else "damaged",
                   f"qc:{inspeksi}", oleh)


def a_tarik(d, u):
    g, lot, alasan = erp.grade_of(d.get("grade")), erp.text(d.get("lot"), 60).upper(), erp.text(d.get("alasan"), 300)
    with v.tx():
        unit = erp.all_("SELECT serial,status,pelanggan,so FROM seri_unit WHERE tenant_id=%s AND grade=%s AND lot=%s "
                        "AND status<>'DITARIK' ORDER BY serial FOR UPDATE", (erp.TENANT, g, lot))
        if not unit:
            raise erp.Bad("tidak ada unit aktif pada lot ini")
        di_gudang = sum(r["status"] == "DI_GUDANG" for r in unit)
        if di_gudang:
            #  masih milik kita: pindah dari persediaan bisa dijual (1200) ke karantina (1210), belum jadi beban
            for cabang, n, nilai in erp.keluar_lintas_area(g, di_gudang, f"Recall lot {lot}", u["name"]):
                kid = v.sql("INSERT INTO seri_karantina(tenant_id,grade,lot,cabang,qty,nilai,alasan,waktu) "
                            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                            (erp.TENANT, g, lot, cabang, n, nilai, alasan, v.now())).fetchone()[0]
                if nilai:
                    erp.post(erp.today(), f"Karantina recall {g} lot {lot}", [("1210", nilai, 0), ("1200", 0, nilai)],
                             f"recall:{erp.TENANT}:{kid}", u["name"], cabang=cabang)
        for r in unit:
            v.sql("UPDATE seri_unit SET status='DITARIK' WHERE tenant_id=%s AND grade=%s AND serial=%s", (erp.TENANT, g, r["serial"]))
            _peristiwa(g, r["serial"], "holding", "recalled", alasan, u["name"])
        terdampak = {}
        for r in unit:
            if r["pelanggan"]:
                terdampak.setdefault(r["pelanggan"], []).append({"serial": r["serial"], "so": r["so"]})
        for p in terdampak:
            arsip.tahan(p, f"Recall {g} lot {lot}: {alasan}", u["name"])
    return {"ditarik": len(unit), "dikarantina": di_gudang, "pelanggan": terdampak}


#  sisa karantina = jumlah saat recall dikurangi retur ke pemasok yang sudah disetujui
_SISA = ("SELECT k.id,k.grade,k.lot,k.cabang,k.alasan,k.waktu,k.status,k.diputus_oleh,k.bukti,"
         "(k.qty-COALESCE(r.q,0))::int qty,(k.nilai-COALESCE(r.n,0))::bigint nilai,COALESCE(r.a,0)::int diajukan "
         "FROM seri_karantina k LEFT JOIN LATERAL (SELECT SUM(qty) FILTER (WHERE status='DISETUJUI') q,"
         "SUM(nilai_buku) FILTER (WHERE status='DISETUJUI') n,SUM(qty) FILTER (WHERE status='DIAJUKAN') a "
         "FROM retur_beli WHERE karantina=k.id AND tenant_id=k.tenant_id) r ON true WHERE k.tenant_id=%s")


def sisa_karantina(kid: int):
    """Kunci satu baris karantina yang masih ditahan. Panggil di dalam transaksi."""
    v.sql("SELECT 1 FROM seri_karantina WHERE tenant_id=%s AND id=%s FOR UPDATE", (erp.TENANT, kid))
    k = v.sql(_SISA + " AND k.id=%s", (erp.TENANT, kid)).fetchone()
    if not k or k["status"] != "DITAHAN":
        raise erp.Bad("karantina tidak ditemukan atau sudah diputus")
    return k


def lepas_karantina(kid: int, qty: int) -> tuple:
    """Nilai buku (sen) dan area untuk qty unit yang keluar dari karantina; unit terakhir mengambil sisa pembulatan."""
    k = sisa_karantina(kid)
    if qty > k["qty"]:
        raise erp.Bad("jumlah melebihi sisa karantina")
    return (k["nilai"] if qty == k["qty"] else round(k["nilai"] * qty / k["qty"])), k["cabang"]


def tutup_karantina(kid: int) -> None:
    """Sesudah retur disetujui: baris yang habis ditandai DIRETUR."""
    if not sisa_karantina(kid)["qty"]:
        v.sql("UPDATE seri_karantina SET status='DIRETUR' WHERE tenant_id=%s AND id=%s", (erp.TENANT, kid))


def _unit_ditahan(grade: str, lot: str) -> list:
    """Unit recall yang masih di karantina: ditarik, tidak di pelanggan, dan peristiwa terakhirnya "holding".
    Unit yang sudah diretur, dimusnahkan, atau kembali lewat RMA punya peristiwa yang lebih baru."""
    return [r[0] for r in v.sql(
        "SELECT s.serial FROM seri_unit s WHERE s.tenant_id=%s AND s.grade=%s AND s.lot=%s AND s.status='DITARIK' "
        "AND s.pelanggan IS NULL AND (SELECT e.langkah FROM seri_peristiwa e WHERE e.tenant_id=s.tenant_id AND e.grade=s.grade "
        "AND e.serial=s.serial ORDER BY e.id DESC LIMIT 1)='holding' ORDER BY s.serial FOR UPDATE OF s",
        (erp.TENANT, grade, lot)).fetchall()]


def pilih_karantina(k, qty: int, x, dipesan: set = frozenset()) -> list:
    """Seri yang keluar dari karantina ``k``. Boleh kosong hanya bila pilihannya tunggal (semua unit tersisa).
    ``dipesan`` = seri pada retur lain yang belum diputuskan. Panggil di dalam transaksi."""
    ada = [s for s in _unit_ditahan(k["grade"], k["lot"]) if s not in dipesan]
    if not str(x or "").strip():
        if ada and len(ada) != qty:
            raise erp.Bad(f"isi {qty} nomor seri yang keluar dari karantina")
        return ada
    pilih = sorted(_daftar_seri(x))
    if len(pilih) != qty:
        raise erp.Bad("jumlah nomor seri harus sama dengan qty")
    if asing := sorted(set(pilih) - set(ada)):
        raise erp.Bad(f"seri {asing[0]} tidak ada di karantina lot ini atau sudah dipesan retur lain")
    return pilih


def catat_keluar(k, pilih: list, langkah: str, disposisi: str, rujukan: str, oleh: str) -> None:
    for s in pilih:
        _peristiwa(k["grade"], s, langkah, disposisi, rujukan, oleh)


def a_musnahkan(d, u):
    """Hapus buku sisa karantina recall sebagai beban (IAS 2 par. 34)."""
    kid, bukti = erp.text(d.get("id"), 18), erp.text(d.get("bukti"), 300)
    if not kid.isdigit() or not bukti:
        raise erp.Bad("isi id karantina dan bukti pemusnahan")
    with v.tx():
        k = sisa_karantina(int(kid))
        if k["diajukan"]:
            raise erp.Bad("masih ada retur ke pemasok yang belum diputuskan")
        catat_keluar(k, pilih_karantina(k, k["qty"], d.get("serial")), "destroying", "destroyed", f"musnah:{kid}", u["name"])
        v.sql("UPDATE seri_karantina SET status='DIMUSNAHKAN', diputus_oleh=%s, bukti=%s WHERE tenant_id=%s AND id=%s",
              (u["name"], bukti, erp.TENANT, k["id"]))
        if k["nilai"]:
            erp.post(erp.today(), f"Musnah recall {k['grade']} lot {k['lot']}: {bukti}",
                     [("5900", k["nilai"], 0), ("1210", 0, k["nilai"])],
                     f"recall-musnah:{erp.TENANT}:{kid}", u["name"], cabang=k["cabang"])
    return {"dimusnahkan": k["qty"], "nilai": k["nilai"]}


#  recall sebelum jurnal karantina ada: stok sudah keluar, buku belum
_TANPA_JURNAL = (
    "SELECT m.grade, substr(m.reason,12) lot, (-SUM(m.qty))::int qty FROM stock_moves m "
    "WHERE m.tenant_id=%s AND m.reason LIKE 'Recall lot %%' AND m.qty<0 AND NOT EXISTS("
    "SELECT 1 FROM seri_karantina k WHERE k.tenant_id=m.tenant_id AND k.grade=m.grade AND k.lot=substr(m.reason,12)) "
    "GROUP BY m.grade, substr(m.reason,12) ORDER BY 1,2")


def a_susulan(d, u):
    """Koreksi recall lama: pratinjau, lalu jalankan=ya membukukan Dr 1210 / Cr 1200 di periode berjalan.
    Bila jumlahnya material, IAS 8 meminta angka pembanding periode lalu disajikan ulang; itu keputusan akuntan.
    Nilai memakai rata-rata bersama saat ini kecuali ``harga`` (biaya per unit menurut dokumen asli) diisi."""
    jalan = str(d.get("jalankan", "")).lower() == "ya"
    harga = erp.sen(d["harga"]) if str(d.get("harga") or "").strip() else None
    with v.tx():
        v.sql("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"recall-susulan:{erp.TENANT}",))
        baris = erp.all_(_TANPA_JURNAL, (erp.TENANT,))
        for b in baris:
            b["nilai"] = round(b["qty"] * (harga if harga is not None else erp.hpp(b["grade"])))
            if not jalan:
                continue
            alasan = "koreksi recall lama"
            kid = v.sql("INSERT INTO seri_karantina(tenant_id,grade,lot,cabang,qty,nilai,alasan,waktu) "
                        "VALUES(%s,%s,%s,'',%s,%s,%s,%s) RETURNING id",
                        (erp.TENANT, b["grade"], b["lot"], b["qty"], b["nilai"], alasan, v.now())).fetchone()[0]
            if b["nilai"]:
                erp.post(erp.today(), f"Koreksi karantina recall {b['grade']} lot {b['lot']}",
                         [("1210", b["nilai"], 0), ("1200", 0, b["nilai"])], f"recall:{erp.TENANT}:{kid}", u["name"])
    return {"dibukukan": jalan, "baris": [{**b, "nilai": erp.rm(b["nilai"])} for b in baris]}


def a_karantina(d, u):
    #  layar /app menampilkan tujuh kolom pertama: jumlah dan nilai harus termasuk di dalamnya
    return [dict(id=k["id"], grade=k["grade"], lot=k["lot"], cabang=k["cabang"], qty=k["qty"], nilai=erp.rm(k["nilai"]),
                 status=k["status"], diajukan=k["diajukan"], alasan=k["alasan"], waktu=k["waktu"],
                 diputus_oleh=k["diputus_oleh"], bukti=k["bukti"])
            for k in erp.all_(_SISA + " ORDER BY k.id DESC LIMIT 500", (erp.TENANT,))]


def a_riwayat(d, u):
    return erp.all_("SELECT langkah,disposisi,rujukan,oleh,waktu FROM seri_peristiwa WHERE tenant_id=%s AND grade=%s AND serial=%s ORDER BY id",
                    (erp.TENANT, erp.grade_of(d.get("grade")), erp.text(d.get("serial"), 40).upper()))


def a_daftar_unit(d, u):
    return erp.all_("SELECT grade,serial,lot,status,so,pelanggan FROM seri_unit WHERE tenant_id=%s ORDER BY grade,serial LIMIT 500", (erp.TENANT,))


def pasang() -> None:
    v._db.executescript(SKEMA)
    migrasi.naik(v._db, "016_rma_seri")
    erp.daftarkan_aksi({"seri_daftarkan": ("inv", a_daftarkan), "seri_kirim": ("inv", a_kirim),
                        "seri_tarik": ("owner", a_tarik), "seri_riwayat": ("inv", a_riwayat), "seri_daftar": ("inv", a_daftar_unit),
                        "karantina_daftar": ("inv", a_karantina), "karantina_musnahkan": ("owner", a_musnahkan),
                        "karantina_susulan": ("owner", a_susulan)},
                       baca={"seri_riwayat", "seri_daftar", "karantina_daftar"})

