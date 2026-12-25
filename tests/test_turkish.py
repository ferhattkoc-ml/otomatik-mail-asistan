"""Çekim eklerine dayanıklı eşleşme: katalog sorgusu, değer doğrulama, sözlük çözümleme."""

import pytest

from posta.turkish import match_key, stem
from posta.understanding import _grounded
from posta.turkish import stems


@pytest.mark.parametrize("a,b", [
    ("rüzgarlık", "rüzgarlığı"), ("yemek masası", "yemek masanızın"), ("ayakkabı", "ayakkabıyı"),
    ("kılıf", "kılıfı"), ("kılıf", "KILIFLAR"), ("ön panjur sporu", "ön panjur sporunun"),
    ("çelik", "çeliği"), ("paspas", "paspasları"), ("Fiat Egea", "fiat egea"),
])
def test_inflected_and_plain_forms_share_a_key(a, b):
    assert match_key(a) == match_key(b)


@pytest.mark.parametrize("a,b", [
    ("masa", "kasa"), ("kılıf", "kılıç"), ("vida", "vida%"), ("a3", "a4"), ("m4", "m5"), ("bot", "boy"),
    ("sandalye", "sandalet"), ("42", "420"),
])
def test_different_words_keep_different_keys(a, b):
    assert match_key(a) != match_key(b)


def test_short_words_and_codes_are_untouched():
    assert [stem(t) for t in ("bot", "m4", "9x5", "42", "a3")] == ["bot", "m4", "9x5", "42", "a3"]


def test_grounding_accepts_inflection_but_not_invention():
    mail = "yemek masanızın fiyatı nedir"
    assert _grounded("yemek masası", "", frozenset(stems(mail)))
    assert not _grounded("yemek sandalyesi", "", frozenset(stems(mail)))
    assert not _grounded("masa 180", "", frozenset(stems(mail)))   # rakamlı değer kesin eşleşme ister
