"""Katman 0c: Ek ve özel tür tespiti.

Mailin gövdesine değil yapısına bakar: ek var mı, iletilmiş mi, yalnız görsel mi,
boş mu. Ek dosyalar ASLA açılmaz ve içeriği okunmaz (güvenlik ve maliyet).

Sonuç: ek varsa müşteriye "ekinizi aldık, ekibimiz inceleyecek" cevabı gider ve
görüşme insana devredilir. İletilmiş ve boş mailler de devre düşer.

İlke: emin değilsek ekli sayarız. İmza logosu gibi açıkça süs olan küçük satır içi
görseller dışında her dosya ek sayılır; ek saymamak bilgi kaybettirir.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from .models import Attachment, Email

# Bundan küçük, satır içi görseller imza logosu/izleme pikseli kabul edilir.
DECORATIVE_IMAGE_MAX_BYTES = 30_000

_FORWARD_SUBJECT = re.compile(r"^\s*(fw|fwd|ilt|iletilen)\s*:", re.IGNORECASE)
# Satır başında, tek başına duran iletme işaretleri. Cümle ortasındaki
# "forwarded message" ifadesi sayılmaz.
_FORWARD_BODY = re.compile(
    r"^\s*(-{2,}\s*(forwarded message|iletilen ileti|iletilen mesaj)\s*-{2,}"
    r"|begin forwarded message:?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_QUOTE_LINE = re.compile(r"^\s*>")
_HTML_TAG = re.compile(r"<[^>]*>")


class ContentKind(str, Enum):
    ATTACHMENT = "attachment"
    IMAGE_ONLY = "image_only"
    FORWARDED = "forwarded"
    EMPTY = "empty"


@dataclass(frozen=True)
class Content:
    kinds: frozenset[ContentKind] = field(default_factory=frozenset)
    attachment_names: tuple[str, ...] = ()

    @property
    def plain(self) -> bool:
        return not self.kinds

    @property
    def handoff(self) -> bool:
        """Otomatik cevap yerine insana devredilmeli mi?"""
        return bool(self.kinds)

    @property
    def ack_reply(self) -> bool:
        """Müşteriye "ekinizi aldık" cevabı gitmeli mi?"""
        return ContentKind.ATTACHMENT in self.kinds or ContentKind.IMAGE_ONLY in self.kinds


def _is_image(att: Attachment) -> bool:
    return att.content_type.lower().startswith("image/")


def _is_decorative(att: Attachment) -> bool:
    return att.inline and _is_image(att) and 0 < att.size <= DECORATIVE_IMAGE_MAX_BYTES


def _own_text(email: Email) -> str:
    """Müşterinin kendi yazdığı metin: alıntı satırları ve boşluklar çıkarılır."""
    lines = [ln for ln in email.text.splitlines() if not _QUOTE_LINE.match(ln)]
    return "\n".join(lines).strip()


def _has_words(text: str) -> bool:
    # Tek karakterli cevaplar ("5", "M4") gerçektir; yalnız harf/rakamsız metin boştur.
    return any(ch.isalnum() for ch in text)


def _is_forwarded(email: Email) -> bool:
    if _FORWARD_SUBJECT.match(email.subject):
        return True
    if _FORWARD_BODY.search(email.text):
        return True
    return any(a.content_type.lower() == "message/rfc822" for a in email.attachments)


def classify_content(email: Email) -> Content:
    kinds: set[ContentKind] = set()

    real = [a for a in email.attachments if not _is_decorative(a)]
    # message/rfc822 ek değil, iletme sinyalidir; yine de ekler listesinde kalır.
    if real:
        kinds.add(ContentKind.ATTACHMENT)

    if _is_forwarded(email):
        kinds.add(ContentKind.FORWARDED)

    has_text = _has_words(_own_text(email))
    if not email.text.strip() and email.html:
        has_text = _has_words(_HTML_TAG.sub(" ", email.html))
    if not has_text:
        if any(_is_image(a) for a in real):
            kinds.add(ContentKind.IMAGE_ONLY)
        elif not real:
            kinds.add(ContentKind.EMPTY)

    names = tuple(a.filename for a in real if a.filename)
    return Content(frozenset(kinds), names)
