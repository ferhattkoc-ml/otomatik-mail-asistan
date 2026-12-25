"""Türkçe çekim eklerine dayanıklı karşılaştırma anahtarı.

Müşteri "yemek masanızın", "rüzgarlığı", "ayakkabıyı" yazar; katalog ve model "yemek masası",
"rüzgarlık", "ayakkabı" der. Her iki taraf aynı `stem` işleminden geçince çekimli ve yalın yazım aynı
anahtara iner. Bu bir sözlük gerektirmeyen, kasıtlı olarak basit bir kök bulucudur:

- Yalnız yaygın hâl/iyelik/çoğul ekleri sağdan soyulur; geriye en az 4 harf kalmalıdır (kısa sözcükler
  olduğu gibi kalır, yanlış birleşme riski düşer).
- Rakam içeren belirteçlere (M4, 9x5, a3, 42) dokunulmaz.
- Sondaki ünsüz yumuşaması geri alınır (rüzgarlığı -> rüzgarlık).

İki ayrı sözcüğün aynı köke inmesi mümkündür; bu yüzden anahtar yalnız "aynı şeyi mi kastediyor" sorusunda
kullanılır, sayı ve ürün kodu gibi kesin değerlerde kullanılmaz.
"""

from __future__ import annotations

import re

from .prefilter import _fold

# Harf duyarsız (_fold sonrası, ı->i ü->u ...) ekler; uzundan kısaya denenir.
_SUFFIXES = sorted(
    ["leri", "lari", "ler", "lar", "nin", "nun", "nizin", "nuzun", "niz", "nuz", "imiz", "umuz", "iniz", "unuz",
     "in", "un", "dan", "den", "tan", "ten", "da", "de", "ta", "te", "ya", "ye", "yi", "yu", "si", "su", "ni", "nu",
     "la", "le", "ki", "ca", "ce", "i", "u", "a", "e"],
    key=len, reverse=True,
)
_MIN_ROOT = 4
_SOFT = {"g": "k", "b": "p", "d": "t"}


def stem(token: str) -> str:
    """Katlanmış (`_fold`) tek bir belirteç için kök anahtarı."""
    if not token.isalpha():  # rakam ya da noktalama içerenlere (M4, 9x5, vida%) dokunulmaz
        return token
    while True:
        for suffix in _SUFFIXES:
            if token.endswith(suffix) and len(token) - len(suffix) >= _MIN_ROOT:
                token = token[: -len(suffix)]
                break
        else:
            break
    if len(token) >= _MIN_ROOT and token[-1] in _SOFT:
        token = token[:-1] + _SOFT[token[-1]]
    return token


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _fold(text))


def match_key(text: str) -> str:
    """Metin alanı karşılaştırma anahtarı: harf duyarsız, ek duyarsız, belirteç sırası korunur."""
    # Kesme işareti özel ad ekini ayırır ("Egea'nın" -> "egea").
    return " ".join(stem(re.split(r"['’`´]", w)[0]) for w in _fold(text).split())


def stems(text: str) -> set[str]:
    """Mailde geçen sözcüklerin kökleri (yalnız harf/rakam belirteçleri)."""
    return {stem(w) for w in words(text)}


_UNITS = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9}
_TENS = {"on": 10, "yirmi": 20, "otuz": 30, "kirk": 40, "elli": 50, "altmis": 60, "yetmis": 70, "seksen": 80, "doksan": 90}


def number_words(text: str) -> frozenset[int]:
    """Metinde yazıyla yazılmış sayılar ("bin", "iki yüz elli", "on bin") tam sayıya çevrilir.
    Yalnız doğrulama içindir: modelin "1000" dediği miktarın mailde "bin" diye geçtiğini görmek için."""
    found: set[int] = set()
    total = current = 0
    seen = False

    def flush() -> None:
        nonlocal total, current, seen
        if seen:
            found.add(total + current)
        total = current = 0
        seen = False

    for token in words(text):
        if token in _UNITS or token in _TENS:
            current += _UNITS.get(token) or _TENS[token]
            seen = True
        elif token == "yuz":
            current = (current or 1) * 100
            seen = True
        elif token == "bin":
            total += (current or 1) * 1000
            current = 0
            seen = True
        else:
            flush()
    flush()
    return frozenset(found)
