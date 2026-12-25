"""Toplam hesaplama (adet x birim fiyat). Hesap YALNIZ kodda yapılır, model hesap yapmaz.

Kurallar:
- Birim fiyatın para birimi ve KDV durumu (dahil/hariç, oran) toplamda aynen korunur:
  "1,20 TL + %20 KDV" x 500 = "600,00 TL + %20 KDV". KDV eklenip çıkarılmaz; katalogda
  yazmayanı uydurmayız.
- Genel toplam yalnız tüm kalemlerin para birimi, KDV durumu ve oranı aynıysa verilir.
  Karışık olanları toplamak yanıltıcı olacağından kalem toplamları ayrı kalır.
- Adet pozitif ve makul büyüklükte olmalıdır; aksi halde toplam verilmez (None).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Iterable

from .catalog import Price

MAX_QUANTITY = Decimal("100000000")


def to_decimal(value: float | int | Decimal | str) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def line_total(price: Price | None, quantity: float | int | Decimal | None) -> Price | None:
    """Kalem toplamı: aynı para birimi ve KDV bilgisiyle yeni bir `Price`. Hesaplanamazsa None."""
    if price is None or quantity is None or isinstance(quantity, bool):
        return None
    qty = to_decimal(quantity)
    if qty is None or not qty.is_finite() or qty <= 0 or qty > MAX_QUANTITY:
        return None
    return Price(price.amount * qty, price.currency, price.vat_status, price.vat_rate)


def grand_total(totals: Iterable[Price | None]) -> Price | None:
    """Kalem toplamlarının toplamı. Boş, eksik kalemli veya karışık KDV/para birimli ise None."""
    items = list(totals)
    if len(items) < 2 or any(t is None for t in items):
        return None
    first = items[0]
    assert first is not None
    for t in items:
        assert t is not None
        if (t.currency, t.vat_status, t.vat_rate) != (first.currency, first.vat_status, first.vat_rate):
            return None
    return Price(sum((t.amount for t in items if t), Decimal(0)),
                 first.currency, first.vat_status, first.vat_rate)
