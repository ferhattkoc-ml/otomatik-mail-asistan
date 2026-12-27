"""Maildeki katalog kodu: model çağrılmadan ürün bulunur; emin olunmayan durumda model yoluna dönülür."""

from pathlib import Path

import pytest

from posta.catalog_source import SqliteCatalog
from posta.code_match import read_codes
from posta.profile import load_profile

from test_pipeline import T0, ScriptedModel, World, mail, understanding

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def parts():
    profile = load_profile(ROOT / "profiles" / "vida.yaml")
    return profile, SqliteCatalog.from_profile(profile)


def read(parts, body, subject="Teklif"):
    return read_codes(parts[0], parts[1], subject, body)


def test_single_code_with_quantity_and_price_words(parts):
    r = read(parts, "Merhaba, V-0316 kodlu üründen 100 adet için teklif rica ederim.")
    assert r.codes == ["V-0316"] and r.asked_price and r.quote and not r.force_draft
    item = r.items[0]
    assert item["adet"] == "100" and item["tur"] == "vida" and item["malzeme"] == "paslanmaz"
    assert item["cap_mm"] == "3" and item["boy_mm"] == "16"


@pytest.mark.parametrize("written", ["v0316", "V 0316", "v-0316", "V-0316."])
def test_spelling_variants_of_the_code(parts, written):
    r = read(parts, f"{written} var mı?")
    assert r is not None and r.codes == ["V-0316"]


def test_unknown_code_or_no_code_returns_none(parts):
    assert read(parts, "V-9999 var mı?") is None
    assert read(parts, "3 mm 16 mm paslanmaz vida var mı?") is None


def test_complaint_words_skip_this_path(parts):
    assert read(parts, "V-0316 ürünü bozuk geldi, iade etmek istiyorum") is None


def test_two_codes_with_unclear_quantity_force_a_draft(parts):
    r = read(parts, "V-0316 ve V-0310 için 100 adet fiyat verir misiniz?")
    assert sorted(r.codes) == ["V-0310", "V-0316"] and r.force_draft
    assert all(i["adet"] is None for i in r.items)


def test_two_codes_each_with_its_own_quantity(parts):
    r = read(parts, "50 adet V-0316 ve 200 adet V-0310 lazım")
    by = {c: i["adet"] for c, i in zip(r.codes, r.items)}
    assert by == {"V-0316": "50", "V-0310": "200"}


def test_very_long_mail_is_left_to_the_model_path(parts):
    assert read(parts, "V-0316 " + "x " * 1000) is None


# --- boru hattında: model hiç çağrılmaz ----------------------------------------------------------------------------


def test_pipeline_answers_a_code_mail_without_calling_the_model():
    w = World(ScriptedModel(understanding()))
    out = w.pipeline.process(mail("V-0316 kodlu üründen 100 adet için teklif rica ederim."), T0)
    assert w.model.calls == []
    assert "Birim fiyat: 1,20 TL + %20 KDV" in out.reply_text and "100 adet için toplam: 120,00 TL + %20 KDV" in out.reply_text
    assert "V-0316" in out.reply_text


def test_pipeline_keeps_the_sender_check_label():
    w = World(ScriptedModel(understanding()))
    out = w.pipeline.process(mail("V-0316 fiyatı nedir?", headers={"Authentication-Results": ""}), T0)
    assert w.model.calls == []
    assert "gönderen doğrulanamadı" in out.reasons and "gönderen hız sınırı" not in out.reasons
