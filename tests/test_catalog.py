from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from posta.catalog import CatalogError, load_catalog, parse_date, parse_decimal
from posta.profile import load_profile

ROOT = Path(__file__).resolve().parent.parent
HEADER = "kod,tur,cap_mm,boy_mm,malzeme,stok,birim_fiyat,para_birimi,kdv_durumu,kdv_orani,guncelleme"
GOOD = "V-1,vida,2,10,çelik,100,\"0,45\",TL,haric,20,2026-12-01"


@pytest.fixture()
def profile():
    return load_profile(ROOT / "profiles" / "vida.yaml")


def load(profile, tmp_path, *rows, header=HEADER, strict=False, sep=","):
    path = tmp_path / "k.csv"
    text = "\n".join([header, *rows]) + "\n"
    if sep != ",":
        text = text.replace(",", sep)
    path.write_text(text, encoding="utf-8")
    return load_catalog(profile, path, strict=strict)


# --- sayı ve tarih ------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2", "2"), ("0,45", "0.45"), ("0.45", "0.45"), ("1.250,50", "1250.50"),
        ("1,250.50", "1250.50"), ("1250", "1250"), ("1.250.000", "1250000"),
        ("12,5", "12.5"), ("0,450", "0.450"), (" 3 ", "3"), ("1 250,5", "1250.5"),
    ],
)
def test_parse_decimal_ok(text, expected):
    assert parse_decimal(text) == Decimal(expected)


def test_parse_decimal_empty_is_none():
    assert parse_decimal("  ") is None


@pytest.mark.parametrize("text", ["1.250", "2,500", "abc", "1,2,3", "1.2.3", "12a", "--5", "1e5", "1..2"])
def test_parse_decimal_rejects_ambiguous_or_invalid(text):
    with pytest.raises(ValueError):
        parse_decimal(text)


def test_parse_date_formats():
    assert parse_date("2026-12-01") == date(2026, 12, 1)
    assert parse_date("01.12.2026") == date(2026, 12, 1)
    assert parse_date("") is None
    with pytest.raises(ValueError):
        parse_date("32.13.2026")


# --- örnek katalog ------------------------------------------------------


def test_example_catalog_is_clean(profile):
    r = load_catalog(profile)
    assert r.clean and not r.warnings
    assert len(r.catalog.items) == 9
    item = r.catalog.by_code("v-0210")
    assert item.price.amount == Decimal("0.45") and item.price.currency == "TL"
    assert item.values["cap_mm"] == 2.0 and item.stock == 5000.0
    assert r.catalog.by_code("S-0006").values["boy_mm"] is None


# --- satır doğrulama ----------------------------------------------------


def test_good_row(profile, tmp_path):
    r = load(profile, tmp_path, GOOD)
    assert r.clean and r.catalog.items[0].price.vat_status == "haric"


def test_bad_number_skips_row_and_reports(profile, tmp_path):
    r = load(profile, tmp_path, GOOD, "V-2,vida,iki,10,çelik,5,\"1,00\",TL,haric,20,2026-12-01")
    assert [i.code for i in r.catalog.items] == ["V-1"]
    assert len(r.errors) == 1 and r.errors[0].row == 3 and "cap_mm" in r.errors[0].message
    assert not r.clean


def test_ambiguous_number_reported(profile, tmp_path):
    r = load(profile, tmp_path, GOOD, 'V-2,vida,2,"1.250",çelik,5,"1,00",TL,haric,20,2026-12-01')
    assert "belirsiz" in r.errors[0].message


def test_negative_values_rejected(profile, tmp_path):
    r = load(profile, tmp_path, GOOD, "V-2,vida,2,10,çelik,-5,\"1,00\",TL,haric,20,2026-12-01")
    assert "negatif" in r.errors[0].message


def test_empty_code_and_duplicate_code(profile, tmp_path):
    r = load(profile, tmp_path, GOOD, ",vida,2,10,çelik,5,\"1,00\",TL,haric,20,2026-12-01",
             "v-1,vida,3,10,çelik,5,\"1,00\",TL,haric,20,2026-12-01")
    assert len(r.catalog.items) == 1
    assert "kod boş" in r.errors[0].message
    assert "yinelenen" in r.errors[1].message and "satır 2" in r.errors[1].message


def test_wrong_column_count(profile, tmp_path):
    r = load(profile, tmp_path, GOOD, "V-2,vida,2")
    assert "sütun sayısı" in r.errors[0].message


def test_blank_lines_ignored(profile, tmp_path):
    r = load(profile, tmp_path, GOOD, ",,,,,,,,,,")
    assert r.clean and len(r.catalog.items) == 1


def test_strict_mode_raises(profile, tmp_path):
    with pytest.raises(CatalogError, match="satır 3"):
        load(profile, tmp_path, GOOD, "V-2,vida,iki,10,çelik,5,\"1,00\",TL,haric,20,2026-12-01", strict=True)


# --- fiyat kuralları ----------------------------------------------------


@pytest.mark.parametrize(
    "tail, fragment",
    [
        ('"1,00",,haric,20,2026-12-01', "para_birimi"),
        ('"1,00",TL,,20,2026-12-01', "kdv_durumu"),
        ('"1,00",XYZ,haric,20,2026-12-01', "para_birimi"),
        ('"1,00",TL,belki,20,2026-12-01', "kdv_durumu"),
        ('"1,00",TL,haric,150,2026-12-01', "kdv_orani"),
    ],
)
def test_unusable_price_dropped_with_warning(profile, tmp_path, tail, fragment):
    r = load(profile, tmp_path, f"V-1,vida,2,10,çelik,5,{tail}")
    item = r.catalog.items[0]
    assert item.price is None and r.clean  # kayıt kalır, yalnız fiyat yazılmaz
    assert any("fiyat yazılmayacak" in w.message and fragment in w.message for w in r.warnings)


def test_empty_price_is_just_no_price(profile, tmp_path):
    r = load(profile, tmp_path, "V-1,vida,2,10,çelik,5,,,,,2026-12-01")
    assert r.catalog.items[0].price is None and not r.warnings


def test_currency_and_vat_normalised(profile, tmp_path):
    r = load(profile, tmp_path, 'V-1,vida,2,10,çelik,5,"1,00",try,HARİÇ,20,2026-12-01',
             'V-2,vida,3,10,çelik,5,"1,00",usd,Dahil,,2026-12-01')
    assert r.catalog.items[0].price.currency == "TL" and r.catalog.items[0].price.vat_status == "haric"
    assert r.catalog.items[1].price.currency == "USD" and r.catalog.items[1].price.vat_rate is None


def test_price_uses_decimal_not_float(profile, tmp_path):
    r = load(profile, tmp_path, 'V-1,vida,2,10,çelik,5,"0,10",TL,haric,20,2026-12-01')
    assert r.catalog.items[0].price.amount == Decimal("0.10")


# --- dosya düzeyi -------------------------------------------------------


def test_missing_column_fails(profile, tmp_path):
    with pytest.raises(CatalogError, match="eksik sütun: stok"):
        load(profile, tmp_path, "V-1,vida", header="kod,tur,cap_mm,boy_mm,malzeme,birim_fiyat,para_birimi,kdv_durumu,kdv_orani,guncelleme")


def test_extra_column_ignored_with_warning(profile, tmp_path):
    r = load(profile, tmp_path, GOOD + ",gizli", header=HEADER + ",ic_notu")
    assert r.clean and any("ic_notu" in w.message for w in r.warnings)
    assert "ic_notu" not in r.catalog.columns


def test_duplicate_header_fails(profile, tmp_path):
    with pytest.raises(CatalogError, match="yinelenen sütun"):
        load(profile, tmp_path, GOOD + ",1", header=HEADER + ",stok")


def test_empty_and_missing_file(profile, tmp_path):
    p = tmp_path / "bos.csv"
    p.write_text("", encoding="utf-8")
    with pytest.raises(CatalogError, match="boş"):
        load_catalog(profile, p)
    with pytest.raises(CatalogError, match="okunamadı"):
        load_catalog(profile, tmp_path / "yok.csv")


def test_no_valid_rows_fails(profile, tmp_path):
    with pytest.raises(CatalogError, match="geçerli kayıt yok"):
        load(profile, tmp_path, "V-1,vida,iki,10,çelik,5,,,,,2026-12-01")


def test_semicolon_delimiter_and_turkish_decimals(profile, tmp_path):
    path = tmp_path / "k.csv"
    path.write_text(
        HEADER.replace(",", ";") + "\nV-1;vida;2;10;çelik;100;0,45;TL;haric;20;01.12.2026\n",
        encoding="utf-8-sig",
    )
    r = load_catalog(profile, path)
    assert r.clean and r.catalog.items[0].price.amount == Decimal("0.45")
    assert r.catalog.updated_at == date(2026, 12, 1)


def test_cp1254_file_decoded_with_warning(profile, tmp_path):
    path = tmp_path / "k.csv"
    path.write_bytes((HEADER + "\n" + GOOD.replace("çelik", "çelik")).encode("cp1254"))
    r = load_catalog(profile, path)
    assert r.catalog.items[0].values["malzeme"] == "çelik"
    assert any("Windows-1254" in w.message for w in r.warnings)


# --- sürüm ve eskime ----------------------------------------------------


def test_version_is_newest_date_and_changes_with_content(profile, tmp_path):
    a = load(profile, tmp_path, GOOD, GOOD.replace("V-1", "V-2").replace("2026-12-01", "2026-12-10"))
    assert a.catalog.updated_at == date(2026, 12, 10)
    b = load(profile, tmp_path, GOOD)
    assert a.catalog.version != b.catalog.version
    assert a.catalog.version.startswith("2026-12-10#")


def test_staleness(profile, tmp_path):
    cat = load(profile, tmp_path, GOOD).catalog
    assert not cat.is_stale(date(2026, 12, 25), 30)
    assert cat.is_stale(date(2027, 1, 2), 30)
    assert not cat.is_stale(date(2026, 12, 31), 30)  # tam sınır: 30 gün


def test_unknown_date_counts_as_stale(profile, tmp_path):
    cat = load(profile, tmp_path, "V-1,vida,2,10,çelik,5,\"1,00\",TL,haric,20,").catalog
    assert cat.updated_at is None and cat.is_stale(date(2026, 12, 25), 30)


def test_bad_date_is_warning_not_error(profile, tmp_path):
    r = load(profile, tmp_path, GOOD.replace("2026-12-01", "dün"))
    assert r.clean and r.catalog.items[0].updated is None
    assert any("tarih" in w.message for w in r.warnings)
