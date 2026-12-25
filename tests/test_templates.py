from pathlib import Path

import pytest

from posta.templates import TEMPLATE_SPECS, TemplateError, Templates, load_templates, sanitize_value

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def tpl():
    return load_templates(ROOT / "templates" / "tr.yaml")


def write(tmp_path, overrides=None, drop=(), extra=None, top=""):
    base = load_templates(ROOT / "templates" / "tr.yaml")
    blocks = {k: base.text(k) for k in base.keys}
    blocks.update(overrides or {})
    for k in drop:
        blocks.pop(k)
    blocks.update(extra or {})
    import yaml
    p = tmp_path / "t.yaml"
    p.write_text(top + yaml.safe_dump({"dil": "tr", "sablonlar": blocks}, allow_unicode=True), encoding="utf-8")
    return p


# --- örnek dosya --------------------------------------------------------


def test_bundled_file_loads_and_covers_all_keys(tpl):
    assert set(tpl.keys) == set(TEMPLATE_SPECS) and tpl.language == "tr"


def test_every_bundled_template_uses_exactly_its_placeholders(tpl):
    import re
    for key, allowed in TEMPLATE_SPECS.items():
        assert set(re.findall(r"\{([a-z_]+)\}", tpl.text(key))) == set(allowed), key


def test_render_examples(tpl):
    assert tpl.render("selam_adli", ad="Ali Yılmaz") == "Merhaba Ali Yılmaz,"
    assert tpl.render("selam_adsiz") == "Merhaba,"
    assert tpl.render("kalem_stokta", aciklama="vida 2 mm x 10 mm", kod="V-0210") == (
        "vida 2 mm x 10 mm (V-0210) stokumuzda mevcuttur.")
    assert tpl.render("soru_secenekli", soru="Kaç mm uzunluğunda olmalı?", secenekler="10 veya 12") == (
        "Kaç mm uzunluğunda olmalı? Mevcut seçenekler: 10 veya 12.")
    assert tpl.render("kapanis", firma_adi="Örnek A.Ş.").splitlines() == ["İyi çalışmalar dileriz.", "Örnek A.Ş."]
    assert tpl.render("devir", devir="ekibimize iletildi") == "Talebiniz ekibimize iletildi."


# --- yükleme doğrulaması ------------------------------------------------


def test_unknown_placeholder_rejected(tmp_path):
    with pytest.raises(TemplateError, match=r"izin verilmeyen yer tutucu: \{fiyat\}"):
        load_templates(write(tmp_path, {"kalem_stokta": "{aciklama} {kod} {fiyat}"}))


def test_missing_required_placeholder_rejected(tmp_path):
    with pytest.raises(TemplateError, match=r"zorunlu yer tutucu eksik: \{kod\}"):
        load_templates(write(tmp_path, {"kalem_stokta": "{aciklama} stokta."}))


def test_stray_braces_rejected(tmp_path):
    with pytest.raises(TemplateError, match="süslü parantez"):
        load_templates(write(tmp_path, {"selam_adsiz": "Merhaba {"}))
    with pytest.raises(TemplateError, match="süslü parantez"):
        load_templates(write(tmp_path, {"selam_adsiz": "Merhaba {Ad}"}))


def test_placeholder_in_template_without_spec_rejected(tmp_path):
    with pytest.raises(TemplateError, match="izin verilmeyen"):
        load_templates(write(tmp_path, {"selam_adsiz": "Merhaba {ad}"}))


def test_missing_template_rejected(tmp_path):
    with pytest.raises(TemplateError, match="eksik şablon: fiyat"):
        load_templates(write(tmp_path, drop=["fiyat"]))


def test_unknown_template_key_rejected(tmp_path):
    with pytest.raises(TemplateError, match="bilinmeyen şablon anahtarı: ozel"):
        load_templates(write(tmp_path, extra={"ozel": "x"}))


@pytest.mark.parametrize("bad", ["", "   ", None, 5, ["a"]])
def test_empty_or_non_text_rejected(tmp_path, bad):
    with pytest.raises(TemplateError):
        load_templates(write(tmp_path, {"selam_adsiz": bad}))


def test_structure_errors(tmp_path):
    p = tmp_path / "t.yaml"
    p.write_text("- a", encoding="utf-8")
    with pytest.raises(TemplateError, match="sablonlar"):
        load_templates(p)
    p.write_text("dil: tr\nsablonlar: {}\nfoo: 1\n", encoding="utf-8")
    with pytest.raises(TemplateError, match="bilinmeyen üst anahtar"):
        load_templates(p)
    p.write_text("a: [", encoding="utf-8")
    with pytest.raises(TemplateError, match="YAML"):
        load_templates(p)
    with pytest.raises(TemplateError, match="okunamadı"):
        load_templates(tmp_path / "yok.yaml")


# --- işleme -------------------------------------------------------------


def test_missing_value_rejected(tpl):
    with pytest.raises(TemplateError, match="eksik: kod"):
        tpl.render("kalem_stokta", aciklama="vida")


def test_extra_value_rejected(tpl):
    with pytest.raises(TemplateError, match="fazla: fiyat"):
        tpl.render("selam_adsiz", fiyat="1")


def test_unknown_template_rejected(tpl):
    with pytest.raises(TemplateError, match="bilinmeyen şablon"):
        tpl.render("yok")


def test_empty_value_rejected_so_no_half_sentences(tpl):
    with pytest.raises(TemplateError, match="boş olamaz"):
        tpl.render("kalem_stokta", aciklama="vida", kod="   ")


def test_values_are_not_reinterpreted(tpl):
    out = tpl.render("kalem_stokta", aciklama="{kod}", kod="{aciklama}")
    assert out == "{kod} ({aciklama}) stokumuzda mevcuttur."


def test_newlines_and_control_chars_removed_from_values(tpl):
    out = tpl.render("selam_adli", ad="Ali\r\nBcc: x@y.com\x00\x07")
    assert "\n" not in out and "\x00" not in out and out == "Merhaba Ali Bcc: x@y.com,"


def test_long_value_truncated(tpl):
    assert len(sanitize_value("a" * 5000)) == 500


def test_numbers_accepted_via_str_conversion(tpl):
    assert "500" in tpl.render("kalem_stok_yeterli", aciklama="vida", kod="V-1", miktar=500)


def test_templates_object_built_directly_still_checks_unknown_keys():
    with pytest.raises(TemplateError):
        Templates({"x": "y"}).render("x")
