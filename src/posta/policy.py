"""Yeniden deneme ve otomatik gönderim kararları (saf mantık, dış dünya yok).

1) Hata sınıflandırma (`classify_failure`):
   - Geçici sağlayıcı hatası (`ProviderError.retryable`): artan beklemeyle yeniden dene.
   - Bütçe tavanı (`BudgetExceeded`): yeniden denemez, devir moduna geçilir (asistan susar,
     panelde uyarı). Tavan zaten günlük; tekrar deneyip para yakmak istemeyiz.
   - Diğer her şey (kalıcı hata, beklenmeyen istisna): yeniden denenmez, insana devir.
   Hiçbiri sessizce yutulmaz; her karar bir `reason` taşır.

2) Otomatik gönderim (`decide_send`): sistemin amacı mailin taslakta beklememesidir, bu
   yüzden varsayılan GÖNDER. Taslağa düşme nedenleri tek tek sayılır:
   otomatik gönderim kapalı, niyet izin listesinde değil, anlama başarısız, mail çok
   beklemiş, gönderen limiti ya da günlük tavan dolu. Gönderim `delay_seconds` sonra
   yapılır; bu sürede panelden iptal edilebilir.
   `POSTA_OTOMATIK_GONDERIM=0` ortam değişkeni tek komutla kapatır.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Mapping

from .model_client import BudgetExceeded
from .providers import ProviderError
from .understanding import Intent

ENV_SWITCH = "POSTA_OTOMATIK_GONDERIM"


class FailureAction(str, Enum):
    RETRY = "retry"
    HANDOFF = "handoff"


@dataclass(frozen=True)
class FailureDecision:
    action: FailureAction
    reason: str
    retry_at: datetime | None = None


@dataclass(frozen=True)
class RetryPolicy:
    backoff_seconds: tuple[int, ...] = (60, 300, 900)  # 1. başarısızlıktan sonra 1 dk, sonra 5 dk, 15 dk

    def __post_init__(self) -> None:
        if not self.backoff_seconds or any(b < 1 for b in self.backoff_seconds):
            raise ValueError("backoff_seconds boş olamaz ve pozitif olmalı")

    def delay(self, attempts: int) -> int:
        """`attempts`: o ana kadar yapılan deneme sayısı (>=1)."""
        index = min(max(attempts, 1), len(self.backoff_seconds)) - 1
        return self.backoff_seconds[index]


def classify_failure(exc: BaseException, attempts: int, now: datetime,
                     policy: RetryPolicy = RetryPolicy()) -> FailureDecision:
    if isinstance(exc, BudgetExceeded):
        return FailureDecision(FailureAction.HANDOFF, "günlük model bütçesi doldu")
    if isinstance(exc, ProviderError) and exc.retryable:
        return FailureDecision(FailureAction.RETRY, "sağlayıcı geçici olarak yanıt vermedi",
                               now + timedelta(seconds=policy.delay(attempts)))
    if isinstance(exc, ProviderError):
        return FailureDecision(FailureAction.HANDOFF, "sağlayıcı isteği reddetti")
    return FailureDecision(FailureAction.HANDOFF, f"beklenmeyen hata: {type(exc).__name__}")


# --- otomatik gönderim ----------------------------------------------------

DEFAULT_INTENTS = frozenset({Intent.STOCK_OR_SPEC, Intent.PRICE, Intent.QUANTITY_OR_QUOTE, Intent.GENERAL_INFO})


@dataclass(frozen=True)
class AutoSendSettings:
    enabled: bool = True                      # karar (2026-12-25): varsayılan açık
    intents: frozenset[Intent] = DEFAULT_INTENTS
    delay_seconds: int = 180                  # iptal penceresi (2-5 dk)
    max_wait_seconds: int = 2 * 3600          # bundan uzun beklemiş mail otomatik gitmez

    def __post_init__(self) -> None:
        if self.delay_seconds < 0 or self.max_wait_seconds < 1:
            raise ValueError("delay_seconds negatif, max_wait_seconds sıfır/negatif olamaz")

    @classmethod
    def from_env(cls, environ: Mapping[str, str], **kwargs) -> "AutoSendSettings":
        """`POSTA_OTOMATIK_GONDERIM=0` (veya hayır/kapali/false/off) otomatik gönderimi kapatır."""
        raw = environ.get(ENV_SWITCH, "").strip().lower()
        off = raw in {"0", "false", "off", "hayir", "hayır", "kapali", "kapalı"}
        return cls(enabled=not off, **kwargs)


class SendAction(str, Enum):
    SEND = "send"
    DRAFT = "draft"


@dataclass(frozen=True)
class SendDecision:
    action: SendAction
    delay_seconds: int = 0
    reasons: list[str] = field(default_factory=list)  # taslağa düşme nedenleri (boşsa gider)


def decide_send(
    settings: AutoSendSettings,
    *,
    intent: Intent | None,
    waited_seconds: int,
    sender_allowed: bool = True,
    daily_cap_ok: bool = True,
    static_reply: bool = False,
) -> SendDecision:
    """Cevap otomatik gitsin mi? `intent=None`: anlama başarısız oldu.

    `static_reply`: katalog bilgisi içermeyen sabit şablon cevap (ek alındı, ekibe iletildi).
    Niyet izin listesine bakılmaz; diğer koşullar (kapalı, bekleme, limitler) geçerlidir."""
    reasons: list[str] = []
    if not settings.enabled:
        reasons.append("otomatik gönderim kapalı")
    if static_reply:
        pass
    elif intent is None:
        reasons.append("niyet anlaşılamadı")
    elif intent not in settings.intents:
        reasons.append(f"niyet izin listesinde değil: {intent.value}")
    if waited_seconds > settings.max_wait_seconds:
        reasons.append("mail çok uzun süre beklemiş")
    if not sender_allowed:
        reasons.append("gönderen doğrulanamadı")
    if not daily_cap_ok:
        reasons.append("günlük otomatik gönderim tavanı doldu")
    if reasons:
        return SendDecision(SendAction.DRAFT, 0, reasons)
    return SendDecision(SendAction.SEND, settings.delay_seconds)
