from pathlib import Path

import pytest

from posta.catalog import load_catalog
from posta.normalize import (
    NormStatus,
    _edit_distance_le1,
    canonicals_missing_in_catalog,
    normalize,
    normalize_all,
)
from posta.profile import ProfileError, load_profile

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def profile():
    return load_profile(ROOT / "profiles" / "vida.yaml")


def val(profile, field, raw):
    r = normalize(profile, field, raw)
    assert r.ok, (field, raw, r)
    return r.value


def status(profile, field, raw):
    return normalize(profile, field, raw).status


# --- yazım hatası uzaklığı ----------------------------------------------


@pytest.mark.parametrize("a,b", [("abcde", "abcde"), ("abcde", "abXde"), ("abcde", "abde"),
                                 ("abcde", "abcXde"), ("abcde", "abdce")])
def test_edit_distance_true(a, b):
    assert _edit_distance_le1(a, b)


@pytest.mark.parametrize("a,b", [("abcde", "abXYe"), ("abcde", "ab"), ("abcde", "edcba"), ("abcde", "abcdefg")])
def test_edit_distance_false(a, b):
    assert not _edit_distance_le1(a, b)


# --- çap: M kalıbı, birimler --------------------------------------------


@pytest.mark.parametrize("raw, expected", [("M3", 3.0), ("m3", 3.0), ("M 4", 4.0), ("M2,5", 2.5), ("M2.5", 2.5)])
def test_metric_thread_pattern(profile, raw, expected):
    r = normalize(profile, "cap_mm", raw)
    assert r.ok and r.value == expected and r.how == "pattern"


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("3", 3.0), ("3 mm", 3.0), ("3mm", 3.0), ("3 MM", 3.0), ("2,5 mm", 2.5), ("2.5mm", 2.5),
        ("0,5 cm", 5.0), ("1 cm", 10.0), ("5 santim", 50.0), ("1 m", 1000.0),
        ("3 milimetre", 3.0), ("10 mm'lik", 10.0), ("10mm'lik", 10.0), ("10 mm.", 10.0),
    ],
)
def test_length_units(profile, raw, expected):
    assert val(profile, "boy_mm", raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("1/2 inç", 12.7), ("1/2 inc", 12.7), ("1/2 inch", 12.7), ('1/2"', 12.7), ("1/2”", 12.7),
        ("1 1/2 inç", 38.1), ("1 inç", 25.4), ("0,5 inç", 12.7), ("1/4 in", 6.35), ("3/8\"", 9.525),
        ("5/16 inç", 7.9375),
    ],
)
def test_inch_conversion(profile, raw, expected):
    assert val(profile, "boy_mm", raw) == expected


def test_m_pattern_not_applied_to_length_field(profile):
    # boy_mm'de "M3" kalıbı yok: uydurma yapılmaz
    assert status(profile, "boy_mm", "M3") is NormStatus.UNKNOWN


@pytest.mark.parametrize(
    "raw, fragment",
    [("3 kg", "bilinmeyen birim"), ("üç", "sayı bulunamadı"), ("", "boş"), ("1.250", "belirsiz"),
     ("0", "sıfır"), ("0 mm", "sıfır"), ("1/0 inç", "payda"), ("3 x 10", "bilinmeyen birim"),
     ("-3", "sayı bulunamadı"), ("2,500 mm", "belirsiz")],
)
def test_number_failures_are_unknown(profile, raw, fragment):
    r = normalize(profile, "boy_mm", raw)
    assert r.status is NormStatus.UNKNOWN and fragment in r.reason and r.value is None


def test_clear_decimals_not_ambiguous(profile):
    assert val(profile, "boy_mm", "0,450") == 0.45
    assert val(profile, "boy_mm", "12,25 mm") == 12.25


# --- adet (tam sayı) ----------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [("500", 500.0), ("500 adet", 500.0), ("1.000", 1000.0), ("1.000 adet", 1000.0), ("2,500 tane", 2500.0),
     ("10000", 10000.0), ("1.250.000", 1250000.0), ("5 pcs", 5.0)],
)
def test_quantity(profile, raw, expected):
    assert val(profile, "adet", raw) == expected


@pytest.mark.parametrize("raw", ["1,5", "iki", "10 kutu", "0", "12.34"])
def test_quantity_rejected(profile, raw):
    assert status(profile, "adet", raw) is NormStatus.UNKNOWN


# --- metin: eşanlamlılar ------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("304", "paslanmaz"), ("316", "paslanmaz"), ("A2", "paslanmaz"), ("a2-70", "paslanmaz"),
        ("A4-80", "paslanmaz"), ("inox", "paslanmaz"), ("INOX", "paslanmaz"), ("paslanmaz", "paslanmaz"),
        ("paslanmaz çelik", "paslanmaz"), ("paslanmaz celik", "paslanmaz"),
        ("304 paslanmaz çelik", "paslanmaz"), ("stainless steel", "paslanmaz"),
        ("çelik", "çelik"), ("celik", "çelik"), ("ÇELİK", "çelik"), ("steel", "çelik"),
        ("karbon çeliği", "çelik"), ("pirinc", "pirinç"), ("PİRİNÇ", "pirinç"), ("brass", "pirinç"),
        ("civata", "cıvata"), ("CIVATA", "cıvata"), ("cıvatalar", "cıvata"), ("vidalar", "vida"),
        ("vida", "vida"), ("somunlar", "somun"), ("nut", "somun"),
    ],
)
def test_synonyms(profile, raw, expected):
    field = "tur" if expected in ("vida", "cıvata", "somun") else "malzeme"
    assert val(profile, field, raw) == expected


def test_longest_phrase_wins_over_substring(profile):
    # "paslanmaz çelik" içindeki "çelik" ayrı bir eşleşme sayılmaz
    assert val(profile, "malzeme", "paslanmaz çelik") == "paslanmaz"


def test_value_inside_sentence(profile):
    assert val(profile, "malzeme", "malzeme olarak 304 olsun") == "paslanmaz"


# --- metin: yazım hatası ------------------------------------------------


@pytest.mark.parametrize("raw, expected",
                         [("pasalnmaz", "paslanmaz"), ("paslanmz", "paslanmaz"), ("paslanmazz", "paslanmaz"),
                          ("pirinç", "pirinç"), ("pirnç", "pirinç")])
def test_typos_corrected_when_unique(profile, raw, expected):
    r = normalize(profile, "malzeme", raw)
    assert r.ok and r.value == expected


def test_typo_marked_as_such(profile):
    assert normalize(profile, "malzeme", "pasalnmaz").how == "typo"


def test_short_words_never_fuzzy_matched(profile):
    # "vita" (4 harf) "vida"ya düzeltilmez
    assert status(profile, "tur", "vita") is NormStatus.UNKNOWN
    assert status(profile, "malzeme", "inx") is NormStatus.UNKNOWN


def test_two_letter_off_not_corrected(profile):
    assert status(profile, "malzeme", "paslnamzz") is NormStatus.UNKNOWN


# --- metin: bilinmeyen ve belirsiz --------------------------------------


@pytest.mark.parametrize("raw", ["bakır", "plastik", "xyz", "alüminyum", "kırmızı", ""])
def test_unknown_not_invented(profile, raw):
    r = normalize(profile, "malzeme", raw)
    assert r.status is NormStatus.UNKNOWN and r.value is None


def test_ambiguous_lists_candidates(profile):
    r = normalize(profile, "malzeme", "çelik veya pirinç")
    assert r.status is NormStatus.AMBIGUOUS and r.candidates == ("çelik", "pirinç") and r.value is None


def test_same_value_twice_is_not_ambiguous(profile):
    assert val(profile, "malzeme", "304 yani inox") == "paslanmaz"


def test_field_without_dictionary_passes_through(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text('ad: T\nkatalog: k.csv\nalanlar:\n  - {ad: renk, soru: "Renk?", tip: metin}\n', encoding="utf-8")
    prof = load_profile(p)
    r = normalize(prof, "renk", "  Kırmızı ")
    assert r.ok and r.value == "Kırmızı" and r.how == "as_is"
    assert normalize(prof, "renk", "  ").status is NormStatus.UNKNOWN


# --- toplu normalizasyon ------------------------------------------------


def test_normalize_all(profile):
    out = normalize_all(profile, {"cap_mm": "M3", "boy_mm": "10 mm", "malzeme": "inox", "adet": "500 adet",
                                  "tur": "vida"})
    assert {k: v.value for k, v in out.items()} == {
        "cap_mm": 3.0, "boy_mm": 10.0, "malzeme": "paslanmaz", "adet": 500.0, "tur": "vida"}


def test_normalize_all_ignores_unknown_fields_and_blanks(profile):
    out = normalize_all(profile, {"drop_table": "x", "malzeme": " ", "boy_mm": None, "tur": "somun"})
    assert list(out) == ["tur"]


def test_unknown_field_name_raises(profile):
    with pytest.raises(KeyError):
        normalize(profile, "fiyat", "5")


def test_one_bad_field_does_not_block_others(profile):
    out = normalize_all(profile, {"cap_mm": "M3", "malzeme": "bakır"})
    assert out["cap_mm"].ok and out["malzeme"].status is NormStatus.UNKNOWN


# --- sözlük ve katalog tutarlılığı --------------------------------------


def test_dictionary_values_exist_in_example_catalog(profile):
    catalog = load_catalog(profile).catalog
    missing = canonicals_missing_in_catalog(profile, catalog)
    assert missing == {"malzeme": ["pirinç"]}  # katalogda pirinç yok, bilinçli: soru örneğinde geçiyor


def test_normalized_types_exist_in_catalog(profile):
    catalog = load_catalog(profile).catalog
    types = {i.values["tur"] for i in catalog.items}
    for raw in ("vida", "civata", "somun"):
        assert val(profile, "tur", raw) in types


# --- profil doğrulaması -------------------------------------------------

HEAD = "ad: T\nkatalog: k.csv\n"


def prof(tmp_path, body):
    p = tmp_path / "p.yaml"
    p.write_text(HEAD + body, encoding="utf-8")
    return load_profile(p)


def test_conflicting_synonym_rejected(tmp_path):
    with pytest.raises(ProfileError, match="hem"):
        prof(tmp_path, 'alanlar:\n  - {ad: m, soru: s, tip: metin, esanlamlilar: {a: [x], b: [X]}}\n')


def test_synonyms_on_number_field_rejected(tmp_path):
    with pytest.raises(ProfileError, match="yalnız metin"):
        prof(tmp_path, 'alanlar:\n  - {ad: m, soru: s, tip: sayi, esanlamlilar: {a: [x]}}\n')


def test_unit_group_must_exist(tmp_path):
    with pytest.raises(ProfileError, match="tanımlı değil"):
        prof(tmp_path, 'alanlar:\n  - {ad: m, soru: s, tip: sayi, birim_grubu: yok, varsayilan_birim: mm}\n')


def test_default_unit_must_be_in_group(tmp_path):
    with pytest.raises(ProfileError, match="grupta yok"):
        prof(tmp_path, 'birim_gruplari: {u: {mm: 1}}\nalanlar:\n  - {ad: m, soru: s, tip: sayi, birim_grubu: u, varsayilan_birim: cm}\n')


def test_bad_pattern_rejected(tmp_path):
    with pytest.raises(ProfileError, match="desen"):
        prof(tmp_path, 'alanlar:\n  - {ad: m, soru: s, tip: sayi, desenler: [{desen: "(["}]}\n')
    with pytest.raises(ProfileError, match="yakalama grubu"):
        prof(tmp_path, 'alanlar:\n  - {ad: m, soru: s, tip: sayi, desenler: [{desen: "^m3$"}]}\n')


def test_nonpositive_unit_factor_rejected(tmp_path):
    with pytest.raises(ProfileError, match="pozitif"):
        prof(tmp_path, 'birim_gruplari: {u: {mm: 0}}\nalanlar:\n  - {ad: m, soru: s, tip: sayi}\n')


# --- ölçü çarpımı ("3x4") ----------------------------------------------------


@pytest.fixture(scope="module")
def hali_profile():
    return load_profile(ROOT / "profiles" / "hali_yikama.yaml")


@pytest.mark.parametrize("raw,value", [
    ("3x4", 12.0), ("3 x 4", 12.0), ("3m x 4m", 12.0), ("3,5 x 4 m", 14.0), ("3x4 m2", 12.0),
    ("3x4 metrekare", 12.0), ("12", 12.0), ("12 m²", 12.0),
])
def test_dimension_product_is_area(hali_profile, raw, value):
    r = normalize(hali_profile, "alan_m2", raw)
    assert r.status is NormStatus.OK and r.value == value


@pytest.mark.parametrize("raw", ["300x400 cm", "3x4 cm", "0x4", "3 x 4 x 5"])
def test_ambiguous_dimensions_are_not_guessed(hali_profile, raw):
    assert normalize(hali_profile, "alan_m2", raw).status is NormStatus.UNKNOWN


def test_product_is_off_by_default():
    # vida profilinde "3x4" çarpılmaz (cap_mm alanında carpim yok)
    p = load_profile(ROOT / "profiles" / "vida.yaml")
    assert normalize(p, "cap_mm", "3x4").status is NormStatus.UNKNOWN
