#!/bin/sh
# Konteyner girişi: veritabanı yoksa ilk çalıştırmada yönetici hesabı (ve istenirse demo verisi) kurulur.
# Parola yalnız ortam değişkeninden okunur (komut satırına yazılmaz). Çalıştırıcı konteyneri bu kurulumu yapmaz.
set -e
DB=/veri/posta.db

if [ "$1" = "posta" ] && [ "$2" = "sunucu" ] && [ ! -f "$DB" ]; then
  if [ -z "$POSTA_YONETICI_PAROLA" ]; then
    echo "İlk kurulum için POSTA_YONETICI_PAROLA (en az 12 karakter) verilmeli." >&2
    exit 1
  fi
  posta yonetici --veritabani "$DB" --kullanici "${POSTA_YONETICI:-yonetici}"
  if [ "$POSTA_DEMO" = "1" ]; then
    posta demo --veritabani "$DB" >/dev/null
    echo "Demo verisi yüklendi (sentetik örnek mailler ve katalog)."
  fi
fi
exec "$@"
