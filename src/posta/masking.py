"""Katman 1b: Kişisel veri maskeleme.

Modele gidecek metindeki telefon, e-posta, TC kimlik no, IBAN ve kart numarası
yer tutuculara çevrilir ("[TELEFON_1]"). Eşleşme tablosu yalnız yerelde kalır;
model gerçek değeri hiç görmez. Cevap müşteriye giderken yer tutucular geri konur.

Kapsam: regex tabanlı, en iyi çaba, garanti DEĞİL.
- Ad: yalnız BİLİNEN adlar maskelenir (gönderen adı, imzadaki ad). Metinde geçen
  rastgele isimler yakalanamaz (bunun için ad tanıma modeli gerekir).
- Adres: en az iki adres işareti taşıyan satır (mah., sok., cad., no:, daire...).
- Telefon: "tel/cep/gsm" gibi bir bağlam sözcüğünün hemen ardından gelen düz 10 hane
  de telefon sayılır; bağlamsız düz 10 haneli sayı sipariş numarası olabilir, dokunulmaz.

Yanlış yakalama önlemi: yalnız sayıya benzeyen her şey maskelenmez. TC kimlik,
kart ve IBAN sağlama toplamı (checksum) tutarsa maskelenir; ürün kodu ve sipariş
numarası genelde tutmaz. Telefon için biçim kuralları aranır.

Güvenli taraf: maskeleme hata verirse veya maskelenmiş metinde hâlâ kişisel veri
kalıbı kalırsa `prepare_for_model` metni VERMEZ; mail modele gitmez, devre düşer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Iterable

from .prefilter import _fold

LABELS = {
    "email": "E-POSTA",
    "iban": "IBAN",
    "card": "KART",
    "tc": "TC",
    "phone": "TELEFON",
    "name": "AD",
    "address": "ADRES",
}

_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?!\w)")
_IBAN_TR = re.compile(r"(?<!\w)TR\d{2}(?:[ \-]?\d{4}){5}[ \-]?\d{2}(?!\w)", re.IGNORECASE)
_IBAN_ANY = re.compile(
    r"(?<!\w)[A-Z]{2}\d{2}(?:[ \-]?[A-Z0-9]{4}){3,7}(?:[ \-]?[A-Z0-9]{1,3})?(?!\w)"
)
_CARD = re.compile(r"(?<![\w-])(?:\d[ \-]?){12,18}\d(?![\w-])")
_TC = re.compile(r"(?<!\w)[1-9]\d{10}(?!\w)")

_SEP = r"[\s.\-]?"
_TR_PREFIX = rf"(?:(?:\+|00)?90{_SEP}|0{_SEP})"
_TR_PHONE = re.compile(
    rf"(?<![\w+])\(?(?:\+|00)?(?:{_TR_PREFIX})?\(?[2-5]\d{{2}}\)?{_SEP}\d{{3}}{_SEP}\d{{2}}{_SEP}\d{{2}}(?!\w)"
)
_INTL_PHONE = re.compile(
    r"(?<![\w+])\+(?!90)\d{1,3}[\s.\-]?\(?\d{2,4}\)?(?:[\s.\-]?\d{2,4}){2,4}(?!\w)"
)

# Bağlam sözcüğünden hemen sonra gelen düz (ön eksiz, ayraçsız) 10 haneli numara.
_CONTEXT_PHONE = re.compile(
    r"\b(?:tel(?:efon)?|gsm|cep|mobil|whatsapp|numaram|numarası|numaramız|arayın|ara)\b"
    r"[^\d\n]{0,15}?(?<!\d)([2-5]\d{9})(?![\w])",
    re.IGNORECASE,
)

# Adres işaretleri (katlanmış metinde aranır)
_ADDRESS_MARKERS = (
    r"\bmah\b", r"\bmahalle(?:si)?\b", r"\bsok\b", r"\bsokak\b", r"\bsk\b",
    r"\bcad\b", r"\bcadde(?:si)?\b", r"\bcd\b", r"\bbulvar[i]?\b", r"\bblv\b",
    r"\bapt\b", r"\bapartman[i]?\b", r"\bdaire\b", r"\bno\s*[:.]?\s*\d", r"\bkat\s*[:.]\s*\d",
)
_ADDRESS_MARKER_RES = [re.compile(m) for m in _ADDRESS_MARKERS]

_PLACEHOLDER = re.compile(r"\[(?:%s)_\d+\]" % "|".join(LABELS.values()))


# --- sağlama toplamları -------------------------------------------------


def luhn_ok(digits: str) -> bool:
    if not digits.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def tc_ok(digits: str) -> bool:
    if len(digits) != 11 or not digits.isdigit() or digits[0] == "0":
        return False
    d = [int(c) for c in digits]
    if ((sum(d[0:9:2]) * 7) - sum(d[1:8:2])) % 10 != d[9]:
        return False
    return sum(d[:10]) % 10 == d[10]


def iban_ok(value: str) -> bool:
    compact = re.sub(r"[ \-]", "", value).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", compact):
        return False
    if compact.startswith("TR") and len(compact) != 26:
        return False
    moved = compact[4:] + compact[:4]
    number = "".join(str(int(c, 36)) for c in moved)
    return int(number) % 97 == 1


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def _phone_ok(value: str) -> bool:
    """Ön ek ve ayraç yoksa 10 haneli düz sayı telefon sayılmaz (sipariş no olabilir)."""
    digits = _digits(value)
    prefixed = value.lstrip().startswith(("+", "0")) or digits.startswith("90") and len(digits) == 12
    has_sep = bool(re.search(r"[\s.\-()]", value.strip()))
    if len(digits) not in (10, 11, 12, 13, 14):
        return False
    return prefixed or has_sep


def _intl_ok(value: str) -> bool:
    return 8 <= len(_digits(value)) <= 15


# --- maskeleme ----------------------------------------------------------


@dataclass
class Masked:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)  # yer tutucu -> gerçek değer


def _identity(kind: str, value: str) -> str:
    """Aynı değerin farklı yazılışları (boşluk, tire, +90) aynı yer tutucuyu alsın."""
    if kind == "email":
        return value.lower()
    compact = re.sub(r"[^0-9A-Za-z]", "", value).upper()
    return compact[-10:] if kind == "phone" else compact


class _Session:
    def __init__(self) -> None:
        self.mapping: dict[str, str] = {}
        self._by_value: dict[tuple[str, str], str] = {}
        self._counts: dict[str, int] = {}

    def placeholder(self, kind: str, value: str) -> str:
        key = (kind, _identity(kind, value))
        if key in self._by_value:
            return self._by_value[key]
        n = self._counts.get(kind, 0) + 1
        self._counts[kind] = n
        name = f"[{LABELS[kind]}_{n}]"
        self._by_value[key] = name
        self.mapping[name] = value
        return name


def _sub(session: _Session, kind: str, pattern: re.Pattern[str], text: str,
         accept: Callable[[str], bool]) -> str:
    def repl(match: re.Match[str]) -> str:
        value = match.group(0)
        if not accept(value):
            return value
        return session.placeholder(kind, value)

    return pattern.sub(repl, text)


def _mask_context_phone(session: _Session, text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        start, end = match.span(1)
        whole = match.group(0)
        rel = start - match.start()
        return whole[:rel] + session.placeholder("phone", match.group(1)) + whole[rel + (end - start):]

    return _CONTEXT_PHONE.sub(repl, text)


def _mask_names(session: _Session, text: str, names: Iterable[str]) -> str:
    tokens = {t for n in names for t in re.split(r"\s+", n.strip()) if len(t) >= 3}
    for token in sorted(tokens, key=len, reverse=True):
        pattern = re.compile(rf"(?<!\w){re.escape(token)}(?!\w)", re.IGNORECASE)
        text = pattern.sub(lambda m: session.placeholder("name", m.group(0)), text)
    return text


def _mask_address_lines(session: _Session, text: str) -> str:
    out = []
    for line in text.split("\n"):
        folded = _fold(line)
        hits = sum(1 for r in _ADDRESS_MARKER_RES if r.search(folded))
        out.append(session.placeholder("address", line.strip()) if hits >= 2 else line)
    return "\n".join(out)


def mask(text: str, names: Iterable[str] = ()) -> Masked:
    s = _Session()
    text = _sub(s, "email", _EMAIL, text, lambda v: True)
    text = _sub(s, "iban", _IBAN_TR, text, iban_ok)
    text = _sub(s, "iban", _IBAN_ANY, text, iban_ok)
    text = _sub(s, "card", _CARD, text, lambda v: 13 <= len(_digits(v)) <= 19 and luhn_ok(_digits(v)))
    text = _sub(s, "tc", _TC, text, tc_ok)
    text = _sub(s, "phone", _TR_PHONE, text, _phone_ok)
    text = _sub(s, "phone", _INTL_PHONE, text, _intl_ok)
    text = _mask_context_phone(s, text)
    text = _mask_address_lines(s, text)
    text = _mask_names(s, text, names)
    return Masked(text, s.mapping)


def unmask(text: str, mapping: dict[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda m: mapping.get(m.group(0), m.group(0)), text)


# --- ikinci tarama ------------------------------------------------------

_LOOSE_EMAIL = re.compile(r"\S@\S+\.\S")
# Ön ekli (0 / +90) 10 haneli numara; ilk hane kuralı aranmaz, ilk tarama kaçırdıysa yakalar.
_LOOSE_TR_PHONE = re.compile(
    r"(?<![\w+])(?:\+?90|0)[\s.\-]?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{2}[\s.\-]?\d{2}(?!\d)"
)


def find_residual(text: str) -> list[str]:
    """Maskelenmiş metinde kalan kişisel veri kalıplarını (daha gevşek kurallarla) arar."""
    clean = _PLACEHOLDER.sub(" ", text)
    found: list[str] = []
    if _LOOSE_EMAIL.search(clean):
        found.append("email")
    if any(iban_ok(m.group(0)) for m in _IBAN_ANY.finditer(clean.upper())) or any(
        iban_ok(m.group(0)) for m in _IBAN_TR.finditer(clean)
    ):
        found.append("iban")
    if any(luhn_ok(_digits(m.group(0))) and 13 <= len(_digits(m.group(0))) <= 19 for m in _CARD.finditer(clean)):
        found.append("card")
    if any(tc_ok(m.group(0)) for m in _TC.finditer(clean)):
        found.append("tc")
    if _LOOSE_TR_PHONE.search(clean) or any(
        _phone_ok(m.group(0)) for m in _TR_PHONE.finditer(clean)
    ):
        found.append("phone")
    return found


@dataclass
class ModelInput:
    ok: bool
    text: str = ""
    mapping: dict[str, str] = field(default_factory=dict)
    reason: str = ""  # ok değilse: masking_error | residual_pii
    kinds: list[str] = field(default_factory=list)


def prepare_for_model(
    text: str, masker: Callable[..., Masked] = mask, names: Iterable[str] = ()
) -> ModelInput:
    """Metni modele gönderilebilir hale getirir. Güvenli değilse ok=False döner.

    `names`: maskelenecek bilinen adlar (gönderen adı, imzadaki ad).
    """
    try:
        names = tuple(names)
        masked = masker(text, names=names) if names else masker(text)
        residual = find_residual(masked.text)
    except Exception:  # noqa: BLE001 - güvenli taraf: ne olursa olsun modele gitmez
        return ModelInput(ok=False, reason="masking_error")
    if residual:
        return ModelInput(ok=False, reason="residual_pii", kinds=residual)
    return ModelInput(ok=True, text=masked.text, mapping=masked.mapping)
