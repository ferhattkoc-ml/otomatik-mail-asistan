"""İnsan devralma ve döngü koruması.

Her mail işlenmeden ÖNCE `gate` çağrılır ve asistanın cevap verip vermeyeceği buradan
çıkar:

- Ekip bir görüşmeyi devralmışsa (`take_over`) asistan susar; o zincirin yeni mailleri
  yalnız panele düşer. Asistana geri vermek ayrı ve açık bir eylemdir (`give_back`).
- Sınırlar: bir görüşmede en fazla `max_auto_replies` otomatik cevap; iletişim bilgisi
  `max_contact_requests` kez istenip alınamadıysa; arka arkaya `max_offtopic` konu dışı
  mail. Sınır aşılınca asistan BİR kez "talebiniz ekibimize iletildi" der (`HANDOFF_REPLY`),
  görüşme "devirde" olur ve sonrası sessizdir. Sonsuz soru sorulmaz, döngü oluşmaz.
- Devir ve sessizlik nedeni `owner_reason` alanında tutulur (panelde gösterilir).

Karşı tarafın otomatik cevapları (`Auto-Submitted`, `Precedence`) zaten ön elemede
(`prefilter`) cevapsız bırakılır; bu modül ona ek olarak sayaçlarla döngüyü keser.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .conversation import (
    ContactInfo,
    Conversation,
    ConversationSettings,
    Owner,
    missing_contact_fields,
)


class Action(str, Enum):
    REPLY = "reply"                  # normal akış: asistan cevap verir
    HANDOFF_REPLY = "handoff_reply"  # tek seferlik devir cevabı gider, görüşme devire geçer
    SILENT = "silent"                # cevap yok; mail yalnız panele düşer


@dataclass(frozen=True)
class Limits:
    max_auto_replies: int = 6
    max_contact_requests: int = 2
    max_offtopic: int = 2

    def __post_init__(self) -> None:
        for name in ("max_auto_replies", "max_contact_requests", "max_offtopic"):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} en az 1 olmalı")


@dataclass(frozen=True)
class Gate:
    action: Action
    reason: str = ""


def take_over(conv: Conversation, reason: str = "ekip devraldı") -> None:
    """Ekip görüşmeyi devralır (panelden cevap yazdı veya "devral" dedi). Asistan susar."""
    conv.owner = Owner.HUMAN
    conv.owner_reason = reason


def give_back(conv: Conversation) -> None:
    """Görüşmeyi asistana geri verir. Sayaçlar sıfırlanır, yoksa sınır hemen yine tetiklenir."""
    conv.owner = Owner.ASSISTANT
    conv.owner_reason = ""
    conv.auto_replies = 0
    conv.contact_requests = 0
    conv.offtopic_streak = 0


def mark_handed_off(conv: Conversation, reason: str) -> None:
    """Devir cevabı gönderildikten sonra çağrılır: görüşme devirde, asistan susar."""
    conv.owner = Owner.HANDED_OFF
    conv.owner_reason = reason


def gate(
    conv: Conversation,
    *,
    limits: Limits = Limits(),
    settings: ConversationSettings = ConversationSettings(),
    incoming_contact: ContactInfo | None = None,
) -> Gate:
    """Bu mail için asistan ne yapmalı. `incoming_contact`: gelen mailden çıkan iletişim bilgisi
    (iletişim limiti, bu mail eksiği tamamlıyorsa tetiklenmesin diye hesaba katılır)."""
    if conv.owner is Owner.HUMAN:
        return Gate(Action.SILENT, conv.owner_reason or "ekip devraldı")
    if conv.owner is Owner.HANDED_OFF:
        return Gate(Action.SILENT, conv.owner_reason or "görüşme devirde")

    if conv.auto_replies >= limits.max_auto_replies:
        return Gate(Action.HANDOFF_REPLY, f"otomatik cevap sınırına ulaşıldı ({limits.max_auto_replies})")

    if conv.quote_intent and conv.contact_requests >= limits.max_contact_requests:
        merged = ContactInfo(**vars(conv.contact))
        if incoming_contact is not None:
            merged.merge(incoming_contact)
        if missing_contact_fields(merged, settings):
            return Gate(Action.HANDOFF_REPLY, "iletişim bilgisi istendi ama alınamadı")

    if conv.offtopic_streak >= limits.max_offtopic:
        return Gate(Action.HANDOFF_REPLY, "arka arkaya konu dışı mailler")

    return Gate(Action.REPLY)
