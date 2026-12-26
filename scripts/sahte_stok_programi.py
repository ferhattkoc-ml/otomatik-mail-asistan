"""Sahte bir stok programı veritabanı üretir (bağlayıcı denemesi ve testleri için).

    python scripts/sahte_stok_programi.py /tmp/sahte_stok.db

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


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("kullanım: python scripts/sahte_stok_programi.py <dosya.db>")
    olustur(sys.argv[1])
    print(f"yazıldı: {sys.argv[1]}")
