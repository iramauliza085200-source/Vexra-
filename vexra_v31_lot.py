"""Lapisan lot persediaan FIFO/FEFO: urutan ambil, kedaluwarsa, dan pembanding nilai.

IAS 2 par. 25: rumus biaya FIFO atau rata-rata tertimbang, sama untuk persediaan sejenis. Buku besar VEXRA
memakai rata-rata tertimbang, jadi nilai FIFO di sini hanya pembanding dan TIDAK dijurnal.
https://www.ifrs.org/issued-standards/list-of-standards/ias-2-inventories/
Trigger pada tabel stock menangkap semua jalur mutasi (bot, ERP, QC, produksi) di satu tempat.
FEFO: tanggal kedaluwarsa terdekat dulu; tanpa tanggal, urutan masuk (FIFO). Tes: python test_lot.py
"""

import secrets

import vexra_v31_base as v
import vexra_v31_erp as erp

SKEMA = """
CREATE TABLE IF NOT EXISTS stok_lot(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, grade TEXT NOT NULL,
 sisa BIGINT NOT NULL CHECK(sisa>=0), biaya NUMERIC(20,6), masuk TEXT NOT NULL, lot TEXT NOT NULL DEFAULT '',
 kedaluwarsa TEXT);
CREATE INDEX IF NOT EXISTS ix_stok_lot ON stok_lot(tenant_id, grade, kedaluwarsa, id) WHERE sisa>0;

CREATE TABLE IF NOT EXISTS stok_lot_pakai(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, ref TEXT NOT NULL,
 lot_id BIGINT NOT NULL REFERENCES stok_lot(id), sisa BIGINT NOT NULL CHECK(sisa>=0));

CREATE OR REPLACE FUNCTION stok_lot_ikut() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d BIGINT; r RECORD; n BIGINT;
  asal TEXT := NULLIF(current_setting('vexra.ref', true), '');
  musnah BIGINT := NULLIF(current_setting('vexra.musnah', true), '')::bigint;
  dari TEXT := NULLIF(current_setting('vexra.dari', true), '');
  hari TEXT := to_char(now() AT TIME ZONE 'Asia/Kuala_Lumpur', 'YYYY-MM-DD');
BEGIN
  IF TG_OP = 'INSERT' THEN d := NEW.qty; ELSE d := NEW.qty - OLD.qty; END IF;
  IF d > 0 THEN
    -- barang kembali dengan rujukan yang sama masuk lagi ke lot asalnya
    FOR r IN SELECT id, lot_id, sisa FROM stok_lot_pakai WHERE tenant_id = NEW.tenant_id AND ref = asal AND sisa > 0
             AND lot_id IN (SELECT id FROM stok_lot WHERE grade = NEW.grade) ORDER BY id FOR UPDATE LOOP
      EXIT WHEN d = 0;
      n := LEAST(d, r.sisa);
      UPDATE stok_lot SET sisa = sisa + n WHERE id = r.lot_id;
      UPDATE stok_lot_pakai SET sisa = sisa - n WHERE id = r.id;
      d := d - n;
    END LOOP;
    IF d > 0 THEN
    INSERT INTO stok_lot(tenant_id, grade, sisa, biaya, masuk) VALUES(NEW.tenant_id, NEW.grade, d,
      COALESCE(NULLIF(current_setting('vexra.biaya', true), '')::numeric,
               (SELECT rata FROM erp_hpp WHERE grade = NEW.grade AND cabang = '')),
      hari);
    END IF;
  ELSE
    d := -d;
    FOR r IN SELECT id, sisa FROM stok_lot WHERE tenant_id = NEW.tenant_id AND grade = NEW.grade AND sisa > 0
             AND CASE WHEN musnah IS NULL THEN kedaluwarsa IS NULL OR kedaluwarsa >= hari
                  OR id IN (SELECT lot_id FROM stok_lot_pakai WHERE tenant_id = NEW.tenant_id AND ref = dari) ELSE id = musnah END
             ORDER BY COALESCE(id IN (SELECT lot_id FROM stok_lot_pakai WHERE tenant_id = NEW.tenant_id AND ref = dari), false) DESC,
                      kedaluwarsa NULLS LAST, id FOR UPDATE LOOP
      EXIT WHEN d = 0;
      n := LEAST(d, r.sisa);
      UPDATE stok_lot SET sisa = sisa - n WHERE id = r.id;
      IF asal IS NOT NULL THEN
        INSERT INTO stok_lot_pakai(tenant_id, ref, lot_id, sisa) VALUES(NEW.tenant_id, asal, r.id, n);
      END IF;
      d := d - n;
    END LOOP;
    IF d > 0 AND EXISTS(SELECT 1 FROM stok_lot WHERE tenant_id = NEW.tenant_id AND grade = NEW.grade
                        AND sisa > 0 AND kedaluwarsa < hari) THEN
      RAISE EXCEPTION 'stok kedaluwarsa tidak boleh keluar';
    END IF;
  END IF;
  PERFORM set_config('vexra.ref', '', true);
  PERFORM set_config('vexra.musnah', '', true);
  PERFORM set_config('vexra.dari', '', true);
  PERFORM set_config('vexra.biaya', '', true);
  RETURN NEW;
END $$;

LOCK TABLE stock IN SHARE ROW EXCLUSIVE MODE;
CREATE OR REPLACE TRIGGER trg_stok_lot AFTER INSERT OR UPDATE OF qty ON stock
 FOR EACH ROW EXECUTE FUNCTION stok_lot_ikut();
INSERT INTO stok_lot(tenant_id, grade, sisa, biaya, masuk)
 SELECT s.tenant_id, s.grade, s.qty, h.rata, to_char(now(), 'YYYY-MM-DD')
 FROM stock s LEFT JOIN erp_hpp h ON h.grade = s.grade AND h.cabang = ''
 WHERE s.qty > 0 AND NOT EXISTS(SELECT 1 FROM stok_lot l WHERE l.tenant_id = s.tenant_id AND l.grade = s.grade);
"""


def label(lot_id: int, lot: str, kedaluwarsa: str | None, qty: int | None = None, sudah_lewat: bool = False) -> None:
    """Dengan qty, lapisan dipecah: hanya qty unit yang diberi label (untuk memilah stok lama per batch)."""
    exp = erp.day_of(kedaluwarsa) if kedaluwarsa else None
    if exp and exp < erp.today() and not sudah_lewat:
        raise erp.Bad("tanggal sudah lewat: bila memang kedaluwarsa, kirim sudah_lewat=ya")
    with v.tx():
        r = v.sql(
            "SELECT sisa FROM stok_lot WHERE id=%s AND tenant_id=%s AND sisa>0 FOR UPDATE", (lot_id, erp.TENANT)
        ).fetchone()
        if not r or (qty is not None and not 0 < qty <= r[0]):
            raise erp.Bad("lapisan lot tidak ditemukan atau jumlah melebihi sisa")
        if qty is not None and qty < r[0]:
            v.sql("UPDATE stok_lot SET sisa=sisa-%s WHERE id=%s", (qty, lot_id))
            lot_id = v.sql(
                "INSERT INTO stok_lot(tenant_id,grade,sisa,biaya,masuk) "
                "SELECT tenant_id,grade,%s,biaya,masuk FROM stok_lot WHERE id=%s RETURNING id",
                (qty, lot_id),
            ).fetchone()[0]
        v.sql("UPDATE stok_lot SET lot=%s, kedaluwarsa=%s WHERE id=%s", (lot, exp, lot_id))


def sapu() -> int:
    """Hapus buku unit kedaluwarsa (Dr 5900 / Cr 1200) agar tidak lagi terhitung bisa dijual.
    IAS 2 par. 34: penurunan nilai persediaan diakui sebagai beban. Unit yang sedang ditahan invois dilewati."""
    total = 0
    with v.tx():
        for r in v.sql(
            "SELECT id,grade,sisa FROM stok_lot WHERE tenant_id=%s AND sisa>0 AND kedaluwarsa<%s ORDER BY id",
            (erp.TENANT, erp.today()),
        ).fetchall():
            bebas = v.stock_of(erp.TENANT, r[1]) - v.reserved(erp.TENANT, r[1])
            n = min(r[2], max(0, bebas))
            if not n:
                continue
            v.sql("SELECT set_config('vexra.musnah', %s, true)", (str(r[0]),))
            for cabang, _, nilai in erp.keluar_lintas_area(r[1], n, f"Kedaluwarsa lot #{r[0]}", "sistem"):
                erp.post(erp.today(), f"Kedaluwarsa lot #{r[0]}", [("5900", nilai, 0), ("1200", 0, nilai)],
                         f"exp:{erp.TENANT}:{r[0]}:{secrets.token_hex(6)}", "sistem", cabang=cabang)
            total += n
    return total


async def t_kedaluwarsa() -> None:
    sapu()


def daftar() -> list:
    """Urut sesuai urutan ambil."""
    hari = erp.today()
    return [
        dict(id=r[0], grade=r[1], lot=r[2], sisa=r[3], masuk=r[4], kedaluwarsa=r[5] or "",
             status="KEDALUWARSA" if r[5] and r[5] < hari else "LAYAK")
        for r in v.sql(
            "SELECT id,grade,lot,sisa,masuk,kedaluwarsa FROM stok_lot WHERE tenant_id=%s AND sisa>0 "
            "ORDER BY grade, kedaluwarsa NULLS LAST, id LIMIT 500",
            (erp.TENANT,),
        ).fetchall()
    ]


def valuasi() -> list:
    """Nilai lapisan (FEFO/FIFO) dibanding nilai buku rata-rata tertimbang."""
    total: dict = {}
    for r in v.sql("SELECT grade,sisa,biaya FROM stok_lot WHERE tenant_id=%s AND sisa>0", (erp.TENANT,)).fetchall():
        qty, nilai = total.get(r[0], (0, 0))
        total[r[0]] = (qty + r[1], nilai + r[1] * (r[2] if r[2] is not None else erp.hpp(r[0])))
    hasil = []
    daftar = erp.areas()
    for g, (qty, nilai) in sorted(total.items()):
        lapis = round(nilai)
        buku = round(sum(erp.stok_area(g, a) * erp.hpp(g, a) for a in daftar))
        hasil.append(dict(grade=g, qty=qty, fifo=erp.rm(lapis), buku=erp.rm(buku), selisih=erp.rm(lapis - buku)))
    return hasil


def a_label(d, u):
    label(
        erp.whole(d.get("id"), 1, 10**12),
        erp.text(d.get("lot"), 60),
        d.get("kedaluwarsa"),
        erp.whole(d["qty"]) if d.get("qty") else None,
        d.get("sudah_lewat") == "ya",
    )
    return "lot diberi label"


AKSI = {
    "lot_label": ("inv", a_label),
    "lot_daftar": ("inv", lambda d, u: daftar()),
    "lot_sapu": ("inv", lambda d, u: dict(dimusnahkan=sapu())),
    "lot_valuasi": ("gl", lambda d, u: valuasi()),
}


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(AKSI, baca={"lot_daftar", "lot_valuasi"})
    v.daftar("kedaluwarsa")(t_kedaluwarsa)

