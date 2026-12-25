from datetime import date
from decimal import Decimal

import pytest

from posta.catalog import Price
from posta.compose import PriceMode, ReplySettings
from posta.totals import MAX_QUANTITY, grand_total, line_total

from test_compose import ITEM, profile, run, source, tpl  # noqa: F401

D = Decimal
HARIC = Price(D("1.20"), "TL", "haric", D("20"))


# --- line_total ---------------------------------------------------------


def test_line_total_keeps_currency_and_vat():
    t = line_total(HARIC, 500)
    assert t == Price(D("600.00"), "TL", "haric", D("20"))


def test_line_total_is_exact_decimal():
    assert line_total(Price(D("0.10"), "TL", "dahil"), 3).amount == D("0.30")  # float'ta 0.30000000000000004


def test_line_total_fractional_quantity():
    assert line_total(HARIC, 2.5).amount == D("3.000")


@pytest.mark.parametrize("qty", [None, 0, -5, True, float("nan"), float("inf"), MAX_QUANTITY + 1])
def test_line_total_refuses_bad_quantity(qty):
    assert line_total(HARIC, qty) is None


def test_line_total_without_price():
    assert line_total(None, 10) is None


# --- grand_total --------------------------------------------------------


def test_grand_total_sums_same_basis():
    a, b = line_total(HARIC, 10), line_total(Price(D("0.30"), "TL", "haric", D("20")), 100)
    assert grand_total([a, b]).amount == D("42.00")


def test_grand_total_none_when_a_line_missing():
    assert grand_total([line_total(HARIC, 10), None]) is None


@pytest.mark.parametrize("other", [
    Price(D("1"), "USD", "haric", D("20")),
    Price(D("1"), "TL", "dahil", D("20")),
    Price(D("1"), "TL", "haric", D("10")),
    Price(D("1"), "TL", "haric", None),
])
def test_grand_total_none_when_basis_differs(other):
    assert grand_total([HARIC, other]) is None


def test_grand_total_needs_two_lines():
    assert grand_total([HARIC]) is None and grand_total([]) is None


# --- cevapta toplam -----------------------------------------------------


def test_reply_shows_total_with_price(profile, tpl, source):  # noqa: F811
    r = run(profile, tpl, source, [{**ITEM, "adet": "200"}], asked=[True])
    assert "Birim fiyat: 1,20 TL + %20 KDV." in r.text
    assert "200 adet için toplam: 240,00 TL + %20 KDV." in r.text
    assert r.facts["totals"] == ["240,00 TL + %20 KDV"]


def test_reply_no_total_without_quantity(profile, tpl, source):  # noqa: F811
    r = run(profile, tpl, source, [ITEM], asked=[True])
    assert "toplam" not in r.text.lower() and r.facts["totals"] == []


def test_reply_no_total_when_price_not_shown(profile, tpl, source):  # noqa: F811
    r = run(profile, tpl, source, [{**ITEM, "adet": "200"}])  # fiyat sorulmadı
    assert "toplam" not in r.text.lower() and r.facts["totals"] == []


def test_reply_no_total_when_price_display_off(profile, tpl, source):  # noqa: F811
    r = run(profile, tpl, source, [{**ITEM, "adet": "200"}], asked=[True],
            settings=ReplySettings("X", price_mode=PriceMode.NEVER))
    assert "toplam" not in r.text.lower()


def test_reply_no_total_when_catalog_stale(profile, tpl, source):  # noqa: F811
    r = run(profile, tpl, source, [{**ITEM, "adet": "200"}], asked=[True], today=date(2027, 2, 1))
    assert "toplam" not in r.text.lower() and r.facts["totals"] == []


def test_reply_grand_total_for_multiple_items(profile, tpl, source):  # noqa: F811
    items = [{"tur": "vida", "cap_mm": "2", "boy_mm": "10", "adet": "1000"},
             {"tur": "somun", "cap_mm": "6", "adet": "100"}]
    r = run(profile, tpl, source, items, asked=[True, True])
    assert "1.000 adet için toplam: 450,00 TL + %20 KDV." in r.text
    assert "100 adet için toplam: 30,00 TL + %20 KDV." in r.text
    assert "Genel toplam: 480,00 TL + %20 KDV." in r.text
    assert r.facts["totals"] == ["450,00 TL + %20 KDV", "30,00 TL + %20 KDV", "480,00 TL + %20 KDV"]


def test_reply_no_grand_total_if_one_item_has_no_total(profile, tpl, source):  # noqa: F811
    items = [{"tur": "vida", "cap_mm": "2", "boy_mm": "10", "adet": "1000"},
             {"tur": "somun", "cap_mm": "6"}]
    r = run(profile, tpl, source, items, asked=[True, True])
    assert "Genel toplam" not in r.text and "1.000 adet için toplam" in r.text


def test_polish_rejects_changed_total(profile, tpl, source):  # noqa: F811
    from posta.polish import verify

    r = run(profile, tpl, source, [{**ITEM, "adet": "200"}], asked=[True])
    assert verify(r, r.text, []) == []
    assert any("totals" in p for p in verify(r, r.text.replace("240,00", "230,00"), []))
