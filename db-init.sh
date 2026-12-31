#!/bin/sh
# Dijalankan image postgres HANYA saat volume masih kosong. Aplikasi bukan superuser supaya RLS berlaku.
set -e
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v db="$POSTGRES_DB" -v app="$APP_DB_PASS" -v bk="$BACKUP_DB_PASS" <<'SQL'
CREATE ROLE vexra LOGIN PASSWORD :'app';
CREATE ROLE vexra_backup LOGIN BYPASSRLS PASSWORD :'bk';
GRANT pg_read_all_data TO vexra_backup;
ALTER DATABASE :"db" OWNER TO vexra;
SQL

