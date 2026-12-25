"""Katman 3: Katalog sorgusu ve eksik bilgi soruları.

Normalleştirilmiş kalemleri katalogda arar. Mail başına birden çok kalem olabilir;
her biri ayrı sorgulanır ve ayrı sonuç alır. Bir kalem net eşleşmezse yalnız o kalem
için soru sorulur, diğerleri cevaplanır.

Bir kalemin sonucu dört durumdan biridir:
- MATCH: katalogda tek ve net eşleşme, zorunlu alanlar dolu.
- NEEDS_INFO: bilgi eksik veya tanınmadı; müşteriye profildeki soru sorulur.
- NONE: katalogda böyle bir kayıt yok. "Yakın seçenekler" yalnız taslakta, açık
  etiketle sunulmak üzere ayrıca verilir; otomatik gönderim yalnız MATCH ile çalışır.
- MULTIPLE: birden fazla özdeş kayıt var, sorulacak ayırt edici alan yok (devir).

Karar tamamen kodda verilir; model yalnız ham ifadeleri çıkarmıştır.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping

from .catalog import Item
from .catalog_source import CatalogSource
from .normalize import NormResult, NormStatus, normalize_all
from .profile import FieldSpec, Profile

DEFAULT_MAX_ITEMS = 10
MAX_NEAR_OPTIONS = 3


class ItemStatus(str, Enum):
    MATCH = "match"
    NEEDS_INFO = "needs_info"
    NONE = "none"
    MULTIPLE = "multiple"


class QuestionKind(str, Enum):
    MISSING = "missing"      # zorunlu alan hiç verilmedi
    UNKNOWN = "unknown"      # verildi ama sözlükte/biçimde tanınmadı
    AMBIGUOUS = "ambiguous"  # birden fazla anlama geldi
    CHOOSE = "choose"        # birden çok kayıt var, ayırt edici alan soruluyor


@dataclass(frozen=True)
class Question:
    field: str
    text: str  # profildeki hazır soru
    kind: QuestionKind
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class NearOption:
    """Yakın seçenek: yalnız taslakta, açıkça etiketlenerek sunulur."""

    item: Item
    differs_in: str


@dataclass
class ItemResult:
    status: ItemStatus
    raw: dict[str, str | None]
    normalized: dict[str, NormResult] = field(default_factory=dict)
    match: Item | None = None
    candidates: list[Item] = field(default_factory=list)
    questions: list[Question] = field(default_factory=list)
    near: list[NearOption] = field(default_factory=list)
    quantity: float | None = None
    available: float | None = None  # eşleşen kaydın stoku (biliniyorsa)
    enough: bool | None = None       # miktar ve stok biliniyorsa: stok yeterli mi


@dataclass
class QueryResult:
    items: list[ItemResult]
    overflow: bool = False  # kalem sayısı tavanı aştı: tüm mail devir

    @property
    def all_matched(self) -> bool:
        return bool(self.items) and not self.overflow and all(i.status is ItemStatus.MATCH for i in self.items)


def _provided(raw: Mapping[str, str | None]) -> dict[str, str]:
    return {k: v for k, v in raw.items() if isinstance(v, str) and v.strip()}


def _format_option(value: object) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def query_item(
    profile: Profile,
    source: CatalogSource,
    raw: Mapping[str, str | None],
) -> ItemResult:
    """Tek bir kalemi sorgular."""
    raw_clean = {name: raw.get(name) for name in profile.field_names if name in raw}
    normalized = normalize_all(profile, raw_clean)
    result = ItemResult(ItemStatus.NEEDS_INFO, raw_clean, normalized)

    quantity_name = profile.quantity_field
    if quantity_name and quantity_name in normalized and normalized[quantity_name].ok:
        result.quantity = float(normalized[quantity_name].value)  # type: ignore[arg-type]

    # 1. Tanınmayan veya belirsiz alanlar: eşleştirmeden önce sor
    bad: list[Question] = []
    for name, norm in normalized.items():
        spec = profile.field(name)
        if norm.status is NormStatus.UNKNOWN:
            bad.append(Question(name, spec.question, QuestionKind.UNKNOWN))
        elif norm.status is NormStatus.AMBIGUOUS:
            bad.append(Question(name, spec.question, QuestionKind.AMBIGUOUS, norm.candidates))
    if bad:
        result.questions = bad
        return result

    criteria = {
        name: norm.value
        for name, norm in normalized.items()
        if norm.ok and profile.field(name).in_catalog and norm.value is not None
    }

    # 2. Hiç katalog alanı verilmediyse zorunlu alanları sor
    required = [f for f in profile.fields if f.required and f.in_catalog]
    if not criteria:
        result.questions = [Question(f.name, f.question, QuestionKind.MISSING) for f in required]
        return result

    rows = source.search(criteria)  # type: ignore[arg-type]
    result.candidates = rows

    # 3. Böyle bir kayıt yok
    if not rows:
        result.status = ItemStatus.NONE
        result.near = _near_options(profile, source, criteria)
        return result

    # 4. Zorunlu ama verilmemiş alanlar: yalnız adaylarda değeri olan alanlar sorulur
    #    (ör. somunun boyu yoktur, sorulmaz)
    missing = [
        f for f in required
        if f.name not in criteria and any(row.values.get(f.name) is not None for row in rows)
    ]
    if missing:
        result.questions = [_missing_question(f, rows) for f in missing]
        return result

    # 5. Tek kayıt: net eşleşme
    if len(rows) == 1:
        result.status = ItemStatus.MATCH
        result.match = rows[0]
        _fill_stock(result)
        return result

    # 6. Birden çok kayıt: verilmemiş alanlardan ayırt edici olanı sor
    for spec in profile.fields:
        if not spec.in_catalog or spec.name in criteria:
            continue
        values = {row.values.get(spec.name) for row in rows if row.values.get(spec.name) is not None}
        if len(values) > 1:
            options = tuple(_format_option(v) for v in sorted(values, key=str))
            result.questions = [Question(spec.name, spec.question, QuestionKind.CHOOSE, options)]
            return result

    result.status = ItemStatus.MULTIPLE
    return result


def _missing_question(spec: FieldSpec, rows: list[Item]) -> Question:
    options: tuple[str, ...] = ()
    values = {row.values.get(spec.name) for row in rows if row.values.get(spec.name) is not None}
    if 1 <= len(values) <= 8:
        options = tuple(_format_option(v) for v in sorted(values, key=str))
    return Question(spec.name, spec.question, QuestionKind.MISSING, options)


def _fill_stock(result: ItemResult) -> None:
    item = result.match
    if item is None or item.stock is None:
        return
    result.available = item.stock
    if result.quantity is not None:
        result.enough = item.stock >= result.quantity


def _distance(item: Item, criteria: Mapping[str, object]) -> float:
    total = 0.0
    for name, wanted in criteria.items():
        have = item.values.get(name)
        if isinstance(wanted, float) and isinstance(have, float):
            total += abs(have - wanted)
    return total


def _near_options(profile: Profile, source: CatalogSource, criteria: Mapping[str, object]) -> list[NearOption]:
    """Bir alanı gevşeterek bulunan yakın kayıtlar (en çok MAX_NEAR_OPTIONS tane)."""
    if len(criteria) < 2:
        return []
    found: dict[str, NearOption] = {}
    for name in criteria:
        relaxed = {k: v for k, v in criteria.items() if k != name}
        for item in source.search(relaxed):  # type: ignore[arg-type]
            found.setdefault(item.code, NearOption(item, name))
    ranked = sorted(found.values(), key=lambda o: (_distance(o.item, criteria), o.item.row))
    return ranked[:MAX_NEAR_OPTIONS]


def query_items(
    profile: Profile,
    source: CatalogSource,
    raw_items: list[Mapping[str, str | None]],
    max_items: int = DEFAULT_MAX_ITEMS,
) -> QueryResult:
    """Mail başına tüm kalemleri sorgular. Kalem sayısı tavanı aşarsa hiçbiri
    sorgulanmaz, `overflow` işaretlenir (devir)."""
    if len(raw_items) > max_items:
        return QueryResult([], overflow=True)
    return QueryResult([query_item(profile, source, raw) for raw in raw_items])
