"""Sahte SQL Server stok veritabanını kurar: veritabanı, tablolar, veri, salt okunur giriş (`stok_okur`).

Önce `docker compose -f scripts/sahte_stok_mssql/docker-compose.yml up -d`; STOK_DB_YONETICI_PAROLA ve STOK_DB_OKUR_PAROLA ortamda olmalı.
Tekrar çalıştırılabilir: veritabanı varsa dokunmaz.
"""

import os
import re
import sys
import time
from pathlib import Path

import pymssql

INIT = Path(__file__).resolve().parent / "init"


def _batches(text: str) -> list[str]:
    return [b.strip() for b in re.split(r"^\s*GO\s*$", text, flags=re.M | re.I) if b.strip()]


def main() -> int:
    admin, reader = os.environ.get("STOK_DB_YONETICI_PAROLA"), os.environ.get("STOK_DB_OKUR_PAROLA")
    if not admin or not reader:
        print("STOK_DB_YONETICI_PAROLA ve STOK_DB_OKUR_PAROLA gerekli", file=sys.stderr)
        return 2
    for _ in range(60):  # SQL Server açılırken bağlantı reddedebilir
        try:
            conn = pymssql.connect(server="127.0.0.1", port="1434", user="sa", password=admin, autocommit=True, login_timeout=5)
            break
        except pymssql.Error:
            time.sleep(3)
    else:
        print("SQL Server'a ulaşılamadı", file=sys.stderr)
        return 1
    cur = conn.cursor()
    cur.execute("SELECT DB_ID('stok')")
    if cur.fetchone()[0] is not None:
        print("veritabanı zaten var; dokunulmadı")
        return 0
    cur.execute("CREATE DATABASE stok")
    cur.execute("USE stok")
    for batch in _batches((INIT / "01-veri.sql").read_text(encoding="utf-8")):
        cur.execute(batch)
    # Parola ifadesi parametre almaz; yalnız bu betiğin kendi ortam değişkeninden gelir, tek tırnak kaçırılır.
    cur.execute("CREATE LOGIN stok_okur WITH PASSWORD = N'" + reader.replace("'", "''") + "', CHECK_POLICY = OFF")
    cur.execute("CREATE USER stok_okur FOR LOGIN stok_okur")
    cur.execute("ALTER ROLE db_datareader ADD MEMBER stok_okur")
    print("sahte SQL Server hazır")
    return 0


if __name__ == "__main__":
    sys.exit(main())
