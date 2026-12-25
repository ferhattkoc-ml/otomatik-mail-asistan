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


def test_number_words_turns_spelled_quantities_into_integers():
    from posta.turkish import number_words

    assert number_words("Bin adet alsam indirim olur mu?") == {1000}
    assert number_words("iki yüz elli adet, on bin vida ve beş somun") == {250, 10000, 5}
    assert number_words("üç bin beş yüz") == {3500}
    assert number_words("yüz adet") == {100}
    assert number_words("vida var mı") == frozenset()


def test_spelled_quantity_is_grounded_in_the_mail():
    from posta.understanding import _canon, _grounded
    from posta.turkish import number_words

    mail = "Bin adet alsam indirim olur mu? Ayrıca beş yüz somun lazım."
    hay, spelled = _canon(mail), number_words(mail)
    assert _grounded("1000", hay, spelled=spelled) and _grounded("500", hay, spelled=spelled)
    assert _grounded("1.000", hay, spelled=spelled)
    assert not _grounded("2000", hay, spelled=spelled)  # uydurma miktar yine reddedilir
