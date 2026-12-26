#!/bin/sh
# Yalnız okuma yetkili kullanıcı: bağlayıcı bununla bağlanır, yazamaz.
set -e
psql -v ON_ERROR_STOP=1 -v okur_parola="$STOK_DB_OKUR_PAROLA" --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE stok_okur LOGIN PASSWORD :'okur_parola';
GRANT CONNECT ON DATABASE stok TO stok_okur;
GRANT USAGE ON SCHEMA public TO stok_okur;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO stok_okur;
SQL
