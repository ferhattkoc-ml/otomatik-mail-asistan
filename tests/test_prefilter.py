import pytest

from posta.models import Email
from posta.prefilter import SkipReason, Verdict, prefilter


def make(**kw) -> Email:
    base = dict(
        message_id="<1@example.com>",
        sender="ali@musteri.com",
        subject="2 mm x 10 mm vida var mı?",
        text="Merhaba, 2 mm çaplı 10 mm uzunlukta vida var mı?",
    )
    base.update(kw)
    return Email(**base)


# --- Normal mail işlenmeli -------------------------------------------------


def test_normal_customer_mail_is_processed():
    d = prefilter(make())
    assert d.verdict is Verdict.PROCESS
    assert d.reason is None


@pytest.mark.parametrize(
    "subject",
    [
        "Otomatik vida makinesi hakkında",  # "otomatik" geçiyor ama cevap değil
        "Fiyat soruyorum",
        "Re: Teklif talebi",
        "Ofis malzemeleri için vida",  # "ofis" geçiyor ama ofis dışı cevabı değil
    ],
)
def test_real_questions_are_not_dropped(subject):
    assert prefilter(make(subject=subject)).verdict is Verdict.PROCESS


def test_auto_submitted_no_is_processed():
    # RFC 3834: "no" insan tarafından yazıldığı anlamına gelir
    d = prefilter(make(headers={"Auto-Submitted": "no"}))
    assert d.verdict is Verdict.PROCESS


# --- Gönderen -------------------------------------------------------------


@pytest.mark.parametrize("sender", ["", "   ", "adres-yok", None])
def test_missing_or_invalid_sender_is_skipped(sender):
    d = prefilter(make(sender=sender or ""))
    assert d.skip
    assert d.reason is SkipReason.NO_SENDER


def test_own_address_is_skipped_case_insensitive():
    d = prefilter(make(sender="Satis@Firma.com"), own_addresses=["satis@firma.com"])
    assert d.reason is SkipReason.SELF


# --- Otomatik cevaplar -----------------------------------------------------


@pytest.mark.parametrize("value", ["auto-replied", "auto-generated", "Auto-Replied"])
def test_auto_submitted_header_is_skipped(value):
    d = prefilter(make(headers={"Auto-Submitted": value}))
    assert d.reason is SkipReason.AUTO_REPLY


def test_header_names_are_case_insensitive():
    d = prefilter(make(headers={"auto-submitted": "auto-replied"}))
    assert d.reason is SkipReason.AUTO_REPLY


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Auto-Response-Suppress": "All"},
        {"X-Autoreply": "yes"},
        {"x-autorespond": "1"},
        {"Precedence": "auto_reply"},
        {"Precedence": "Auto-Reply"},
    ],
)
def test_other_auto_reply_headers_are_skipped(headers):
    d = prefilter(make(headers=headers))
    assert d.reason is SkipReason.AUTO_REPLY


@pytest.mark.parametrize(
    "subject",
    [
        "Automatic reply: Teklif talebi",
        "Out of Office: ben tatildeyim",
        "OTOMATİK YANIT: Fiyat sorusu",  # büyük İ ve Türkçe harfler
        "Otomatik Cevap: Re: Teklif",
        "Re: Otomatik yanıt: Vida",
        "Ofis dışında: 10 Ocak'a kadar",
    ],
)
def test_out_of_office_subjects_are_skipped(subject):
    d = prefilter(make(subject=subject))
    assert d.reason is SkipReason.OUT_OF_OFFICE


# --- Bounce ---------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(sender="MAILER-DAEMON@mail.example.com"),
        dict(sender="postmaster@mail.example.com"),
        dict(headers={"Return-Path": "<>"}),
        dict(headers={"Content-Type": "multipart/report; report-type=delivery-status; boundary=x"}),
        dict(subject="Undelivered Mail Returned to Sender"),
        dict(subject="Mail delivery failed: returning message to sender"),
        dict(subject="Teslim edilemedi: teklif"),
    ],
)
def test_bounces_are_skipped(kwargs):
    d = prefilter(make(**kwargs))
    assert d.reason is SkipReason.BOUNCE


# --- Bülten ---------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"List-Unsubscribe": "<mailto:cik@bulten.com>"},
        {"List-Id": "<bulten.example.com>"},
        {"Precedence": "bulk"},
        {"Precedence": "junk"},
        {"Precedence": "list"},
    ],
)
def test_newsletters_are_skipped(headers):
    d = prefilter(make(headers=headers))
    assert d.reason is SkipReason.NEWSLETTER


def test_precedence_normal_value_is_processed():
    assert prefilter(make(headers={"Precedence": "first-class"})).verdict is Verdict.PROCESS


# --- Cevap verilemeyen adresler -----------------------------------------------


@pytest.mark.parametrize(
    "sender",
    [
        "noreply@firma.com",
        "no-reply@firma.com",
        "no_reply@firma.com",
        "do-not-reply@firma.com",
        "donotreply@firma.com",
        "NoReply@Firma.com",
        "bounces@firma.com",
    ],
)
def test_no_reply_addresses_are_skipped(sender):
    d = prefilter(make(sender=sender))
    assert d.reason is SkipReason.NO_REPLY_ADDRESS


@pytest.mark.parametrize("sender", ["replyali@firma.com", "ali.noreplyson@firma.com", "reply@firma.com"])
def test_lookalike_addresses_are_processed(sender):
    assert prefilter(make(sender=sender)).verdict is Verdict.PROCESS


# --- Karar nesnesi -------------------------------------------------------------


def test_skip_decision_carries_reason_and_detail():
    d = prefilter(make(headers={"List-Id": "<x>"}))
    assert d.skip
    assert d.detail
