"""Mail metninde yazılı katalog kodunu bulur (model çağrılmaz, veri dışarı çıkmaz).

Müşteri "V-0316 kodlu üründen 100 adet" yazdıysa özellikleri (çap, boy, malzeme) tahmin etmeye gerek yoktur: kod katalogda
birebir vardır. Bu katman yalnız KATALOGDA GERÇEKTEN OLAN kodları tanır ve ürünün özelliklerini katalogdan alır; kodda
yazım farkı (V0316, v 0316) tolere edilir, başka hiçbir şey tahmin edilmez.

Temkin kuralları (emin değilsek model yoluna döneriz, orada da emin değilsek insana devrederiz):
- Kod en az 4 karakter ve en az bir rakam içermeli (kısa/sözlük kelimesi gibi kodlar eşleşmez).
- Şikayet/iade sözcükleri geçiyorsa, çok uzun ya da çok kodlu mailde bu yol kullanılmaz.
- Adet yalnız koda yakın "N adet/tane/parça" kalıbından okunur; birden çok kodda belirsizse adet boş bırakılır ve
  taslak insana düşer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .prefilter import _fold

MIN_CODE_CHARS = 4
MAX_CODES = 10
MAX_CHARS = 1500
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/\-]*")
_QTY = re.compile(r"(?<![\w.,])(\d{1,6})\s*(?:adet|ad\.?|tane|parça|parca)\b", re.IGNORECASE)
_PRICE_WORDS = ("fiyat", "teklif", "ücret", "ucret", "ne kadar", "kaç para", "kac para", "tutar", "bedel")
_BLOCK_WORDS = ("şikayet", "sikayet", "iade", "yanlış gönder", "yanlis gonder", "kırık", "kirik", "bozuk", "memnun değil",
                "memnun degil", "geç kaldı", "gec kaldi", "iptal")


def _compact(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", _fold(text))


@dataclass
class CodeRead:
    items: list[dict] = field(default_factory=list)      # query_items girdisi: katalogdan alınan alanlar (+ adet)
    asked_price: bool = False
    quote: bool = False                                   # adet ya da "teklif" geçiyor
    codes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)       # nedenler listesine (varsa taslağa zorlar)
    force_draft: bool = False


def _fmt(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, float):
        return format(value, "g")
    return str(value)


def read_codes(profile, catalog, subject: str, body: str) -> CodeRead | None:
    """Maildeki katalog kodlarını çözer; kod yoksa ya da emin olunamıyorsa None (çağıran model yoluna döner)."""
    text = f"{subject}\n{body}".strip()
    if not text or len(text) > MAX_CHARS:
        return None
    folded = _fold(text)
    if any(w in folded for w in _BLOCK_WORDS):
        return None
    all_items = getattr(catalog, "all_items", None)
    if not callable(all_items):
        return None
    by_compact: dict[str, object] = {}
    for it in all_items():
        key = _compact(it.code)
        if len(key) >= MIN_CODE_CHARS and any(c.isdigit() for c in key):
            by_compact[key] = it
    if not by_compact:
        return None

    tokens = [(m.group(0).strip(".,;:/-_"), m.start(), m.end()) for m in _TOKEN.finditer(text)]
    hits: list[tuple[object, int, int]] = []   # (ürün, başlangıç, bitiş)
    used_until = -1
    for i, (tok, start, end) in enumerate(tokens):
        if start < used_until:
            continue
        found = None
        # önce iki bitişik parça ("V 0316"), sonra tek parça ("V-0316" / "V0316")
        if i + 1 < len(tokens):
            pair = _compact(tok + tokens[i + 1][0])
            if pair in by_compact and tokens[i + 1][1] - end <= 2:
                found = (by_compact[pair], start, tokens[i + 1][2])
        if found is None and _compact(tok) in by_compact:
            found = (by_compact[_compact(tok)], start, end)
        if found:
            hits.append(found)
            used_until = found[2]
    if not hits:
        return None
    # aynı ürün tekrar yazıldıysa bir kez sayılır
    unique: list[tuple[object, int, int]] = []
    seen: set[str] = set()
    for h in hits:
        if h[0].code not in seen:
            seen.add(h[0].code)
            unique.append(h)
    if len(unique) > MAX_CODES:
        return None

    out = CodeRead(asked_price=any(w in folded for w in _PRICE_WORDS))
    qty_field = getattr(profile, "quantity_field", None)
    quantities = [(m.start(), m.end(), m.group(1)) for m in _QTY.finditer(text)]
    for item, start, end in unique:
        raw: dict[str, str | None] = {name: None for name in profile.field_names}
        for spec in profile.fields:
            if spec.in_catalog:
                raw[spec.name] = _fmt(item.values.get(spec.name))
        qty = None
        if qty_field and qty_field in raw:
            if len(unique) == 1 and len(quantities) == 1:
                qty = quantities[0][2]
            else:  # birden çok kod/adet: kodun hemen önündeki "N adet" kalıbı; yoksa hemen sonundaki (başka koda değmeden)
                before = [q for q in quantities if 0 <= start - q[1] <= 3]
                nxt = min((h[1] for h in unique if h[1] > end), default=len(text) + 1)
                after = [q for q in quantities if 0 <= q[0] - end <= 25 and q[1] <= nxt]
                if len(before) == 1:
                    qty = before[0][2]
                elif not before and len(after) == 1 and not any(0 <= start - h[2] <= 25 for h in unique if h[2] <= start):
                    # sonraki adet yalnız başka bir kodla gruplanmamış koda aittir ("A ve B için 100 adet" belirsizdir)
                    qty = after[0][2]
                else:
                    out.force_draft = True
            raw[qty_field] = qty
        out.items.append(raw)
        out.codes.append(item.code)
    out.quote = bool(quantities) or "teklif" in folded
    if len(unique) > 1:
        out.force_draft = True
    out.notes.append("ürün kodu mail metninden katalogdan bulundu: " + ", ".join(out.codes))
    if out.force_draft:
        out.notes.append("adet ya da kalem belirsiz olabilir: onayınız gerekir")
    return out
