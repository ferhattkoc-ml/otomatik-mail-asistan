from posta.cleaning import MAX_BODY_CHARS, clean_email, html_to_text
from posta.models import Email


def mail(text="", html=""):
    return Email(message_id="<1@x>", sender="ali@musteri.com", text=text, html=html)


def body(text):
    return clean_email(mail(text)).body


# --- alıntılar -----------------------------------------------------------


def test_plain_text_unchanged():
    assert body("2x10 vida var mı?\nFiyatı nedir?") == "2x10 vida var mı?\nFiyatı nedir?"


def test_quoted_lines_removed():
    c = clean_email(mail("Tamam, 500 adet.\n> eski metin\n> daha eski"))
    assert c.body == "Tamam, 500 adet."
    assert c.had_quote


def test_english_wrote_header_with_unquoted_rest_is_cut():
    text = "500 adet istiyorum.\n\nOn Mon, 21 Dec 2026 at 10:00, Firma <info@firma.com> wrote:\nSize nasıl yardımcı olabilirim?"
    assert body(text) == "500 adet istiyorum."


def test_turkish_wrote_header_cut():
    text = "Evet kabul.\n\n21 Ara 2026 Pzt 10:00 tarihinde Firma <info@firma.com> şunu yazdı:\nEski cevap"
    assert body(text) == "Evet kabul."


def test_wrapped_wrote_header_cut():
    text = "Tamam.\n\nOn Mon, 21 Dec 2026 at 10:00, Firma Destek Ekibi\n<info@firma.com> wrote:\nEski"
    assert body(text) == "Tamam."


def test_bottom_posting_keeps_reply_below_quoted_block():
    text = "On Mon, Firma wrote:\n> Kaç adet?\n\n500 adet.\n"
    assert body(text) == "500 adet."


def test_original_message_divider_cut():
    text = "Tamam.\n\n-----Original Message-----\nFrom: x\nSent: y\nEski"
    assert body(text) == "Tamam."


def test_outlook_header_block_cut():
    text = "Tamam.\n\nFrom: Firma <info@firma.com>\nSent: Monday, December 21, 2026 10:00\nTo: Ali\nSubject: Re: soru\n\nEski metin"
    assert body(text) == "Tamam."


def test_outlook_turkish_header_block_cut():
    text = "Tamam.\n\nGönderen: Firma\nGönderilme: 21 Aralık 2026\nKime: Ali\nKonu: soru\n\nEski"
    assert body(text) == "Tamam."


def test_outlook_underscore_divider_cut():
    text = "Tamam.\n________________________________\nFrom: Firma\nSent: x\nEski"
    assert body(text) == "Tamam."


# --- benzer görünen ama gerçek metin -------------------------------------


def test_customer_text_starting_with_from_is_kept():
    text = "From: İzmir'deyiz, kargo kaç günde gelir?\nM4 somun istiyoruz."
    assert "kargo kaç günde" in body(text)
    assert "M4 somun" in body(text)


def test_sentence_with_wrote_in_middle_is_kept():
    text = "Geçen hafta sizin yazdığınız teklif için on the phone he wrote: tamam dedi.\nFiyat güncel mi?"
    assert "Fiyat güncel mi?" in body(text)


def test_sentence_ending_with_yazdi_but_short_is_kept():
    # Çok kısa satırlar başlık sayılmaz (en az 5 karakterlik tarih/ad kısmı gerekir)
    assert "Ali yazdı:" in body("Ali yazdı:\nM4 var mı?")


def test_double_dash_in_text_not_signature_delimiter():
    assert "a--b" in body("kod a--b olmalı\nvar mı?")


# --- imza ----------------------------------------------------------------


def test_signature_delimiter_splits_signature():
    c = clean_email(mail("500 adet.\n-- \nAli Yılmaz\n0532 111 22 33"))
    assert c.body == "500 adet."
    assert "0532 111 22 33" in c.signature


def test_mobile_footer_moved_to_signature():
    c = clean_email(mail("500 adet var mı?\n\nSent from my iPhone"))
    assert c.body == "500 adet var mı?"
    assert "iPhone" in c.signature


def test_turkish_mobile_footer():
    c = clean_email(mail("Var mı?\n\niPhone'umdan gönderildi"))
    assert c.body == "Var mı?"


def test_closing_greeting_stays_in_body():
    c = clean_email(mail("Var mı?\n\nSaygılarımla,\nAli Yılmaz"))
    assert "Saygılarımla" in c.body and c.signature == ""


# --- HTML ----------------------------------------------------------------


def test_html_only_mail():
    c = clean_email(mail(html="<html><head><style>p{}</style></head><body><p>M4 somun</p><p>var mı?</p></body></html>"))
    assert c.body == "M4 somun\nvar mı?"


def test_html_blockquote_dropped_and_flagged():
    c = clean_email(mail(html="<div>Tamam.</div><blockquote>Eski metin</blockquote>"))
    assert c.body == "Tamam."
    assert c.had_quote


def test_html_entities_and_script_removed():
    text, _ = html_to_text("<script>alert(1)</script>5 &lt; 10 &amp; M4&nbsp;vida")
    assert "alert" not in text
    assert "5 < 10 & M4" in text


def test_text_part_preferred_over_html():
    assert clean_email(mail(text="Düz metin", html="<p>HTML metin</p>")).body == "Düz metin"


# --- biçim ve sınırlar ---------------------------------------------------


def test_blank_lines_collapsed_and_trimmed():
    assert body("\n\nA\n\n\n\n\nB\n\n") == "A\n\nB"


def test_crlf_and_nbsp_normalised():
    assert body("A\r\nB\u00a0C") == "A\nB C"


def test_long_body_truncated_and_flagged():
    c = clean_email(mail("x" * (MAX_BODY_CHARS + 500)))
    assert len(c.body) == MAX_BODY_CHARS and c.truncated


def test_empty_mail():
    c = clean_email(mail(""))
    assert c.body == "" and c.signature == ""
