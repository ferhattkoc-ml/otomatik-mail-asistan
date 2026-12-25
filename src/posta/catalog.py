"""Katalog yükleme ve içe aktarma doğrulaması.

Katalog, işletmenin sattığı şeylerin kaydıdır (ürün, plan, hizmet). CSV dosyasından
okunur, profile göre doğrulanır. Hatalı satırlar sessizce yutulmaz: atlanır ve
raporlanır. Sütunlar profildeki beyaz listeye bağlıdır; listede olmayan sütun yok
sayılır ve uyarı verilir.

Fiyat kuralı: fiyat, para birimi ve KDV durumu birlikte geçerli değilse kaydın fiyatı
"kullanılamaz" olur ve hiçbir cevapta yazılmaz.

Sayı biçimi: Türkçe (1.250,50) ve İngilizce (1,250.50) yazımı anlaşılır. Tek ayraçlı
ve belirsiz olanlar ("1.250", "2,500") tahmin EDİLMEZ, satır hata olarak raporlanır.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .prefilter import _fold
from .profile import Profile

_CURRENCIES = {"TL": "TL", "TRY": "TL", "USD": "USD", "EUR": "EUR", "GBP": "GBP"}
_VAT_STATUS = {"dahil": "dahil", "haric": "haric"}


class CatalogError(ValueError):
    """Katalog yüklenemedi (dosya düzeyinde hata veya strict kipte satır hatası)."""


# --- sayı ve tarih ------------------------------------------------------

_GROUPED_DOT = re.compile(r"^\d{1,3}(\.\d{3})+$")
_GROUPED_COMMA = re.compile(r"^\d{1,3}(,\d{3})+$")


def parse_decimal(text: str) -> Decimal | None:
    """Boşsa None. Biçim belirsiz veya geçersizse ValueError."""
    raw = text.strip().replace(" ", "").replace("\u00a0", "")
    if not raw:
        return None
    sign = ""
    if raw.startswith("-"):
        sign, raw = "-", raw[1:]
    if not re.fullmatch(r"[0-9.,]+", raw):
        raise ValueError(f"sayı değil: {text!r}")
    has_dot, has_comma = "." in raw, "," in raw
    if has_dot and has_comma:
        decimal_sep = "." if raw.rfind(".") > raw.rfind(",") else ","
        thousands = "," if decimal_sep == "." else "."
        if raw.count(decimal_sep) != 1:
            raise ValueError(f"sayı biçimi geçersiz: {text!r}")
        raw = raw.replace(thousands, "").replace(decimal_sep, ".")
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        if raw.count(sep) > 1:
            # 1.250.000 gibi: yalnız düzgün binlik gruplaması kabul
            pattern = _GROUPED_DOT if sep == "." else _GROUPED_COMMA
            if not pattern.match(raw):
                raise ValueError(f"sayı biçimi geçersiz: {text!r}")
            raw = raw.replace(sep, "")
        else:
            head, tail = raw.split(sep)
            if len(tail) == 3 and 1 <= len(head) <= 3 and head != "0":
                raise ValueError(
                    f"belirsiz sayı: {text!r} (binlik mi ondalık mı?). "
                    "Ondalık için 2,5 / binlik için 1250 yazın"
                )
            raw = f"{head}.{tail}"
    try:
        return Decimal(sign + raw)
    except InvalidOperation as exc:
        raise ValueError(f"sayı değil: {text!r}") from exc


def parse_date(text: str) -> date | None:
    raw = text.strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"tarih anlaşılamadı: {text!r} (YYYY-AA-GG veya GG.AA.YYYY)")


# --- modeller -----------------------------------------------------------


@dataclass(frozen=True)
class Price:
    amount: Decimal
    currency: str
    vat_status: str  # dahil | haric
    vat_rate: Decimal | None = None


@dataclass(frozen=True)
class Item:
    code: str
    values: dict[str, str | float | None]  # profil alanları; sayi ise float, boşsa None
    stock: float | None = None
    price: Price | None = None  # yalnız geçerli ve kullanılabilir fiyat
    updated: date | None = None
    row: int = 0  # dosyadaki satır numarası (başlık = 1)


@dataclass(frozen=True)
class Issue:
    row: int | None
    message: str

    def __str__(self) -> str:
        return f"satır {self.row}: {self.message}" if self.row else self.message


@dataclass
class Catalog:
    items: list[Item]
    fingerprint: str  # dosya içeriğinin özeti; önbellek anahtarı için
    updated_at: date | None  # kayıtların en yeni güncelleme tarihi
    columns: list[str] = field(default_factory=list)

    def by_code(self, code: str) -> Item | None:
        wanted = _fold(code).strip()
        return next((i for i in self.items if _fold(i.code).strip() == wanted), None)

    @property
    def version(self) -> str:
        day = self.updated_at.isoformat() if self.updated_at else "tarihsiz"
        return f"{day}#{self.fingerprint}"

    def is_stale(self, today: date, max_age_days: int) -> bool:
        """Tarihi bilinmeyen katalog eski sayılır: otomatik gönderim için emin olamayız."""
        if self.updated_at is None:
            return True
        return today - self.updated_at > timedelta(days=max_age_days)


@dataclass
class LoadResult:
    catalog: Catalog | None
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return self.catalog is not None and not self.errors


# --- yükleme ------------------------------------------------------------


def _decode(data: bytes, warnings: list[Issue]) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        warnings.append(Issue(None, "dosya UTF-8 değil, Windows-1254 (Türkçe) varsayıldı"))
        try:
            return data.decode("cp1254")
        except UnicodeDecodeError as exc:
            raise CatalogError("dosya kodlaması anlaşılamadı (UTF-8 kaydedin)") from exc


def normalize_header(text: str) -> str:
    """Sütun başlığını profildeki ada çevirir: büyük/küçük harf, Türkçe harf, boşluk ve tire farkı yok sayılır
    ("Birim Fiyat", "BİRİM-FİYAT" -> birim_fiyat)."""
    return re.sub(r"[\s\-.]+", "_", _fold(text).strip()).strip("_")


def _delimiter(header_line: str) -> str:
    counts = {d: header_line.count(d) for d in (",", ";", "\t")}
    return max(counts, key=counts.get) if any(counts.values()) else ","


def load_catalog(profile: Profile, path: str | Path | None = None, strict: bool = False) -> LoadResult:
    """Kataloğu okur ve doğrular.

    Dosya düzeyinde hata (yok, boş, sütun eksik) CatalogError fırlatır. Satır hataları
    `errors` listesine yazılır ve o satırlar atlanır; `strict=True` ise hiçbir satır
    atlanmaz, ilk hatada CatalogError fırlatılır.
    """
    source = Path(path) if path is not None else profile.catalog_path
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise CatalogError(f"katalog okunamadı: {source}: {exc.strerror}") from exc
    return load_catalog_data(profile, data, strict=strict, label=str(source))


def load_catalog_data(profile: Profile, data: bytes, strict: bool = False, label: str = "katalog") -> LoadResult:
    """`load_catalog` ile aynı doğrulama, dosya yerine bayt dizisi üzerinde (panelden yükleme, saklı sürümler)."""
    if not data.strip():
        raise CatalogError(f"katalog boş: {label}")

    warnings: list[Issue] = []
    errors: list[Issue] = []
    text = _decode(data, warnings)
    first_line = text.splitlines()[0] if text.splitlines() else ""
    reader = csv.reader(io.StringIO(text), delimiter=_delimiter(first_line))
    rows = list(reader)
    header = [normalize_header(h) for h in rows[0]]

    wanted = profile.catalog_columns()
    missing = [c for c in wanted if c not in header]
    if missing:
        raise CatalogError(f"katalogda eksik sütun: {', '.join(missing)}")
    extra = [h for h in header if h and h not in wanted]
    if extra:
        warnings.append(Issue(None, f"profilde olmayan sütunlar yok sayıldı: {', '.join(extra)}"))
    if len(set(header)) != len(header):
        raise CatalogError("katalogda yinelenen sütun başlığı var")
    idx = {c: header.index(c) for c in wanted}

    items: list[Item] = []
    seen: dict[str, int] = {}

    def fail(row_no: int, message: str) -> None:
        if strict:
            raise CatalogError(f"satır {row_no}: {message}")
        errors.append(Issue(row_no, message))

    for row_no, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(header):
            fail(row_no, f"sütun sayısı {len(row)}, beklenen {len(header)}")
            continue

        def cell(name: str, _row=row) -> str:
            return _row[idx[name]].strip()

        code = cell(profile.code_field)
        if not code:
            fail(row_no, f"{profile.code_field} boş")
            continue
        key = _fold(code)
        if key in seen:
            fail(row_no, f"yinelenen kod {code!r} (ilk: satır {seen[key]})")
            continue

        problems: list[str] = []
        values: dict[str, str | float | None] = {}
        for spec in profile.fields:
            if not spec.in_catalog:
                continue
            raw = cell(spec.name)
            if spec.type == "metin":
                values[spec.name] = raw or None
                continue
            try:
                number = parse_decimal(raw)
            except ValueError as exc:
                problems.append(f"{spec.name}: {exc}")
                continue
            if number is not None and number < 0:
                problems.append(f"{spec.name}: negatif olamaz")
                continue
            values[spec.name] = float(number) if number is not None else None

        stock = None
        if profile.stock_field:
            try:
                dec = parse_decimal(cell(profile.stock_field))
                if dec is not None and dec < 0:
                    problems.append(f"{profile.stock_field}: negatif olamaz")
                stock = float(dec) if dec is not None else None
            except ValueError as exc:
                problems.append(f"{profile.stock_field}: {exc}")

        updated = None
        if profile.updated_field:
            try:
                updated = parse_date(cell(profile.updated_field))
            except ValueError as exc:
                warnings.append(Issue(row_no, f"{profile.updated_field}: {exc}"))

        price = None
        if profile.price_field:
            price, price_problem, price_warning = _read_price(profile, cell)
            if price_problem:
                problems.append(price_problem)
            if price_warning:
                warnings.append(Issue(row_no, price_warning))

        if problems:
            fail(row_no, "; ".join(problems))
            continue

        seen[key] = row_no
        items.append(Item(code, values, stock, price, updated, row_no))

    if not items:
        raise CatalogError("katalogda geçerli kayıt yok" + (f" ({len(errors)} satır hatalı)" if errors else ""))

    dates = [i.updated for i in items if i.updated]
    catalog = Catalog(
        items=items,
        fingerprint=hashlib.sha256(data).hexdigest()[:12],
        updated_at=max(dates) if dates else None,
        columns=wanted,
    )
    return LoadResult(catalog, errors, warnings)


def _read_price(profile: Profile, cell) -> tuple[Price | None, str, str]:
    """(fiyat, hata, uyarı). Fiyat sayısı bozuksa hata; eksik/geçersiz para birimi veya
    KDV bilgisi ise fiyat kullanılamaz olur (uyarı)."""
    raw_amount = cell(profile.price_field)
    try:
        amount = parse_decimal(raw_amount)
    except ValueError as exc:
        return None, f"{profile.price_field}: {exc}", ""
    if amount is None:
        return None, "", ""
    if amount < 0:
        return None, f"{profile.price_field}: negatif olamaz", ""

    currency = _CURRENCIES.get(cell(profile.currency_field).upper())
    vat = _VAT_STATUS.get(_fold(cell(profile.vat_status_field)))
    reasons = []
    if currency is None:
        reasons.append(f"{profile.currency_field} boş veya tanınmıyor")
    if vat is None:
        reasons.append(f"{profile.vat_status_field} boş veya tanınmıyor (dahil/haric)")

    rate = None
    if profile.vat_rate_field:
        try:
            rate = parse_decimal(cell(profile.vat_rate_field))
            if rate is not None and not (0 <= rate <= 100):
                reasons.append(f"{profile.vat_rate_field} 0-100 arasında olmalı")
                rate = None
        except ValueError as exc:
            reasons.append(f"{profile.vat_rate_field}: {exc}")

    if reasons:
        return None, "", "fiyat yazılmayacak: " + "; ".join(reasons)
    return Price(amount, currency, vat, rate), "", ""
