#!/bin/sh
# Latihan pemulihan: dump SUMBER, pulihkan ke database KOSONG TUJUAN, bandingkan jumlah baris tiap tabel.
# Pakai: SUMBER=postgresql://.../vexra TUJUAN=postgresql://.../vexra_latihan sh latihan_pulih.sh
# SUMBER dan TUJUAN sama-sama harus peran BYPASSRLS atau superuser, karena RLS menyembunyikan baris.
# Jangan ada tulisan baru selama latihan.
set -eu
: "${SUMBER:?isi SUMBER}" "${TUJUAN:?isi TUJUAN}"
[ "$SUMBER" != "$TUJUAN" ] || { echo "SUMBER dan TUJUAN sama"; exit 1; }
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
pg_dump --no-owner --exclude-schema='mem_*' -f "$t/d.sql" "$SUMBER"
psql -q -v ON_ERROR_STOP=1 --single-transaction -f "$t/d.sql" "$TUJUAN" >/dev/null
hitung() {
  psql -At -v ON_ERROR_STOP=1 "$1" -c "SELECT format('%I.%I',schemaname,tablename) || ' ' || (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) c FROM %I.%I',schemaname,tablename),false,true,'')))[1]::text FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema') AND schemaname NOT LIKE 'mem\_%' ORDER BY 1"
}
hitung "$SUMBER" >"$t/a"
hitung "$TUJUAN" >"$t/b"
diff "$t/a" "$t/b" && echo "PULIH: $(wc -l <"$t/a") tabel cocok"

