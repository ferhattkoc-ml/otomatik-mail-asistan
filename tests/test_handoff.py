import pytest

from posta.conversation import (
    ContactInfo, Conversation, ConversationSettings, Owner, advance,
)
from posta.handoff import Action, Limits, gate, give_back, mark_handed_off, take_over
from posta.models import Email
from posta.understanding import Intent

FULL = ContactInfo(email="ali@firma.com", name="Ali Yılmaz")
ONLY_EMAIL = ContactInfo(email="ali@firma.com")


def mail(mid="<m@x>"):
    return Email(message_id=mid, sender="ali@firma.com", sender_name="", text="", headers={})


def step(conv, intent, contact=ONLY_EMAIL, replied=True):
    return advance(conv, mail(f"<{conv.auto_replies}-{conv.contact_requests}@x>"), intent,
                   contact=ContactInfo(**vars(contact)), replied=replied)


def test_fresh_conversation_gets_reply():
    assert gate(Conversation("k")).action is Action.REPLY


def test_human_takeover_is_silent_with_reason():
    c = Conversation("k")
    take_over(c, "Ayşe panelden yazdı")
    g = gate(c)
    assert g.action is Action.SILENT and g.reason == "Ayşe panelden yazdı" and c.owner is Owner.HUMAN


def test_human_stays_silent_even_when_limits_would_pass():
    c = Conversation("k")
    take_over(c)
    for _ in range(3):
        assert gate(c).action is Action.SILENT


def test_give_back_resumes_and_resets_counters():
    c = Conversation("k", auto_replies=6, contact_requests=2, offtopic_streak=2)
    take_over(c)
    give_back(c)
    assert c.owner is Owner.ASSISTANT and c.owner_reason == ""
    assert (c.auto_replies, c.contact_requests, c.offtopic_streak) == (0, 0, 0)
    assert gate(c).action is Action.REPLY


def test_auto_reply_cap_hands_off():
    c = Conversation("k", auto_replies=6)
    g = gate(c, limits=Limits(max_auto_replies=6))
    assert g.action is Action.HANDOFF_REPLY and "sınır" in g.reason
    assert gate(Conversation("k", auto_replies=5)).action is Action.REPLY


def test_handoff_reply_once_then_silent():
    c = Conversation("k", auto_replies=6)
    g = gate(c)
    assert g.action is Action.HANDOFF_REPLY
    mark_handed_off(c, g.reason)
    assert gate(c).action is Action.SILENT and c.owner is Owner.HANDED_OFF


def test_contact_never_given_hands_off_after_two_asks():
    c = Conversation("k")
    step(c, Intent.QUANTITY_OR_QUOTE)           # 1. istek
    assert gate(c, incoming_contact=ONLY_EMAIL).action is Action.REPLY
    step(c, Intent.QUANTITY_OR_QUOTE)           # 2. istek
    assert c.contact_requests == 2
    g = gate(c, incoming_contact=ONLY_EMAIL)
    assert g.action is Action.HANDOFF_REPLY and "iletişim" in g.reason


def test_incoming_mail_completing_contact_avoids_handoff():
    c = Conversation("k")
    step(c, Intent.QUANTITY_OR_QUOTE)
    step(c, Intent.QUANTITY_OR_QUOTE)
    assert gate(c, incoming_contact=FULL).action is Action.REPLY


def test_phone_required_counts_as_missing():
    c = Conversation("k", contact=ContactInfo(email="a@b.com", name="Ali"), quote_intent=True, contact_requests=2)
    s = ConversationSettings(phone_required=True)
    assert gate(c, settings=s).action is Action.HANDOFF_REPLY
    assert gate(c).action is Action.REPLY  # telefon zorunlu değil: iletişim tam


def test_contact_limit_ignored_without_quote_intent():
    assert gate(Conversation("k", contact_requests=5)).action is Action.REPLY


def test_offtopic_streak_hands_off_and_resets_on_real_intent():
    c = Conversation("k")
    step(c, Intent.OTHER)
    assert gate(c).action is Action.REPLY
    step(c, Intent.OTHER)
    assert gate(c).action is Action.HANDOFF_REPLY
    c2 = Conversation("k2")
    step(c2, Intent.OTHER)
    step(c2, Intent.STOCK_OR_SPEC)
    step(c2, Intent.OTHER)
    assert c2.offtopic_streak == 1 and gate(c2).action is Action.REPLY


def test_contact_requests_not_counted_when_contact_complete_or_no_reply():
    c = Conversation("k")
    step(c, Intent.QUANTITY_OR_QUOTE, contact=FULL)
    assert c.contact_requests == 0
    c2 = Conversation("k2")
    step(c2, Intent.QUANTITY_OR_QUOTE, replied=False)
    assert c2.contact_requests == 0


@pytest.mark.parametrize("field", ["max_auto_replies", "max_contact_requests", "max_offtopic"])
def test_limits_validate(field):
    with pytest.raises(ValueError):
        Limits(**{field: 0})
