"""Katman 2b: Normalizasyon.

Modelin müşteri mailinden çıkardığı ham ifadeleri ("M3", "1/2 inç", "304", "paslanmaz
çelik") profildeki sözlükle katalog diline çevirir. Modelsizdir, deterministiktir.

Kurallar:
- Sözlükte olmayan ifade UYDURULMAZ: sonuç UNKNOWN olur ve profildeki soru sorulur.
- Birden fazla katalog değerine giden ifade ("çelik veya pirinç") AMBIGUOUS olur.
- Yazım hatası düzeltmesi yalnız sözlük sözcüklerine, en az 5 harfli sözcüklerde ve
  tek harf farkla yapılır. Birden fazla sözcüğe eşit uzaklıktaysa düzeltme yapılmaz.
- Birim yoksa alanın varsayılan birimi (ör. mm) varsayılır; bilinmeyen birim UNKNOWN.
- Belirsiz sayı yazımı ("1.250" mm) UNKNOWN olur.
- Karşılaştırmalar Türkçe harf duyarsızdır (`_fold`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from fractions import Fraction

from .catalog import parse_decimal
from .prefilter import _fold
from .turkish import stem
from .profile import FieldSpec, Profile


class NormStatus(str, Enum):
    OK = "ok"
    UNKNOWN = "unknown"      # tanınmadı: müşteriye profildeki soru sorulur
    AMBIGUOUS = "ambiguous"  # birden fazla anlam: müşteriye seçenekler sorulur


@dataclass(frozen=True)
class NormResult:
    status: NormStatus
    value: str | float | None = None
    raw: str = ""
    how: str = ""  # exact | synonym | typo | unit | pattern | fraction | as_is
    candidates: tuple[str, ...] = ()
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.status is NormStatus.OK


def _unknown(raw: str, reason: str) -> NormResult:
    return NormResult(NormStatus.UNKNOWN, None, raw, reason=reason)


# --- metin alanları -----------------------------------------------------


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _fold(text))


def _edit_distance_le1(a: str, b: str) -> bool:
    """Damerau (yer değiştirme dahil) uzaklığı <= 1 mi?"""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = j = 0
    skipped = False
    while i < len(short) and j < len(long_):
        if short[i] == long_[j]:
            i += 1
            j += 1
        elif skipped:
            return False
        else:
            skipped = True
            j += 1
    return True


class _TextIndex:
    """Bir metin alanının sözlüğü: ifade (belirteç dizisi) -> katalog değeri."""

    def __init__(self, spec: FieldSpec) -> None:
        self.phrases: dict[tuple[str, ...], str] = {}
        for canonical, phrases in spec.synonyms.items():
            for phrase in [canonical, *phrases]:
                toks = tuple(_tokens(str(phrase)))
                if toks:
                    self.phrases[toks] = canonical
        self.ordered = sorted(self.phrases, key=len, reverse=True)
        self.vocab = {t for toks in self.phrases for t in toks}
        self.long_vocab = {t for t in self.vocab if len(t) >= 5}

    def resolve_token(self, token: str) -> tuple[str, bool]:
        """(çözülmüş belirteç, yazım düzeltmesi yapıldı mı)."""
        if token in self.vocab:
            return token, False
        for suffix in ("lar", "ler"):
            if token.endswith(suffix) and token[: -len(suffix)] in self.vocab:
                return token[: -len(suffix)], False
        # Çekimli yazım ("rüzgarlığı", "masanızın"): kökü sözlükteki bir sözcüğün köküyle aynıysa onu al.
        rooted = {v for v in self.vocab if stem(v) == stem(token)}
        if rooted:
            return min(rooted, key=lambda v: (len(v), v)), False
        if len(token) >= 5:
            near = [v for v in self.long_vocab if _edit_distance_le1(token, v)]
            if len(near) == 1:
                return near[0], True
        return token, False


def _normalize_text(spec: FieldSpec, raw: str) -> NormResult:
    if not spec.synonyms:
        value = raw.strip()
        return NormResult(NormStatus.OK, value, raw, "as_is") if value else _unknown(raw, "boş değer")

    index = _TextIndex(spec)
    corrected = False
    tokens: list[str] = []
    for tok in _tokens(raw):
        resolved, fixed = index.resolve_token(tok)
        tokens.append(resolved)
        corrected = corrected or fixed

    found: list[str] = []
    exact = False
    i = 0
    while i < len(tokens):
        for phrase in index.ordered:
            n = len(phrase)
            if tuple(tokens[i : i + n]) == phrase:
                canonical = index.phrases[phrase]
                if canonical not in found:
                    found.append(canonical)
                if n == len(tokens) and i == 0:
                    exact = True
                i += n
                break
        else:
            i += 1

    if not found:
        return _unknown(raw, "sözlükte yok")
    if len(found) > 1:
        return NormResult(NormStatus.AMBIGUOUS, None, raw, candidates=tuple(found), reason="birden fazla değer")
    how = "typo" if corrected else ("exact" if exact else "synonym")
    return NormResult(NormStatus.OK, found[0], raw, how)


# --- sayı alanları ------------------------------------------------------

_QUOTES = str.maketrans({"”": '"', "“": '"', "″": '"', "’": "'", "‘": "'"})
_MIXED_FRACTION = re.compile(r"^(?:(\d+)\s+)?(\d+)\s*/\s*(\d+)")
_NUMBER = re.compile(r"^\d+(?:[.,]\d+)*")
_INT = re.compile(r"^\d{1,3}(?:[.,]\d{3})+$|^\d+$")


def _unit_factor(profile: Profile, spec: FieldSpec, unit_text: str) -> Decimal | None:
    group = profile.unit_groups[spec.unit_group]  # type: ignore[index]
    wanted = _fold(unit_text).strip()
    for alias, factor in group.items():
        if _fold(alias).strip() == wanted:
            return factor
    return None


def _round(value: Fraction | Decimal) -> float:
    return round(float(value), 4)


_LENGTH_UNITS = frozenset({"m", "mt", "metre"})
_NUM = r"(\d+(?:[.,]\d+)?)"
_PRODUCT = re.compile(rf"{_NUM}\s*([a-z0-9²]*)\s*[x*×]\s*{_NUM}\s*([a-z0-9² ]*)")


def _normalize_product(profile: Profile, spec: FieldSpec, raw: str, text: str) -> NormResult | None:
    """"3x4", "3 m x 4 m", "3x4 m2" -> 12. Yalnız metre ölçüleri çarpılır; santimetre vb. belirsizdir,
    eşleşmezse None (sıradan sayı yolu denenir) ya da birim tanınmıyorsa UNKNOWN döner."""
    match = _PRODUCT.fullmatch(text)
    if not match:
        return None
    a_txt, a_unit, b_txt, tail = match.group(1), match.group(2), match.group(3), match.group(4).strip()
    for unit in (a_unit,):
        if unit and unit not in _LENGTH_UNITS:
            return _unknown(raw, f"çarpım için bilinmeyen birim: {unit}")
    factor = Decimal(1)
    if tail and tail not in _LENGTH_UNITS:
        found = _unit_factor(profile, spec, tail)
        if found is None:
            return _unknown(raw, f"çarpım için bilinmeyen birim: {tail}")
        factor = found
    try:
        a, b = parse_decimal(a_txt), parse_decimal(b_txt)
    except ValueError:
        return _unknown(raw, "sayı anlaşılamadı")
    if a is None or b is None or a <= 0 or b <= 0:
        return _unknown(raw, "sıfır veya negatif")
    return NormResult(NormStatus.OK, _round(a * b * factor), raw, "product")


def _normalize_number(profile: Profile, spec: FieldSpec, raw: str) -> NormResult:
    text = _fold(raw.translate(_QUOTES)).strip()
    if not text:
        return _unknown(raw, "boş değer")

    if spec.product:
        product = _normalize_product(profile, spec, raw, text)
        if product is not None:
            return product

    for pattern in spec.patterns:
        match = re.fullmatch(pattern.regex, text)
        if match:
            try:
                number = parse_decimal(match.group(1))
            except ValueError:
                return _unknown(raw, "sayı anlaşılamadı")
            if number is None or number <= 0:
                return _unknown(raw, "sıfır veya negatif")
            return NormResult(NormStatus.OK, _round(number * pattern.factor), raw, "pattern")

    amount: Fraction
    rest: str
    how = "unit" if spec.unit_group else "exact"
    frac = _MIXED_FRACTION.match(text)
    if frac and not spec.integer:
        whole, num, den = frac.group(1), int(frac.group(2)), int(frac.group(3))
        if den == 0:
            return _unknown(raw, "paydası sıfır")
        amount = Fraction(int(whole or 0)) + Fraction(num, den)
        rest = text[frac.end():]
        how = "fraction"
    else:
        num_match = _NUMBER.match(text)
        if not num_match:
            return _unknown(raw, "sayı bulunamadı")
        token = num_match.group(0)
        rest = text[num_match.end():]
        if spec.integer:
            if not _INT.match(token):
                return _unknown(raw, "tam sayı değil")
            amount = Fraction(int(re.sub(r"[.,]", "", token)))
        else:
            try:
                parsed = parse_decimal(token)
            except ValueError as exc:
                return _unknown(raw, str(exc))
            assert parsed is not None
            amount = Fraction(parsed)

    unit_text = re.split(r"['’]", rest)[0].strip().rstrip(".").strip()
    factor = Decimal(1)
    if unit_text:
        if not spec.unit_group:
            return _unknown(raw, f"birim beklenmiyor: {unit_text}")
        found = _unit_factor(profile, spec, unit_text)
        if found is None:
            return _unknown(raw, f"bilinmeyen birim: {unit_text}")
        factor = found
    elif spec.unit_group:
        default = _unit_factor(profile, spec, spec.default_unit or "")
        factor = default if default is not None else Decimal(1)

    value = amount * Fraction(str(factor))
    if value <= 0:
        return _unknown(raw, "sıfır veya negatif")
    return NormResult(NormStatus.OK, _round(value), raw, how)


# --- genel arayüz -------------------------------------------------------


def normalize(profile: Profile, field_name: str, raw: str) -> NormResult:
    """Tek bir alan değerini normalleştirir. Alan profilde yoksa KeyError."""
    spec = profile.field(field_name)
    raw = raw if isinstance(raw, str) else str(raw)
    if spec.type == "metin":
        return _normalize_text(spec, raw)
    return _normalize_number(profile, spec, raw)


def normalize_all(profile: Profile, raw_fields: dict[str, str | None]) -> dict[str, NormResult]:
    """Model çıktısındaki alanları normalleştirir. Profilde olmayan alanlar yok sayılır
    (alan adları yalnız profilden gelir, model çıktısından türetilmez). Boş değerler atlanır."""
    out: dict[str, NormResult] = {}
    for name in profile.field_names:
        raw = raw_fields.get(name)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        out[name] = normalize(profile, name, raw)
    return out


def canonicals_missing_in_catalog(profile: Profile, catalog) -> dict[str, list[str]]:
    """Sözlükte tanımlı ama katalogda hiç geçmeyen değerler (profil yazarına uyarı için)."""
    missing: dict[str, list[str]] = {}
    for spec in profile.fields:
        if spec.type != "metin" or not spec.synonyms or not spec.in_catalog:
            continue
        present = {_fold(str(i.values.get(spec.name) or "")).strip() for i in catalog.items}
        gone = [c for c in spec.synonyms if _fold(c).strip() not in present]
        if gone:
            missing[spec.name] = gone
    return missing
