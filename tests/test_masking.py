import pytest

from posta.masking import (
    Masked,
    find_residual,
    iban_ok,
    luhn_ok,
    mask,
    prepare_for_model,
    tc_ok,
    unmask,
)

TC = "10000000146"          # geçerli sağlama toplamı
IBAN = "TR330006100519786457841326"
CARD = "4111111111111111"   # Luhn geçerli


def masked(text):
    return mask(text).text


# --- sağlama toplamı yardımcıları --------------------------------------


def test_checksums():
    assert tc_ok(TC) and not tc_ok("10000000147") and not tc_ok("01234567890")
    assert iban_ok(IBAN) and not iban_ok("TR330006100519786457841327")
    assert luhn_ok(CARD) and not luhn_ok("4111111111111112")


# --- e-posta ------------------------------------------------------------


@pytest.mark.parametrize("addr", ["ali@firma.com", "ali.veli+vida@alt.firma.com.tr", "a_b-c@x.io"])
def test_email_masked(addr):
    assert masked(f"Bana {addr} adresinden yazın") == "Bana [E-POSTA_1] adresinden yazın"


def test_email_in_angle_brackets_and_with_punctuation():
    assert masked("<ali@firma.com>,") == "<[E-POSTA_1]>,"


def test_at_sign_without_domain_not_masked():
    assert masked("M4@10 vida") == "M4@10 vida"


# --- telefon ------------------------------------------------------------


@pytest.mark.parametrize(
    "phone",
    [
        "0532 111 22 33",
        "0532-111-22-33",
        "0532.111.22.33",
        "05321112233",
        "+90 532 111 22 33",
        "+905321112233",
        "0090 532 111 22 33",
        "(0532) 111 22 33",
        "532 111 22 33",
        "0212 555 12 34",
        "(212) 555 12 34",
        "+49 170 1234567",
    ],
)
def test_phone_formats_masked(phone):
    out = masked(f"Beni {phone} numarasından arayın")
    assert out == "Beni [TELEFON_1] numarasından arayın", phone


def test_phone_followed_by_turkish_suffix():
    assert masked("0532 111 22 33'ten arayın") == "[TELEFON_1]'ten arayın"


def test_two_phones_get_two_placeholders():
    out = masked("0532 111 22 33 veya 0533 444 55 66")
    assert out == "[TELEFON_1] veya [TELEFON_2]"


def test_same_phone_twice_same_placeholder():
    out = masked("0532 111 22 33 ... tekrar 0532-111-22-33")
    assert out == "[TELEFON_1] ... tekrar [TELEFON_1]"


# --- TC / IBAN / kart ---------------------------------------------------


def test_tc_masked():
    assert masked(f"TC no {TC} dir") == "TC no [TC_1] dir"


@pytest.mark.parametrize(
    "iban",
    [IBAN, "TR33 0006 1005 1978 6457 8413 26", "tr33 0006 1005 1978 6457 8413 26",
     "TR33-0006-1005-1978-6457-8413-26"],
)
def test_iban_masked(iban):
    assert masked(f"IBAN: {iban} teşekkürler") == "IBAN: [IBAN_1] teşekkürler"


def test_foreign_iban_masked():
    assert masked("DE89 3704 0044 0532 0130 00 hesabına") == "[IBAN_1] hesabına"


@pytest.mark.parametrize("card", [CARD, "4111 1111 1111 1111", "4111-1111-1111-1111"])
def test_card_masked(card):
    assert masked(f"kart {card} son") == "kart [KART_1] son"


def test_mixed_message_all_kinds():
    text = f"Ali, {TC}, 0532 111 22 33, ali@x.com, {IBAN}, {CARD}"
    out = masked(text)
    for label in ("TC_1", "TELEFON_1", "E-POSTA_1", "IBAN_1", "KART_1"):
        assert f"[{label}]" in out
    assert not find_residual(out)


# --- yanlış yakalama (maskelenmemeli) -----------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "2x10 vida 500 adet",
        "DIN 933 M8x40 A2-70 kodlu vida",
        "Ürün kodu VD-2010-304",
        "Sipariş no: 5321112233",          # ön eksiz, ayraçsız 10 hane
        "Sipariş no 20261225001",          # 11 hane ama TC sağlaması tutmaz
        "Sipariş 1234567890123456",        # 16 hane ama Luhn tutmaz
        "Stok: 100 200 300 400",
        "Fiyat 1.250,50 TL, KDV %20",
        "12.03.2026 tarihinde",
        "90 250 100 adet",
        "TR2026 kampanya kodu",
        "SKU5321112233",
    ],
)
def test_not_masked(text):
    assert masked(text) == text


# --- geri koyma ---------------------------------------------------------


def test_unmask_restores():
    m = mask("0532 111 22 33 ve ali@x.com")
    assert unmask(f"Size {m.text} ile ulaşırız", m.mapping) == "Size 0532 111 22 33 ve ali@x.com ile ulaşırız"


def test_unmask_unknown_placeholder_left_alone():
    assert unmask("[TELEFON_9]", {}) == "[TELEFON_9]"


def test_mapping_not_in_masked_text():
    m = mask("ali@x.com")
    assert "ali@x.com" not in m.text


# --- ikinci tarama ve başarısızlık --------------------------------------


def test_find_residual_clean_text():
    assert find_residual("[TELEFON_1] numaralı müşteri, 2x10 vida") == []


def test_find_residual_detects_leftovers():
    assert "email" in find_residual("yaz: ali@x.com")
    assert "phone" in find_residual("ara 0532 111 22 33")
    assert "tc" in find_residual(f"tc {TC}")
    assert "card" in find_residual(f"kart {CARD}")
    assert "iban" in find_residual(f"iban {IBAN}")


def test_prepare_ok():
    r = prepare_for_model("0532 111 22 33 numaralı müşteri 2x10 vida soruyor")
    assert r.ok and "0532" not in r.text and r.mapping["[TELEFON_1]"] == "0532 111 22 33"


def test_prepare_blocks_when_masker_raises():
    def boom(text):
        raise RuntimeError("regex hatası")

    r = prepare_for_model("merhaba", masker=boom)
    assert not r.ok and r.reason == "masking_error" and r.text == ""


def test_prepare_blocks_when_masker_misses_something():
    def lazy(text):
        return Masked(text, {})  # hiçbir şeyi maskelemeyen bozuk maskeleyici

    r = prepare_for_model("mail: ali@x.com", masker=lazy)
    assert not r.ok and r.reason == "residual_pii" and "email" in r.kinds
    assert r.text == ""


def test_placeholders_are_not_residual():
    r = prepare_for_model(f"{TC} ve {CARD}")
    assert r.ok


# --- bağlamlı düz telefon -----------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Tel: 5321112233", "Tel: [TELEFON_1]"),
        ("cep numaram 5321112233", "cep numaram [TELEFON_1]"),
        ("GSM 5321112233 den arayın", "GSM [TELEFON_1] den arayın"),
        ("Telefon no: 2125551234", "Telefon no: [TELEFON_1]"),
        ("beni 5321112233 numarasından arayın", "beni 5321112233 numarasından arayın"),  # bağlam sözcüğü sayıdan ÖNCE
    ],
)
def test_context_plain_phone(text, expected):
    assert masked(text) == expected


def test_plain_ten_digits_without_context_still_untouched():
    assert masked("Sipariş no: 5321112233") == "Sipariş no: 5321112233"
    assert masked("Parti 5321112233 hazır") == "Parti 5321112233 hazır"


def test_context_word_inside_other_word_ignored():
    assert masked("Karaca 5321112233") == "Karaca 5321112233"


# --- bilinen adlar ------------------------------------------------------


def test_known_sender_name_masked():
    m = mask("Merhaba, ben Ali Yılmaz. ali yılmaz adına teklif", names=["Ali Yılmaz"])
    assert m.text == "Merhaba, ben [AD_2] [AD_1]. [AD_2] [AD_1] adına teklif"


def test_name_not_masked_inside_longer_word():
    m = mask("Alihan Beyin vidası ve Ali", names=["Ali"])
    assert "Alihan" in m.text and m.text.endswith("[AD_1]")


def test_short_name_tokens_ignored():
    assert mask("Al bu vidayı", names=["Al"]).text == "Al bu vidayı"


def test_names_reach_prepare_for_model():
    r = prepare_for_model("Ben Ayşe, M4 var mı?", names=["Ayşe Demir"])
    assert r.ok and "Ayşe" not in r.text and r.mapping["[AD_1]"] == "Ayşe"


# --- adres satırları ----------------------------------------------------


def test_address_line_masked():
    text = "Teslimat:\nAtatürk Mah. Gül Sok. No: 12 Daire 3 Kadıköy\nTeşekkürler"
    out = masked(text)
    assert out == "Teslimat:\n[ADRES_1]\nTeşekkürler"


def test_single_marker_line_is_not_address():
    assert masked("Kat: 3 vida kutusu") == "Kat: 3 vida kutusu"
    assert masked("No: 12 kodlu ürün") == "No: 12 kodlu ürün"
    assert masked("Bu sokak lambası vidası var mı?") == "Bu sokak lambası vidası var mı?"


def test_address_not_restored_wrongly():
    m = mask("Atatürk Mah. Gül Sok. No: 12")
    assert unmask(m.text, m.mapping) == "Atatürk Mah. Gül Sok. No: 12"
