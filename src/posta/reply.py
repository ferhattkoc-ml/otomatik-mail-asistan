"""Cevap başlıkları.

Otomatik cevapların spam sayılmaması ve doğru zincire düşmesi için:
- `In-Reply-To` ve `References` doğru yazılır, cevap aynı konuşmanın içinde görünür.
- Cevap YALNIZ `From` adresine gider. `Reply-To` yok sayılır: saldırgan Reply-To ile
  üçüncü bir kişiyi hedef gösterip sistemi o kişiye mail attırabilir (backscatter).
- Otomatik gönderilen cevaplarda `Auto-Submitted: auto-replied` bulunur (RFC 3834).
  Bu, karşı tarafın otomatik cevap döngüsüne girmesini önler. İnsan onayıyla giden
  cevaplarda bulunmaz.
- Müşteriden gelen hiçbir değer başlığa satır sonu sokamaz (başlık enjeksiyonu).
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field

from .models import Email

_MSGID = re.compile(r"<[^<>\s@]+@[^<>\s@]+>")
_DOMAIN = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_REPLY_PREFIX = re.compile(r"^\s*((re|ynt|yan|ref)\s*:\s*)+", re.IGNORECASE)
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
MAX_REFERENCES = 20
MAX_SUBJECT = 200


@dataclass(frozen=True)
class ReplyHeaders:
    to: str
    subject: str
    in_reply_to: str | None
    references: tuple[str, ...]
    extra: dict[str, str] = field(default_factory=dict)

    def as_dict(self, message_id: str | None = None) -> dict[str, str]:
        out = {"To": self.to, "Subject": self.subject}
        if self.in_reply_to:
            out["In-Reply-To"] = self.in_reply_to
        if self.references:
            out["References"] = " ".join(self.references)
        if message_id:
            out["Message-ID"] = message_id
        out.update(self.extra)
        return out


def _clean(value: str) -> str:
    return _CTRL.sub(" ", value).strip()


def normalize_message_id(raw: str) -> str | None:
    """"abc@x.com" veya "<abc@x.com>" -> "<abc@x.com>"; geçersizse None."""
    value = _clean(raw)
    if not value.startswith("<"):
        value = f"<{value}>"
    return value if _MSGID.fullmatch(value) else None


def reply_subject(subject: str) -> str:
    base = _REPLY_PREFIX.sub("", _clean(subject)).strip()
    base = base[:MAX_SUBJECT] if base else "Talebiniz"
    return f"Re: {base}"


def build_references(email: Email) -> tuple[str, ...]:
    ids = _MSGID.findall(_clean(email.header("References")))
    own = normalize_message_id(email.message_id)
    if own:
        ids.append(own)
    seen: set[str] = set()
    unique = [i for i in ids if not (i in seen or seen.add(i))]
    if len(unique) > MAX_REFERENCES:  # zincirin başı ve en yeni halkaları kalsın
        unique = [unique[0], *unique[-(MAX_REFERENCES - 1):]]
    return tuple(unique)


def build_reply_headers(email: Email, automatic: bool = True) -> ReplyHeaders:
    """Gelen maile verilecek cevabın başlıkları. `automatic`: insan onayı olmadan gidiyor mu."""
    to = _clean(email.sender)
    if not to or "@" not in to:
        raise ValueError("cevap verilecek geçerli bir gönderen adresi yok")
    extra: dict[str, str] = {}
    if automatic:
        extra["Auto-Submitted"] = "auto-replied"
        extra["X-Auto-Response-Suppress"] = "All"
    return ReplyHeaders(
        to=to,
        subject=reply_subject(email.subject),
        in_reply_to=normalize_message_id(email.message_id),
        references=build_references(email),
        extra=extra,
    )


def make_message_id(domain: str) -> str:
    """Giden mail için benzersiz Message-ID."""
    if not _DOMAIN.match(domain) or ".." in domain:
        raise ValueError(f"geçersiz alan adı: {domain!r}")
    return f"<{uuid.uuid4().hex}.{int(time.time())}@{domain}>"
