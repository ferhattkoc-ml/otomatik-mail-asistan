from posta.content_kind import ContentKind, classify_content
from posta.models import Attachment, Email


def mail(text="2x10 vida var mı?", subject="Soru", attachments=(), html=""):
    return Email(
        message_id="<1@x>",
        sender="ali@musteri.com",
        subject=subject,
        text=text,
        html=html,
        attachments=list(attachments),
    )


def pdf(name="cizim.pdf", size=200_000):
    return Attachment(filename=name, content_type="application/pdf", size=size)


def logo(size=4_000, inline=True):
    return Attachment(filename="image001.png", content_type="image/png", size=size, inline=inline)


# --- düz mail ------------------------------------------------------------


def test_plain_mail():
    c = classify_content(mail())
    assert c.plain and not c.handoff and not c.ack_reply


# --- ekler ---------------------------------------------------------------


def test_pdf_attachment():
    c = classify_content(mail(attachments=[pdf()]))
    assert ContentKind.ATTACHMENT in c.kinds
    assert c.handoff and c.ack_reply
    assert c.attachment_names == ("cizim.pdf",)


def test_small_inline_signature_logo_is_not_attachment():
    c = classify_content(mail(attachments=[logo()]))
    assert c.plain


def test_large_inline_image_is_attachment():
    c = classify_content(mail(attachments=[logo(size=900_000)]))
    assert ContentKind.ATTACHMENT in c.kinds


def test_small_image_not_inline_is_attachment():
    # Satır içi değil: müşterinin bilerek eklediği küçük bir fotoğraf olabilir.
    c = classify_content(mail(attachments=[logo(inline=False)]))
    assert ContentKind.ATTACHMENT in c.kinds


def test_unknown_size_inline_image_counts_as_attachment():
    # Boyutu bilinmiyorsa emin değiliz, ek sayarız.
    c = classify_content(mail(attachments=[logo(size=0)]))
    assert ContentKind.ATTACHMENT in c.kinds


def test_logo_plus_pdf_reports_only_pdf():
    c = classify_content(mail(attachments=[logo(), pdf()]))
    assert c.attachment_names == ("cizim.pdf",)


# --- yalnız görsel / boş -------------------------------------------------


def test_image_only():
    photo = Attachment(filename="foto.jpg", content_type="image/jpeg", size=500_000)
    c = classify_content(mail(text="", attachments=[photo]))
    assert ContentKind.IMAGE_ONLY in c.kinds and c.ack_reply


def test_image_with_question_is_not_image_only():
    photo = Attachment(filename="foto.jpg", content_type="image/jpeg", size=500_000)
    c = classify_content(mail(text="Bu vidanın aynısı var mı?", attachments=[photo]))
    assert ContentKind.IMAGE_ONLY not in c.kinds
    assert ContentKind.ATTACHMENT in c.kinds


def test_only_quoted_text_counts_as_no_text():
    photo = Attachment(filename="foto.jpg", content_type="image/jpeg", size=500_000)
    c = classify_content(mail(text="> eski mail metni\n> devamı", attachments=[photo]))
    assert ContentKind.IMAGE_ONLY in c.kinds


def test_empty_mail():
    c = classify_content(mail(text="  \n "))
    assert ContentKind.EMPTY in c.kinds and c.handoff and not c.ack_reply


def test_empty_text_but_html_body_is_not_empty():
    c = classify_content(mail(text="", html="<p>M4 somun var mı</p>"))
    assert c.plain


def test_html_tags_only_is_empty():
    c = classify_content(mail(text="", html="<div><br></div>"))
    assert ContentKind.EMPTY in c.kinds


def test_short_real_answer_is_not_empty():
    assert classify_content(mail(text="M4")).plain


# --- iletilmiş mail ------------------------------------------------------


def test_forward_subject():
    c = classify_content(mail(subject="Fwd: teklif"))
    assert ContentKind.FORWARDED in c.kinds and c.handoff and not c.ack_reply


def test_turkish_forward_subject():
    assert ContentKind.FORWARDED in classify_content(mail(subject="İLT: teklif")).kinds


def test_forward_marker_in_body():
    body = "Bakar mısın\n\n---------- Forwarded message ---------\nFrom: x"
    assert ContentKind.FORWARDED in classify_content(mail(text=body)).kinds


def test_rfc822_attachment_is_forward():
    eml = Attachment(filename="mesaj.eml", content_type="message/rfc822", size=5_000)
    assert ContentKind.FORWARDED in classify_content(mail(attachments=[eml])).kinds


def test_reply_is_not_forward():
    assert classify_content(mail(subject="Re: Fwd: teklif")).plain


def test_forward_word_mid_sentence_is_not_forward():
    text = "Önceki forwarded message konusunda sorum var, 3x20 vida var mı?"
    assert classify_content(mail(text=text, subject="Soru")).plain


def test_subject_with_fw_inside_word_is_not_forward():
    assert classify_content(mail(subject="Fwd-uyumlu vida")).plain
