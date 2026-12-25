from datetime import datetime, timedelta, timezone

import pytest

from posta.db import connect
from posta.mail_io import OutgoingMail, SimulatedMailbox
from posta.outbox import Outbox, OutboxKind, OutboxStatus
from posta.policy import AutoSendSettings, SendAction, decide_send
from posta.understanding import Intent

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def out(mid="<o1@x>", to="ali@firma.com"):
    return OutgoingMail(to, "Re: Stok", "Merhaba", {"In-Reply-To": "<a@x>"}, mid)


@pytest.fixture
def box():
    return Outbox(connect())


def test_auto_waits_for_delay_then_sends(box):
    eid = box.add_auto(out(), T0, delay_seconds=180)
    sim = SimulatedMailbox()
    assert box.flush(sim, T0 + timedelta(seconds=179)) == {"sent": 0, "retry": 0, "failed": 0}
    assert box.flush(sim, T0 + timedelta(seconds=180))["sent"] == 1
    assert sim.sent[0].message_id == "<o1@x>" and box.get(eid).status is OutboxStatus.SENT
    assert box.flush(sim, T0 + timedelta(hours=1))["sent"] == 0  # ikinci kez gitmez


def test_cancel_within_delay(box):
    eid = box.add_auto(out(), T0, 180)
    assert box.cancel(eid, T0 + timedelta(seconds=60))
    sim = SimulatedMailbox()
    assert box.flush(sim, T0 + timedelta(hours=1))["sent"] == 0 and sim.sent == []
    assert not box.cancel(eid, T0)  # zaten iptal


def test_cannot_cancel_after_sent(box):
    eid = box.add_auto(out(), T0, 0)
    box.flush(SimulatedMailbox(), T0)
    assert not box.cancel(eid, T0)


def test_draft_not_sent_until_approved(box):
    eid = box.add_draft(out(), T0, ["otomatik gönderim kapalı"], conv_key="<a@x>")
    sim = SimulatedMailbox()
    assert box.flush(sim, T0 + timedelta(days=1))["sent"] == 0
    (d,) = box.drafts()
    assert d.id == eid and d.reasons == ["otomatik gönderim kapalı"] and d.kind is OutboxKind.DRAFT
    assert box.approve(eid, T0 + timedelta(days=1))
    assert box.flush(sim, T0 + timedelta(days=1))["sent"] == 1 and box.drafts() == []


def test_discard_draft_and_wrong_kind_ops(box):
    d, a = box.add_draft(out("<d@x>"), T0, ["r"]), box.add_auto(out("<a@x>"), T0, 60)
    assert not box.discard(a, T0) and not box.cancel(d, T0) and not box.approve(a, T0)
    assert box.discard(d, T0) and box.drafts() == []


def test_retryable_failure_retries_with_backoff_then_fails(box):
    eid = box.add_auto(out(), T0, 0)
    sim = SimulatedMailbox()
    now = T0
    for expected_delay in (60, 300, 900):
        sim.fail_next_send(retryable=True)
        assert box.flush(sim, now)["retry"] == 1
        assert box.flush(sim, now + timedelta(seconds=expected_delay - 1))["sent"] == 0
        now += timedelta(seconds=expected_delay)
    sim.fail_next_send(retryable=True)
    assert box.flush(sim, now)["failed"] == 1
    e = box.get(eid)
    assert e.status is OutboxStatus.FAILED and e.attempts == 4 and sim.sent == []


def test_permanent_failure_fails_at_once(box):
    eid = box.add_auto(out(), T0, 0)
    sim = SimulatedMailbox()
    sim.fail_next_send(retryable=False, message="adres reddedildi")
    assert box.flush(sim, T0)["failed"] == 1
    assert box.get(eid).last_error == "adres reddedildi"


def test_unexpected_sender_exception_recorded_without_content(box):
    class Boom:
        def send(self, mail):
            raise RuntimeError("ali@firma.com gizli")

    eid = box.add_auto(out(), T0, 0)
    assert box.flush(Boom(), T0)["failed"] == 1
    assert box.get(eid).last_error == "beklenmeyen hata: RuntimeError"


def test_stuck_sending_is_failed_not_resent(box):
    eid = box.add_auto(out(), T0, 0)
    box._claim_due(T0)  # gönderim başladı, süreç çöktü
    assert box.recover_stuck(T0 + timedelta(minutes=5)) == 0
    assert box.recover_stuck(T0 + timedelta(minutes=11)) == 1
    assert box.get(eid).status is OutboxStatus.FAILED
    assert box.flush(SimulatedMailbox(), T0 + timedelta(hours=1))["sent"] == 0


def test_headers_roundtrip(box):
    eid = box.add_auto(out(), T0, 0)
    assert box.get(eid).mail == out()


def test_static_reply_skips_intent_allowlist_only():
    s = AutoSendSettings()
    assert decide_send(s, intent=Intent.OTHER, waited_seconds=0).action is SendAction.DRAFT
    assert decide_send(s, intent=Intent.OTHER, waited_seconds=0, static_reply=True).action is SendAction.SEND
    d = decide_send(AutoSendSettings(enabled=False), intent=None, waited_seconds=0, static_reply=True)
    assert d.action is SendAction.DRAFT and d.reasons == ["otomatik gönderim kapalı"]
