"""Cevap metninde kullanılan biçimlendirme yardımcıları (Türkçe yazım).

Tüm sayılar ve fiyatlar kodda biçimlendirilir; model hiçbir rakamı yazmaz. Biçim
tek yerde olduğu için sonradan yapılan rakam doğrulaması (4b) aynı biçimi arar.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

from .catalog import Price


def fmt_number(value: float | int | Decimal) -> str:
    """12.7 -> "12,7", 1250 -> "1.250", 0.45 -> "0,45". En çok 4 ondalık, sondaki sıfırlar atılır."""
    dec = Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP).normalize()
    text = format(dec, "f")
    whole, _, frac = text.partition(".")
    sign = "-" if whole.startswith("-") else ""
    whole = whole.lstrip("-")
    grouped = f"{int(whole):,}".replace(",", ".")
    return f"{sign}{grouped}" + (f",{frac}" if frac else "")


def fmt_amount(value: Decimal) -> str:
    """Para tutarı: her zaman iki ondalık. 0.45 -> "0,45", 1250.5 -> "1.250,50"."""
    q = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{q:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_price(price: Price) -> str:
    """Fiyat, para birimi ve KDV durumuyla birlikte yazılır; hiçbiri eksik bırakılmaz.

    haric, oransız:  "0,45 TL + KDV"      haric, oranlı: "0,45 TL + %20 KDV"
    dahil, oransız:  "0,45 TL KDV dahil"  dahil, oranlı: "0,45 TL (%20 KDV dahil)"
    """
    amount = f"{fmt_amount(price.amount)} {price.currency}"
    rate = f"%{fmt_number(price.vat_rate)} " if price.vat_rate is not None else ""
    if price.vat_status == "haric":
        return f"{amount} + {rate}KDV"
    return f"{amount} ({rate}KDV dahil)" if rate else f"{amount} KDV dahil"


def join_or(items: Iterable[str]) -> str:
    """["10", "12", "16"] -> "10, 12 veya 16"."""
    parts = [str(i) for i in items]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " veya " + parts[-1]
