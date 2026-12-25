from datetime import date
from pathlib import Path

import pytest

from posta.catalog import load_catalog
from posta.catalog_source import CatalogSource, SqliteCatalog
from posta.profile import load_profile

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def profile():
    return load_profile(ROOT / "profiles" / "vida.yaml")


@pytest.fixture(scope="module")
def source(profile):
    return SqliteCatalog.from_profile(profile)


def codes(items):
    return [i.code for i in items]


def test_implements_protocol(source):
    s: CatalogSource = source  # tip denetimi için
    assert s.version.startswith("2026-12-01#")


def test_no_criteria_returns_all_in_catalog_order(source):
    assert codes(source.search({})) == [
        "V-0210", "V-0212", "V-0310", "V-0316", "V-0420", "V-0520", "C-0620", "C-0825", "S-0006"]


def test_text_match_is_turkish_case_insensitive(source):
    assert codes(source.search({"tur": "CIVATA"})) == ["C-0620", "C-0825"]
    assert codes(source.search({"tur": "cıvata"})) == ["C-0620", "C-0825"]
    assert codes(source.search({"malzeme": "ÇELİK", "tur": "vida"})) == ["V-0210", "V-0212", "V-0310", "V-0420"]


def test_number_match_exact(source):
    assert codes(source.search({"cap_mm": 3.0})) == ["V-0310", "V-0316"]
    assert codes(source.search({"cap_mm": 3})) == ["V-0310", "V-0316"]
    assert source.search({"cap_mm": 3.5}) == []


def test_criteria_are_anded(source):
    assert codes(source.search({"tur": "vida", "cap_mm": 3.0, "boy_mm": 16.0})) == ["V-0316"]


def test_null_value_never_matches_number(source):
    assert source.search({"tur": "somun", "boy_mm": 0.0}) == []


def test_unknown_field_rejected(source):
    with pytest.raises(ValueError, match="böyle bir alan yok"):
        source.search({"fiyat": 1.0})
    with pytest.raises(ValueError):
        source.search({"stok": 1.0})  # stok sorgu alanı değil


def test_wrong_value_type_rejected(source):
    with pytest.raises(ValueError, match="metin bekleniyor"):
        source.search({"tur": 5})
    with pytest.raises(ValueError, match="sayı bekleniyor"):
        source.search({"cap_mm": "3"})
    with pytest.raises(ValueError, match="sayı bekleniyor"):
        source.search({"cap_mm": True})


# --- SQL enjeksiyonu ----------------------------------------------------


@pytest.mark.parametrize(
    "key",
    ["cap_mm; DROP TABLE items", "cap_mm OR 1=1", "1=1) --", "tur') OR ('1'='1", "code", "f_tur"],
)
def test_malicious_column_names_rejected(source, key):
    with pytest.raises(ValueError):
        source.search({key: "x"})
    assert len(source.search({})) == 9  # tablo sağlam


@pytest.mark.parametrize("value", ["' OR 1=1 --", "vida'; DROP TABLE items; --", '" OR ""="', "%", "_ida", "vida%"])
def test_malicious_values_are_just_text(source, value):
    assert source.search({"tur": value}) == []
    assert len(source.search({})) == 9


# --- sürüm ve eskime ----------------------------------------------------


def test_staleness_passthrough(source):
    assert not source.is_stale(date(2026, 12, 25), 30)
    assert source.is_stale(date(2027, 2, 1), 30)
    assert source.updated_at == date(2026, 12, 1)


def test_load_result_kept_for_reporting(profile, tmp_path):
    csv = (ROOT / "data" / "ornek" / "vida_katalog.csv").read_text(encoding="utf-8")
    bad = tmp_path / "k.csv"
    bad.write_text(csv + "X-1,vida,iki,10,çelik,5,,,,,2026-12-01\n", encoding="utf-8")
    result = load_catalog(profile, bad)
    src = SqliteCatalog(profile, result.catalog, result)
    assert len(src.search({})) == 9 and len(src.load_result.errors) == 1
