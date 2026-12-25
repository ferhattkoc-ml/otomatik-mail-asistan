from decimal import Decimal

import pytest

from posta.catalog import Price
from posta.formatting import fmt_amount, fmt_number, fmt_price, join_or


@pytest.mark.parametrize(
    "value, expected",
    [(12.7, "12,7"), (1250, "1.250"), (0.45, "0,45"), (3.0, "3"), (1250000, "1.250.000"), (6.35, "6,35"),
     (9.525, "9,525"), (7.9375, "7,9375"), (0, "0"), (Decimal("20"), "20"), (1234.5, "1.234,5"),
     (0.1 + 0.2, "0,3"), (999, "999"), (1000, "1.000")],
)
def test_fmt_number(value, expected):
    assert fmt_number(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [(Decimal("0.45"), "0,45"), (Decimal("1250.5"), "1.250,50"), (Decimal("3"), "3,00"),
     (Decimal("0.005"), "0,01"), (Decimal("1234567.891"), "1.234.567,89"), (Decimal("0.1"), "0,10")],
)
def test_fmt_amount(value, expected):
    assert fmt_amount(value) == expected


@pytest.mark.parametrize(
    "price, expected",
    [
        (Price(Decimal("0.45"), "TL", "haric"), "0,45 TL + KDV"),
        (Price(Decimal("0.45"), "TL", "haric", Decimal("20")), "0,45 TL + %20 KDV"),
        (Price(Decimal("1.2"), "TL", "dahil"), "1,20 TL KDV dahil"),
        (Price(Decimal("1.2"), "TL", "dahil", Decimal("20")), "1,20 TL (%20 KDV dahil)"),
        (Price(Decimal("1250"), "USD", "haric", Decimal("10.5")), "1.250,00 USD + %10,5 KDV"),
    ],
)
def test_fmt_price_always_has_currency_and_vat(price, expected):
    assert fmt_price(price) == expected


@pytest.mark.parametrize(
    "items, expected",
    [([], ""), (["10"], "10"), (["10", "12"], "10 veya 12"), (["10", "12", "16"], "10, 12 veya 16")],
)
def test_join_or(items, expected):
    assert join_or(items) == expected
