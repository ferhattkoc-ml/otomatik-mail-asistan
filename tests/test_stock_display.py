"""Stok gösterimi: kesin sayı / bant (var-sınırlı-yok) / söyleme. Bant ve söylemede stok sayısı cevaba girmez."""

from datetime import date
from pathlib import Path

import pytest

from posta.catalog_source import SqliteCatalog
from posta.compose import ReplyMode, ReplySettings, StockDisplay, compose_reply
from posta.profile import load_profile
from posta.query import query_items
from posta.templates import load_templates
from tests.test_compose import DISCLAIMER

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 25)
ITEM = {"tur": "vida", "cap_mm": "M3", "boy_mm": "16"}          # stok 300
OUT = {"tur": "vida", "cap_mm": "4", "boy_mm": "20"}             # stokta yok


@pytest.fixture(scope="module")
def profile():
    return load_profile(ROOT / "profiles" / "vida.yaml")


@pytest.fixture(scope="module")
def tpl():
    return load_templates(ROOT / "templates" / "tr.yaml")


@pytest.fixture(scope="module")
def source(profile):
    return SqliteCatalog.from_profile(profile)


def run(profile, tpl, source, item, mode, low=10):
    settings = ReplySettings("Örnek A.Ş.", stock_display=mode, low_stock=low)
    return compose_reply(profile, tpl, source, query_items(profile, source, [item]), settings=settings, today=TODAY, customer_name="Ali")


# --- kesin ---------------------------------------------------------------------------------------

def test_kesin_eski_davranis(profile, tpl, source):
    r = run(profile, tpl, source, {**ITEM, "adet": "1.000"}, StockDisplay.EXACT)
    assert "stokumuzda 300 adet bulunuyor" in r.text and r.facts["stocks"] == ["300"] and r.mode is ReplyMode.AUTO_ELIGIBLE


# --- bant ----------------------------------------------------------------------------------------

def test_bant_yeterli_stokta_sayi_soylemez(profile, tpl, source):
    r = run(profile, tpl, source, ITEM, StockDisplay.BAND)
    assert "stokumuzda mevcuttur" in r.text and "300" not in r.text and r.facts["stocks"] == []


def test_bant_sinirli_stok(profile, tpl, source):
    r = run(profile, tpl, source, ITEM, StockDisplay.BAND, low=500)
    assert "sınırlı sayıda bulunuyor" in r.text and "300" not in r.text and DISCLAIMER in r.text


def test_bant_talep_stoktan_fazlaysa_sayi_yok_ve_gorusme_insana_duser(profile, tpl, source):
    r = run(profile, tpl, source, {**ITEM, "adet": "1.000"}, StockDisplay.BAND)
    assert "1.000 adetlik talebinizin tamamı şu an stokumuzdan karşılanamıyor" in r.text and "300" not in r.text
    assert r.facts["stocks"] == [] and r.facts["quantities"] == ["1.000"]
    assert r.mode is ReplyMode.HANDOFF  # müşteriye dönüş vaat edildi: görüşme insana düşmeli
    assert any("stoktan fazla" in x for x in r.reasons)


def test_bant_yeterli_miktar_degismez(profile, tpl, source):
    r = run(profile, tpl, source, {**ITEM, "adet": "200"}, StockDisplay.BAND)
    assert "200 adetlik talebiniz stokumuzla karşılanabilir" in r.text and "300" not in r.text


def test_bant_stokta_yok(profile, tpl, source):
    r = run(profile, tpl, source, OUT, StockDisplay.BAND)
    assert "şu an stokumuzda bulunmuyor" in r.text


# --- söyleme -------------------------------------------------------------------------------------

def test_soyleme_stokta_var_demez_sayi_vermez(profile, tpl, source):
    r = run(profile, tpl, source, {**ITEM, "adet": "1.000"}, StockDisplay.NONE)
    assert "kataloğumuzda yer alıyor" in r.text and "stokumuzda" not in r.text and "300" not in r.text
    assert r.facts["stocks"] == []


def test_soyleme_stokta_yoksa_teyit_ve_insana_duser(profile, tpl, source):
    r = run(profile, tpl, source, OUT, StockDisplay.NONE)
    assert "güncel stok bilgisini teyit edip size dönüş yapacağız" in r.text and "bulunmuyor" not in r.text
    assert r.mode is ReplyMode.HANDOFF and any("stok gösterimi kapalı" in x for x in r.reasons)


# --- şablonlar -----------------------------------------------------------------------------------

def test_eski_sablon_dosyasi_yeni_anahtarsiz_yuklenir(tmp_path):
    import yaml
    base = load_templates(ROOT / "templates" / "tr.yaml")
    blocks = {k: base.text(k) for k in base.keys if k not in ("kalem_stok_az", "kalem_stok_yetersiz_bant")}
    path = tmp_path / "eski.yaml"
    path.write_text(yaml.safe_dump({"dil": "tr", "sablonlar": blocks}, allow_unicode=True), encoding="utf-8")
    old = load_templates(path)
    assert "sınırlı sayıda" in old.render("kalem_stok_az", aciklama="vida", kod="V-1")


def test_hali_yikama_yeni_sablonlari_var():
    t = load_templates(ROOT / "templates" / "hali_yikama_tr.yaml")
    assert "kapasiteyle" in t.render("kalem_stok_az", aciklama="Halı yıkama", kod="H-1")
    assert "m²" in t.render("kalem_stok_yetersiz_bant", aciklama="Halı yıkama", kod="H-1", miktar=50)
