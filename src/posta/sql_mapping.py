"""Sütun eşleme sihirbazının arka yüzü: tablo/sütun listesinden eşleme tahmini ve eşlemeden SELECT sorgusu üretimi.

Sorguyu kullanıcı yazmaz; panel eşlemeyi gönderir, burada **gerçek şemaya karşı doğrulanıp** tırnaklanarak sorguya çevrilir.
Kullanıcıdan gelen hiçbir ad SQL'e doğrudan konmaz: tablo ve sütun yalnız veritabanından okunan şemada varsa kullanılır,
sabit değerler tırnaklanır. Üretilen sorgu yine bağlayıcının kurallarından (tek SELECT, salt okunur oturum) geçer.
"""

from __future__ import annotations

import re
from typing import Mapping, Sequence

MAX_CONST = 50
_TR = str.maketrans({"ı": "i", "İ": "i", "ğ": "g", "Ğ": "g", "ü": "u", "Ü": "u", "ş": "s", "Ş": "s", "ö": "o", "Ö": "o", "ç": "c", "Ç": "c"})

# Katalog sütunu -> kaynak sütun adı olabilecek (normalleştirilmiş) yaygın adlar. Tahmindir; kullanıcı düzeltir.
SYNONYMS: dict[str, set[str]] = {
    "kod": {"kod", "stokkodu", "urunkodu", "urunkod", "code", "sku", "productcode", "itemcode", "malzemekodu", "stokno"},
    "tur": {"tur", "turu", "cins", "kategori", "category", "type", "urunturu", "grup", "urungrubu"},
    "malzeme": {"malzeme", "material", "hammadde"},
    "birim_fiyat": {"birimfiyat", "fiyat", "price", "satisfiyati", "listefiyati", "unitprice", "satisfiyat"},
    "para_birimi": {"parabirimi", "dovizcinsi", "currency", "doviz", "pb"},
    "kdv_orani": {"kdvorani", "kdv", "vatrate", "kdvyuzdesi", "kdvoran"},
    "kdv_durumu": {"kdvdurumu", "kdvdahil", "vatstatus"},
    "cap_mm": {"cap", "capmm", "diameter", "caps"},
    "boy_mm": {"boy", "boymm", "length", "uzunluk"},
    "guncelleme": {"guncelleme", "guncellemetarihi", "updatedat", "songuncelleme", "degistirmetarihi", "tarih"},
}
STOCK_CODE = {"kod", "stokkodu", "urunkodu", "urunkod", "code", "sku", "productcode", "itemcode", "malzemekodu", "stokno"}
STOCK_QTY = {"eldeki", "miktar", "stok", "quantity", "bakiye", "mevcut", "stokmiktari", "qty", "eldekimiktar"}
STOCK_RESERVED = {"rezerve", "rezervemiktar", "ayrilan", "reserved", "blokaj", "rezervemiktari"}


class MappingError(ValueError):
    """Eşleme geçersiz (kullanıcıya gösterilecek kısa mesaj)."""


def normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.translate(_TR).lower())


def _find(columns: Sequence[str], wanted: set[str]) -> str | None:
    for column in columns:
        if normalize(column) in wanted:
            return column
    return None


def guess_products(catalog_columns: Sequence[str], tables: Sequence[Mapping[str, object]]) -> dict[str, object] | None:
    """Katalog sütunlarını en çok eşleştiren tabloyu ve sütun eşlemesini önerir."""
    best: tuple[int, dict[str, object]] | None = None
    for table in tables:
        names = [c["name"] for c in table["columns"]]  # type: ignore[index]
        mapping: dict[str, object] = {}
        for cat in catalog_columns:
            wanted = SYNONYMS.get(cat, set()) | {normalize(cat)}
            found = _find(names, wanted)
            if found:
                mapping[cat] = {"column": found}
        if "kod" in mapping or any(normalize(c) == normalize(catalog_columns[0]) for c in names):
            score = len(mapping)
            if best is None or score > best[0]:
                best = (score, {"table": table["key"], "columns": mapping})
    return best[1] if best and best[0] >= 2 else None


def guess_stock(tables: Sequence[Mapping[str, object]]) -> dict[str, object] | None:
    for table in tables:
        names = [c["name"] for c in table["columns"]]  # type: ignore[index]
        code, qty = _find(names, STOCK_CODE), _find(names, STOCK_QTY)
        if code and qty:
            return {"table": table["key"], "code": code, "quantity": qty, "reserved": _find(names, STOCK_RESERVED)}
    return None


def quote_identifier(dialect: str, name: str) -> str:
    if dialect == "mysql":
        return "`" + name.replace("`", "``") + "`"
    if dialect == "mssql":
        return "[" + name.replace("]", "]]") + "]"
    return '"' + name.replace('"', '""') + '"'


def quote_literal(dialect: str, value: str) -> str:
    if len(value) > MAX_CONST or any(ord(c) < 32 for c in value) or ";" in value:
        raise MappingError("sabit değer çok uzun, noktalı virgül veya geçersiz karakter içeriyor")
    text = value.replace("'", "''")
    if dialect == "mssql":
        return "N'" + text + "'"  # N: Türkçe karakterler SQL Server'da bozulmasın
    return "'" + (text.replace("\\", "\\\\") if dialect == "mysql" else text) + "'"


def _table(dialect: str, tables: Sequence[Mapping[str, object]], key: object) -> tuple[str, set[str]]:
    for table in tables:
        if table["key"] == key:
            names = {c["name"] for c in table["columns"]}  # type: ignore[index]
            ident = quote_identifier(dialect, str(table["table"]))
            if table.get("schema"):
                ident = quote_identifier(dialect, str(table["schema"])) + "." + ident
            return ident, names  # type: ignore[return-value]
    raise MappingError("tablo bulunamadı")


def build_products(dialect: str, catalog_columns: Sequence[str], tables: Sequence[Mapping[str, object]],
                   mapping: Mapping[str, object]) -> str:
    table_ident, names = _table(dialect, tables, mapping.get("table"))
    columns = mapping.get("columns")
    if not isinstance(columns, Mapping) or not columns:
        raise MappingError("hiçbir sütun eşlenmemiş")
    parts: list[str] = []
    order = ""
    for cat in catalog_columns:  # katalog sırasıyla; bilinmeyen anahtarlar sessizce yutulmaz
        source = columns.get(cat)
        if source is None:
            continue
        if not isinstance(source, Mapping):
            raise MappingError(f"{cat} eşlemesi geçersiz")
        alias = quote_identifier(dialect, cat)
        if source.get("column"):
            col = str(source["column"])
            if col not in names:
                raise MappingError(f"{cat} için seçilen sütun tabloda yok")
            parts.append(f"{quote_identifier(dialect, col)} AS {alias}")
            if cat == catalog_columns[0]:
                order = f" ORDER BY {quote_identifier(dialect, col)}"
        elif source.get("value") is not None:
            parts.append(f"{quote_literal(dialect, str(source['value']))} AS {alias}")
        else:
            raise MappingError(f"{cat} eşlemesi geçersiz")
    unknown = set(columns) - set(catalog_columns)
    if unknown:
        raise MappingError("bilinmeyen katalog sütunu: " + ", ".join(sorted(map(str, unknown))))
    if not order:
        raise MappingError(f"{catalog_columns[0]} (ürün kodu) bir sütundan eşlenmeli")
    return f"SELECT {', '.join(parts)} FROM {table_ident}{order}"


def build_stock(dialect: str, tables: Sequence[Mapping[str, object]], mapping: Mapping[str, object]) -> str:
    table_ident, names = _table(dialect, tables, mapping.get("table"))
    code, qty, reserved = mapping.get("code"), mapping.get("quantity"), mapping.get("reserved") or None
    for label, col in (("ürün kodu", code), ("miktar", qty), ("rezerve", reserved)):
        if col is not None and col not in names:
            raise MappingError(f"{label} için seçilen sütun tabloda yok")
    if not code or not qty:
        raise MappingError("ürün kodu ve miktar sütunları seçilmeli")
    q = f"COALESCE({quote_identifier(dialect, str(qty))}, 0)"
    if reserved:
        q += f" - COALESCE({quote_identifier(dialect, str(reserved))}, 0)"
    code_ident = quote_identifier(dialect, str(code))
    return f"SELECT {code_ident}, SUM({q}) FROM {table_ident} GROUP BY {code_ident}"
