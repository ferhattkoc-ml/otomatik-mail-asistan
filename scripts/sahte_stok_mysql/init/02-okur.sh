#!/bin/sh
# Yalnız okuma yetkili kullanıcı: bağlayıcı bununla bağlanır, yazamaz.
set -e
mysql -uroot -p"$MYSQL_ROOT_PASSWORD" <<SQL
CREATE USER 'stok_okur'@'%' IDENTIFIED BY '$STOK_DB_OKUR_PAROLA';
GRANT SELECT ON stok.* TO 'stok_okur'@'%';
SQL
