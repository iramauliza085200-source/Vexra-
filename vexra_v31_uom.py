"""Multi satuan (UoM). Stok selalu disimpan dalam satuan dasar; faktor konversi disimpan NUMERIC(24,8).

PO boleh dibuat dalam satuan beli (mis. KARTON): aksi po_new menerima field `satuan` dan mengubah qty serta
harga ke satuan dasar. Konversi yang tidak bulat ditolak, tidak pernah dibulatkan diam-diam.
"""

from decimal import Decimal

import vexra_v31_base as v
import vexra_v31_erp as erp
from vexra_v31_uang import desimal

SKEMA = """
CREATE TABLE IF NOT EXISTS uom_konversi(tenant_id TEXT NOT NULL, grade TEXT NOT NULL, satuan TEXT NOT NULL,
 faktor NUMERIC(24,8) NOT NULL CHECK(faktor>0), PRIMARY KEY(tenant_id, grade, satuan));
"""


def faktor(grade: str, satuan: str) -> Decimal:
    r = v.sql("SELECT faktor FROM uom_konversi WHERE tenant_id=%s AND grade=%s AND satuan=%s",
              (erp.TENANT, grade, satuan.upper())).fetchone()
    if not r:
        raise erp.Bad(f"konversi satuan {satuan} untuk {grade} belum ada")
    return Decimal(r[0])


def ke_dasar(grade: str, qty, harga_sen: int, satuan: str) -> tuple:
    """(qty_dasar, harga_dasar_sen) dengan nilai total tetap sama persis."""
    f = faktor(grade, satuan)
    q = desimal(qty) * f
    h = Decimal(harga_sen) / f
    if q != q.to_integral_value() or h != h.to_integral_value():
        raise erp.Bad(f"1 {satuan} = {f.normalize():f}: qty atau harga per satuan dasar tidak bulat")
    return int(q), int(h)


def a_set(d, u):
    g, s = erp.grade_of(d.get("grade")), erp.text(d.get("satuan"), 12).upper()
    f = desimal(d.get("faktor"))
    if not 0 < f <= 1_000_000 or f != f.quantize(Decimal("0.00000001")):
        raise erp.Bad("faktor: lebih dari 0, maksimal 8 desimal")
    v.sql("INSERT INTO uom_konversi VALUES(%s,%s,%s,%s) ON CONFLICT (tenant_id,grade,satuan) DO UPDATE SET faktor=excluded.faktor",
          (erp.TENANT, g, s, f))
    return f"1 {s} = {f.normalize():f} satuan dasar {g}"


def a_daftar(d, u):
    return [dict(r, faktor=f"{Decimal(r['faktor']).normalize():f}")
            for r in erp.all_("SELECT grade,satuan,faktor FROM uom_konversi WHERE tenant_id=%s ORDER BY grade,satuan", (erp.TENANT,))]


def lengkapi_satuan(nama, d, u):
    """PO dalam satuan beli dan komponen BOM "A:2:karton" dikonversi ke satuan dasar sebelum disimpan."""
    if nama == "po_new":
        if d.get("satuan"):
            g = erp.grade_of(d.get("grade"))
            q, h = ke_dasar(g, d.get("qty"), erp.sen(d.get("unit_cost")), str(d["satuan"]))
            d = {**d, "grade": g, "qty": q, "unit_cost": str(Decimal(h) / 100)}
        return d
    bagian = []
    for x in str(d.get("komponen") or "").split(","):
        isi = [s.strip() for s in x.split(":")]
        if len(isi) == 3:
            q = desimal(isi[1]) * faktor(erp.grade_of(isi[0]), isi[2])
            if q != q.to_integral_value():
                raise erp.Bad(f"komponen {isi[0]}: qty satuan dasar tidak bulat")
            x = f"{isi[0]}:{int(q)}"
        bagian.append(x)
    return {**d, "komponen": ",".join(bagian)}


def pasang() -> None:
    v._db.executescript(SKEMA)
    if "uom_set" in erp.API:
        return
    erp.daftarkan_aksi({"uom_set": ("inv", a_set), "uom_daftar": ("inv", a_daftar)}, baca={"uom_daftar"})
    erp.kait_aksi("lengkapi", "satuan", ("po_new", "bom_buat"), lengkapi_satuan)

