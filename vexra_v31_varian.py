"""Varian SKU: satu produk induk, beberapa varian dengan stok sendiri. Jumlah stok semua varian per mutu
tidak boleh melebihi stok fisik mutu itu."""

import re
import time

import vexra_v31_base as v
import vexra_v31_erp as erp


def _milik(tenant: str, kode: str) -> list:
    return v.sql("SELECT sku,atribut FROM ent_varian WHERE tenant_id=%s AND kode=%s ORDER BY sku", (tenant, kode)).fetchall()


def bebas(tenant: str, sku: str, lewati: str = "") -> int:
    """Stok varian dikurangi invois terbuka varian itu (ATP per SKU)."""
    r = v.sql(
        "SELECT qty - (SELECT COALESCE(SUM(qty),0) FROM invoices WHERE tenant_id=%s AND sku=%s AND order_id<>%s "
        "AND status IN ('OPEN','HELD') AND expires>=%s) FROM ent_varian WHERE tenant_id=%s AND sku=%s",
        (tenant, sku, lewati, time.time(), tenant, sku),
    ).fetchone()
    return max(0, int(r[0])) if r else 0


def batasi(s, tersedia: int) -> int:
    ada = any(r["sku"] == s.sku for r in _milik(s.tenant_id, s.grade))
    return min(tersedia, bebas(s.tenant_id, s.sku, s.order_id)) if ada else tersedia


def pilih(s, teks: str) -> bool:
    """Kenali SKU atau atribut di pesan pembeli; hanya bila tepat satu yang cocok. SKU milik mutu lain dibuang."""
    daftar = _milik(s.tenant_id, s.grade)
    if not any(r["sku"] == s.sku for r in daftar):
        s.sku = ""

    def ada(x):
        return bool(x) and re.search(r"(?<![\w-])" + re.escape(x.lower()) + r"(?![\w-])", teks.lower())

    cocok = [r["sku"] for r in daftar if ada(r["sku"])] or [r["sku"] for r in daftar if ada(r["atribut"])]
    if len(cocok) != 1 or cocok[0] == s.sku:
        return False
    s.sku = cocok[0]
    return True


def perlu(s) -> str:
    """Pertanyaan untuk pembeli bila mutu ini bervarian dan belum dipilih; kosong bila tidak perlu."""
    daftar = _milik(s.tenant_id, s.grade)
    if not daftar or any(r["sku"] == s.sku for r in daftar):
        return ""
    isi = [f"{r['sku']} ({r['atribut']})" for r in daftar if bebas(s.tenant_id, r["sku"], s.order_id) > 0]
    return "Pilih varian dahulu, balas kodnya: " + ", ".join(isi) if isi else "Maaf, semua varian sedang habis."


def gerak(tenant: str, sku: str, delta: int, lewati: str = "") -> bool:
    """Satu-satunya mutasi stok varian karena barang keluar/masuk. Keluar tidak boleh memakan cadangan invois lain."""
    return v.sql(
        "UPDATE ent_varian SET qty=qty+%s WHERE tenant_id=%s AND sku=%s AND qty+%s >= CASE WHEN %s<0 THEN "
        "(SELECT COALESCE(SUM(qty),0) FROM invoices WHERE tenant_id=%s AND sku=%s AND order_id<>%s "
        "AND status IN ('OPEN','HELD') AND expires>=%s) ELSE 0 END",
        (delta, tenant, sku, delta, delta, tenant, sku, lewati, time.time()),
    ).rowcount == 1


def wajib(tenant: str, grade: str, sku) -> str:
    """SKU sah untuk transaksi di luar bot: wajib bila mutu bervarian, ditolak bila tidak cocok."""
    sku = str(sku or "").strip().upper()
    daftar = [r["sku"] for r in _milik(tenant, grade)]
    if (daftar or sku) and sku not in daftar:
        raise erp.Bad(f"sku varian untuk {grade}: " + (", ".join(daftar) or "produk ini tanpa varian"))
    return sku


def a_varian_buat(d, u):
    induk, sku = erp.text(d.get("induk"), 40).upper(), erp.text(d.get("sku"), 40).upper()
    atribut = erp.text(d.get("atribut"), 80)
    with v.tx():
        r = v.sql("SELECT kode FROM prod_items WHERE tenant_id=%s AND sku=%s", (erp.TENANT, induk)).fetchone()
        if not r:
            raise erp.Bad("produk induk tidak ada")
        if v.sql("SELECT 1 FROM ent_varian WHERE tenant_id=%s AND sku=%s", (erp.TENANT, sku)).fetchone():
            raise erp.Bad("SKU varian sudah ada")
        v.sql("INSERT INTO ent_varian VALUES(%s,%s,%s,%s,%s,0)", (erp.TENANT, sku, induk, r[0], atribut))
    return sku


def a_varian_stok(d, u):
    """qty positif menambah, negatif mengurangi."""
    sku = erp.text(d.get("sku"), 40).upper()
    qty = erp.whole(d.get("qty"), -1_000_000, 1_000_000)
    with v.tx():
        r = v.sql("SELECT kode,qty FROM ent_varian WHERE tenant_id=%s AND sku=%s FOR UPDATE", (erp.TENANT, sku)).fetchone()
        if not r:
            raise erp.Bad("varian tidak ada")
        baru = r["qty"] + qty
        lain = v.sql(
            "SELECT COALESCE(SUM(qty),0) FROM ent_varian WHERE tenant_id=%s AND kode=%s AND sku<>%s",
            (erp.TENANT, r["kode"], sku),
        ).fetchone()[0]
        if baru < 0 or lain + baru > v.stock_of(erp.TENANT, r["kode"]):
            raise erp.Bad("stok varian di luar batas stok fisik")
        v.sql("UPDATE ent_varian SET qty=%s WHERE tenant_id=%s AND sku=%s", (baru, erp.TENANT, sku))
    return {"sku": sku, "qty": int(baru)}


def a_varian_daftar(d, u):
    return erp.all_("SELECT sku,induk,kode,atribut,qty FROM ent_varian WHERE tenant_id=%s ORDER BY induk,sku LIMIT 500", (erp.TENANT,))


def pasang() -> None:
    erp.daftarkan_aksi(
        {"varian_buat": ("inv", a_varian_buat), "varian_stok": ("inv", a_varian_stok),
         "varian_daftar": ("inv", a_varian_daftar)},
        baca={"varian_daftar"},
    )

