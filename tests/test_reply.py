import pytest

from posta.models import Email
from posta.reply import (
    MAX_REFERENCES,
    build_reply_headers,
    make_message_id,
    normalize_message_id,
    reply_subject,
)


def mail(**kw):
    base = dict(message_id="<m3@musteri.com>", sender="ali@musteri.com", subject="Vida fiyatı")
    base.update(kw)
    return Email(**base)


# --- konu ---------------------------------------------------------------


@pytest.mark.parametrize(
    "subject, expected",
    [("Vida fiyatı", "Re: Vida fiyatı"), ("Re: Vida fiyatı", "Re: Vida fiyatı"), ("RE: RE: x", "Re: x"),
     ("Ynt: x", "Re: x"), ("YNT: Re: x", "Re: x"), ("Fwd: x", "Re: Fwd: x"), ("", "Re: Talebiniz"),
     ("  ", "Re: Talebiniz"), ("Re:", "Re: Talebiniz"), ("Research raporu", "Re: Research raporu"),
     ("Reçete", "Re: Reçete")],
)
def test_reply_subject(subject, expected):
    assert reply_subject(subject) == expected


def test_subject_header_injection_neutralised():
    out = reply_subject("x\r\nBcc: evil@x.com")
    assert "\n" not in out and "\r" not in out


def test_long_subject_truncated():
    assert len(reply_subject("a" * 1000)) <= 204


# --- zincir -------------------------------------------------------------


def test_first_reply_references_only_original():
    h = build_reply_headers(mail(message_id="<m1@musteri.com>"))
    assert h.in_reply_to == "<m1@musteri.com>" and h.references == ("<m1@musteri.com>",)


def test_references_chain_extended():
    h = build_reply_headers(mail(headers={"References": "<m1@a.com> <m2@b.com>"}))
    assert h.references == ("<m1@a.com>", "<m2@b.com>", "<m3@musteri.com>")


def test_references_deduplicated():
    h = build_reply_headers(mail(headers={"References": "<m3@musteri.com> <m1@a.com>"}))
    assert h.references == ("<m3@musteri.com>", "<m1@a.com>")


def test_references_header_case_and_folding():
    h = build_reply_headers(mail(headers={"references": "<m1@a.com>\r\n <m2@b.com>"}))
    assert h.references[:2] == ("<m1@a.com>", "<m2@b.com>")


def test_long_chain_keeps_root_and_newest():
    refs = " ".join(f"<m{i}@a.com>" for i in range(50))
    h = build_reply_headers(mail(headers={"References": refs}))
    assert len(h.references) == MAX_REFERENCES
    assert h.references[0] == "<m0@a.com>" and h.references[-1] == "<m3@musteri.com>"


def test_garbage_in_references_ignored():
    h = build_reply_headers(mail(headers={"References": "yarım <x@ <a b@c> <ok@d.com>"}))
    assert h.references == ("<ok@d.com>", "<m3@musteri.com>")


@pytest.mark.parametrize("raw, expected", [("abc@x.com", "<abc@x.com>"), ("<abc@x.com>", "<abc@x.com>"),
                                           ("", None), ("<a b@x.com>", None), ("noat", None), ("<>", None)])
def test_normalize_message_id(raw, expected):
    assert normalize_message_id(raw) == expected


def test_invalid_original_message_id_gives_no_in_reply_to():
    h = build_reply_headers(mail(message_id="bozuk id"))
    assert h.in_reply_to is None and "In-Reply-To" not in h.as_dict()


# --- alıcı --------------------------------------------------------------


def test_reply_goes_to_from_not_reply_to():
    h = build_reply_headers(mail(headers={"Reply-To": "kurban@third.com"}))
    assert h.to == "ali@musteri.com"


def test_no_cc_or_bcc_headers():
    d = build_reply_headers(mail(headers={"Cc": "x@y.com"})).as_dict()
    assert "Cc" not in d and "Bcc" not in d


def test_sender_with_newline_cannot_inject_header():
    h = build_reply_headers(mail(sender="ali@musteri.com\r\nBcc: evil@x.com"))
    assert "\n" not in h.to and "\r" not in h.to


@pytest.mark.parametrize("sender", ["", "adres-yok", "   "])
def test_invalid_sender_rejected(sender):
    with pytest.raises(ValueError):
        build_reply_headers(mail(sender=sender))


# --- otomatik gönderim işareti ------------------------------------------


def test_automatic_reply_marked():
    d = build_reply_headers(mail(), automatic=True).as_dict()
    assert d["Auto-Submitted"] == "auto-replied" and d["X-Auto-Response-Suppress"] == "All"


def test_human_approved_reply_not_marked():
    d = build_reply_headers(mail(), automatic=False).as_dict()
    assert "Auto-Submitted" not in d


def test_our_own_auto_reply_would_be_skipped_by_prefilter():
    from posta.prefilter import prefilter
    ours = Email(message_id="<x@firma.com>", sender="info@firma.com", subject="Re: x",
                 headers=build_reply_headers(mail(), automatic=True).extra)
    assert prefilter(ours).skip


# --- Message-ID ---------------------------------------------------------


def test_make_message_id_unique_and_valid():
    a, b = make_message_id("firma.com"), make_message_id("firma.com")
    assert a != b and normalize_message_id(a) == a and a.endswith("@firma.com>")


@pytest.mark.parametrize("domain", ["", "a b.com", "firma..com", "x@y.com", "firma.com>\r\nBcc: x", "-a.com"])
def test_make_message_id_rejects_bad_domain(domain):
    with pytest.raises(ValueError):
        make_message_id(domain)


def test_as_dict_includes_message_id():
    d = build_reply_headers(mail()).as_dict(message_id="<n@firma.com>")
    assert d["Message-ID"] == "<n@firma.com>" and d["To"] == "ali@musteri.com"
