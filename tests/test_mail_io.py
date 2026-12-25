import pytest

from posta.mail_io import MailSendError, MailSender, MailSource, SimulatedMailbox, build_outgoing
from posta.models import Email


def mail(mid="<a@x>", sender="ali@firma.com", subject="Stok", headers=None):
    return Email(message_id=mid, sender=sender, subject=subject, text="m", headers=headers or {})


def test_simulator_satisfies_both_protocols():
    box = SimulatedMailbox()
    source: MailSource = box
    sender: MailSender = box
    assert source.fetch() == [] and sender is box


def test_fetch_returns_each_mail_once_in_order():
    box = SimulatedMailbox()
    for i in range(3):
        box.deliver(mail(f"<{i}@x>"))
    assert [m.message_id for m in box.fetch(limit=2)] == ["<0@x>", "<1@x>"]
    assert [m.message_id for m in box.fetch()] == ["<2@x>"]
    assert box.fetch() == []
    box.deliver(mail("<3@x>"))
    assert [m.message_id for m in box.fetch()] == ["<3@x>"]


def test_fetch_limit_validated():
    with pytest.raises(ValueError):
        SimulatedMailbox().fetch(limit=0)


def test_build_outgoing_threads_and_marks_automatic():
    out = build_outgoing(mail("<a@x>", subject="Re: Stok"), "Merhaba", domain="firma.com")
    assert out.to == "ali@firma.com" and out.subject == "Re: Stok" and out.body == "Merhaba"
    assert out.headers["In-Reply-To"] == "<a@x>" and out.headers["References"] == "<a@x>"
    assert out.headers["Auto-Submitted"] == "auto-replied"
    assert out.headers["Message-ID"] == out.message_id and out.message_id.endswith("@firma.com>")


def test_build_outgoing_human_sent_has_no_auto_header():
    out = build_outgoing(mail(), "x", domain="firma.com", automatic=False)
    assert "Auto-Submitted" not in out.headers


def test_build_outgoing_refuses_without_sender():
    with pytest.raises(ValueError):
        build_outgoing(mail(sender=""), "x", domain="firma.com")


def test_build_outgoing_ignores_reply_to_header():
    m = mail(headers={"Reply-To": "kurban@baska.com"})
    assert build_outgoing(m, "x", domain="firma.com").to == "ali@firma.com"


def test_send_records_and_returns_message_id():
    box = SimulatedMailbox()
    out = build_outgoing(mail(), "x", domain="firma.com")
    assert box.send(out) == out.message_id and box.sent == [out]
    assert box.sent_to("ALI@firma.com") == [out] and box.sent_to("baska@x.com") == []


def test_injected_failures_are_consumed_in_order():
    box = SimulatedMailbox()
    out = build_outgoing(mail(), "x", domain="firma.com")
    box.fail_next_send(retryable=True)
    box.fail_next_send(retryable=False, message="reddedildi")
    with pytest.raises(MailSendError) as e1:
        box.send(out)
    assert e1.value.retryable
    with pytest.raises(MailSendError) as e2:
        box.send(out)
    assert not e2.value.retryable and "reddedildi" in str(e2.value)
    assert box.sent == [] and box.send(out) == out.message_id
