"""Mail alma/gönderme arayüzleri ve simülatör gelen kutusu (ilk uygulama).

Çekirdek Gmail, IMAP veya SMTP bilmez; yalnız şu iki arayüzü bilir:
- `MailSource.fetch()`: yeni mailleri ayrıştırılmış `Email` olarak verir. Bir kez verilen mail
  tekrar verilmez (kaynak "okundu" tutar); aynı mail yine de gelirse kuyruktaki tekrar koruması
  (`MailQueue.enqueue`) onu eler.
- `MailSender.send()`: hazır `OutgoingMail`'i gönderir ve Message-ID döndürür. Hatada
  `MailSendError` fırlatır; `retryable` geçici hatayı belirtir (6.2'deki politika kullanır).

`SimulatedMailbox` ikisini de bellekte uygular: gerçek hesap bağlamadan "müşteri mail yazdı"
(`deliver`) ve "asistan cevap gönderdi" (`sent`) akışını denemek için. Hata enjekte edilebilir
(`fail_next_send`), böylece yeniden deneme yolları gerçek sunucu olmadan test edilir.
IMAP/SMTP bağlayıcıları aynı arayüzle Faz 3'te gelir.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from .models import Email
from .reply import build_reply_headers, make_message_id


class MailSendError(Exception):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class OutgoingMail:
    to: str
    subject: str
    body: str
    headers: dict[str, str]  # In-Reply-To, References, Auto-Submitted, ...
    message_id: str


class MailSource(Protocol):
    def fetch(self, limit: int = 50) -> list[Email]:
        """En fazla `limit` yeni maili verir ve bunları okundu işaretler."""
        ...


class MailSender(Protocol):
    def send(self, mail: OutgoingMail) -> str:
        """Maili gönderir, Message-ID döndürür. Başarısızlıkta `MailSendError`."""
        ...


def build_outgoing(email: Email, body: str, *, domain: str, automatic: bool = True) -> OutgoingMail:
    """Gelen maile verilecek cevabı kurar: doğru zincir başlıkları, yalnız `From` adresine gider."""
    headers = build_reply_headers(email, automatic=automatic)
    message_id = make_message_id(domain)
    return OutgoingMail(
        to=headers.to,
        subject=headers.subject,
        body=body,
        headers=headers.as_dict(message_id),
        message_id=message_id,
    )


@dataclass
class SimulatedMailbox:
    """Bellek içi gelen/giden kutusu. `MailSource` ve `MailSender` arayüzlerini birlikte uygular."""

    inbox: list[Email] = field(default_factory=list)
    sent: list[OutgoingMail] = field(default_factory=list)
    _fetched: int = 0
    _failures: list[MailSendError] = field(default_factory=list)

    def deliver(self, email: Email) -> None:
        """Müşteri mail yazdı."""
        self.inbox.append(email)

    def fetch(self, limit: int = 50) -> list[Email]:
        if limit < 1:
            raise ValueError("limit en az 1 olmalı")
        batch = self.inbox[self._fetched:self._fetched + limit]
        self._fetched += len(batch)
        return list(batch)

    def fail_next_send(self, *, retryable: bool = True, message: str = "simüle edilmiş gönderim hatası") -> None:
        """Bir sonraki `send` çağrısı hata versin (birden çok çağrılırsa sırayla)."""
        self._failures.append(MailSendError(message, retryable=retryable))

    def send(self, mail: OutgoingMail) -> str:
        if self._failures:
            raise self._failures.pop(0)
        self.sent.append(mail)
        return mail.message_id

    def sent_to(self, address: str) -> list[OutgoingMail]:
        wanted = address.strip().lower()
        return [m for m in self.sent if m.to.lower() == wanted]
