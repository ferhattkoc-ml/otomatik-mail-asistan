"""Sahte bir stok programı veritabanı üretir (bağlayıcı denemesi ve testleri için).

    python scripts/sahte_stok_programi.py /tmp/sahte_stok.db
    python scripts/sahte_stok_programi.py --postgres-sql scripts/sahte_stok_postgres/init/01-veri.sql
    python scripts/sahte_stok_programi.py --mysql-sql scripts/sahte_stok_mysql/init/01-veri.sql

Gerçek bir programın şemasını taklit etmez; yalnız "ürün tablosu + depo stok tablosu (eldeki, rezerve)" biçimini
gösterir. Ürünler `data/ornek/vida_katalog.csv` dosyasından alınır. Veriler uydurmadır.
"""

from __future__ import annotations

import csv
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = """
CREATE TABLE urun (
    kod TEXT PRIMARY KEY, tur TEXT, cap_mm REAL, boy_mm REAL, malzeme TEXT, fiyat REAL, aktif INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE depo_stok (
    kod TEXT NOT NULL, depo TEXT NOT NULL, eldeki REAL NOT NULL, rezerve REAL NOT NULL DEFAULT 0, PRIMARY KEY (kod, depo)
);
"""


def _sayi(text: str) -> float | None:
    return float(text.replace(",", ".")) if text.strip() else None


def olustur(path: str | Path, katalog: str | Path = ROOT / "data" / "ornek" / "vida_katalog.csv") -> None:
    target = Path(path)
    if target.exists():
        target.unlink()
    conn = sqlite3.connect(target)
    try:
        conn.executescript(SCHEMA)
        with open(katalog, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                fiyat = float(row["birim_fiyat"].replace(",", "."))
                conn.execute(
                    "INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (?, ?, ?, ?, ?, ?)",
                    (row["kod"], row["tur"], _sayi(row["cap_mm"]), _sayi(row["boy_mm"]), row["malzeme"] or None, fiyat),
                )
                eldeki = float(row["stok"] or 0)
                # Stok iki depoya bölünür; küçük bir kısmı siparişe ayrılmıştır.
                conn.execute("INSERT INTO depo_stok VALUES (?, 'merkez', ?, ?)", (row["kod"], eldeki * 0.7, eldeki * 0.1))
                conn.execute("INSERT INTO depo_stok VALUES (?, 'sube', ?, 0)", (row["kod"], eldeki * 0.3))
        conn.commit()
    finally:
        conn.close()


PG_SCHEMA = """
CREATE TABLE urun (
    kod TEXT PRIMARY KEY, tur TEXT, cap_mm NUMERIC, boy_mm NUMERIC, malzeme TEXT, fiyat NUMERIC NOT NULL, aktif BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE depo_stok (
    kod TEXT NOT NULL REFERENCES urun (kod), depo TEXT NOT NULL, eldeki NUMERIC NOT NULL, rezerve NUMERIC NOT NULL DEFAULT 0, PRIMARY KEY (kod, depo)
);
"""


MYSQL_SCHEMA = """
CREATE TABLE urun (
    kod VARCHAR(64) PRIMARY KEY, tur VARCHAR(64), cap_mm DECIMAL(10,3), boy_mm DECIMAL(10,3), malzeme VARCHAR(64), fiyat DECIMAL(12,4) NOT NULL, aktif BOOLEAN NOT NULL DEFAULT TRUE
) DEFAULT CHARSET=utf8mb4;
CREATE TABLE depo_stok (
    kod VARCHAR(64) NOT NULL, depo VARCHAR(64) NOT NULL, eldeki DECIMAL(14,3) NOT NULL, rezerve DECIMAL(14,3) NOT NULL DEFAULT 0, PRIMARY KEY (kod, depo),
    FOREIGN KEY (kod) REFERENCES urun (kod)
) DEFAULT CHARSET=utf8mb4;
"""


def _sql_metin(value: str | None) -> str:
    if value is None:
        return "NULL"
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"  # MySQL ters eğik çizgiyi de kaçış sayar; PostgreSQL'de de zararsızdır


def _sql_sayi(value: float | None) -> str:
    return "NULL" if value is None else repr(float(value))


def postgres_sql(katalog: str | Path = ROOT / "data" / "ornek" / "vida_katalog.csv") -> str:
    """Aynı sahte veriyi PostgreSQL için SQL metni olarak üretir (docker-entrypoint-initdb.d içinde çalışır)."""
    return _sql_uret(PG_SCHEMA, katalog)


def mysql_sql(katalog: str | Path = ROOT / "data" / "ornek" / "vida_katalog.csv") -> str:
    """Aynı sahte veriyi MySQL için SQL metni olarak üretir."""
    return _sql_uret(MYSQL_SCHEMA, katalog)


def _sql_uret(schema: str, katalog: str | Path) -> str:
    lines = [schema.strip()]
    with open(katalog, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            fiyat = float(row["birim_fiyat"].replace(",", "."))
            lines.append(
                "INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES "
                f"({_sql_metin(row['kod'])}, {_sql_metin(row['tur'] or None)}, {_sql_sayi(_sayi(row['cap_mm']))}, "
                f"{_sql_sayi(_sayi(row['boy_mm']))}, {_sql_metin(row['malzeme'] or None)}, {_sql_sayi(fiyat)});"
            )
            eldeki = float(row["stok"] or 0)
            lines.append(f"INSERT INTO depo_stok VALUES ({_sql_metin(row['kod'])}, 'merkez', {eldeki * 0.7!r}, {eldeki * 0.1!r});")
            lines.append(f"INSERT INTO depo_stok VALUES ({_sql_metin(row['kod'])}, 'sube', {eldeki * 0.3!r}, 0);")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("--postgres-sql", "--mysql-sql"):
        Path(sys.argv[2]).parent.mkdir(parents=True, exist_ok=True)
        Path(sys.argv[2]).write_text(postgres_sql() if sys.argv[1] == "--postgres-sql" else mysql_sql(), encoding="utf-8")
        print(f"yazıldı: {sys.argv[2]}")
    elif len(sys.argv) == 2:
        olustur(sys.argv[1])
        print(f"yazıldı: {sys.argv[1]}")
    else:
        raise SystemExit("kullanım: python scripts/sahte_stok_programi.py <dosya.db> | --postgres-sql <dosya.sql> | --mysql-sql <dosya.sql>")
