"""Stok katmanı: ürün kataloğundan ayrı, sık güncellenen miktar tablosu.

Katalog sürümlüdür (doğrulama raporu, onay, geri alma); stok ise dakikalar içinde değişir.
Her stok senkronunda yeni katalog sürümü açmak sürüm geçmişini kullanılmaz hale getirir. Bu yüzden
stok burada, sürümsüz ve onaysız tutulur; her senkronun saati kayıtlıdır.

- `StockStore`: `stock_level` (ürün kodu -> miktar) ve `stock_state` (son başarılı senkron). Bir
  senkron ya tamamen uygulanır ya hiç (tek işlem). Bozuk veri (negatif, sayı olmayan, çok büyük) ve
  stoklu ürün sayısının ani düşüşü reddedilir; önceki stok olduğu gibi kalır.
- `StockOverlay`: bir `CatalogSource`'u sarar; arama sonuçlarındaki ürünlerin stokunu bu katmandan
  verir. Son başarılı senkron eşik süreden eskiyse stok bilgisi **verilmez** (`stock=None`); eski sayı
  müşteriye söylenmez. Katmanda kaydı olmayan ürün için de stok bilinmiyor sayılır.

Dış sisteme yazılmaz; bu katman yalnız okunan veriyi tutar.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Mapping

from .catalog import Item
from .catalog_source import CatalogSource, Criteria
from .db import epoch, transaction

DEFAULT_MAX_AGE_MINUTES = 15
MAX_QUANTITY = 1_000_000_000.0
SHRINK_LIMIT = 0.5       # stoklu ürün sayısı bu oranın altına düşerse senkron reddedilir
SHRINK_MIN_ITEMS = 10    # küçük kataloglarda bu koruma devreye girmez
MAX_CODES = 200_000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS stock_level (
    code TEXT PRIMARY KEY,
    qty  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_state (
    id        INTEGER PRIMARY KEY CHECK (id = 1),
    synced_at INTEGER NOT NULL,
    codes     INTEGER NOT NULL,
    in_stock  INTEGER NOT NULL
);
"""

Clock = Callable[[], datetime]


class StockRejected(Exception):
    """Senkron uygulanmadı; önceki stok korunur. Mesaj kullanıcıya gösterilebilir (ayrıntısız)."""


@dataclass(frozen=True)
class StockApplied:
    codes: int
    in_stock: int  # miktarı 0'dan büyük ürün sayısı


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class StockStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)

    def replace(self, levels: Mapping[str, float], now: datetime) -> StockApplied:
        """Tüm stok tablosunu verilen miktarlarla değiştirir (ya hep ya hiç)."""
        clean = self._validate(levels)
        in_stock = sum(1 for q in clean.values() if q > 0)
        previous = self.conn.execute("SELECT in_stock FROM stock_state WHERE id=1").fetchone()
        if previous is not None and previous["in_stock"] >= SHRINK_MIN_ITEMS and in_stock < previous["in_stock"] * SHRINK_LIMIT:
            raise StockRejected(f"stoklu ürün sayısı {previous['in_stock']} → {in_stock} düştü; stok güncellenmedi")
        with transaction(self.conn):
            self.conn.execute("DELETE FROM stock_level")
            self.conn.executemany("INSERT INTO stock_level (code, qty) VALUES (?, ?)", sorted(clean.items()))
            self.conn.execute(
                "INSERT INTO stock_state (id, synced_at, codes, in_stock) VALUES (1, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET synced_at=excluded.synced_at, codes=excluded.codes, in_stock=excluded.in_stock",
                (epoch(now), len(clean), in_stock),
            )
        return StockApplied(len(clean), in_stock)

    @staticmethod
    def _validate(levels: Mapping[str, float]) -> dict[str, float]:
        if len(levels) > MAX_CODES:
            raise StockRejected("stok listesi çok büyük")
        clean: dict[str, float] = {}
        for code, qty in levels.items():
            if not isinstance(code, str) or not code.strip():
                raise StockRejected("ürün kodu boş olamaz")
            if isinstance(qty, bool) or not isinstance(qty, (int, float)) or not math.isfinite(qty):
                raise StockRejected(f"{code}: miktar sayı olmalı")
            if qty < 0:
                raise StockRejected(f"{code}: miktar negatif olamaz")
            if qty > MAX_QUANTITY:
                raise StockRejected(f"{code}: miktar çok büyük")
            clean[code.strip()] = float(qty)
        return clean

    def synced_at(self) -> datetime | None:
        row = self.conn.execute("SELECT synced_at FROM stock_state WHERE id=1").fetchone()
        return datetime.fromtimestamp(row["synced_at"], tz=timezone.utc) if row else None

    def levels(self) -> dict[str, float]:
        return {r["code"]: r["qty"] for r in self.conn.execute("SELECT code, qty FROM stock_level")}

    def clear(self) -> None:
        with transaction(self.conn):
            self.conn.execute("DELETE FROM stock_level")
            self.conn.execute("DELETE FROM stock_state")


class StockOverlay:
    """`CatalogSource`: iç kaynağın ürünleri, stok katmanından gelen miktarla."""

    def __init__(
        self,
        inner: CatalogSource,
        store: StockStore,
        *,
        max_age_minutes: int | Callable[[], int] = DEFAULT_MAX_AGE_MINUTES,
        enabled: Callable[[], bool] = lambda: True,
        clock: Clock = _utc_now,
    ) -> None:
        self._max_age = max_age_minutes if callable(max_age_minutes) else (lambda: max_age_minutes)
        if not callable(max_age_minutes) and max_age_minutes < 1:
            raise ValueError("stok geçerlilik süresi en az 1 dakika olmalı")
        self._inner, self._store, self._clock, self._enabled = inner, store, clock, enabled

    @property
    def max_age(self) -> timedelta:
        return timedelta(minutes=max(1, self._max_age()))

    # --- tazelik ---------------------------------------------------------

    def stock_stale(self) -> bool:
        """Katman açıkken: hiç senkron olmadıysa veya sonuncusu eşikten eskiyse True. Kapalıyken (bağlayıcı yok) False."""
        if not self._enabled():
            return False
        synced = self._store.synced_at()
        return synced is None or self._clock() - synced > self.max_age

    # --- CatalogSource ---------------------------------------------------

    @property
    def version(self) -> str:
        # Cevap önbelleği sürüme bağlıdır: stok değişince veya eskiyince sürüm de değişmeli.
        if not self._enabled():
            return self._inner.version
        synced = self._store.synced_at()
        mark = "yok" if synced is None else str(epoch(synced))
        return f"{self._inner.version}+stok:{mark}{'+eski' if self.stock_stale() else ''}"

    @property
    def updated_at(self) -> date | None:
        return self._inner.updated_at

    def is_stale(self, today: date, max_age_days: int) -> bool:
        return self._inner.is_stale(today, max_age_days)

    def search(self, criteria: Criteria) -> list[Item]:
        items = self._inner.search(criteria)
        if not self._enabled():
            return items  # bağlayıcı yok: stok katalogdaki sütundan gelir
        if self.stock_stale():
            return [replace(i, stock=None) for i in items]
        levels = self._store.levels()
        return [replace(i, stock=levels.get(i.code)) for i in items]

    def __getattr__(self, name: str):  # all_items, load_result gibi iç kaynağın diğer üyeleri
        return getattr(self._inner, name)
