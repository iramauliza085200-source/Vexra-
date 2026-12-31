"""Retur tuntas: RMA diterima -> kredit toko / nota kredit, jurnal seimbang. Butuh DATABASE_URL."""
import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(VEXRA_DEV="1", VEXRA_DB=os.path.join(d, "t.db"), VEXRA_V26_DB=os.path.join(d, "v26.db"))

import vexra_app  # noqa: F401
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_operasi as op


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


def gagal(f, pesan):
    try:
        f()
    except erp.Bad as e:
        cek(pesan in str(e), f"ditolak: {e}")
    else:
        raise AssertionError("seharusnya ditolak: " + pesan)


v.sql("INSERT INTO so_order(tenant_id,nomor,pelanggan,status,ppn,berlaku,oleh,dibuat) "
      "VALUES(%s,'SO-R1','PT Uji','SELESAI',0,'2099-01-01','bos','x')", (erp.TENANT,))
so = v.sql("SELECT id FROM so_order WHERE nomor='SO-R1'").fetchone()[0]
baris = v.sql("INSERT INTO so_baris(tenant_id,so_id,grade,qty,harga,terkirim) VALUES(%s,%s,'A',3,1000,3) RETURNING id",
              (erp.TENANT, so)).fetchone()[0]
v.sql("INSERT INTO ar_faktur(tenant_id,nomor,pelanggan,mata_uang,asing,kurs,sisa_asing,sisa,tanggal,tempo,pajak) "
      "VALUES(%s,'INV-R1','PT Uji',%s,3000,'1',1000,1000,%s,%s,0)", (erp.TENANT, op.ent.BASE, erp.today(), erp.today()))
v.sql("INSERT INTO so_kirim VALUES(%s,'k1',%s,%s,3,'SJ-1','INV-R1',%s)", (erp.TENANT, so, baris, erp.today()))


def klaim():
    return v.sql("INSERT INTO srv_rma_claims(tenant_id,tiket,kode,qty,status,oleh) VALUES(%s,1,'A',1,'DITERIMA','cs') RETURNING id",
                 (erp.TENANT,)).fetchone()[0]


u = {"name": "bos", "role": "owner"}
a, b, c, d4 = klaim(), klaim(), klaim(), klaim()
gagal(lambda: op.a_rma_ganti({"id": a, "nomor": "SO-R1", "cara": "KREDIT_TOKO"}, {"name": "cs"}), "sendiri")
r = op.a_rma_ganti({"id": a, "nomor": "SO-R1", "cara": "KREDIT_TOKO"}, u)
cek(r["kode"] and v.sql("SELECT sisa FROM loy_voucher").fetchone()[0] == 1000, "kredit toko terbit 10.00")
gagal(lambda: op.a_rma_ganti({"id": a, "nomor": "SO-R1", "cara": "KREDIT_TOKO"}, u), "sudah diselesaikan")
op.a_rma_ganti({"id": b, "nomor": "SO-R1", "cara": "NOTA_KREDIT"}, u)
cek(v.sql("SELECT sisa FROM ar_faktur WHERE nomor='INV-R1'").fetchone()[0] == 0, "nota kredit memotong piutang")
gagal(lambda: op.a_rma_ganti({"id": c, "nomor": "SO-R1", "cara": "NOTA_KREDIT"}, u), "tidak ada faktur")
op.a_rma_ganti({"id": c, "nomor": "SO-R1", "cara": "KREDIT_TOKO"}, u)
gagal(lambda: op.a_rma_ganti({"id": d4, "nomor": "SO-R1", "cara": "KREDIT_TOKO"}, u), "melebihi yang terkirim")
cek(v.sql("SELECT SUM(debit)-SUM(credit) FROM gl_lines").fetchone()[0] == 0, "jurnal seimbang")
print("LULUS rma_ganti")

