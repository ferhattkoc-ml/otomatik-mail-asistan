"""Katalog kaynağı arayüzü ve yerel (SQLite) uygulaması.

Çekirdek kataloğu `CatalogSource` arayüzü üzerinden sorgular. İlk ve tek uygulama
yereldir: CSV'den yüklenen katalog bellek içi SQLite'a konur. Başka bir sistem (CRM,
ERP, harici veritabanı) aynı arayüzü uygulayarak bağlanır, çekirdek değişmez.

Güvenlik: tüm sorgular parametrelidir. Sütun adları yalnız profilin beyaz listesinden
gelir; çağıran kriter anahtarı olarak listede olmayan bir ad verirse ValueError
fırlatılır. Model çıktısından hiçbir zaman sütun adı veya SQL metni türetilmez.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import date
from typing import Mapping, Protocol

from .catalog import Catalog, Item, LoadResult, load_catalog
from .prefilter import _fold
from .profile import Profile

Criteria = Mapping[str, "str | float"]

_NUMBER_TOLERANCE = 1e-6


class CatalogSource(Protocol):
    """Çekirdeğin katalogdan beklediği her şey."""

    @property
    def version(self) -> str: ...

    @property
    def updated_at(self) -> date | None: ...

    def is_stale(self, today: date, max_age_days: int) -> bool: ...

    def search(self, criteria: Criteria) -> list[Item]:
        """Tüm kriterlere uyan kayıtlar (VE). Metin eşleşmesi Türkçe harf duyarsızdır,
        sayı eşleşmesi tam eşitliktir. Sonuç katalog sırasındadır."""
        ...


class SqliteCatalog:
    """`CatalogSource`'un yerel uygulaması: yüklenmiş kataloğu bellek içi SQLite'a koyar."""

    def __init__(self, profile: Profile, catalog: Catalog, load_result: LoadResult | None = None) -> None:
        self._profile = profile
        self._catalog = catalog
        self.load_result = load_result
        self._by_code = {item.code: item for item in catalog.items}
        self._order = {item.code: n for n, item in enumerate(catalog.items)}
        self._text = {f.name for f in profile.fields if f.in_catalog and f.type == "metin"}
        self._number = {f.name for f in profile.fields if f.in_catalog and f.type == "sayi"}
        self._lock = threading.Lock()
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._build()

    @classmethod
    def from_profile(cls, profile: Profile, strict: bool = False) -> "SqliteCatalog":
        result = load_catalog(profile, strict=strict)
        assert result.catalog is not None
        return cls(profile, result.catalog, result)

    # --- CatalogSource ---------------------------------------------------

    @property
    def version(self) -> str:
        return self._catalog.version

    @property
    def updated_at(self) -> date | None:
        return self._catalog.updated_at

    def is_stale(self, today: date, max_age_days: int) -> bool:
        return self._catalog.is_stale(today, max_age_days)

    def all_items(self) -> list[Item]:
        return list(self._catalog.items)

    def search(self, criteria: Criteria) -> list[Item]:
        clauses: list[str] = []
        params: list[object] = []
        for name, value in criteria.items():
            if name in self._text:
                if not isinstance(value, str):
                    raise ValueError(f"{name}: metin bekleniyor")
                clauses.append(f"f_{name} = ?")
                params.append(_fold(value).strip())
            elif name in self._number:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError(f"{name}: sayı bekleniyor")
                clauses.append(f"ABS({name} - ?) < ?")
                params.extend([float(value), _NUMBER_TOLERANCE])
            else:
                raise ValueError(f"katalogda böyle bir alan yok: {name!r}")
        # Sütun adları yukarıda beyaz listeden (profil) doğrulandı; değerler parametre.
        sql = "SELECT code FROM items" + (" WHERE " + " AND ".join(clauses) if clauses else "")
        with self._lock:
            codes = [row[0] for row in self._db.execute(sql, params)]
        codes.sort(key=self._order.__getitem__)
        return [self._by_code[c] for c in codes]

    # --- iç ---------------------------------------------------------------

    def _build(self) -> None:
        number = sorted(self._number)
        text = sorted(self._text)
        names = ["code", *number, *[f"f_{n}" for n in text]]
        cols = ["code TEXT PRIMARY KEY", *[f"{n} REAL" for n in number], *[f"f_{n} TEXT" for n in text]]
        rows = []
        for item in self._catalog.items:
            row: list[object] = [item.code]
            for n in number:
                v = item.values.get(n)
                row.append(float(v) if v is not None else None)
            for n in text:
                v = item.values.get(n)
                row.append(_fold(str(v)).strip() if v is not None else None)
            rows.append(row)
        marks = ", ".join("?" for _ in names)
        with self._lock:
            self._db.execute(f"CREATE TABLE items ({', '.join(cols)})")
            self._db.executemany(f"INSERT INTO items ({', '.join(names)}) VALUES ({marks})", rows)
