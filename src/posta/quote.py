"""Teklif taslağı (Aşama 5): talep kartından müşteriye gidecek teklif metnini KODLA kurar.

- Fiyat, adet ve toplamlar katalogdan o anda yeniden okunur ve `totals.py` ile hesaplanır; model hesap yapmaz, kartta saklanan eski
  metin kullanılmaz. Karttaki fiyat güncel fiyattan farklıysa uyarı olarak gösterilir.
- Hep ya da hiç: çözülmemiş kalem, katalogda bulunamayan kod, fiyatsız ürün, eski katalog ya da geçersiz adet varsa teklif KURULMAZ
  (`problems` dolu döner); eksik teklif müşteriye gitmez.
- Metin tamamen şablondan gelir. Teklif her zaman taslak olarak onaya düşer, kendiliğinden gitmez.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from .catalog import Price
from .compose import _assemble, usable_name
from .customer_prices import resolve as resolve_price
from .formatting import fmt_number, fmt_price
from .profile import Profile
from .templates import Templates
from .totals import MAX_QUANTITY, grand_total, line_total

QUOTE_VALIDITY_DAYS = 7
MARKER = "teklif taslağı"          # taslağın nedenler listesindeki işareti; onaylanınca talep "teklif verildi" olur


@dataclass
class QuoteLine:
    description: str
    code: str
    quantity: Decimal
    unit_price: Price
    total: Price


@dataclass
class Quote:
    lines: list[QuoteLine] = field(default_factory=list)
    grand_total: Price | None = None
    text: str = ""
    problems: list[str] = field(default_factory=list)   # doluysa teklif kurulamadı
    warnings: list[str] = field(default_factory=list)   # teklif kuruldu ama insan bakmalı

    @property
    def ok(self) -> bool:
        return not self.problems and bool(self.lines)

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok, "text": self.text, "problems": self.problems, "warnings": self.warnings,
            "grand_total": fmt_price(self.grand_total) if self.grand_total else None,
            "lines": [{"description": ln.description, "code": ln.code, "quantity": fmt_number(ln.quantity),
                       "unit_price": fmt_price(ln.unit_price), "total": fmt_price(ln.total)} for ln in self.lines],
        }


def _items(catalog) -> dict[str, object]:
    getter = getattr(catalog, "items", None) or getattr(catalog, "all_items", None)
    return {i.code: i for i in getter()} if callable(getter) else {}


def prepare(request: dict, catalog, profile: Profile, templates: Templates, *, company: str, today: date,
            validity_days: int = QUOTE_VALIDITY_DAYS, prices=None) -> Quote:
    from .compose import describe

    quote = Quote()
    stored = request.get("lines") or []
    if not stored:
        quote.problems.append("talepte kalem yok")
        return quote
    if catalog.is_stale(today, profile.max_catalog_age_days):
        quote.problems.append("katalog güncel değil: önce kataloğu güncelleyin ya da \"kontrol edildi\" olarak işaretleyin")
        return quote
    by_code = _items(catalog)
    customer = None
    if request.get("price_customer") is not None:  # talep, doğrulanmış göndericiye özel fiyatla kurulmuştu; tanım güncel haliyle okunur
        customer = prices.get(int(request["price_customer"])) if prices is not None else None
        if customer is None:
            quote.warnings.append("müşteriye özel fiyat tanımı artık yok: liste fiyatı kullanıldı")
    special_used = False
    for n, line in enumerate(stored, start=1):
        label = f"{n}. kalem"
        if not line.get("resolved") or not line.get("code"):
            quote.problems.append(f"{label} çözülmemiş: {line.get('description') or 'belirsiz ürün'}")
            continue
        item = by_code.get(str(line["code"]))
        if item is None:
            quote.problems.append(f"{label}: {line['code']} kodu artık katalogda yok")
            continue
        try:
            qty = Decimal(str(line.get("quantity_value")))
        except (InvalidOperation, ValueError):
            quote.problems.append(f"{label}: adet okunamadı (talebi yeniden oluşturun veya adedi kontrol edin)")
            continue
        if not qty.is_finite() or qty <= 0 or qty > MAX_QUANTITY:
            quote.problems.append(f"{label}: adet geçersiz")
            continue
        unit, special = resolve_price(customer, item)
        if unit is None:
            quote.problems.append(f"{label}: {item.code} için katalogda geçerli fiyat yok")
            continue
        special_used = special_used or special
        total = line_total(unit, qty)
        if total is None:
            quote.problems.append(f"{label}: toplam hesaplanamadı")
            continue
        if line.get("unit_price") and line["unit_price"] != fmt_price(unit):
            quote.warnings.append(f"{label}: karttaki fiyat ({line['unit_price']}) güncel fiyattan farklıydı; güncel fiyat kullanıldı")
        if item.stock is not None and item.stock < float(qty):
            quote.warnings.append(f"{label}: stok yetersiz görünüyor ({fmt_number(item.stock)} adet var)")
        quote.lines.append(QuoteLine(describe(profile, dict(item.values)), item.code, qty, unit, total))
    if quote.problems:
        quote.lines, quote.warnings = [], []
        return quote
    quote.grand_total = grand_total([ln.total for ln in quote.lines])
    if len(quote.lines) > 1 and quote.grand_total is None:
        quote.warnings.append("kalemlerin para birimi veya KDV durumu farklı: genel toplam yazılmadı")
    contact = request.get("contact") or {}
    blocks = [templates.render("teklif_giris")]
    blocks += [templates.render("teklif_kalem", sira=i, aciklama=ln.description, kod=ln.code, miktar=fmt_number(ln.quantity),
                                fiyat=fmt_price(ln.unit_price), toplam=fmt_price(ln.total))
               for i, ln in enumerate(quote.lines, start=1)]
    if quote.grand_total is not None:
        blocks.append(templates.render("genel_toplam", toplam=fmt_price(quote.grand_total)))
    if special_used:
        blocks.append(templates.render("teklif_ozel_fiyat"))
    blocks.append(templates.render("teklif_gecerlilik", gun=validity_days))
    blocks.append(templates.render("teklif_onay"))
    name = usable_name(contact.get("name"))
    greeting = templates.render("selam_adli", ad=name) if name else templates.render("selam_adsiz")
    quote.text = _assemble(greeting, ["\n".join(blocks[:1 + len(quote.lines)]), *blocks[1 + len(quote.lines):]],
                           templates.render("kapanis", firma_adi=company))
    return quote
