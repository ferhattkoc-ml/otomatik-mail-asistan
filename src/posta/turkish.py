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
