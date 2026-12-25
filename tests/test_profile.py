from pathlib import Path

import pytest

from posta.profile import ProfileError, load_profile

ROOT = Path(__file__).resolve().parent.parent

BASE = """
ad: Test
katalog: k.csv
alanlar:
  - {ad: tur, soru: "Tür?", tip: metin, zorunlu: true}
  - {ad: cap_mm, soru: "Çap?", tip: sayi}
"""


def write(tmp_path, text):
    p = tmp_path / "p.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_example_profile_loads():
    p = load_profile(ROOT / "profiles" / "vida.yaml")
    assert p.name == "Bağlantı elemanları"
    assert p.catalog_path.exists()
    assert p.field_names == ["tur", "cap_mm", "boy_mm", "malzeme", "adet"]
    assert p.field("tur").required and not p.field("adet").in_catalog
    assert "adet" not in p.catalog_columns()
    assert {"kod", "stok", "birim_fiyat", "para_birimi", "kdv_durumu", "guncelleme"} <= set(p.catalog_columns())


def test_catalog_path_relative_to_profile_dir(tmp_path):
    p = load_profile(write(tmp_path, BASE))
    assert p.catalog_path == (tmp_path / "k.csv").resolve()


def test_base_dir_override(tmp_path):
    p = load_profile(write(tmp_path, BASE), base_dir=tmp_path / "x")
    assert p.catalog_path == (tmp_path / "x" / "k.csv").resolve()


def test_missing_file(tmp_path):
    with pytest.raises(ProfileError, match="okunamadı"):
        load_profile(tmp_path / "yok.yaml")


def test_bad_yaml(tmp_path):
    with pytest.raises(ProfileError, match="YAML"):
        load_profile(write(tmp_path, "ad: [bozuk"))


def test_not_a_mapping(tmp_path):
    with pytest.raises(ProfileError, match="sözlüğü"):
        load_profile(write(tmp_path, "- a\n- b"))


def test_unknown_key_rejected(tmp_path):
    with pytest.raises(ProfileError, match="alanlr|extra|izin"):
        load_profile(write(tmp_path, BASE + "alanlr: []\n"))


def test_missing_required_key(tmp_path):
    with pytest.raises(ProfileError, match="katalog"):
        load_profile(write(tmp_path, "ad: x\nalanlar:\n  - {ad: a, soru: s, tip: metin}\n"))


@pytest.mark.parametrize("bad", ["Cap", "cap mm", "1cap", "cap;drop", "çap", ""])
def test_field_name_whitelist(tmp_path, bad):
    text = BASE.replace("cap_mm", bad if bad else '""')
    with pytest.raises(ProfileError):
        load_profile(write(tmp_path, text))


def test_duplicate_field_names(tmp_path):
    text = BASE + "  - {ad: tur, soru: x, tip: metin}\n"
    with pytest.raises(ProfileError, match="yinelenen"):
        load_profile(write(tmp_path, text))


def test_invalid_type(tmp_path):
    with pytest.raises(ProfileError):
        load_profile(write(tmp_path, BASE.replace("tip: sayi", "tip: tarih")))


def test_price_requires_currency_and_vat(tmp_path):
    with pytest.raises(ProfileError, match="para_birimi_alani"):
        load_profile(write(tmp_path, BASE + "fiyat_alani: fiyat\n"))


def test_currency_without_price_rejected(tmp_path):
    with pytest.raises(ProfileError, match="anlamsız"):
        load_profile(write(tmp_path, BASE + "para_birimi_alani: pb\n"))


def test_column_reuse_rejected(tmp_path):
    with pytest.raises(ProfileError, match="birden fazla"):
        load_profile(write(tmp_path, BASE + "stok_alani: tur\n"))


def test_empty_question_rejected(tmp_path):
    with pytest.raises(ProfileError, match="soru"):
        load_profile(write(tmp_path, BASE.replace('"Tür?"', '"  "')))


def test_defaults(tmp_path):
    p = load_profile(write(tmp_path, BASE))
    assert p.max_catalog_age_days == 30
    assert p.handoff.default == "ekibimize iletildi"
    assert p.price_field is None and p.catalog_columns() == ["kod", "tur", "cap_mm"]


def test_quantity_field_must_be_non_catalog_number(tmp_path):
    with pytest.raises(ProfileError, match="alanlar içinde yok"):
        load_profile(write(tmp_path, BASE + "miktar_alani: yok\n"))
    with pytest.raises(ProfileError, match="katalogda: false"):
        load_profile(write(tmp_path, BASE + "miktar_alani: cap_mm\n"))


def test_quantity_field_ok(tmp_path):
    text = BASE + '  - {ad: adet, soru: "Adet?", tip: sayi, katalogda: false}\nmiktar_alani: adet\n'
    assert load_profile(write(tmp_path, text)).quantity_field == "adet"
