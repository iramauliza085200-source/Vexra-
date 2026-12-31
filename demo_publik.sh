#!/bin/sh
# Pakai: sh demo_publik.sh demo.domainanda.com   (DNS domain sudah mengarah ke server ini)
# Jalan ulang mengganti kunci demo. Matikan: docker compose --env-file .env.demo -f docker-compose.demo.yml down
set -eu
cd "$(dirname "$0")"
[ -n "${1:-}" ] || { echo "pakai: sh demo_publik.sh domain" >&2; exit 1; }
if [ ! -f .env.demo ]; then
  umask 077
  for n in PG_PASS APP_DB_PASS BACKUP_DB_PASS RAHASIA_WA RAHASIA_VERIFY RAHASIA_ADMIN RAHASIA_HMAC; do
    echo "$n=$(openssl rand -hex 24)"
  done > .env.demo
  echo "DOMAIN=$1" >> .env.demo
fi
dc() { docker compose --env-file .env.demo -f docker-compose.demo.yml "$@"; }
dc build
dc run --rm isi
dc up -d db app proxy

