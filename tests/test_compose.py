from datetime import date
from pathlib import Path

import pytest

from posta.catalog import load_catalog
from posta.catalog_source import SqliteCatalog
from posta.compose import (
    PriceMode,
    ReplyMode,
    ReplySettings,
    compose_ack,
    compose_handoff,
    compose_reply,
    describe,
    usable_name,
)
from posta.profile import ProfileError, load_profile
from posta.query import query_items
from posta.templates import load_templates

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 25)
HEADER = "kod,tur,cap_mm,boy_mm,malzeme,stok,birim_fiyat,para_birimi,kdv_durumu,kdv_orani,guncelleme"
DISCLAIMER = "Fiyat ve stok bilgisi anlık değişebilir, bağlayıcı teklif değildir."
EXPERT = "Size en uygun seçeneği sunabilmemiz için iletişim bilgilerinizi paylaşırsanız çözüm uzmanlarımız sizinle iletişime geçecektir."


@pytest.fixture(scope="module")
def profile():
    return load_profile(ROOT / "profiles" / "vida.yaml")


@pytest.fixture(scope="module")
def tpl():
    return load_templates(ROOT / "templates" / "tr.yaml")


@pytest.fixture(scope="module")
def source(profile):
    return SqliteCatalog.from_profile(profile)


def custom(profile, tmp_path, *rows):
    path = tmp_path / "k.csv"
    path.write_text("\n".join([HEADER, *rows]) + "\n", encoding="utf-8")
    return SqliteCatalog(profile, load_catalog(profile, path).catalog)


def run(profile, tpl, source, items, asked=(), name="Ali Yılmaz", settings=None, today=TODAY):
    settings = settings or ReplySettings("Örnek A.Ş.")
    res = query_items(profile, source, items)
    return compose_reply(profile, tpl, source, res, settings=settings, today=today,
                         customer_name=name, asked_price=asked)


def assert_clean(reply):
    assert "{" not in reply.text and "}" not in reply.text
    for values in reply.facts.values():
        for v in values:
            assert v in reply.text, v


ITEM = {"tur": "vida", "cap_mm": "M3", "boy_mm": "16"}


# --- eşleşme, stok ------------------------------------------------------


def test_match_without_quantity_says_in_stock(profile, tpl, source):
    r = run(profile, tpl, source, [ITEM])
    assert r.mode is ReplyMode.AUTO_ELIGIBLE and r.reasons == []
    assert "Vida 3 mm x 16 mm paslanmaz (V-0316) stokumuzda mevcuttur." in r.text
    assert "Birim fiyat" not in r.text  # sorulmadı, otomatik modda yazılmaz
    assert DISCLAIMER in r.text
    assert r.facts["codes"] == ["V-0316"] and r.facts["prices"] == []
    assert_clean(r)


def test_enough_stock_with_quantity(profile, tpl, source):
    r = run(profile, tpl, source, [{**ITEM, "adet": "200"}])
    assert "200 adetlik talebiniz stokumuzla karşılanabilir" in r.text
    assert r.facts["quantities"] == ["200"]
    assert_clean(r)


def test_insufficient_stock_states_both_numbers(profile, tpl, source):
    r = run(profile, tpl, source, [{**ITEM, "adet": "1.000"}])
    assert "stokumuzda 300 adet bulunuyor, 1.000 adetlik talebinizin tamamı şu an karşılanamıyor" in r.text
    assert r.facts["quantities"] == ["1.000"] and r.facts["stocks"] == ["300"]
    assert r.mode is ReplyMode.AUTO_ELIGIBLE
    assert_clean(r)


def test_out_of_stock(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "4", "boy_mm": "20"}])
    assert "şu an stokumuzda bulunmuyor" in r.text and DISCLAIMER in r.text


def test_unknown_stock_never_claims_availability(profile, tpl, tmp_path):
    src = custom(profile, tmp_path, "V-1,vida,3,10,çelik,,,,,,2026-12-01")
    r = run(profile, tpl, src, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10"}])
    assert "kataloğumuzda yer alıyor" in r.text and "stok" not in r.text.lower().replace("stokumuz", "")
    assert DISCLAIMER not in r.text  # stok/fiyat bilgisi verilmedi


def test_nut_description_has_no_missing_length(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "somun", "cap_mm": "M6"}])
    assert "Somun 6 mm çelik (S-0006)" in r.text and " x " not in r.text


# --- fiyat --------------------------------------------------------------


def test_price_when_asked(profile, tpl, source):
    r = run(profile, tpl, source, [ITEM], asked=[True])
    assert "Birim fiyat: 1,20 TL + %20 KDV." in r.text and r.facts["prices"] == ["1,20 TL + %20 KDV"]
    assert_clean(r)


def test_price_always_mode(profile, tpl, source):
    r = run(profile, tpl, source, [ITEM], settings=ReplySettings("X", price_mode=PriceMode.ALWAYS))
    assert "Birim fiyat" in r.text and r.mode is ReplyMode.AUTO_ELIGIBLE


def test_price_never_mode_and_customer_asked_refers_to_expert(profile, tpl, source):
    s = ReplySettings("X", price_mode=PriceMode.NEVER)
    r = run(profile, tpl, source, [ITEM], asked=[True], settings=s)
    assert "Birim fiyat" not in r.text and r.mode is ReplyMode.HANDOFF
    assert "güncel fiyat bilgisini çözüm uzmanlarımız iletecektir" in r.text and EXPERT in r.text
    assert "(V-0316) stokumuzda mevcuttur" in r.text  # bilinen kısım yine cevaplanır
    assert any("fiyat gösterimi kapalı" in x for x in r.reasons)


def test_price_never_mode_not_asked_is_fine(profile, tpl, source):
    r = run(profile, tpl, source, [ITEM], settings=ReplySettings("X", price_mode=PriceMode.NEVER))
    assert r.mode is ReplyMode.AUTO_ELIGIBLE


def test_price_asked_but_missing_refers_to_expert(profile, tpl, tmp_path):
    src = custom(profile, tmp_path, "V-1,vida,3,10,çelik,50,,,,,2026-12-01")
    r = run(profile, tpl, src, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10"}], asked=[True])
    assert "Birim fiyat" not in r.text and r.mode is ReplyMode.HANDOFF
    assert "güncel fiyat bilgisini çözüm uzmanlarımız iletecektir" in r.text and EXPERT in r.text
    assert any("kullanılabilir fiyat yok" in x for x in r.reasons)


def test_price_with_unusable_currency_never_written(profile, tpl, tmp_path):
    src = custom(profile, tmp_path, 'V-1,vida,3,10,çelik,50,"1,00",,haric,20,2026-12-01')
    r = run(profile, tpl, src, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10"}], asked=[True],
            settings=ReplySettings("X", price_mode=PriceMode.ALWAYS))
    assert "1,00" not in r.text and r.mode is ReplyMode.HANDOFF


# --- ibare --------------------------------------------------------------


def test_disclaimer_can_be_disabled(profile, tpl, source):
    r = run(profile, tpl, source, [ITEM], settings=ReplySettings("X", disclaimer=False))
    assert DISCLAIMER not in r.text


def test_no_disclaimer_on_pure_question(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "3"}])
    assert DISCLAIMER not in r.text


# --- sorular ------------------------------------------------------------


def test_missing_length_question_with_options_is_auto_eligible(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "2 mm"}])
    assert "Kaç mm uzunluğunda olmalı? Mevcut seçenekler: 10 veya 12." in r.text
    assert r.mode is ReplyMode.AUTO_ELIGIBLE and r.reasons == []


def test_unknown_material_question_without_options(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10", "malzeme": "bakır"}])
    assert "Hangi malzeme (çelik, paslanmaz, pirinç)?" in r.text and "Mevcut seçenekler" not in r.text


def test_ambiguous_material_question_lists_candidates(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10", "malzeme": "çelik veya pirinç"}])
    assert "Mevcut seçenekler: çelik veya pirinç." in r.text


def test_choose_question_for_distinguishing_field(profile, tpl, tmp_path):
    src = custom(profile, tmp_path,
                 'A-1,vida,3,10,çelik,5,"1,00",TL,haric,20,2026-12-01',
                 'A-2,vida,3,10,paslanmaz,5,"1,00",TL,haric,20,2026-12-01')
    r = run(profile, tpl, src, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10"}])
    assert "Mevcut seçenekler: paslanmaz veya çelik." in r.text


# --- bulunamadı ---------------------------------------------------------


def test_not_found_is_sent_with_expert_referral_and_no_near_options_by_default(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "7", "boy_mm": "20"}])
    assert r.mode is ReplyMode.HANDOFF and r.reasons == ["katalogda eşleşme yok"]
    assert "Vida 7 mm x 20 mm katalogumuzda bulunmuyor." in r.text and EXPERT in r.text
    assert "Yakın seçenekler" not in r.text and r.facts["codes"] == []
    assert_clean(r)


def test_near_options_only_when_enabled(profile, tpl, source):
    s = ReplySettings("X", near_options=True)
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "7", "boy_mm": "20"}], settings=s)
    assert "Yakın seçenekler:" in r.text and "(V-0520)" in r.text and EXPERT in r.text
    assert set(r.reasons) == {"yakın seçenek önerildi", "katalogda eşleşme yok"}
    assert_clean(r)


def test_not_found_far_from_anything(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "50", "boy_mm": "500"}])
    assert r.mode is ReplyMode.HANDOFF and r.reasons == ["katalogda eşleşme yok"]
    assert "Vida 50 mm x 500 mm katalogumuzda bulunmuyor." in r.text and EXPERT in r.text


def test_inch_request_described_in_mm(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "M3", "boy_mm": "1/2 inç"}])
    assert "Vida 3 mm x 12,7 mm katalogumuzda bulunmuyor." in r.text


# --- devir --------------------------------------------------------------


def test_identical_rows_hand_off(profile, tpl, tmp_path):
    src = custom(profile, tmp_path,
                 'A-1,vida,3,10,çelik,5,"1,00",TL,haric,20,2026-12-01',
                 'A-2,vida,3,10,çelik,5,"1,00",TL,haric,20,2026-12-01')
    r = run(profile, tpl, src, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10"}])
    assert r.mode is ReplyMode.HANDOFF and EXPERT in r.text
    assert "Vida 3 mm x 10 mm için en uygun seçeneği çözüm uzmanlarımız belirleyecektir." in r.text
    assert "V-" not in r.text  # özdeş kayıtlardan biri seçilip söylenmez


def test_mixed_with_identical_rows_answers_the_rest(profile, tpl, tmp_path):
    src = custom(profile, tmp_path,
                 'A-1,vida,3,10,çelik,5,"1,00",TL,haric,20,2026-12-01',
                 'A-2,vida,3,10,çelik,5,"1,00",TL,haric,20,2026-12-01',
                 'B-1,vida,4,10,çelik,5,"1,00",TL,haric,20,2026-12-01')
    r = run(profile, tpl, src, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10"},
                                 {"tur": "vida", "cap_mm": "4", "boy_mm": "10"}])
    assert r.mode is ReplyMode.HANDOFF and "(B-1) stokumuzda" in r.text
    assert "çözüm uzmanlarımız belirleyecektir" in r.text and r.text.count(EXPERT) == 1


def test_overflow_hands_off_without_item_text(profile, tpl, source):
    r = run(profile, tpl, source, [ITEM] * 11)
    assert r.mode is ReplyMode.HANDOFF and "V-0316" not in r.text and r.reasons == ["kalem sayısı sınırı aşıldı"]
    assert EXPERT in r.text


def test_no_items_hands_off(profile, tpl, source):
    r = run(profile, tpl, source, [])
    assert r.mode is ReplyMode.HANDOFF and r.reasons == ["cevaplanacak kalem çıkarılamadı"] and EXPERT in r.text


def test_custom_handoff_text_from_profile(profile, tpl, source):
    r = compose_handoff(profile, tpl, ReplySettings("X"), "Ali Yılmaz")
    assert "Talebiniz ekibimize iletildi." in r.text and r.mode is ReplyMode.HANDOFF


def test_ack_reply(tpl):
    r = compose_ack(tpl, ReplySettings("Örnek A.Ş."), "Ayşe Demir")
    assert "Ekinizi aldık" in r.text and r.mode is ReplyMode.HANDOFF and r.text.startswith("Merhaba Ayşe Demir,")


# --- katalog eskimesi ---------------------------------------------------


def test_stale_catalog_states_no_stock_or_price(profile, tpl, source):
    r = run(profile, tpl, source, [{**ITEM, "adet": "200"}], asked=[True], today=date(2027, 2, 1))
    assert r.mode is ReplyMode.HANDOFF and "katalog güncel değil" in r.reasons
    assert "güncel stok ve fiyat bilgisini çözüm uzmanlarımız iletecektir" in r.text and EXPERT in r.text
    for forbidden in ("stokumuzda", "Birim fiyat", "1,20", "V-0316", DISCLAIMER):
        assert forbidden not in r.text
    assert r.facts == {"codes": [], "quantities": [], "stocks": [], "prices": [], "totals": []}


def test_stale_catalog_does_not_claim_not_found(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "7", "boy_mm": "20"}], today=date(2027, 2, 1))
    assert "bulunmuyor" not in r.text and "belirleyecektir" in r.text


def test_stale_catalog_still_asks_questions(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "3"}], today=date(2027, 2, 1))
    assert "Kaç mm uzunluğunda olmalı?" in r.text
    assert r.mode is ReplyMode.AUTO_ELIGIBLE and r.reasons == []


def test_fresh_catalog_boundary(profile, tpl, source):
    assert run(profile, tpl, source, [ITEM], today=date(2026, 12, 31)).mode is ReplyMode.AUTO_ELIGIBLE


# --- çok kalem ----------------------------------------------------------


def test_multi_item_numbered_blocks(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "2", "boy_mm": "10"}, {"tur": "somun", "cap_mm": "6"}])
    assert "1. kalem (vida 2 mm x 10 mm çelik):" in r.text and "2. kalem (somun 6 mm çelik):" in r.text
    assert r.mode is ReplyMode.AUTO_ELIGIBLE
    assert r.facts["codes"] == ["V-0210", "S-0006"]
    assert_clean(r)


def test_multi_item_question_item_keeps_others_answered(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "2", "boy_mm": "10"}, {"tur": "vida", "cap_mm": "3"}])
    assert "(V-0210) stokumuzda" in r.text and "Mevcut seçenekler: 10 veya 16." in r.text
    assert "2. kalem (vida 3 mm):" in r.text


def test_price_asked_per_item(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "2", "boy_mm": "10"}, {"tur": "somun", "cap_mm": "6"}],
            asked=[False, True])
    assert r.text.count("Birim fiyat") == 1 and r.facts["prices"] == ["0,30 TL + %20 KDV"]


def test_item_without_any_recognised_field_gets_placeholder_description(profile, tpl, source):
    r = run(profile, tpl, source, [{"tur": "vida", "cap_mm": "2", "boy_mm": "10"}, {"malzeme": "bakır"}])
    assert "2. kalem (belirtilmemiş ürün):" in r.text


# --- selam ve güvenlik --------------------------------------------------


@pytest.mark.parametrize(
    "name, expected",
    [("Ali Yılmaz", "Ali Yılmaz"), ('"Ali Yılmaz"', "Ali Yılmaz"), ("ali@x.com", None), ("Ali123", None),
     ("A", None), ("", None), (None, None), ("http://x.com", None), ("Firma <x>", None),
     ("x" * 80, None), ("  Ayşe   Demir ", "Ayşe Demir"), ("www.site.com", None)],
)
def test_usable_name(name, expected):
    assert usable_name(name) == expected


def test_unusable_name_falls_back_to_plain_greeting(profile, tpl, source):
    r = run(profile, tpl, source, [ITEM], name="ali@evil.com")
    assert r.text.startswith("Merhaba,\n")


def test_hostile_name_cannot_inject_text(profile, tpl, source):
    r = run(profile, tpl, source, [ITEM], name="Ali\nBcc: x@y.com")
    assert r.text.startswith("Merhaba,")  # '@' içeren ad kullanılmaz
    r2 = run(profile, tpl, source, [ITEM], name="Ali\r\n{kod}")
    assert r2.text.startswith("Merhaba,")


def test_settings_require_company_name():
    with pytest.raises(ValueError):
        ReplySettings("  ")


# --- tüm senaryolarda değişmezler ---------------------------------------


@pytest.mark.parametrize(
    "items, asked",
    [([ITEM], [True]), ([{**ITEM, "adet": "1000"}], [True]), ([{"tur": "vida", "cap_mm": "7", "boy_mm": "20"}], []),
     ([{"tur": "vida", "cap_mm": "2", "boy_mm": "10", "adet": "50"}, {"tur": "somun", "cap_mm": "6"}], [True, True]),
     ([{"tur": "vida", "cap_mm": "3"}], [])],
)
def test_every_stated_fact_appears_verbatim_and_no_leftover_placeholders(profile, tpl, source, items, asked):
    assert_clean(run(profile, tpl, source, items, asked))


# --- describe / profil gosterim -----------------------------------------


def test_describe_formats_numbers_and_skips_empty(profile):
    assert describe(profile, {"tur": "vida", "cap_mm": 3.0, "boy_mm": 12.7, "malzeme": None}) == "vida 3 mm x 12,7 mm"
    assert describe(profile, {}) == ""


@pytest.mark.parametrize("bad", ['"x"', '"{} {}"', '"{x}"', '"{} }"'])
def test_gosterim_must_have_exactly_one_slot(tmp_path, bad):
    p = tmp_path / "p.yaml"
    p.write_text(f'ad: T\nkatalog: k.csv\nalanlar:\n  - {{ad: a, soru: s, tip: metin, gosterim: {bad}}}\n', encoding="utf-8")
    with pytest.raises(ProfileError, match="gosterim"):
        load_profile(p)


# --- cümle başı büyük harf ----------------------------------------------


def test_sentence_case_turkish_rules():
    from posta.compose import sentence_case
    assert sentence_case("ışık var\nistek tamam\n1. kalem\nV-0316 hazır") == "Işık var\nİstek tamam\n1. kalem\nV-0316 hazır"
