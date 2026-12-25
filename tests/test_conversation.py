import pytest

from posta.cleaning import clean_email
from posta.conversation import (
    ContactInfo,
    Conversation,
    ConversationSettings,
    ConversationStore,
    Stage,
    advance,
    extract_contact,
    missing_contact_fields,
    thread_key,
)
from posta.models import Email
from posta.understanding import Intent


def mail(text="", *, sender="ali@firma.com", name="", mid="<m1@x>", headers=None, **kw):
    return Email(message_id=mid, sender=sender, sender_name=name, text=text, headers=headers or {}, **kw)


# --- zincir anahtarı -------------------------------------------------------


def test_new_mail_keys_by_own_id():
    assert thread_key(mail(mid="<A@X>")) == "<a@x>"


def test_reply_uses_first_reference():
    m = mail(mid="<c@x>", headers={"References": "<a@x> <b@x>", "In-Reply-To": "<b@x>"})
    assert thread_key(m) == "<a@x>"


def test_in_reply_to_without_references():
    assert thread_key(mail(mid="<c@x>", headers={"In-Reply-To": "<b@x>"})) == "<b@x>"


def test_header_names_are_case_insensitive():
    assert thread_key(mail(mid="<c@x>", headers={"references": "<a@x>"})) == "<a@x>"


def test_whole_thread_shares_a_conversation():
    store = ConversationStore()
    first = mail(mid="<a@x>")
    reply = mail(mid="<b@x>", headers={"In-Reply-To": "<a@x>"})
    later = mail(mid="<c@x>", headers={"References": "<a@x> <b@x>"})
    assert store.get_or_create(first) is store.get_or_create(reply) is store.get_or_create(later)
    assert len(store) == 1
    assert store.get_or_create(mail(mid="<z@x>")) is not store.get_or_create(first)


# --- iletişim çıkarma ------------------------------------------------------


def test_email_comes_from_header_lowercased():
    assert extract_contact(mail(sender="Ali@Firma.COM")).email == "ali@firma.com"


def test_name_from_display_name():
    assert extract_contact(mail(name="Ali Yılmaz")).name == "Ali Yılmaz"


@pytest.mark.parametrize("bad", ["ali@firma.com", "Satış 2", "<Ali>", "A", ""])
def test_unusable_display_names_are_ignored(bad):
    assert extract_contact(mail("vida var mı", name=bad)).name == ""


def test_name_from_text_after_closing():
    c = extract_contact(mail("3 mm vida var mı?\n\nSaygılarımla,\nAyşe Demir\n"))
    assert c.name == "Ayşe Demir"


def test_display_name_wins_over_text():
    assert extract_contact(mail("Teşekkürler\nAyşe Demir", name="Ali Yılmaz")).name == "Ali Yılmaz"


@pytest.mark.parametrize("line", ["Demir Çelik A.Ş.", "Satış Departmanı 3", "İyi Günler", "ali@firma.com", "Çok Uzun Bir Ad Soyad Daha"])
def test_non_names_after_closing_are_ignored(line):
    assert extract_contact(mail(f"vida var mı\nSaygılarımla,\n{line}")).name == ""


def test_no_guessing_from_plain_sentences():
    assert extract_contact(mail("Merhaba Ahmet Bey, vida var mı")).name == ""


def test_phone_from_body():
    assert extract_contact(mail("Beni arayın: 0532 123 45 67")).phone == "0532 123 45 67"


def test_phone_from_signature():
    text = "vida var mı\n\n-- \nAli Yılmaz\nTel: +90 532 123 45 67\n"
    assert "532" in extract_contact(mail(text)).phone


def test_first_phone_wins():
    c = extract_contact(mail("0532 111 22 33 veya 0533 444 55 66"))
    assert c.phone == "0532 111 22 33"


def test_product_codes_are_not_phones():
    assert extract_contact(mail("V-0310 kodlu vida 5000 adet, 12345 sipariş")).phone == ""


def test_phone_in_quoted_history_is_ignored():
    text = "evet olur\n\n> Bizi arayın: 0212 555 11 22\n> Örnek A.Ş."
    assert extract_contact(mail(text)).phone == ""


def test_nothing_found_stays_empty():
    c = extract_contact(mail("vida var mı", sender="x@y.com"))
    assert (c.name, c.phone, c.company) == ("", "", "")


def test_uses_given_cleaned_mail():
    m = mail("vida var mı")
    assert extract_contact(m, clean_email(m)) == extract_contact(m)


# --- eksik alanlar ---------------------------------------------------------


def test_missing_fields_default_needs_only_email_and_name():
    assert missing_contact_fields(ContactInfo(email="a@b.com")) == ["name"]
    assert missing_contact_fields(ContactInfo(email="a@b.com", name="Ali Yılmaz")) == []


def test_phone_required_setting():
    s = ConversationSettings(phone_required=True)
    assert missing_contact_fields(ContactInfo(email="a@b.com", name="Ali Yılmaz"), s) == ["phone"]
    assert missing_contact_fields(ContactInfo(email="a@b.com", name="Ali Yılmaz", phone="05"), s) == []


def test_merge_fills_gaps_but_never_overwrites():
    a = ContactInfo(email="a@b.com", name="Ali Yılmaz")
    a.merge(ContactInfo(email="x@y.com", name="Veli", phone="0532 111 22 33"))
    assert (a.email, a.name, a.phone) == ("a@b.com", "Ali Yılmaz", "0532 111 22 33")


# --- aşamalar --------------------------------------------------------------


def run(conv, text="", intent=Intent.STOCK_OR_SPEC, **kw):
    n = len(conv.message_ids) + 1
    return advance(conv, mail(text, mid=f"<m{n}@x>", name=kw.pop("name", "")), intent, **kw)


def test_first_answered_mail():
    c = Conversation("k")
    assert run(c) is Stage.ANSWERED and c.auto_replies == 1


def test_not_replied_stays_question():
    c = Conversation("k")
    assert run(c, replied=False) is Stage.QUESTION and c.auto_replies == 0


def test_quote_without_name_requests_contact():
    c = Conversation("k")
    assert run(c, intent=Intent.QUANTITY_OR_QUOTE) is Stage.CONTACT_REQUESTED
    assert c.quote_intent


def test_quote_with_display_name_is_ready_immediately():
    c = Conversation("k")
    assert run(c, intent=Intent.QUANTITY_OR_QUOTE, name="Ali Yılmaz") is Stage.REQUEST_READY


def test_contact_arrives_in_followup_mail():
    c = Conversation("k")
    run(c, intent=Intent.QUANTITY_OR_QUOTE)
    assert c.stage is Stage.CONTACT_REQUESTED
    assert run(c, "Adım Ayşe Demir\nSaygılarımla,\nAyşe Demir", intent=Intent.OTHER) is Stage.REQUEST_READY
    assert c.contact.name == "Ayşe Demir"


def test_followup_without_quote_intent_keeps_quote_intent():
    c = Conversation("k")
    run(c, intent=Intent.QUANTITY_OR_QUOTE, name="Ali Yılmaz")
    assert run(c, intent=Intent.GENERAL_INFO, name="Ali Yılmaz") is Stage.REQUEST_READY


def test_complete_contact_but_no_items_is_contact_received():
    c = Conversation("k")
    assert run(c, intent=Intent.QUANTITY_OR_QUOTE, name="Ali Yılmaz", has_items=False) is Stage.CONTACT_RECEIVED
    assert run(c, intent=Intent.QUANTITY_OR_QUOTE, name="Ali Yılmaz", has_items=True) is Stage.REQUEST_READY


def test_stage_never_goes_back():
    c = Conversation("k")
    run(c, intent=Intent.QUANTITY_OR_QUOTE, name="Ali Yılmaz")
    assert run(c, intent=None, replied=False, name="Ali Yılmaz") is Stage.REQUEST_READY


def test_understanding_failure_is_handled():
    c = Conversation("k")
    assert run(c, intent=None) is Stage.ANSWERED


def test_phone_required_blocks_ready_until_phone():
    s = ConversationSettings(phone_required=True)
    c = Conversation("k")
    assert run(c, intent=Intent.QUANTITY_OR_QUOTE, name="Ali Yılmaz", settings=s) is Stage.CONTACT_REQUESTED
    assert run(c, "0532 111 22 33", intent=Intent.OTHER, name="Ali Yılmaz", settings=s) is Stage.REQUEST_READY


def test_message_ids_are_recorded_once():
    c = Conversation("k")
    m = mail("a", mid="<same@x>")
    advance(c, m, Intent.OTHER)
    advance(c, m, Intent.OTHER)
    assert c.message_ids == ["<same@x>"]


def test_explicit_contact_overrides_extraction():
    c = Conversation("k")
    advance(c, mail("x"), Intent.QUANTITY_OR_QUOTE, contact=ContactInfo(email="a@b.com", name="Ali Yılmaz"))
    assert c.stage is Stage.REQUEST_READY


def test_name_from_signature_block():
    text = "vida var mı\n\n-- \nAyşe Demir\nTel: 0532 111 22 33\n"
    c = extract_contact(mail(text))
    assert c.name == "Ayşe Demir" and c.phone == "0532 111 22 33"
