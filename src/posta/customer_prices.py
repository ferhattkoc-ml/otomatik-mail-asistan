"""Müşteriye özel fiyat (Aşama 6): firma panelden müşteri tanımlar, asistan YALNIZ tanımlı fiyatı söyler.

- Bir müşteri tanımı: ad (yalnız panelde görünür), eşleşme listesi (tam adres ya da `@alanadi.com`), isteğe bağlı iskonto yüzdesi ve
  isteğe bağlı ürün koduna göre özel fiyatlar. Ürüne özel fiyat iskontodan önce gelir; ikisi de yoksa liste fiyatı.
- Pazarlık, "indirim yaparız" sözü ya da hesaplanmamış fiyat YOKTUR. Fiyat kodla bulunur ve iki ondalığa YUVARLANIR; böylece cevapta
  görünen birim fiyatla adet toplamı birbirini tutar.
- Güvenlik: bu modül yalnız eşleştirir. Gönderen doğrulaması (SPF/DKIM/DMARC) geçmediyse çağıran özel fiyatı HİÇ kullanmaz
  (bkz. `pipeline.py`); ücretsiz posta alanları (gmail.com vb.) alan adı eşleşmesiyle tanımlanamaz.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .catalog import Item, Price
from .db import epoch, transaction

FREE_MAIL = frozenset({
    "gmail.com", "googlemail.com", "hotmail.com", "hotmail.com.tr", "outlook.com", "outlook.com.tr", "live.com", "msn.com", "yahoo.com",
    "yahoo.com.tr", "icloud.com", "me.com", "mac.com", "yandex.com", "yandex.com.tr", "yandex.ru", "proton.me", "protonmail.com", "aol.com",
    "gmx.com", "mail.com", "mynet.com", "ttmail.com",
})
MAX_DISCOUNT = Decimal("90")
MAX_PRICE = Decimal("1000000000")
MAX_MATCHES = 50
MAX_PRICES = 5000
MAX_NAME = 80

_ADDRESS = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9\-]+(\.[a-z0-9\-]+)+$")
_DOMAIN = re.compile(r"^@[a-z0-9\-]+(\.[a-z0-9\-]+)+$")
_NUMBER = re.compile(r"^\d+([.,]\d{1,2})?$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS customer_price (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    matches TEXT NOT NULL,
    discount TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS customer_price_item (
    customer_id INTEGER NOT NULL REFERENCES customer_price(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    amount TEXT NOT NULL,
    PRIMARY KEY (customer_id, code)
);
"""


class PriceError(ValueError):
    """Tanım geçersiz; mesaj yöneticiye gösterilir (müşteri verisi içermez)."""


@dataclass(frozen=True)
class Customer:
    id: int
    name: str
    matches: tuple[str, ...]
    discount: Decimal | None
    prices: dict[str, Decimal]

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id, "name": self.name, "matches": list(self.matches),
            "discount": format(self.discount, "f") if self.discount is not None else "",
            "prices_text": "\n".join(f"{code};{format(amount, 'f').replace('.', ',')}" for code, amount in sorted(self.prices.items())),
            "price_count": len(self.prices),
        }


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_discount(text: str | None) -> Decimal | None:
    raw = (text or "").strip().replace(",", ".").rstrip("%").strip()
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise PriceError("iskonto bir sayı olmalı (örn. 10 ya da 7,5)") from None
    if not value.is_finite() or value <= 0 or value > MAX_DISCOUNT or value.as_tuple().exponent < -2:  # type: ignore[operator]
        raise PriceError(f"iskonto 0'dan büyük ve en çok %{MAX_DISCOUNT} olmalı, en çok iki ondalık")
    return value


def parse_prices(text: str, known_codes: set[str] | None) -> dict[str, Decimal]:
    """Satır başına `KOD;fiyat` (iki ondalıklı, virgül ya da nokta). Hatada satır numarası verir."""
    out: dict[str, Decimal] = {}
    for n, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        code, sep, amount = (p.strip() for p in line.partition(";"))
        if not sep or not code or not _NUMBER.match(amount):
            raise PriceError(f"satır {n}: \"KOD;fiyat\" biçiminde olmalı (örn. V-0210;0,40)")
        if known_codes is not None and code not in known_codes:
            raise PriceError(f"satır {n}: katalogda böyle bir ürün kodu yok")
        value = Decimal(amount.replace(",", "."))
        if value <= 0 or value > MAX_PRICE:
            raise PriceError(f"satır {n}: fiyat sıfırdan büyük olmalı")
        if code in out:
            raise PriceError(f"satır {n}: bu ürün kodu iki kez yazılmış")
        out[code] = value
        if len(out) > MAX_PRICES:
            raise PriceError(f"en çok {MAX_PRICES} özel fiyat tanımlanabilir")
    return out


def normalize_matches(values: list[str]) -> tuple[str, ...]:
    out: list[str] = []
    for raw in values:
        v = raw.strip().lower()
        if not v:
            continue
        if _DOMAIN.match(v):
            if v[1:] in FREE_MAIL:
                raise PriceError(f"{v} herkese açık bir posta alanı; alan adıyla değil, tek tek adresle tanımlayın")
        elif not _ADDRESS.match(v):
            raise PriceError(f"geçersiz eşleşme: {raw.strip()[:60]!r} (tam adres ya da @alanadi.com yazın)")
        if v not in out:
            out.append(v)
    if not out:
        raise PriceError("en az bir e-posta adresi ya da @alanadi.com yazın")
    if len(out) > MAX_MATCHES:
        raise PriceError(f"en çok {MAX_MATCHES} eşleşme tanımlanabilir")
    return tuple(out)


class CustomerPrices:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(SCHEMA)

    # --- okuma -----------------------------------------------------------------------------------------------------

    def _load(self, row: sqlite3.Row) -> Customer:
        items = self.conn.execute("SELECT code, amount FROM customer_price_item WHERE customer_id=?", (row["id"],)).fetchall()
        return Customer(row["id"], row["name"], tuple(json.loads(row["matches"])),
                        Decimal(row["discount"]) if row["discount"] else None, {i["code"]: Decimal(i["amount"]) for i in items})

    def list(self) -> list[Customer]:
        return [self._load(r) for r in self.conn.execute("SELECT * FROM customer_price ORDER BY name COLLATE NOCASE, id").fetchall()]

    def get(self, customer_id: int) -> Customer | None:
        row = self.conn.execute("SELECT * FROM customer_price WHERE id=?", (customer_id,)).fetchone()
        return self._load(row) if row else None

    def match(self, sender: str) -> Customer | None:
        """Gönderene uyan tanım: tam adres alan adından önce gelir. Eşleşmeler tanımlar arasında benzersizdir."""
        address = sender.strip().lower()
        if not _ADDRESS.match(address):
            return None
        domain = "@" + address.split("@", 1)[1]
        for key in (address, domain):
            for c in self.list():
                if key in c.matches:
                    return c
        return None

    # --- yazma -----------------------------------------------------------------------------------------------------

    def save(self, customer_id: int | None, *, name: str, matches: list[str], discount: str | None, prices_text: str,
             known_codes: set[str] | None, now) -> Customer:
        if customer_id is not None and self.get(customer_id) is None:
            raise KeyError(customer_id)
        name = " ".join(name.split())
        if not name or len(name) > MAX_NAME:
            raise PriceError(f"ad boş olamaz ve en çok {MAX_NAME} karakter olmalı")
        normalized = normalize_matches(matches)
        disc = parse_discount(discount)
        prices = parse_prices(prices_text, known_codes)
        if disc is None and not prices:
            raise PriceError("iskonto yüzdesi ya da en az bir özel fiyat tanımlayın")
        for other in self.list():
            if other.id == customer_id:
                continue
            clash = sorted(set(other.matches) & set(normalized))
            if clash:
                raise PriceError(f"{clash[0]} zaten başka bir müşteri tanımında var")
        t = epoch(now)
        with transaction(self.conn) as c:
            if customer_id is None:
                cur = c.execute("INSERT INTO customer_price(name, matches, discount, created_at, updated_at) VALUES (?,?,?,?,?)",
                                (name, json.dumps(list(normalized)), format(disc, "f") if disc is not None else "", t, t))
                customer_id = int(cur.lastrowid)
            else:
                cur = c.execute("UPDATE customer_price SET name=?, matches=?, discount=?, updated_at=? WHERE id=?",
                                (name, json.dumps(list(normalized)), format(disc, "f") if disc is not None else "", t, customer_id))
                if not cur.rowcount:
                    raise KeyError(customer_id)
                c.execute("DELETE FROM customer_price_item WHERE customer_id=?", (customer_id,))
            c.executemany("INSERT INTO customer_price_item(customer_id, code, amount) VALUES (?,?,?)",
                          [(customer_id, code, format(amount, "f")) for code, amount in prices.items()])
        found = self.get(customer_id)
        assert found is not None
        return found

    def delete(self, customer_id: int) -> bool:
        with transaction(self.conn) as c:
            c.execute("DELETE FROM customer_price_item WHERE customer_id=?", (customer_id,))
            return bool(c.execute("DELETE FROM customer_price WHERE id=?", (customer_id,)).rowcount)


def resolve(customer: Customer | None, item: Item) -> tuple[Price | None, bool]:
    """(kullanılacak fiyat, müşteriye özel mi). Liste fiyatı yoksa özel fiyat da yok: önce liste fiyatının para birimi ve KDV bilgisi gerekir."""
    base = item.price
    if base is None or customer is None:
        return base, False
    special = customer.prices.get(item.code)
    if special is not None:
        price = Price(_money(special), base.currency, base.vat_status, base.vat_rate)
    elif customer.discount is not None:
        price = Price(_money(base.amount * (Decimal(100) - customer.discount) / Decimal(100)), base.currency, base.vat_status, base.vat_rate)
    else:
        return base, False
    return (price, True) if price.amount != _money(base.amount) else (base, False)
