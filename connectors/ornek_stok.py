"""Örnek bağlayıcı: sahte bir stok programının SQLite veritabanından ürün ve stok okur.

Gerçek bir stok programı yazmanız gerekmez; `scripts/sahte_stok_programi.py` bu bağlayıcının okuduğu
veritabanını üretir. Kendi bağlayıcınızı yazarken bu dosyayı kopyalayın (bağlayıcı rehberi istek üzerine paylaşılır).

Sözleşme: `create(options)` bir nesne döndürür; nesnede `products()` ve/veya `stock()` olur. Bağlayıcı yalnız okur.

Seçenekler (panelde veya ayarda):
    veritabani   sahte stok programının SQLite dosyası (zorunlu)
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterator, Mapping

_PRODUCTS = """
SELECT kod, tur, cap_mm, boy_mm, malzeme, fiyat AS birim_fiyat, 'TL' AS para_birimi,
       'haric' AS kdv_durumu, 20 AS kdv_orani, date('now') AS guncelleme
FROM urun WHERE aktif = 1 ORDER BY kod
"""

# "Satılabilir stok": depodaki miktardan sipariş için ayrılmış (rezerve) miktar düşülür.
_STOCK = """
SELECT u.kod, COALESCE(SUM(d.eldeki - d.rezerve), 0) AS satilabilir
FROM urun u LEFT JOIN depo_stok d ON d.kod = u.kod
WHERE u.aktif = 1 GROUP BY u.kod
"""


class SahteStokProgrami:
    def __init__(self, path: Path) -> None:
        self._path = path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self._path}?mode=ro", uri=True, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        return conn

    def products(self) -> Iterator[Mapping[str, object]]:
        conn = self._connect()
        try:
            for row in conn.execute(_PRODUCTS):
                yield dict(row)
        finally:
            conn.close()

    def stock(self) -> Mapping[str, float]:
        conn = self._connect()
        try:
            # Negatif satılabilir stok (fazla rezerve) müşteriye "yok" olarak yansır: 0'a çekilir.
            return {r["kod"]: max(0.0, float(r["satilabilir"])) for r in conn.execute(_STOCK)}
        finally:
            conn.close()


def create(options: Mapping[str, str]) -> SahteStokProgrami:
    path = options.get("veritabani", "").strip()
    if not path:
        raise ValueError("veritabani seçeneği gerekli")
    return SahteStokProgrami(Path(path))
