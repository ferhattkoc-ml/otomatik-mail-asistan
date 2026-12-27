"""Katman 4: Şablonlu cevap.

Sorgu sonucundan müşteriye gidecek cevap metnini YALNIZ şablonlardan kurar. Model
burada yoktur; her rakam, kod ve fiyat katalogdan gelir ve kodda biçimlenir.

Sistemin amacı hiçbir mailin insan beklemeden kalmamasıdır. Bu yüzden cevap HER ZAMAN
otomatik gönderilebilir metin üretir. Bilmediğimiz yerde uydurmak yerine müşteriye
açıkça söyleriz ve iletişim bilgisi isteriz ("çözüm uzmanlarımız sizinle iletişime
geçecektir"). Kodda bilinen kısım cevaplanır, bilinmeyen kısım uzmana aktarılır.

Cevapla birlikte iki şey döner:
- `facts`: metne yazılan kod, miktar, stok ve fiyat dizgeleri. Üslup cilasından
  sonra (4b) cilalı metnin bunları aynen koruduğu bu listeye bakılarak doğrulanır.
- `mode` ve `reasons`: AUTO_ELIGIBLE = cevap tek başına yeterli; HANDOFF = cevap
  gider AMA görüşme ayrıca insana (panele) düşer, çünkü bir kısmı bilinemedi.
  `reasons` panelde "neden insana düştü" bilgisidir. Günlük tavan, hız sınırı,
  niyet izin listesi gibi dış koşulları 6.2 ekler; taslak istenirse oradan seçilir.

Karar tablosu:
- Net eşleşme, eksik bilgi sorusu: AUTO_ELIGIBLE.
- Katalogda yok, fiyat soruldu ama yok/gösterim kapalı, özdeş kayıtlar, katalog eski,
  kalem sayısı tavanı, kalem çıkarılamadı: cevap gider + uzmana yönlendirme + HANDOFF.
- Katalog eskiyse stok ve fiyat HİÇ söylenmez (eski veriyi gerçek diye sunmayız).
- Yakın seçenek önerisi varsayılan KAPALI (`near_options`), açılırsa "yakın seçenek"
  etiketiyle yazılır.
- Stok bilinmiyorsa "stokta" denmez.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Sequence

from .catalog import Item, Price
from .catalog_source import CatalogSource
from .formatting import fmt_number, fmt_price, join_or
from .profile import Profile
from .query import ItemResult, ItemStatus, QueryResult, Question
from .templates import Templates
from .totals import grand_total, line_total


class PriceMode(str, Enum):
    AUTO = "otomatik"      # yalnız müşteri sorduysa
    ALWAYS = "her_zaman"
    NEVER = "hic"


class StockDisplay(str, Enum):
    EXACT = "kesin"    # "stokumuzda 36 adet bulunuyor"
    BAND = "bant"      # var / sınırlı / yok; sayı söylenmez
    NONE = "soyleme"   # stokta var/yok söylenmez; yok ise uzmana aktarılır


class ReplyMode(str, Enum):
    AUTO_ELIGIBLE = "auto_eligible"  # cevap tek başına yeterli
    HANDOFF = "handoff"              # cevap gider, görüşme ayrıca insana (panele) düşer


@dataclass(frozen=True)
class ReplySettings:
    company_name: str
    price_mode: PriceMode = PriceMode.AUTO
    disclaimer: bool = True  # fiyat/stok içeren cevaplara "bağlayıcı değildir" cümlesi
    near_options: bool = False  # bulunamayan kalem için "yakın seçenek" öner (varsayılan kapalı)
    stock_display: StockDisplay = StockDisplay.EXACT
    low_stock: float = 10  # bant gösteriminde bu miktar ve altı "sınırlı sayıda" sayılır

    def __post_init__(self) -> None:
        if not self.company_name.strip():
            raise ValueError("company_name boş olamaz")


@dataclass
class Reply:
    text: str
    mode: ReplyMode
    reasons: list[str] = field(default_factory=list)
    facts: dict[str, list[str]] = field(
        default_factory=lambda: {"codes": [], "quantities": [], "stocks": [], "prices": [], "totals": []}
    )


# --- yardımcılar --------------------------------------------------------


def usable_name(name: str | None) -> str | None:
    """Selamda kullanılacak ad. E-posta, rakam veya bağlantı içeren görünen adlar kullanılmaz."""
    if not name:
        return None
    clean = re.sub(r"\s+", " ", name).strip().strip("\"'")
    if not (2 <= len(clean) <= 60):
        return None
    if re.search(r"[@\d<>/\\:;{}\[\]|]", clean) or "http" in clean.lower() or "www." in clean.lower():
        return None
    return clean


def describe(profile: Profile, values: dict[str, object]) -> str:
    """Kaydın kısa tarifi, profildeki `gosterim` kalıplarıyla: "vida 3 mm x 16 mm paslanmaz"."""
    parts: list[str] = []
    for spec in profile.fields:
        if not spec.in_catalog:
            continue
        value = values.get(spec.name)
        if value is None or value == "":
            continue
        text = fmt_number(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)
        parts.append(spec.display.replace("{}", text, 1))
    return " ".join(parts)


def _describe_item(profile: Profile, item: Item) -> str:
    return describe(profile, dict(item.values))


def _describe_request(profile: Profile, result: ItemResult) -> str:
    values = {
        name: norm.value
        for name, norm in result.normalized.items()
        if norm.ok and profile.field(name).in_catalog
    }
    return describe(profile, values)


def _empty_facts() -> dict[str, list[str]]:
    return {"codes": [], "quantities": [], "stocks": [], "prices": [], "totals": []}


class _Builder:
    def __init__(self, profile: Profile, templates: Templates, settings: ReplySettings, price_for=None) -> None:
        self.p, self.t, self.s = profile, templates, settings
        self.price_for = price_for  # (Item) -> (Price | None, müşteriye özel mi); yoksa liste fiyatı
        self.facts = _empty_facts()
        self.reasons: list[str] = []
        self.expert = False  # uzmana aktarılan bir kısım var mı
        self.states_fact = False  # stok veya fiyat bilgisi verildi mi (ibare için)
        self.stale = False
        self.stock_stale = False  # stok kaynağı eski: stok sayısı söylenmez
        self.last_total: Price | None = None  # son işlenen kalemin toplamı

    def _add(self, kind: str, value: str) -> None:
        if value not in self.facts[kind]:
            self.facts[kind].append(value)

    def question_line(self, q: Question) -> str:
        if q.options:
            return self.t.render("soru_secenekli", soru=q.text, secenekler=join_or(q.options))
        return self.t.render("soru", soru=q.text)

    def item_lines(self, result: ItemResult, asked_price: bool) -> list[str]:
        lines: list[str] = []
        self.last_total = None
        if result.status is ItemStatus.NEEDS_INFO:
            return [self.question_line(q) for q in result.questions]

        if result.status is ItemStatus.NONE:
            desc = _describe_request(self.p, result) or self.t.render("aciklama_yok")
            self.expert = True
            self.reasons.append("katalogda eşleşme yok")
            if self.stale:  # eski katalogla "yok" demeyiz
                self.reasons.append("katalog güncel değil")
                lines.append(self.t.render("kalem_uzmana", aciklama=desc))
                return lines
            lines.append(self.t.render("kalem_bulunamadi", aciklama=desc))
            if result.near and self.s.near_options:
                lines.append(self.t.render("yakin_secenekler_baslik"))
                for option in result.near:
                    lines.append(self.t.render(
                        "yakin_secenek", aciklama=_describe_item(self.p, option.item), kod=option.item.code))
                    self._add("codes", option.item.code)
                self.reasons.append("yakın seçenek önerildi")
            return lines

        if result.status is ItemStatus.MULTIPLE:
            self.expert = True
            self.reasons.append("özdeş birden fazla kayıt var")
            desc = _describe_request(self.p, result) or self.t.render("aciklama_yok")
            lines.append(self.t.render("kalem_uzmana", aciklama=desc))
            return lines

        item = result.match
        assert item is not None
        desc = _describe_item(self.p, item)
        if self.stale:
            self.expert = True
            self.reasons.append("katalog güncel değil")
            lines.append(self.t.render("bilgi_uzmana", aciklama=desc))
            return lines
        self._add("codes", item.code)
        stock, qty = result.available, result.quantity
        if stock is None and self.stock_stale and self.p.stock_field:
            lines.append(self.t.render("stok_teyit", aciklama=desc, kod=item.code))
            self.expert = True
            self.reasons.append("stok bilgisi güncel değil")
        elif stock is None:
            lines.append(self.t.render("kalem_kayitli", aciklama=desc, kod=item.code))
        elif stock <= 0 and self.s.stock_display is StockDisplay.NONE:
            # stok gösterimi kapalı: "yok" demeyiz ama "var" da demeyiz; müşteri bilgilendirilir ve görüşme insana düşer
            lines.append(self.t.render("stok_teyit", aciklama=desc, kod=item.code))
            self.expert = True
            self.reasons.append("stok gösterimi kapalı; ürün stokta görünmüyor")
        elif stock <= 0:
            lines.append(self.t.render("kalem_stok_yok", aciklama=desc, kod=item.code))
            self.states_fact = True
        elif self.s.stock_display is StockDisplay.NONE:
            lines.append(self.t.render("kalem_kayitli", aciklama=desc, kod=item.code))
        elif qty is None:
            low = self.s.stock_display is StockDisplay.BAND and stock <= self.s.low_stock
            lines.append(self.t.render("kalem_stok_az" if low else "kalem_stokta", aciklama=desc, kod=item.code))
            self.states_fact = True
        elif result.enough:
            lines.append(self.t.render("kalem_stok_yeterli", aciklama=desc, kod=item.code, miktar=fmt_number(qty)))
            self._add("quantities", fmt_number(qty))
            self.states_fact = True
        elif self.s.stock_display is StockDisplay.BAND:
            # stok sayısı söylenmez; müşteriye dönüş vaat edildiği için görüşme insana düşer
            lines.append(self.t.render("kalem_stok_yetersiz_bant", aciklama=desc, kod=item.code, miktar=fmt_number(qty)))
            self._add("quantities", fmt_number(qty))
            self.expert = True
            self.reasons.append("talep stoktan fazla (stok sayısı gösterilmiyor)")
            self.states_fact = True
        else:
            lines.append(self.t.render(
                "kalem_stok_yetersiz", aciklama=desc, kod=item.code, miktar=fmt_number(qty), stok=fmt_number(stock)))
            self._add("quantities", fmt_number(qty))
            self._add("stocks", fmt_number(stock))
            self.states_fact = True

        mode = self.s.price_mode
        wants_price = mode is PriceMode.ALWAYS or (mode is PriceMode.AUTO and asked_price)
        if wants_price:
            price, special = self.price_for(item) if self.price_for else (item.price, False)
            if price is not None:
                text = fmt_price(price)
                lines.append(self.t.render("fiyat_ozel" if special else "fiyat", fiyat=text))
                self._add("prices", text)
                self.states_fact = True
                total = line_total(price, qty)
                if total is not None:
                    total_text = fmt_price(total)
                    lines.append(self.t.render("toplam", miktar=fmt_number(qty), toplam=total_text))
                    self._add("quantities", fmt_number(qty))
                    self._add("totals", total_text)
                    self.last_total = total
            else:
                lines.append(self.t.render("fiyat_uzmana", aciklama=desc))
                self.expert = True
                self.reasons.append(f"{item.code} için katalogda kullanılabilir fiyat yok")
        elif asked_price:  # müşteri sordu ama gösterim kapalı
            lines.append(self.t.render("fiyat_uzmana", aciklama=desc))
            self.expert = True
            self.reasons.append("müşteri fiyat sordu, fiyat gösterimi kapalı")
        return lines


def _greeting(t: Templates, name: str | None) -> str:
    clean = usable_name(name)
    return t.render("selam_adli", ad=clean) if clean else t.render("selam_adsiz")


_UPPER = str.maketrans({"i": "İ", "ı": "I"})


def sentence_case(text: str) -> str:
    """Her satırın ilk harfini Türkçe kurallarıyla büyütür (i -> İ, ı -> I). Açıklama şablonların
    başına gelince cümle küçük harfle başlamasın diye; kodlar ve sayılar etkilenmez."""
    out = []
    for line in text.split("\n"):
        if line and line[0].isalpha() and line[0].islower():
            line = line[0].translate(_UPPER).upper() + line[1:]
        out.append(line)
    return "\n".join(out)


def _assemble(greeting: str, blocks: list[str], closing: str) -> str:
    return "\n\n".join([greeting, *[sentence_case(b) for b in blocks if b], closing])


def contact_request_line(templates: Templates, missing: Sequence[str]) -> str:
    """Eksik iletişim bilgisini isteyen tek cümle; `missing`: "name", "phone". Boşsa boş döner."""
    parts = [templates.render("iletisim_ad") for m in missing if m == "name"]
    parts += [templates.render("iletisim_telefon") for m in missing if m == "phone"]
    return templates.render("iletisim_iste", eksik=" ve ".join(parts)) if parts else ""


def compose_reply(
    profile: Profile,
    templates: Templates,
    source: CatalogSource,
    result: QueryResult,
    *,
    settings: ReplySettings,
    today: date,
    customer_name: str | None = None,
    asked_price: Sequence[bool] = (),
    contact_missing: Sequence[str] = (),
    info_blocks: Sequence[str] = (),
    price_for=None,
) -> Reply:
    """Sorgu sonucundan cevabı kurar. `price_for`: müşteriye özel fiyat çözücü (yoksa liste fiyatı). `asked_price[i]`: i. kalemde müşteri fiyat sordu mu.
    `info_blocks`: yöneticinin yazdığı firma bilgisi cevapları (aynen eklenir, kalem cevabından sonra)."""
    b = _Builder(profile, templates, settings, price_for)
    closing = templates.render("kapanis", firma_adi=settings.company_name)
    greeting = _greeting(templates, customer_name)
    expert_line = templates.render("uzmana_yonlendir")
    contact_line = contact_request_line(templates, contact_missing)

    if not result.overflow and not result.items and info_blocks:
        blocks_i = [*info_blocks] + ([contact_line] if contact_line else [])
        return Reply(_assemble(greeting, blocks_i, closing), ReplyMode.AUTO_ELIGIBLE, ["firma bilgisi cevabı"], _empty_facts())

    if result.overflow or not result.items:
        reason = "kalem sayısı sınırı aşıldı" if result.overflow else "cevaplanacak kalem çıkarılamadı"
        blocks0 = [expert_line] + ([contact_line] if contact_line else [])
        return Reply(_assemble(greeting, blocks0, closing), ReplyMode.HANDOFF, [reason], _empty_facts())

    b.stale = source.is_stale(today, profile.max_catalog_age_days)
    stock_stale = getattr(source, "stock_stale", None)
    b.stock_stale = bool(stock_stale()) if callable(stock_stale) else False

    multi = len(result.items) > 1
    blocks: list[str] = []
    item_totals: list[Price | None] = []
    for index, item_result in enumerate(result.items):
        asked = bool(asked_price[index]) if index < len(asked_price) else False
        lines = b.item_lines(item_result, asked)
        item_totals.append(b.last_total)
        if multi:
            desc = (
                _describe_item(profile, item_result.match)
                if item_result.match
                else _describe_request(profile, item_result)
            ) or templates.render("aciklama_yok")
            lines.insert(0, templates.render("kalem_baslik", sira=index + 1, aciklama=desc))
        blocks.append("\n".join(lines))

    overall = grand_total(item_totals) if multi else None
    if overall is not None:
        overall_text = fmt_price(overall)
        blocks.append(templates.render("genel_toplam", toplam=overall_text))
        b._add("totals", overall_text)
    if b.expert:
        blocks.append(expert_line)
    if b.states_fact and settings.disclaimer:
        blocks.append(templates.render("baglayici_degil"))

    blocks.extend(info_blocks)
    if contact_line:
        blocks.append(contact_line)

    mode = ReplyMode.HANDOFF if b.expert else ReplyMode.AUTO_ELIGIBLE
    return Reply(_assemble(greeting, blocks, closing), mode, _dedupe(b.reasons), b.facts)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    return [i for i in items if not (i in seen or seen.add(i))]


def info_blocks(topics: Sequence[tuple[str, str]]) -> list[str]:
    """(soru, cevap) çiftlerinden cevap blokları: tek konuda yalnız cevap, birden çok konuda soru başlığıyla."""
    if len(topics) == 1:
        return [topics[0][1].strip()]
    return [f"{q}\n{a.strip()}" for q, a in topics]


# --- iç cevaplar ---------------------------------------------------------


def compose_ack(templates: Templates, settings: ReplySettings, customer_name: str | None = None) -> Reply:
    """Ek/görsel/iletilmiş mail için "ekinizi aldık" cevabı. Görüşme insana devredilir."""
    text = _assemble(
        _greeting(templates, customer_name),
        [templates.render("ek_alindi")],
        templates.render("kapanis", firma_adi=settings.company_name),
    )
    return Reply(text, ReplyMode.HANDOFF, ["ek veya özel tür: insan incelemeli"], _empty_facts())


def compose_handoff(
    profile: Profile, templates: Templates, settings: ReplySettings, customer_name: str | None = None,
    reason: str = "devir",
) -> Reply:
    """Genel devir cevabı: "Talebiniz ekibimize iletildi"."""
    text = _assemble(
        _greeting(templates, customer_name),
        [templates.render("devir", devir=profile.handoff.default)],
        templates.render("kapanis", firma_adi=settings.company_name),
    )
    return Reply(text, ReplyMode.HANDOFF, [reason], _empty_facts())
