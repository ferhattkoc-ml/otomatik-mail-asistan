"""Katman 0: Ön eleme.

Cevap verilmemesi gereken mailleri (bülten, otomatik cevap, geri dönen mail,
tatil cevabı, kendi mailimiz) model çağrısı yapmadan, yalnızca başlıklara ve
basit kurallara bakarak ayıklar.

İlke: emin değilsek maili ELEMEYİZ. Yanlışlıkla elenen gerçek müşteri maili,
yanlışlıkla işlenen bir bültenden daha pahalıdır.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Iterable

from .models import Email


class Verdict(str, Enum):
    PROCESS = "process"
    SKIP = "skip"


class SkipReason(str, Enum):
    NO_SENDER = "no_sender"
    SELF = "self"
    AUTO_REPLY = "auto_reply"
    OUT_OF_OFFICE = "out_of_office"
    BOUNCE = "bounce"
    NEWSLETTER = "newsletter"
    NO_REPLY_ADDRESS = "no_reply_address"


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reason: SkipReason | None = None
    detail: str = ""

    @property
    def skip(self) -> bool:
        return self.verdict is Verdict.SKIP


PROCESS = Decision(Verdict.PROCESS)


def _fold(text: str) -> str:
    """Büyük/küçük harf, İ/ı ve Türkçe aksan farklarını yok sayan düz metin."""
    text = text.replace("İ", "i").replace("I", "i").replace("ı", "i")
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


_NO_REPLY_LOCAL = re.compile(
    r"^(no[-_.]?reply|do[-_.]?not[-_.]?reply|donotreply|noreply|"
    r"mailer-daemon|postmaster|bounces?|bounce\+.*)$"
)
_BOUNCE_LOCAL = re.compile(r"^(mailer-daemon|postmaster)$")

_BOUNCE_SUBJECTS = (
    "undelivered mail returned to sender",
    "delivery status notification",
    "mail delivery failed",
    "mail delivery system",
    "returned mail",
    "undeliverable",
    "teslim edilemedi",
    "iletilemedi",
)

# Otomatik cevap konuları genelde belirli bir öneki taşır. Yalnızca konunun
# başına bakarız, böylece "Otomatik vida makinesi hakkında" gibi gerçek bir
# soru yanlışlıkla elenmez.
_AUTO_REPLY_SUBJECT_PREFIXES = (
    "automatic reply",
    "auto-reply",
    "auto reply",
    "autoreply",
    "out of office",
    "otomatik cevap",
    "otomatik yanit",
    "ofis disinda",
    "ofiste degilim",
)

_BULK_PRECEDENCE = {"bulk", "list", "junk"}
_AUTO_PRECEDENCE = {"auto_reply", "auto-reply", "autoreply"}
_AUTO_REPLY_HEADERS = ("X-Auto-Response-Suppress", "X-Autoreply", "X-Autorespond")


def _local_part(address: str) -> str:
    return address.split("@", 1)[0].strip().lower()


def _strip_reply_prefix(subject: str) -> str:
    return re.sub(r"^(\s*(re|yan|fw|fwd|ynt|ilt)\s*:\s*)+", "", subject, flags=re.IGNORECASE)


def prefilter(email: Email, own_addresses: Iterable[str] = ()) -> Decision:
    """Maili işleyip işlemeyeceğimize karar verir."""
    sender = email.sender.strip().lower()
    if not sender or "@" not in sender:
        return Decision(Verdict.SKIP, SkipReason.NO_SENDER, "gönderen adresi yok veya geçersiz")

    own = {a.strip().lower() for a in own_addresses}
    if sender in own:
        return Decision(Verdict.SKIP, SkipReason.SELF, "kendi adresimizden gelen mail")

    local = _local_part(sender)
    folded_subject = _fold(_strip_reply_prefix(email.subject)).strip()

    # Geri dönen (bounce) mailler
    content_type = email.header("Content-Type").lower()
    return_path = email.header("Return-Path").strip()
    if (
        _BOUNCE_LOCAL.match(local)
        or "report-type=delivery-status" in content_type
        or return_path == "<>"
        or any(folded_subject.startswith(s) for s in _BOUNCE_SUBJECTS)
    ):
        return Decision(Verdict.SKIP, SkipReason.BOUNCE, "geri dönen veya teslim edilemeyen mail")

    # Otomatik cevaplar (RFC 3834 ve yaygın başlıklar)
    auto_submitted = email.header("Auto-Submitted").strip().lower()
    if auto_submitted and auto_submitted != "no":
        return Decision(Verdict.SKIP, SkipReason.AUTO_REPLY, f"Auto-Submitted: {auto_submitted}")
    for name in _AUTO_REPLY_HEADERS:
        if email.has_header(name):
            return Decision(Verdict.SKIP, SkipReason.AUTO_REPLY, f"{name} başlığı var")
    if email.header("Precedence").strip().lower() in _AUTO_PRECEDENCE:
        return Decision(Verdict.SKIP, SkipReason.AUTO_REPLY, "Precedence: otomatik cevap")

    # Tatil / ofis dışı cevapları
    if any(folded_subject.startswith(p) for p in _AUTO_REPLY_SUBJECT_PREFIXES):
        return Decision(Verdict.SKIP, SkipReason.OUT_OF_OFFICE, "otomatik cevap konusu")

    # Bülten ve toplu gönderim
    precedence = email.header("Precedence").strip().lower()
    if precedence in _BULK_PRECEDENCE:
        return Decision(Verdict.SKIP, SkipReason.NEWSLETTER, f"Precedence: {precedence}")
    if email.has_header("List-Unsubscribe") or email.has_header("List-Id"):
        return Decision(Verdict.SKIP, SkipReason.NEWSLETTER, "liste başlığı var")

    # Cevap verilemeyen adresler
    if _NO_REPLY_LOCAL.match(local):
        return Decision(Verdict.SKIP, SkipReason.NO_REPLY_ADDRESS, f"cevap verilemeyen adres: {local}")

    return PROCESS
