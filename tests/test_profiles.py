"""Hazır sektör profilleri: hepsi yüklenir, örnek katalogları temizdir, panelden ürün eklenebilir, ad ile seçilir."""

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from posta.catalog import load_catalog
from posta.catalog_manager import ManagedCatalog
from posta.cli import _profile_path, main
from posta.db import connect
from posta.normalize import canonicals_missing_in_catalog
from posta.profile import load_profile

ROOT = Path(__file__).resolve().parent.parent
PROFILES = sorted(p.stem for p in (ROOT / "profiles").glob("*.yaml"))
NEW = ["ayakkabi", "matbaa", "mobilya", "oto_yedek_parca", "telefon_aksesuar"]
T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def test_expected_profiles_exist():
    assert set(NEW) <= set(PROFILES) and {"vida", "hali_yikama"} <= set(PROFILES)


@pytest.mark.parametrize("name", PROFILES)
def test_profile_and_sample_catalog_are_clean(name):
    profile = load_profile(ROOT / "profiles" / f"{name}.yaml")
    result = load_catalog(profile)
    assert result.errors == [] and result.warnings == [] and len(result.catalog.items) >= 6


@pytest.mark.parametrize("name", NEW)
def test_new_profile_dictionary_values_all_appear_in_catalog(name):
    profile = load_profile(ROOT / "profiles" / f"{name}.yaml")
    assert canonicals_missing_in_catalog(profile, load_catalog(profile).catalog) == {}


@pytest.mark.parametrize("name", PROFILES)
def test_add_item_form_matches_profile_columns(name):
    cat = ManagedCatalog(load_profile(ROOT / "profiles" / f"{name}.yaml"), connect())
    assert [c["name"] for c in cat.columns() if c["kind"] != "currency"][0] == "kod"
    first = cat.items()[0]
    values = {"kod": "TEST-1", **{k: str(v) for k, v in first.values.items() if v is not None}}
    if first.price:
        values.update(birim_fiyat="10", para_birimi="TL", kdv_durumu="dahil")
    item, _ = cat.add_item({k: v.replace(".0", "") if v.endswith(".0") else v for k, v in values.items()},
                           actor="t", now=T0, today=date(2026, 12, 25))
    assert item.code == "TEST-1" and len(cat.items()) > 6


def test_profile_selectable_by_short_name():
    assert _profile_path("oto_yedek_parca") == ROOT / "profiles" / "oto_yedek_parca.yaml"
    with pytest.raises(SystemExit, match="Hazır sektörler"):
        _profile_path("yok_boyle_sektor")


def test_profiles_command_lists_all(capsys):
    assert main(["profiller"]) == 0
    out = capsys.readouterr().out
    assert all(name in out for name in PROFILES) and "OKUNAMADI" not in out


@pytest.mark.parametrize("name", PROFILES)
def test_demo_replays_for_every_profile(name, capsys):
    """Her sektörde demo kayıtlı yanıtlarla baştan sona çalışır ve hiçbir mail cevapsız kalmaz."""
    assert main(["demo", "--profil", name]) == 0
    out = capsys.readouterr().out
    assert out.count("GELEN") >= 8 and out.count("ASİSTAN") == out.count("GELEN")


@pytest.mark.parametrize("name,fields,code", [
    ("oto_yedek_parca", {"marka": "Fiat", "model": "Egea", "parca": "rüzgarlığı"}, "EGE-RZG-01"),
    ("oto_yedek_parca", {"model": "Egea'nın", "parca": "paspasları"}, "EGE-PSP-01"),
    ("mobilya", {"urun": "yemek masanızın", "renk": "cevizi", "genislik_cm": "180"}, "MBL-YMS-180-CVZ"),
    ("ayakkabi", {"tur": "spor ayakkabıyı", "numara": "41", "renk": "siyahı"}, "AYK-SPR-41-SYH"),
])
def test_inflected_words_still_find_the_catalog_item(name, fields, code):
    """Müşterinin çekimli yazdığı sözcük (rüzgarlığı, masanızın) kataloğun yalın değeriyle eşleşir."""
    from posta.catalog_source import SqliteCatalog
    from posta.query import ItemStatus, query_item

    profile = load_profile(ROOT / "profiles" / f"{name}.yaml")
    result = query_item(profile, SqliteCatalog.from_profile(profile), fields)
    assert result.status is ItemStatus.MATCH and result.match is not None and result.match.code == code
