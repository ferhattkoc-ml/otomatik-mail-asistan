"""Talep verisi: insanın panelde göreceği "talep kartı" için tek kaynak.

Bir görüşme `REQUEST_READY` aşamasına gelince (teklif niyeti + tam iletişim bilgisi +
belli kalemler) bu veri üretilir. Müşteriye giden cevaptan ayrıdır: fiyat gösterimi
kapalı olsa bile kart, katalog güncelse birim fiyat ve toplamı içerir; çünkü karttaki
bilgi müşteriye değil satış ekibine gidiyor. Katalog eskiyse fiyat/stok HİÇ yazılmaz.

Toplamlar `totals.py` ile kodda hesaplanır. Çözülemeyen kalemler (katalogda yok, özdeş
kayıt, eksik bilgi) kartta "çözülmedi" olarak durur; insan bunlara bakar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum

from .catalog import Price
from .compose import describe
from .conversation import ContactInfo, Conversation, Stage
from .formatting import fmt_number, fmt_price
from .profile import Profile
from .query import ItemResult, ItemStatus, QueryResult
from .totals import grand_total, line_total, to_decimal


class RequestStatus(str, Enum):
    NEW = "yeni"
    CALLED = "arandi"
    QUOTED = "teklif_verildi"
    ORDERED = "siparis_onaylandi"
    CLOSED = "kapandi"


@dataclass(frozen=True)
class RequestLine:
    description: str
    code: str | None = None            # çözülemeyen kalemde None
    quantity: Decimal | None = None
    in_stock: bool | None = None       # stok yeterli mi (bilinmiyorsa None)
    unit_price: Price | None = None
    total: Price | None = None
    resolved: bool = True
    note: str = ""                     # çözülemeyen kalem için neden


@dataclass
class Request:
    key: str                           # görüşme anahtarı
    contact: ContactInfo
    lines: list[RequestLine]
    grand_total: Price | None
    created: date
    status: RequestStatus = RequestStatus.NEW
    catalog_stale: bool = False
    notes: list[str] = field(default_factory=list)
    price_customer: int | None = None   # özel fiyat uygulanan müşteri tanımı (gönderen doğrulanmıştı); yoksa liste fiyatı

    @property
    def unresolved(self) -> int:
        return sum(1 for line in self.lines if not line.resolved)

    def as_dict(self) -> dict[str, object]:
        """Panel/API için düz sözlük; tutarlar müşteriye yazılan biçimle aynıdır."""
        return {
            "key": self.key,
            "status": self.status.value,
            "created": self.created.isoformat(),
            "contact": {
                "email": self.contact.email, "name": self.contact.name,
                "phone": self.contact.phone, "company": self.contact.company,
            },
            "lines": [
                {
                    "description": ln.description,
                    "code": ln.code,
                    "quantity": fmt_number(ln.quantity) if ln.quantity is not None else None,
                    "quantity_value": str(ln.quantity) if ln.quantity is not None else None,  # teklif hesabı için ham sayı
                    "in_stock": ln.in_stock,
                    "unit_price": fmt_price(ln.unit_price) if ln.unit_price else None,
                    "total": fmt_price(ln.total) if ln.total else None,
                    "resolved": ln.resolved,
                    "note": ln.note,
                }
                for ln in self.lines
            ],
            "grand_total": fmt_price(self.grand_total) if self.grand_total else None,
            "catalog_stale": self.catalog_stale,
            "notes": list(self.notes),
            "price_customer": self.price_customer,
        }


_UNRESOLVED_NOTE = {
    ItemStatus.NONE: "katalogda eşleşme yok",
    ItemStatus.MULTIPLE: "özdeş birden fazla kayıt var",
    ItemStatus.NEEDS_INFO: "müşteriden bilgi bekleniyor",
}


def _request_description(profile: Profile, result: ItemResult) -> str:
    values = {n: norm.value for n, norm in result.normalized.items()
              if norm.ok and profile.field(n).in_catalog}
    return describe(profile, values) or "belirtilmemiş ürün"


def _build_line(profile: Profile, result: ItemResult, stale: bool, price_for=None) -> RequestLine:
    if result.status is not ItemStatus.MATCH or result.match is None:
        return RequestLine(
            description=_request_description(profile, result),
            quantity=to_decimal(result.quantity) if result.quantity is not None else None,
            resolved=False, note=_UNRESOLVED_NOTE.get(result.status, "çözülemedi"),
        )
    item = result.match
    qty = to_decimal(result.quantity) if result.quantity is not None else None
    price = None if stale else (price_for(item)[0] if price_for else item.price)
    return RequestLine(
        description=describe(profile, dict(item.values)),
        code=item.code,
        quantity=qty,
        in_stock=None if stale else result.enough,
        unit_price=price,
        total=line_total(price, qty),
    )


def build_request(
    profile: Profile,
    conversation: Conversation,
    result: QueryResult,
    *,
    today: date,
    catalog_stale: bool = False,
    price_for=None,
    price_customer: int | None = None,
) -> Request | None:
    """Talep hazırsa kartı üretir, değilse None. Kalem yoksa (taşma dahil) da None."""
    if conversation.stage is not Stage.REQUEST_READY:
        return None
    if result.overflow or not result.items:
        return None
    lines = [_build_line(profile, r, catalog_stale, price_for) for r in result.items]
    notes: list[str] = []
    if catalog_stale:
        notes.append("katalog güncel değil: fiyat ve stok yazılmadı")
    if any(not ln.resolved for ln in lines):
        notes.append("çözülmemiş kalem var: insan incelemeli")
    return Request(
        key=conversation.key,
        contact=ContactInfo(**vars(conversation.contact)),
        lines=lines,
        grand_total=grand_total([ln.total for ln in lines]),
        created=today,
        catalog_stale=catalog_stale,
        notes=notes,
        price_customer=price_customer,
    )
