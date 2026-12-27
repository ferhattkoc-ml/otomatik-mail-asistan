"""Çalıştırıcı: kaynaktan mail alır, kuyruğa yazar, hattan geçirir, giden kutusunu boşaltır.

`run_once` tek bir tur yapar (zamanlayıcı/komut satırı bunu tekrarlar):
 1 giden kutusunda takılı kalanları kurtar  2 kaynaktan yeni mailleri al ve kuyruğa yaz
 3 kuyruktaki hazır mailleri hattan geçir  4 zamanı gelen cevapları gönder.
Bir mail hata verirse yalnız o mail etkilenir: `policy.classify_failure` yeniden deneme mi
devir mi diyeceğini söyler. Devir kararında mail kaybolmaz; sabit "ekibimize iletildi"
cevabı taslak olarak panele bırakılır (model/sağlayıcı çalışmadığı için otomatik gitmez).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .compose import compose_handoff, usable_name
from .mail_io import MailSender, MailSource, build_outgoing
from .mailbox import MailboxError
from .mailqueue import MailQueue
from .memory import CustomerMemory
from .pipeline import Outcome, Pipeline, Result
from .policy import FailureAction, RetryPolicy, classify_failure
from .stats import OutcomeLog


@dataclass
class RunSummary:
    fetched: int = 0
    duplicates: int = 0
    processed: int = 0
    retried: int = 0
    handed_off: int = 0
    results: dict[str, int] = field(default_factory=dict)
    sent: int = 0
    send_retry: int = 0
    send_failed: int = 0
    fetch_error: str = ""  # kutuya ulaşılamadıysa kısa neden (parola/ayrıntı içermez); kuyruk yine işlenir


class Runner:
    def __init__(self, pipeline: Pipeline, queue: MailQueue, source: MailSource, sender: MailSender,
                 retry: RetryPolicy = RetryPolicy(), fetch_limit: int = 50, batch_limit: int = 100,
                 outcomes: OutcomeLog | None = None, memory: CustomerMemory | None = None) -> None:
        self.p, self.queue, self.source, self.sender = pipeline, queue, source, sender
        self.retry, self.fetch_limit, self.batch_limit = retry, fetch_limit, batch_limit
        self.outcomes = outcomes  # verilirse her mailin sonucu istatistik için kaydedilir
        self.memory = memory      # verilirse gerçek müşteri mailleri gönderici hafızasına işlenir

    def run_once(self, now: datetime) -> RunSummary:
        s = RunSummary()
        self.p.outbox.recover_stuck(now)

        try:
            fetched = self.source.fetch(self.fetch_limit)
        except MailboxError as exc:  # kutu kapalı/parola yanlış: bekleyen mailler yine işlenir ve giden kutusu boşalır
            fetched, s.fetch_error = [], str(exc)
        for email in fetched:
            s.fetched += 1
            if self.queue.enqueue(email, now).duplicate:
                s.duplicates += 1

        for _ in range(self.batch_limit):
            queued = self.queue.claim(now)
            if queued is None:
                break
            try:
                outcome = self.p.process(queued.email, now, waited_seconds=queued.waited(now), mail_id=queued.id)
            except Exception as exc:  # noqa: BLE001 - tek mailin hatası turu durdurmaz
                decision = classify_failure(exc, queued.attempts, now, self.retry)
                if decision.action is FailureAction.RETRY:
                    self.queue.fail(queued.id, now, decision.reason, retry_at=decision.retry_at)
                    s.retried += 1
                else:
                    self._hand_off(queued.id, queued.email, decision.reason, now)
                    s.handed_off += 1
                continue
            self.queue.complete(queued.id, now, _note(outcome))
            if self.outcomes is not None:
                self.outcomes.add(now, result=outcome.result.value, mail_id=queued.id,
                                  intent=outcome.intent.value if outcome.intent else "",
                                  stage=outcome.stage.name if outcome.stage else "", handoff=outcome.handoff,
                                  polished=outcome.polished, reasons=outcome.reasons)
            if self.memory is not None and outcome.result not in (Result.SKIPPED, Result.RATE_LIMITED):
                self.memory.record(queued.email.sender, now, intent=outcome.intent.value if outcome.intent else "", codes=outcome.codes,
                                   request_key=outcome.request.key if outcome.request else "")
            s.processed += 1
            s.results[outcome.result.value] = s.results.get(outcome.result.value, 0) + 1

        flushed = self.p.outbox.flush(self.sender, now)
        s.sent, s.send_retry, s.send_failed = flushed["sent"], flushed["retry"], flushed["failed"]
        return s

    def _hand_off(self, mail_id: int, email, reason: str, now: datetime) -> None:
        """Hat çalışamadı: sabit devir cevabını taslak bırak, maili tamamlandı say (kaybolmaz)."""
        cfg = self.p.cfg
        reply = compose_handoff(self.p.profile, self.p.templates, cfg.reply, usable_name(email.sender_name), reason)
        if email.sender and "@" in email.sender:
            out = build_outgoing(email, reply.text, domain=cfg.domain, automatic=True)
            self.p.outbox.add_draft(out, now, [reason], mail_id=mail_id)
        self.queue.complete(mail_id, now, f"devir: {reason}")
        if self.outcomes is not None:
            self.outcomes.add(now, result="handed_off", mail_id=mail_id, handoff=True, reasons=[reason])
        if self.memory is not None:
            self.memory.record(email.sender, now)


def _note(outcome: Outcome) -> str:
    return f"{outcome.result.value}" + (f": {outcome.reasons[0]}" if outcome.reasons else "")
