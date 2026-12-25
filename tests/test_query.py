from pathlib import Path

import pytest

from posta.catalog import load_catalog
from posta.catalog_source import SqliteCatalog
from posta.profile import load_profile
from posta.query import ItemStatus, QuestionKind, query_item, query_items

ROOT = Path(__file__).resolve().parent.parent
HEADER = "kod,tur,cap_mm,boy_mm,malzeme,stok,birim_fiyat,para_birimi,kdv_durumu,kdv_orani,guncelleme"


@pytest.fixture(scope="module")
def profile():
    return load_profile(ROOT / "profiles" / "vida.yaml")


@pytest.fixture(scope="module")
def source(profile):
    return SqliteCatalog.from_profile(profile)


def custom(profile, tmp_path, *rows):
    path = tmp_path / "k.csv"
    path.write_text("\n".join([HEADER, *rows]) + "\n", encoding="utf-8")
    return SqliteCatalog(profile, load_catalog(profile, path).catalog)


def row(code, tur="vida", cap="3", boy="10", mal="çelik", stok="100"):
    return f'{code},{tur},{cap},{boy},{mal},{stok},"1,00",TL,haric,20,2026-12-01'


def q(profile, source, **raw):
    return query_item(profile, source, raw)


# --- net eşleşme --------------------------------------------------------


def test_exact_match(profile, source):
    r = q(profile, source, tur="vida", cap_mm="3", boy_mm="16")
    assert r.status is ItemStatus.MATCH and r.match.code == "V-0316" and not r.questions


def test_match_with_normalisation(profile, source):
    r = q(profile, source, tur="Vidalar", cap_mm="M3", boy_mm="16 mm", malzeme="304")
    assert r.status is ItemStatus.MATCH and r.match.code == "V-0316"


def test_inch_converted_value_matches_only_if_catalog_has_it(profile, source):
    r = q(profile, source, tur="vida", cap_mm="M3", boy_mm="1/2 inç")  # 12,7 mm katalogda yok
    assert r.status is ItemStatus.NONE


def test_nut_has_no_length_so_none_asked(profile, source):
    r = q(profile, source, tur="somun", cap_mm="M6")
    assert r.status is ItemStatus.MATCH and r.match.code == "S-0006"


def test_single_row_but_required_field_missing_still_asks(profile, source):
    # vida çap 5: tek kayıt var (V-0520) ama boy zorunlu ve verilmedi → emin olmak için sorulur
    r = q(profile, source, tur="vida", cap_mm="5")
    assert r.status is ItemStatus.NEEDS_INFO and [x.field for x in r.questions] == ["boy_mm"]
    assert r.questions[0].options == ("20",)  # tek seçenek de müşteriye gösterilir


# --- eksik bilgi --------------------------------------------------------


def test_missing_length_asks_with_options(profile, source):
    r = q(profile, source, tur="vida", cap_mm="3")
    assert r.status is ItemStatus.NEEDS_INFO
    (question,) = r.questions
    assert question.field == "boy_mm" and question.kind is QuestionKind.MISSING
    assert question.text == profile.field("boy_mm").question
    assert question.options == ("10", "16")


def test_two_mm_screw_without_length_lists_available_lengths(profile, source):
    r = q(profile, source, tur="vida", cap_mm="2 mm")
    assert r.status is ItemStatus.NEEDS_INFO
    (question,) = r.questions
    assert question.field == "boy_mm" and question.options == ("10", "12")


def test_nothing_given_asks_all_required(profile, source):
    r = q(profile, source)
    assert r.status is ItemStatus.NEEDS_INFO
    assert [x.field for x in r.questions] == ["tur", "cap_mm", "boy_mm"]


def test_only_optional_given_asks_required(profile, source):
    r = q(profile, source, malzeme="inox")
    assert [x.field for x in r.questions] == ["tur", "cap_mm", "boy_mm"]


def test_only_quantity_given_asks_required(profile, source):
    r = q(profile, source, adet="500")
    assert r.status is ItemStatus.NEEDS_INFO and r.quantity == 500.0


# --- tanınmayan / belirsiz ifade ----------------------------------------


def test_unknown_material_asks_instead_of_guessing(profile, source):
    r = q(profile, source, tur="vida", cap_mm="3", boy_mm="10", malzeme="bakır")
    assert r.status is ItemStatus.NEEDS_INFO and r.match is None
    assert r.questions[0].field == "malzeme" and r.questions[0].kind is QuestionKind.UNKNOWN


def test_ambiguous_material_lists_options(profile, source):
    r = q(profile, source, tur="vida", cap_mm="3", boy_mm="10", malzeme="çelik veya pirinç")
    assert r.questions[0].kind is QuestionKind.AMBIGUOUS and r.questions[0].options == ("çelik", "pirinç")


def test_bad_unit_asks(profile, source):
    r = q(profile, source, tur="vida", cap_mm="3", boy_mm="10 kg")
    assert r.status is ItemStatus.NEEDS_INFO and r.questions[0].field == "boy_mm"


def test_all_bad_fields_reported_together(profile, source):
    r = q(profile, source, tur="tahta", cap_mm="üç")
    assert [x.field for x in r.questions] == ["tur", "cap_mm"]


# --- bulunamadı ve yakın seçenekler -------------------------------------


def test_none_with_near_options_sorted_by_distance(profile, source):
    r = q(profile, source, tur="vida", cap_mm="7", boy_mm="20")
    assert r.status is ItemStatus.NONE and r.match is None
    near = [(o.item.code, o.differs_in) for o in r.near]
    assert near[0] == ("V-0520", "cap_mm")  # çap 5 en yakın; aynı boy
    assert len(near) <= 3


def test_near_option_for_material_mismatch(profile, source):
    r = q(profile, source, tur="vida", cap_mm="3", boy_mm="10", malzeme="paslanmaz")
    assert r.status is ItemStatus.NONE
    assert ("V-0310", "malzeme") in [(o.item.code, o.differs_in) for o in r.near]


def test_no_near_options_for_single_criterion(profile, source):
    r = q(profile, source, tur="tapa")  # sözlükte yok → soru; tek kriterle yakın seçenek üretilmez
    assert r.near == []


def test_none_when_nothing_close_has_no_near_beyond_cap(profile, source):
    r = q(profile, source, tur="vida", cap_mm="50", boy_mm="500")
    assert r.status is ItemStatus.NONE and len(r.near) <= 3


# --- birden çok kayıt ---------------------------------------------------


def test_multiple_rows_ask_distinguishing_field(profile, tmp_path):
    src = custom(profile, tmp_path, row("A-1", mal="çelik"), row("A-2", mal="paslanmaz"))
    r = q(profile, src, tur="vida", cap_mm="3", boy_mm="10")
    assert r.status is ItemStatus.NEEDS_INFO
    (question,) = r.questions
    assert question.field == "malzeme" and question.kind is QuestionKind.CHOOSE
    assert question.options == ("paslanmaz", "çelik")
    assert len(r.candidates) == 2


def test_multiple_identical_rows_goes_to_handoff(profile, tmp_path):
    src = custom(profile, tmp_path, row("A-1"), row("A-2"))
    r = q(profile, src, tur="vida", cap_mm="3", boy_mm="10")
    assert r.status is ItemStatus.MULTIPLE and r.match is None and not r.questions


def test_answering_the_choice_resolves(profile, tmp_path):
    src = custom(profile, tmp_path, row("A-1", mal="çelik"), row("A-2", mal="paslanmaz"))
    r = q(profile, src, tur="vida", cap_mm="3", boy_mm="10", malzeme="304")
    assert r.status is ItemStatus.MATCH and r.match.code == "A-2"


# --- stok ---------------------------------------------------------------


def test_stock_enough_and_not(profile, source):
    ok = q(profile, source, tur="vida", cap_mm="2", boy_mm="10", adet="500")
    assert ok.status is ItemStatus.MATCH and ok.available == 5000.0 and ok.enough is True
    short = q(profile, source, tur="vida", cap_mm="3", boy_mm="16", adet="500 adet")
    assert short.available == 300.0 and short.enough is False


def test_out_of_stock(profile, source):
    r = q(profile, source, tur="vida", cap_mm="4", boy_mm="20", adet="10")
    assert r.available == 0.0 and r.enough is False


def test_no_quantity_means_enough_unknown(profile, source):
    r = q(profile, source, tur="vida", cap_mm="2", boy_mm="10")
    assert r.available == 5000.0 and r.enough is None and r.quantity is None


def test_exact_stock_boundary(profile, source):
    r = q(profile, source, tur="vida", cap_mm="3", boy_mm="16", adet="300")
    assert r.enough is True


# --- güvenlik -----------------------------------------------------------


def test_unknown_field_names_from_model_are_ignored(profile, source):
    r = q(profile, source, tur="vida", cap_mm="3", boy_mm="16", **{"cap_mm; DROP TABLE items": "1", "fiyat": "0"})
    assert r.status is ItemStatus.MATCH and len(source.search({})) == 9


def test_injection_in_values_is_just_unknown_text(profile, source):
    r = q(profile, source, tur="vida'; DROP TABLE items; --", cap_mm="3")
    assert r.status is ItemStatus.NEEDS_INFO and len(source.search({})) == 9


# --- çok kalemli mail ---------------------------------------------------


def test_multi_item_mail_independent_results(profile, source):
    res = query_items(profile, source, [
        {"tur": "vida", "cap_mm": "M2", "boy_mm": "10", "adet": "100"},   # match
        {"tur": "vida", "cap_mm": "3"},                                   # soru
        {"tur": "vida", "cap_mm": "9", "boy_mm": "9"},                    # yok
        {"tur": "somun", "cap_mm": "M6"},                                 # match
    ])
    assert [r.status for r in res.items] == [
        ItemStatus.MATCH, ItemStatus.NEEDS_INFO, ItemStatus.NONE, ItemStatus.MATCH]
    assert not res.all_matched and not res.overflow


def test_all_matched(profile, source):
    res = query_items(profile, source, [
        {"tur": "vida", "cap_mm": "2", "boy_mm": "10"}, {"tur": "somun", "cap_mm": "6"}])
    assert res.all_matched


def test_overflow_over_limit(profile, source):
    items = [{"tur": "vida", "cap_mm": "2", "boy_mm": "10"}] * 11
    res = query_items(profile, source, items)
    assert res.overflow and res.items == [] and not res.all_matched


def test_exactly_at_limit_is_processed(profile, source):
    items = [{"tur": "vida", "cap_mm": "2", "boy_mm": "10"}] * 10
    res = query_items(profile, source, items)
    assert not res.overflow and len(res.items) == 10


def test_custom_limit(profile, source):
    assert query_items(profile, source, [{"tur": "vida"}] * 3, max_items=2).overflow


def test_empty_item_list_is_not_all_matched(profile, source):
    res = query_items(profile, source, [])
    assert res.items == [] and not res.all_matched
