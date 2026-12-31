"""Stok per gudang dan bin: satu-satunya pemilik isi bin, reservasi per bin, dan pindah antar gudang.

Invarian (dijaga trigger pada tabel stock, jadi berlaku untuk semua jalur keluar: bot, ERP, produksi, QC, retur):
  isi semua bin + dalam perjalanan <= stok perusahaan; reservasi di satu bin <= isi bin itu.
Stok yang belum ditaruh di bin terpakai lebih dulu; bila kurang, bin yang tidak direservasi dikurangi dan dicatat.
Pindah antar gudang dua langkah (kirim, terima); barang dalam perjalanan tidak bisa dijual dan tidak bisa diopname.
Pindah lokasi dalam satu perusahaan tidak dijurnal: nilai dan biaya persediaan tidak berubah (IAS 2 par. 10).
Acuan: SAP S/4HANA Inventory Management, transfer posting one-step dan two-step (learning.sap.com).
Tes: python test_gudang.py
"""

import json
import time

import db as pg
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_migrasi as migrasi

SKEMA = """
-- invarian stok berlaku atas SEMUA bin: saringan cabang dimatikan selama fungsi berjalan
CREATE OR REPLACE FUNCTION wms_ikut() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r RECORD; n BIGINT; kurang BIGINT;
  lingkup TEXT := COALESCE(current_setting('vexra.cabang', true), '');
  ambil TEXT := NULLIF(current_setting('vexra.ambil', true), '');
  semua BOOLEAN := COALESCE(current_setting('vexra.semua', true), '') = '1';  -- koreksi lintas cabang
BEGIN
  PERFORM set_config('vexra.ambil', '', true);
  PERFORM set_config('vexra.semua', '', true);
  PERFORM set_config('vexra.cabang', '', true);
  IF NEW.qty >= OLD.qty THEN PERFORM set_config('vexra.cabang', lingkup, true); RETURN NEW; END IF;
  IF ambil IS NOT NULL THEN
    FOR r IN SELECT key AS lokasi, value::bigint AS qty FROM jsonb_each_text(ambil::jsonb) ORDER BY key LOOP
      UPDATE wms_bins b SET qty = b.qty - r.qty
       WHERE b.tenant_id = NEW.tenant_id AND b.kode = NEW.grade AND b.lokasi = r.lokasi AND b.qty - r.qty >=
         (SELECT COALESCE(SUM(a.qty), 0) FROM so_alokasi a
           WHERE a.tenant_id = NEW.tenant_id AND a.grade = NEW.grade AND a.lokasi = r.lokasi);
      IF NOT FOUND THEN RAISE EXCEPTION 'stok bebas di bin % tidak cukup', r.lokasi; END IF;
      INSERT INTO wms_pindah(tenant_id, grade, qty, dari, ke, status, alasan, oleh)
        VALUES(NEW.tenant_id, NEW.grade, r.qty, r.lokasi, '', 'KELUAR', 'pengiriman', 'sistem');
    END LOOP;
  END IF;
  SELECT COALESCE((SELECT SUM(qty) FROM wms_bins WHERE tenant_id = NEW.tenant_id AND kode = NEW.grade), 0)
       + COALESCE((SELECT SUM(qty) FROM wms_pindah WHERE tenant_id = NEW.tenant_id AND grade = NEW.grade
                   AND status = 'DIKIRIM'), 0) - NEW.qty INTO kurang;
  IF kurang <= 0 THEN PERFORM set_config('vexra.cabang', lingkup, true); RETURN NEW; END IF;
  FOR r IN SELECT b.id, b.lokasi, b.qty - (SELECT COALESCE(SUM(a.qty), 0) FROM so_alokasi a
             WHERE a.tenant_id = b.tenant_id AND a.grade = b.kode AND a.lokasi = b.lokasi) AS bebas
           FROM wms_bins b WHERE b.tenant_id = NEW.tenant_id AND b.kode = NEW.grade
             -- bin milik cabang terdaftar hanya keluar lewat cabangnya (vexra.ambil)
             AND (semua OR NOT EXISTS (SELECT 1 FROM wms_locations l JOIN ent_branches c
                    ON c.tenant_id = l.tenant_id AND c.kode = l.cabang
                   WHERE l.tenant_id = b.tenant_id AND l.lokasi = b.lokasi))
           ORDER BY b.lokasi FOR UPDATE LOOP
    EXIT WHEN kurang <= 0;
    n := LEAST(kurang, r.bebas);
    CONTINUE WHEN n <= 0;
    UPDATE wms_bins SET qty = qty - n WHERE id = r.id;
    INSERT INTO wms_pindah(tenant_id, grade, qty, dari, ke, status, alasan, oleh)
      VALUES(NEW.tenant_id, NEW.grade, n, r.lokasi, '', 'KELUAR', 'stok keluar tanpa bin', 'sistem');
    kurang := kurang - n;
  END LOOP;
  IF kurang > 0 THEN
    RAISE EXCEPTION 'stok % tertahan reservasi bin, milik cabang, atau dalam perjalanan', NEW.grade;
  END IF;
  PERFORM set_config('vexra.cabang', lingkup, true);
  RETURN NEW;
END $$;

LOCK TABLE stock IN SHARE ROW EXCLUSIVE MODE;
CREATE OR REPLACE TRIGGER trg_wms AFTER UPDATE OF qty ON stock FOR EACH ROW EXECUTE FUNCTION wms_ikut();
CREATE TABLE IF NOT EXISTS wms_lot(tenant_id TEXT NOT NULL, lokasi TEXT NOT NULL, kode TEXT NOT NULL,
  lot TEXT NOT NULL, kedaluwarsa DATE NOT NULL, qty BIGINT NOT NULL CHECK(qty > 0),
  PRIMARY KEY(tenant_id, lokasi, kode, lot, kedaluwarsa));
CREATE TABLE IF NOT EXISTS wms_lot_keluar(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, so_id BIGINT, kode TEXT NOT NULL,
  lot TEXT NOT NULL, qty BIGINT NOT NULL, waktu TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE OR REPLACE FUNCTION wms_lot_geser(t TEXT, asal TEXT, tujuan TEXT, k TEXT, n BIGINT) RETURNS void LANGUAGE plpgsql AS $$
DECLARE r RECORD; a BIGINT;
BEGIN
  FOR r IN SELECT * FROM wms_lot WHERE tenant_id=t AND lokasi=asal AND kode=k
           ORDER BY (kedaluwarsa < CURRENT_DATE), kedaluwarsa, lot FOR UPDATE LOOP
    EXIT WHEN n <= 0;
    a := LEAST(n, r.qty); n := n - a;
    IF a = r.qty THEN DELETE FROM wms_lot WHERE tenant_id=t AND lokasi=asal AND kode=k AND lot=r.lot AND kedaluwarsa=r.kedaluwarsa;
    ELSE UPDATE wms_lot SET qty=qty-a WHERE tenant_id=t AND lokasi=asal AND kode=k AND lot=r.lot AND kedaluwarsa=r.kedaluwarsa;
    END IF;
    IF tujuan = '' THEN
      INSERT INTO wms_lot_keluar(tenant_id, so_id, kode, lot, qty)
      VALUES(t, NULLIF(current_setting('vexra.so', true), '')::bigint, k, r.lot, a);
    END IF;
    IF tujuan <> '' THEN
      INSERT INTO wms_lot VALUES(t, tujuan, k, r.lot, r.kedaluwarsa, a)
      ON CONFLICT (tenant_id, lokasi, kode, lot, kedaluwarsa) DO UPDATE SET qty=wms_lot.qty+excluded.qty;
    END IF;
  END LOOP;
END $$;
-- satu pintu: setiap stok bin berkurang (pick, pindah, kirim) memotong lot secara FEFO
CREATE OR REPLACE FUNCTION wms_lot_ikut() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM wms_lot_geser(OLD.tenant_id, OLD.lokasi, COALESCE(current_setting('vexra.lot_ke', true), ''), OLD.kode, OLD.qty - NEW.qty);
  RETURN NEW;
END $$;
-- letak varian: lapisan posisi di atas ent_varian (sumber stok tetap ent_varian, tidak dihitung ganda)
CREATE TABLE IF NOT EXISTS wms_bin_varian(tenant_id TEXT NOT NULL, lokasi TEXT NOT NULL, kode TEXT NOT NULL,
  qty BIGINT NOT NULL CHECK(qty >= 0), PRIMARY KEY(tenant_id, lokasi, kode));
DROP TRIGGER IF EXISTS wms_lot_fefo ON wms_bin_varian;
CREATE TRIGGER wms_lot_fefo AFTER UPDATE OF qty ON wms_bin_varian FOR EACH ROW WHEN (NEW.qty < OLD.qty) EXECUTE FUNCTION wms_lot_ikut();
-- satu pintu untuk semua jalur jual/koreksi varian: letak tidak pernah melebihi stok varian
CREATE OR REPLACE FUNCTION wms_varian_pangkas() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r RECORD; lebih BIGINT; a BIGINT;
BEGIN
  SELECT COALESCE(SUM(qty), 0) - NEW.qty INTO lebih FROM wms_bin_varian WHERE tenant_id=NEW.tenant_id AND kode='sku:'||NEW.sku;
  FOR r IN SELECT lokasi, qty FROM wms_bin_varian WHERE tenant_id=NEW.tenant_id AND kode='sku:'||NEW.sku AND qty>0
           ORDER BY lokasi FOR UPDATE LOOP
    EXIT WHEN lebih <= 0;
    a := LEAST(lebih, r.qty); lebih := lebih - a;
    UPDATE wms_bin_varian SET qty=qty-a WHERE tenant_id=NEW.tenant_id AND lokasi=r.lokasi AND kode='sku:'||NEW.sku;
  END LOOP;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS wms_varian_pangkas ON ent_varian;
CREATE TRIGGER wms_varian_pangkas AFTER UPDATE OF qty ON ent_varian FOR EACH ROW WHEN (NEW.qty < OLD.qty) EXECUTE FUNCTION wms_varian_pangkas();
DROP TRIGGER IF EXISTS wms_lot_fefo ON wms_bins;
CREATE TRIGGER wms_lot_fefo AFTER UPDATE OF qty ON wms_bins FOR EACH ROW WHEN (NEW.qty < OLD.qty) EXECUTE FUNCTION wms_lot_ikut();
"""

#  gudang sebuah bin: kolom gudang; bila kosong, cabangnya
GUDANG = "COALESCE(NULLIF(l.gudang,''), l.cabang)"
TERPAKAI = ("(SELECT COALESCE(SUM(a.qty),0) FROM so_alokasi a WHERE a.tenant_id=b.tenant_id AND a.grade=b.kode "
            "AND a.lokasi=b.lokasi)")


def _nama(x) -> str:
    return erp.text(x, 30).upper()


def kunci(grade: str) -> int:
    """Kunci baris stok: semua perubahan bin, reservasi bin, dan stok satu barang antre di sini."""
    v.stock_of(erp.TENANT, grade)
    return v.sql("SELECT qty FROM stock WHERE tenant_id=%s AND grade=%s FOR UPDATE", (erp.TENANT, grade)).fetchone()[0]


def _lokasi(nama: str):
    r = v.sql(f"SELECT l.lokasi, l.cabang, {GUDANG} AS gudang FROM wms_locations l WHERE l.tenant_id=%s AND l.lokasi=%s",
              (erp.TENANT, nama)).fetchone()
    if not r:
        raise erp.Bad(f"lokasi {nama} tidak ada")
    return r


def _jumlah(tabel_kolom: str, tabel: str, grade: str, syarat: str = "") -> int:
    return int(v.sql(f"SELECT COALESCE(SUM(qty),0) FROM {tabel} WHERE tenant_id=%s AND {tabel_kolom}=%s{syarat}",  # nosec B608
                     (erp.TENANT, grade)).fetchone()[0])


def belum_ditempatkan(grade: str, stok: int) -> int:
    return stok - _jumlah("kode", "wms_bins", grade) - _jumlah("grade", "wms_pindah", grade, " AND status='DIKIRIM'")


def dalam_perjalanan(grade: str) -> int:
    return _jumlah("grade", "wms_pindah", grade, " AND status='DIKIRIM'")


def terpasang() -> bool:
    """Proses tanpa modul gudang (tabel wms_* belum ada) hanya mengenal stok bersama."""
    return v.sql("SELECT to_regclass('wms_bins') IS NOT NULL AND to_regclass('wms_locations') IS NOT NULL "
                 "AND to_regclass('ent_branches') IS NOT NULL").fetchone()[0]


def cabang_lokasi(lokasi: str) -> str:
    return _lokasi(lokasi)["cabang"]


def perjalanan_area(grade: str, area: str) -> int:
    """Kiriman dalam perjalanan masih dinilai di area pengirimnya."""
    cab = dict(v.sql("SELECT lokasi,cabang FROM wms_locations WHERE tenant_id=%s", (erp.TENANT,)).fetchall())
    return sum(r[1] for r in v.sql("SELECT dari,qty FROM wms_pindah WHERE tenant_id=%s AND grade=%s AND status='DIKIRIM'",
                                   (erp.TENANT, grade)).fetchall() if erp.area(cab.get(r[0], "")) == area)


def berbin(cabang: str) -> bool:
    """Cabang yang punya bin memegang stoknya sendiri; tanpa bin, ia memakai stok bersama."""
    return bool(cabang) and bool(v.sql(
        "SELECT 1 FROM wms_locations l JOIN ent_branches c ON c.tenant_id=l.tenant_id AND c.kode=l.cabang "
        "WHERE l.tenant_id=%s AND l.cabang=%s LIMIT 1", (erp.TENANT, cabang)).fetchone())


#  isi bin milik cabang terdaftar; sisanya (belum ditempatkan atau bin tanpa cabang) adalah stok bersama
_BIN_CABANG = ("(SELECT COALESCE(SUM(b.qty),0) FROM wms_bins b JOIN wms_locations l ON l.tenant_id=b.tenant_id "
               "AND l.lokasi=b.lokasi JOIN ent_branches c ON c.tenant_id=l.tenant_id AND c.kode=l.cabang "
               "WHERE b.tenant_id=%s AND b.kode=%s)")


def stok_milik(grade: str, cabang: str = "") -> int:
    """Stok fisik milik satu cabang berbin, atau stok bersama (tanpa barang dalam perjalanan)."""
    stok = v.stock_of(erp.TENANT, grade)
    if berbin(cabang):
        return int(v.sql("SELECT COALESCE(SUM(b.qty),0) FROM wms_bins b JOIN wms_locations l ON l.tenant_id=b.tenant_id "
                         "AND l.lokasi=b.lokasi WHERE b.tenant_id=%s AND b.kode=%s AND l.cabang=%s",
                         (erp.TENANT, grade, cabang)).fetchone()[0])
    di_cabang = int(v.sql(f"SELECT {_BIN_CABANG}", (erp.TENANT, grade)).fetchone()[0])  # nosec B608
    return stok - di_cabang - dalam_perjalanan(grade)


def bebas_milik(grade: str, cabang: str = "") -> int:
    """Yang masih boleh dijual dari stok_milik: dikurangi reservasi bin, pesanan, dan invois."""
    if berbin(cabang):
        tahan = v.sql("SELECT COALESCE(SUM(a.qty),0) FROM so_alokasi a JOIN wms_locations l ON l.tenant_id=a.tenant_id "
                      "AND l.lokasi=a.lokasi WHERE a.tenant_id=%s AND a.grade=%s AND l.cabang=%s",
                      (erp.TENANT, grade, cabang)).fetchone()[0]
        return max(0, min(stok_milik(grade, cabang) - int(tahan), v.available(erp.TENANT, grade, cabang=cabang)))
    return v.available(erp.TENANT, grade)


_SIAP = []  # terisi setelah pasang(): tabel wms_* baru ada sejak itu


def stok_cabang(lanjut, tenant: str, grade: str, skip: str = "", cabang: str = "") -> int:
    """Kanal tanpa cabang (bot, invois) hanya melihat stok bersama."""
    bebas = lanjut(tenant, grade, skip)
    if not _SIAP or tenant != erp.TENANT or berbin(cabang):
        return bebas
    if not v.sql("SELECT 1 FROM wms_locations l JOIN ent_branches c ON c.tenant_id=l.tenant_id AND c.kode=l.cabang "
                 "WHERE l.tenant_id=%s LIMIT 1", (tenant,)).fetchone():
        return bebas  # belum ada cabang pemilik stok: tidak ada yang perlu dipisahkan
    tahan = v.sql(
        "SELECT (SELECT COALESCE(SUM(qty),0) FROM invoices WHERE tenant_id=%s AND grade=%s AND order_id!=%s "
        "AND status IN ('OPEN','HELD') AND expires>=%s) + (SELECT COALESCE(SUM(r.qty),0) FROM so_reservasi r "
        "JOIN so_order o ON o.id=r.so_id WHERE r.tenant_id=%s AND r.grade=%s AND NOT EXISTS (SELECT 1 FROM "
        "ent_branches c JOIN wms_locations l ON l.tenant_id=c.tenant_id AND l.cabang=c.kode "
        "WHERE c.tenant_id=r.tenant_id AND c.kode=o.cabang))",
        (tenant, grade, skip, time.time(), tenant, grade)).fetchone()[0]
    return max(0, min(bebas, stok_milik(grade) - int(tahan)))


def lokasi_terima(cabang: str, lokasi: str) -> str:
    """Bin tujuan penerimaan PO; "" = biarkan belum ditempatkan."""
    if lokasi:
        if cabang and _lokasi(lokasi)["cabang"] != cabang:
            raise erp.Bad(f"lokasi {lokasi} bukan milik cabang {cabang}")
        _lokasi(lokasi)
    elif berbin(cabang):
        raise erp.Bad(f"isi lokasi: bin penerima di cabang {cabang}")
    return lokasi


def ambil_milik_cabang(cabang: str, grade: str, qty: int) -> None:
    """Barang keluar milik cabang (retur, klaim): dipotong dari bin cabang itu. Panggil sebelum stok dikurangi."""
    #  bin asal sudah ditentukan pemanggil (pengiriman): jangan ditimpa
    if not berbin(cabang) or v.sql("SELECT COALESCE(current_setting('vexra.ambil', true), '')").fetchone()[0]:
        return
    kunci(grade)
    ambil, perlu = {}, qty
    for b in v.sql(f"SELECT b.lokasi, b.qty-{TERPAKAI} AS bebas FROM wms_bins b JOIN wms_locations l "  # nosec B608
                   "ON l.tenant_id=b.tenant_id AND l.lokasi=b.lokasi WHERE b.tenant_id=%s AND b.kode=%s AND l.cabang=%s "
                   "ORDER BY b.lokasi", (erp.TENANT, grade, cabang)).fetchall():
        n = min(perlu, b["bebas"])
        if n > 0:
            ambil[b["lokasi"]] = n
            perlu -= n
    if perlu:
        raise erp.Bad(f"stok {grade} bebas di cabang {cabang} kurang {perlu}")
    v.sql("SELECT set_config('vexra.ambil', %s, true)", (json.dumps(ambil),))


def masuk_bin(lokasi: str, grade: str, qty: int) -> None:
    v.sql("INSERT INTO wms_bins(tenant_id,lokasi,kode,qty) VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id,lokasi,kode) "
          "DO UPDATE SET qty=wms_bins.qty+excluded.qty", (erp.TENANT, lokasi, grade, qty))


def _keluar_bin_bebas(lokasi: str, grade: str, qty: int) -> None:
    n = v.sql(f"UPDATE wms_bins b SET qty=b.qty-%s WHERE b.tenant_id=%s AND b.lokasi=%s AND b.kode=%s AND b.qty-%s>={TERPAKAI}",
              (qty, erp.TENANT, lokasi, grade, qty)).rowcount
    if not n:
        raise erp.Bad("isi bin yang tidak direservasi tidak cukup")


def _saring(cabang: str) -> tuple:
    """Bin yang boleh dipakai order: milik cabangnya, atau stok bersama (bukan bin cabang lain)."""
    if berbin(cabang):
        return " AND l.cabang=%s", (cabang,)
    return " AND NOT EXISTS (SELECT 1 FROM ent_branches c WHERE c.tenant_id=l.tenant_id AND c.kode=l.cabang)", ()


def bebas_per_gudang(grades: list, cabang: str = "") -> dict:
    """{gudang: {barang: bebas}} dari bin yang boleh dipakai order cabang ini."""
    saring, arg = _saring(cabang)
    hasil: dict = {}
    for r in v.sql(f"SELECT {GUDANG} AS gudang, b.kode, SUM(b.qty-{TERPAKAI})::bigint AS bebas FROM wms_bins b "  # nosec B608
                   "JOIN wms_locations l ON l.tenant_id=b.tenant_id AND l.lokasi=b.lokasi "
                   f"WHERE b.tenant_id=%s AND b.kode=ANY(%s){saring} GROUP BY 1,2", (erp.TENANT, grades, *arg)).fetchall():
        if r["bebas"] > 0:
            hasil.setdefault(r["gudang"], {})[r["kode"]] = r["bebas"]
    return hasil


def teralokasi(so_id: int, grade: str) -> int:
    return int(v.sql("SELECT COALESCE(SUM(qty),0) FROM so_alokasi WHERE so_id=%s AND grade=%s", (so_id, grade)).fetchone()[0])


def alokasi_order(so_id: int) -> list:
    return erp.all_(f"SELECT {GUDANG} AS gudang, a.grade, a.lokasi, a.qty FROM so_alokasi a JOIN wms_locations l "  # nosec B608
                    "ON l.tenant_id=a.tenant_id AND l.lokasi=a.lokasi WHERE a.tenant_id=%s AND a.so_id=%s ORDER BY 1,2,3",
                    (erp.TENANT, so_id))


def order_per_gudang(kecuali: int = 0) -> dict:
    """Jumlah order yang sedang menahan stok di tiap gudang (beban untuk kapasitas)."""
    return dict(v.sql(f"SELECT {GUDANG}, COUNT(DISTINCT a.so_id) FROM so_alokasi a JOIN wms_locations l "  # nosec B608
                      "ON l.tenant_id=a.tenant_id AND l.lokasi=a.lokasi WHERE a.tenant_id=%s AND a.so_id<>%s GROUP BY 1",
                      (erp.TENANT, kecuali)).fetchall())


def daftar_gudang() -> set:
    return {r[0] for r in v.sql(f"SELECT DISTINCT {GUDANG} FROM wms_locations l WHERE l.tenant_id=%s",  # nosec B608
                                (erp.TENANT,)).fetchall()}


def alokasikan(so_id: int, grade: str, qty: int, gudang: str | None = None, cabang: str = "") -> int:
    """Reservasi per bin untuk bagian order yang belum punya bin. Kembalikan jumlah yang belum dapat bin.
    Panggil di dalam transaksi."""
    kunci(grade)
    sisa = qty - teralokasi(so_id, grade)
    saring, arg = _saring(cabang)
    if gudang is not None:
        saring, arg = f" AND {GUDANG}=%s{saring}", (gudang, *arg)
    bins = v.sql(f"SELECT b.lokasi, b.qty-{TERPAKAI} AS bebas FROM wms_bins b JOIN wms_locations l "
                 f"ON l.tenant_id=b.tenant_id AND l.lokasi=b.lokasi WHERE b.tenant_id=%s AND b.kode=%s{saring} "
                 "ORDER BY 2 DESC, 1", (erp.TENANT, grade, *arg)).fetchall()
    for b in bins:
        n = min(sisa, b["bebas"])
        if n <= 0:
            break
        v.sql("INSERT INTO so_alokasi VALUES(%s,%s,%s,%s,%s) ON CONFLICT (so_id,grade,lokasi) "
              "DO UPDATE SET qty=so_alokasi.qty+excluded.qty", (erp.TENANT, so_id, grade, b["lokasi"], n))
        sisa -= n
    return max(0, sisa)


def _kurangi_alokasi(so_id: int, grade: str, lokasi: str, n: int) -> None:
    v.sql("UPDATE so_alokasi SET qty=qty-%s WHERE so_id=%s AND grade=%s AND lokasi=%s", (n, so_id, grade, lokasi))
    v.sql("DELETE FROM so_alokasi WHERE so_id=%s AND grade=%s AND lokasi=%s AND qty=0", (so_id, grade, lokasi))


def ambil_untuk_kirim(so_id: int, grade: str, qty: int, sisa_order: int, lokasi: str = "",
                     cabang: str = "", gudang: str = "") -> dict:
    """Tentukan bin asal pengiriman dan lepaskan reservasinya; trigger memotong bin saat stok keluar.
    sisa_order = sisa yang belum terkirim SESUDAH pengiriman ini. Panggil di dalam transaksi, sebelum stok dikurangi."""
    kunci(grade)
    punya = {r["lokasi"]: r["qty"] for r in v.sql(
        "SELECT lokasi,qty FROM so_alokasi WHERE so_id=%s AND grade=%s ORDER BY lokasi", (so_id, grade)).fetchall()}
    ambil = {}
    sendiri = berbin(cabang)
    if lokasi:
        asal = _lokasi(lokasi)["cabang"]
        if asal != cabang and (sendiri or berbin(asal)):
            raise erp.Bad(f"lokasi {lokasi} bukan milik cabang {cabang}")
        ambil[lokasi] = qty
        if punya.get(lokasi):
            n = min(qty, punya[lokasi])
            _kurangi_alokasi(so_id, grade, lokasi, n)
            punya[lokasi] -= n
    else:
        perlu = qty
        di_gudang = {r["lokasi"] for r in alokasi_order(so_id) if r["gudang"] == gudang} if gudang else set(punya)
        for lok, ada in punya.items():
            n = min(perlu, ada) if lok in di_gudang else 0
            if n:
                ambil[lok] = n
                _kurangi_alokasi(so_id, grade, lok, n)
                punya[lok] -= n
                perlu -= n
    if gudang and sum(ambil.values()) < qty:
        raise erp.Bad(f"alokasi {grade} di gudang {gudang} hanya {sum(ambil.values())}; lihat so_rencana")
    if sendiri and sum(ambil.values()) < qty:
        raise erp.Bad(f"stok cabang {cabang} belum dialokasikan ke bin: pakai so_alokasi atau isi lokasi")
    lebih = sum(punya.values()) - sisa_order  # reservasi bin tidak boleh melebihi sisa order
    for lok, ada in punya.items():
        n = min(lebih, ada)
        if n > 0:
            _kurangi_alokasi(so_id, grade, lok, n)
            lebih -= n
    v.sql("SELECT set_config('vexra.ambil', %s, true)", (json.dumps(ambil) if ambil else "",))
    v.sql("SELECT set_config('vexra.so', %s, true)", (str(so_id),))
    return ambil


def lepas(so_id: int) -> None:
    v.sql("DELETE FROM so_alokasi WHERE so_id=%s", (so_id,))


def a_lokasi(d, u):
    lok, cab = _nama(d.get("lokasi")), erp.text(d.get("cabang"), 20).upper()
    gudang = str(d.get("gudang") or "").strip().upper()[:30]
    with v.tx():
        if v.sql("SELECT 1 FROM wms_locations WHERE tenant_id=%s AND lokasi=%s", (erp.TENANT, lok)).fetchone():
            raise erp.Bad("lokasi sudah ada")
        v.sql("INSERT INTO wms_locations(tenant_id,lokasi,cabang,gudang) VALUES(%s,%s,%s,%s)", (erp.TENANT, lok, cab, gudang))
    return lok


def a_taruh(d, u):
    lok, kode, qty = _nama(d.get("lokasi")), erp.grade_of(d.get("kode")), erp.whole(d.get("qty"))
    with v.tx():
        _lokasi(lok)
        bebas = belum_ditempatkan(kode, kunci(kode))
        if qty > bebas:
            raise erp.Bad(f"melebihi stok: belum ditempatkan {bebas}")
        erp.pindah_hpp(kode, qty, "", erp.area(lokasi=lok), f"ke {lok}", u["name"])
        masuk_bin(lok, kode, qty)
    return "ditempatkan"


def a_pick(d, u):
    lok, kode, qty = _nama(d.get("lokasi")), erp.grade_of(d.get("kode")), erp.whole(d.get("qty"))
    with v.tx():
        kunci(kode)
        erp.pindah_hpp(kode, qty, erp.area(lokasi=lok), "", f"diambil dari {lok}", u["name"])
        _keluar_bin_bebas(lok, kode, qty)
        return {"id": v.sql("INSERT INTO wms_picking_waves(tenant_id,lokasi,kode,qty,status) VALUES(%s,%s,%s,%s,'DIAMBIL') "
                            "RETURNING id", (erp.TENANT, lok, kode, qty)).fetchone()[0]}


def a_pindah(d, u):
    """Dalam satu gudang selesai seketika; antar gudang menunggu stok_pindah_terima."""
    dari, ke = _nama(d.get("dari")), _nama(d.get("ke"))
    kode, qty, alasan = erp.grade_of(d.get("kode")), erp.whole(d.get("qty")), erp.text(d.get("alasan"), 200)
    if dari == ke:
        raise erp.Bad("lokasi asal dan tujuan sama")
    with v.tx():
        antar = _lokasi(dari)["gudang"] != _lokasi(ke)["gudang"]
        kunci(kode)
        if antar and qty > v.available(erp.TENANT, kode):
            raise erp.Bad("stok sedang ditahan pesanan; tidak bisa dikirim ke gudang lain")
        if not antar:
            erp.pindah_hpp(kode, qty, erp.area(lokasi=dari), erp.area(lokasi=ke), f"{dari} ke {ke}", u["name"])
        v.sql("SELECT set_config('vexra.lot_ke', %s, true)", (f"~{dari}~{ke}" if antar else ke,))
        _keluar_bin_bebas(dari, kode, qty)
        v.sql("SELECT set_config('vexra.lot_ke', '', true)")
        status = "DIKIRIM" if antar else "SELESAI"
        if not antar:
            masuk_bin(ke, kode, qty)
        nomor = v.sql("INSERT INTO wms_pindah(tenant_id,grade,qty,dari,ke,status,alasan,oleh) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) "
                      "RETURNING id", (erp.TENANT, kode, qty, dari, ke, status, alasan, u["name"])).fetchone()[0]
    return {"id": nomor, "status": status}


def a_terima(d, u):
    putus = str(d.get("keputusan", "")).upper()
    if putus not in ("DITERIMA", "BATAL"):
        raise erp.Bad("keputusan: DITERIMA atau BATAL")
    iid = erp.whole(d.get("id"), 1, 2_000_000_000)
    with v.tx():
        r = v.sql("SELECT * FROM wms_pindah WHERE id=%s AND tenant_id=%s AND status='DIKIRIM'", (iid, erp.TENANT)).fetchone()
        if not r:
            raise erp.Bad("tidak ada kiriman dalam perjalanan dengan nomor itu")
        kunci(r["grade"])
        if putus == "DITERIMA":  # sebelum status berubah: kiriman masih terhitung di area asal
            erp.pindah_hpp(r["grade"], r["qty"], erp.area(lokasi=r["dari"]), erp.area(lokasi=r["ke"]),
                           f"kiriman #{iid}", u["name"])
        if not v.sql("UPDATE wms_pindah SET status=%s, diterima_oleh=%s WHERE id=%s AND status='DIKIRIM'",
                     (putus, u["name"], iid)).rowcount:
            raise erp.Bad("kiriman sudah diputuskan")
        tuju = r["ke"] if putus == "DITERIMA" else r["dari"]
        masuk_bin(tuju, r["grade"], r["qty"])
        v.sql("SELECT wms_lot_geser(%s,%s,%s,%s,%s)", (erp.TENANT, f"~{r['dari']}~{r['ke']}", tuju, r["grade"], r["qty"]))
    return {"id": iid, "status": putus}


def a_stok(d, u):
    """Isi per bin dengan reservasinya, ringkasan barang, dan kiriman yang menunggu diterima.
    Akun terikat cabang hanya mendapat bin, jumlah, dan kiriman cabangnya."""
    bins = erp.all_(
        f"SELECT {GUDANG} AS gudang, l.cabang, b.lokasi, b.kode, b.qty AS fisik, {TERPAKAI}::bigint AS direservasi "  # nosec B608
        "FROM wms_bins b JOIN wms_locations l ON l.tenant_id=b.tenant_id AND l.lokasi=b.lokasi "
        "WHERE b.tenant_id=%s AND b.qty>0 ORDER BY 1,3,4", (erp.TENANT,))
    for r in bins:
        r["bebas"] = r["fisik"] - r["direservasi"]
    jalan = erp.all_("SELECT id,grade,qty,dari,ke,oleh FROM wms_pindah WHERE tenant_id=%s AND status='DIKIRIM' ORDER BY id",
                     (erp.TENANT,))
    if pg.CABANG.get():
        milik = {r["lokasi"] for r in erp.all_("SELECT lokasi FROM wms_locations WHERE tenant_id=%s", (erp.TENANT,))}
        jumlah: dict = {}
        for r in bins:
            jumlah[r["kode"]] = jumlah.get(r["kode"], 0) + r["fisik"]
        return {"bin": bins, "barang": [{"kode": k, "stok": n} for k, n in sorted(jumlah.items())],
                "dalam_perjalanan": [x for x in jalan if x["dari"] in milik or x["ke"] in milik]}
    barang = []
    for r in erp.all_("SELECT grade,qty FROM stock WHERE tenant_id=%s ORDER BY grade", (erp.TENANT,)):
        barang.append({"kode": r["grade"], "stok": r["qty"], "dalam_perjalanan": dalam_perjalanan(r["grade"]),
                       "belum_ditempatkan": belum_ditempatkan(r["grade"], r["qty"])})
    return {"bin": bins, "barang": barang, "dalam_perjalanan": jalan}


def rapikan() -> None:
    """Data lama: isi bin dulu tidak ikut berkurang saat stok keluar. Pangkas kelebihannya sekali dan catat."""
    with v.tx():
        for r in v.sql("SELECT kode, SUM(qty)::bigint AS n FROM wms_bins WHERE tenant_id=%s GROUP BY kode ORDER BY kode",
                       (erp.TENANT,)).fetchall():
            lebih = -belum_ditempatkan(r["kode"], kunci(r["kode"]))
            for b in v.sql("SELECT id,lokasi,qty FROM wms_bins WHERE tenant_id=%s AND kode=%s AND qty>0 ORDER BY lokasi",
                           (erp.TENANT, r["kode"])).fetchall():
                n = min(lebih, b["qty"])
                if n <= 0:
                    break
                v.sql("UPDATE wms_bins SET qty=qty-%s WHERE id=%s", (n, b["id"]))
                v.sql("INSERT INTO wms_pindah(tenant_id,grade,qty,dari,ke,status,alasan,oleh) "
                      "VALUES(%s,%s,%s,%s,'','KELUAR','koreksi isi bin melebihi stok','sistem')",
                      (erp.TENANT, r["kode"], n, b["lokasi"]))
                lebih -= n


AKSI = {
    "lokasi_buat": ("inv", a_lokasi), "bin_taruh": ("inv", a_taruh), "pick": ("inv", a_pick),
    "stok_pindah": ("inv", a_pindah), "stok_pindah_terima": ("inv", a_terima),
    "stok_gudang": ("inv", a_stok),
}


def pasang() -> None:
    """Dipanggil operasi.pasang() setelah tabel wms_* ada."""
    migrasi.naik(v._db, "015_wms_gudang")
    import os
    from zoneinfo import ZoneInfo
    zona = str(ZoneInfo(os.getenv("TZ_NAME", "Asia/Kuala_Lumpur")))  # hari bisnis toko, bukan server DB
    v._db.executescript(SKEMA.replace("CURRENT_DATE", f"(now() AT TIME ZONE '{zona}')::date"))
    rapikan()
    erp.daftarkan_aksi(AKSI, baca={"stok_gudang"})
    _SIAP.append(True)

