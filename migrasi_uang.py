"""Ubah kolom uang lama ke NUMERIC(20,4). Matikan aplikasi dan jalankan pg_dump dulu.
Cek saja : DATABASE_URL=... python migrasi_uang.py
Terapkan : DATABASE_URL=... python migrasi_uang.py --jalankan
Satu transaksi: bila satu total berubah atau ada galat, semuanya dibatalkan."""

import os
import sys

from db import ident

KOLOM = {
    "ledger": "revenue cogs ship_income ship_cost expense",
    "customers": "ltv credit",
    "invoices": "total",
    "fees": "amount",
    "lost_deals": "asked offered",
    "camp_sends": "credit revenue",
    "bank_mutations": "amount",
}
CARI = (
    "SELECT table_schema, table_name, column_name FROM information_schema.columns "
    "WHERE data_type IN ('double precision','real') AND table_name = ANY(%s) ORDER BY 1,2,3"
)


def migrasi(conn, jalankan):
    hasil = []
    with conn.transaction():
        for s, tb, k in conn.execute(CARI, (list(KOLOM),)).fetchall():
            if k not in KOLOM[tb].split():
                continue
            nama, kol = ident(s, tb), ident(k)
            hasil.append(f"{nama}.{k}")
            if not jalankan:
                continue
            conn.execute(f"LOCK TABLE {nama} IN ACCESS EXCLUSIVE MODE")
            #  nama objek sudah dikutip oleh ident(); tidak ada nilai pengguna di teks ini
            total = f"SELECT COALESCE(SUM(round({kol}::numeric, 4)), 0) FROM {nama}"  # nosec B608
            sebelum = conn.execute(total).fetchone()[0]
            conn.execute(
                f"ALTER TABLE {nama} ALTER COLUMN {kol} TYPE NUMERIC(20,4) USING round({kol}::numeric, 4)"
            )
            if conn.execute(total).fetchone()[0] != sebelum:
                raise RuntimeError(f"total berubah: {nama}.{k}")
    return hasil


if __name__ == "__main__":
    import psycopg

    ya = "--jalankan" in sys.argv
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        h = migrasi(c, ya)
    print("\n".join(h))
    print(len(h), "kolom", "dimigrasi" if ya else "perlu dimigrasi (belum diubah)")

