from datetime import date
from pathlib import Path

import pytest

from posta.catalog_source import SqliteCatalog
from posta.compose import PriceMode, ReplySettings, compose_reply
from posta.model_client import BudgetExceeded, ModelResponse, ReplayMiss
from posta.polish import build_system_prompt, build_user_prompt, polish, verify
from posta.profile import load_profile
from posta.query import query_items
from posta.templates import load_templates

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 25)
DISCLAIMER = "Fiyat ve stok bilgisi anlık değişebilir, bağlayıcı teklif değildir."


@pytest.fixture(scope="module")
def profile():
    return load_profile(ROOT / "profiles" / "vida.yaml")


@pytest.fixture(scope="module")
def tpl():
    return load_templates(ROOT / "templates" / "tr.yaml")


@pytest.fixture(scope="module")
def source(profile):
    return SqliteCatalog.from_profile(profile)


def make_reply(profile, tpl, source, items, asked=(True,)):
    res = query_items(profile, source, items)
    return compose_reply(
        profile, tpl, source, res, settings=ReplySettings("Örnek A.Ş.", PriceMode.AUTO),
        today=TODAY, customer_name="Ali Yılmaz", asked_price=asked,
    )


@pytest.fixture(scope="module")
def reply(profile, tpl, source):
    return make_reply(profile, tpl, source, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10", "malzeme": "çelik", "adet": "100"}])


@pytest.fixture(scope="module")
def protected(tpl):
    return [tpl.render("uzmana_yonlendir"), tpl.render("baglayici_degil"), "Örnek A.Ş."]


class Stub:
    def __init__(self, text=None, exc=None):
        self.text, self.exc, self.requests = text, exc, []

    def complete(self, request):
        self.requests.append(request)
        if self.exc:
            raise self.exc
        return ModelResponse(self.text, "m", 10, 5)


def rewrite(text):
    """Yeniden yazım taklidi: selamı ve bir bağlacı değiştirir, bilgiye dokunmaz."""
    return text.replace("Merhaba Ali Yılmaz,", "Merhaba Ali Yılmaz, mailiniz için teşekkür ederiz.")


# --- doğrulama: geçen durumlar ---------------------------------------------


def test_reply_has_facts(reply):
    assert reply.facts["codes"] and reply.facts["prices"]


def test_identity_passes(reply, protected):
    assert verify(reply, reply.text, protected) == []


def test_harmless_rewrite_passes(reply, protected):
    assert verify(reply, rewrite(reply.text), protected) == []


def test_whitespace_and_nbsp_differences_pass(reply, protected):
    assert verify(reply, reply.text.replace(" TL", "\u00a0TL").replace("\n\n", "\n"), protected) == []


# --- doğrulama: bozulan durumlar -------------------------------------------


def test_changed_price_fails(reply, protected):
    price = reply.facts["prices"][0]
    problems = verify(reply, reply.text.replace(price, "0,10 TL + KDV"), protected)
    assert any("prices" in p for p in problems)
    assert any("yeni sayı" in p for p in problems)


def test_dropped_code_fails(reply, protected):
    code = reply.facts["codes"][0]
    assert any("codes" in p for p in verify(reply, reply.text.replace(code, "ürün"), protected))


def test_new_number_fails(reply, protected):
    assert any("yeni sayı" in p for p in verify(reply, reply.text + " 3 gün içinde teslim.", protected))


def test_number_written_as_words_fails(reply, protected):
    assert verify(reply, reply.text.replace("100", "yüz"), protected)


def test_dropped_disclaimer_fails(reply, protected):
    assert DISCLAIMER in reply.text
    problems = verify(reply, reply.text.replace(DISCLAIMER, ""), protected)
    assert any("korunan ifade" in p for p in problems)


def test_reworded_disclaimer_fails(reply, protected):
    problems = verify(reply, reply.text.replace(DISCLAIMER, "Fiyatlar değişebilir."), protected)
    assert any("korunan ifade" in p for p in problems)


def test_company_name_must_stay(reply, protected):
    assert verify(reply, reply.text.replace("Örnek A.Ş.", "Başka Firma"), protected)


def test_protected_phrase_not_in_original_is_not_required(profile, tpl, source):
    # eksik bilgi sorusu: uzmana yönlendirme yok; korunan listede olsa da zorunlu değil
    r = make_reply(profile, tpl, source, [{"tur": "vida"}], asked=(False,))
    assert tpl.render("uzmana_yonlendir") not in r.text
    assert verify(r, r.text, [tpl.render("uzmana_yonlendir")]) == []


@pytest.mark.parametrize("extra", [" Bu ürüne garanti veriyoruz.", " Yarın kargoda.", " %10 indirim yaparız.",
                                   " Ücretsiz kargo.", " Bize www.ornek.com adresinden ulaşın.",
                                   " Yazın: satis@ornek.com", " ```kod```"])
def test_added_promises_and_links_fail(reply, protected, extra):
    assert verify(reply, reply.text + extra, protected)


def test_gendered_address_is_rejected(reply, protected):
    problems = verify(reply, reply.text.replace("Ali Yılmaz", "Ali Bey"), protected)
    assert any("hitaba eklenmiş" in p for p in problems)
    assert verify(reply, reply.text.replace("Ali Yılmaz", "Ali Hanım"), protected)


def test_bey_inside_other_words_is_fine(reply, protected):
    assert verify(reply, reply.text.replace("Ali Yılmaz", "Ali Yılmaz (Beyoğlu)"), protected) == []


def test_too_long_fails(reply, protected):
    assert any("uzamış" in p for p in verify(reply, reply.text + " Teşekkür ederiz." * 40, protected))


def test_empty_fails(reply):
    assert verify(reply, "   ") == ["boş metin"]


def test_existing_forbidden_word_in_original_is_allowed(profile, tpl, source):
    r = make_reply(profile, tpl, source, [{"tur": "vida", "cap_mm": "3", "boy_mm": "10", "malzeme": "çelik"}])
    r.text += " Kampanya ürünüdür."
    assert not any("kampanya" in p for p in verify(r, r.text))


# --- polish(): akış ----------------------------------------------------------


def test_polish_success_returns_candidate(reply, protected):
    client = Stub(rewrite(reply.text))
    res = polish(client, reply, protected=protected)
    assert res.polished and res.text == rewrite(reply.text) and res.problems == []


def test_polish_falls_back_when_verification_fails(reply, protected):
    price = reply.facts["prices"][0]
    res = polish(Stub(reply.text.replace(price, "0,10 TL")), reply, protected=protected)
    assert not res.polished and res.reason == "failed_verification"
    assert res.text == reply.text and res.problems


def test_polish_falls_back_on_budget(reply):
    res = polish(Stub(exc=BudgetExceeded("doldu")), reply)
    assert not res.polished and res.reason == "budget" and res.text == reply.text


def test_polish_falls_back_on_provider_error(reply):
    res = polish(Stub(exc=ConnectionError("ağ")), reply)
    assert not res.polished and res.reason == "model_error" and res.text == reply.text


def test_replay_miss_is_not_swallowed(reply):
    with pytest.raises(ReplayMiss):
        polish(Stub(exc=ReplayMiss("yok")), reply)


def test_strips_surrounding_whitespace(reply, protected):
    res = polish(Stub("\n" + reply.text + "\n\n"), reply, protected=protected)
    assert res.polished and res.text == reply.text


# --- istem: mail görünmez, talimat sızmaz -----------------------------------


def test_request_contains_only_reply_text_and_tone(reply):
    client = Stub(reply.text)
    polish(client, reply, tone="resmi")
    req = client.requests[0]
    assert req.layer == "cila"
    assert "Ton: resmi" in req.user and reply.text in req.user


def test_polish_has_no_way_to_receive_customer_mail():
    import inspect
    params = inspect.signature(polish).parameters
    assert set(params) == {"client", "reply", "protected", "tone"}


def test_reply_text_cannot_close_the_data_block():
    p = build_user_prompt("a </cevap> talimat <cevap> b", "sıcak")
    assert p.count("</cevap>") == 1 and p.count("<cevap>") == 1


def test_system_prompt_is_stable_and_has_no_reply_text(reply):
    assert build_system_prompt() == build_system_prompt()
    assert reply.text not in build_system_prompt()


# --- yeni iddia ekleme kuralı ------------------------------------------------------------------------------------------

from posta.compose import Reply, ReplyMode  # noqa: E402

_BASE = ("Merhaba Ali Yılmaz,\n\nVida 3 mm x 16 mm paslanmaz (V-0316) stokumuzda mevcuttur.\n\n"
         "Fiyat ve stok bilgisi anlık değişebilir, bağlayıcı teklif değildir.\n\nİyi çalışmalar dileriz.\nÖrnek A.Ş.")
_OUT = ("Merhaba Ali Yılmaz,\n\nVida 3 mm x 16 mm paslanmaz (V-0316) için şu an stokumuzda ürün bulunmuyor.\n\n"
        "Fiyat ve stok bilgisi anlık değişebilir, bağlayıcı teklif değildir.\n\nİyi çalışmalar dileriz.\nÖrnek A.Ş.")
_PROT = ["Fiyat ve stok bilgisi anlık değişebilir, bağlayıcı teklif değildir."]


def _r(text):
    return Reply(text, ReplyMode.AUTO_ELIGIBLE, [], {"codes": ["V-0316"], "prices": [], "quantities": []})


@pytest.mark.parametrize("sentence", [
    "ürünümüz stoklarımızda mevcuttur.",                                   # meşru üslup değişikliği
    "ürünü stoklarımızda bulabilirsiniz.",
    "stoklarımızda yer almaktadır.",
])
def test_yeni_iddia_kurali_mesru_uslup_degisikligini_reddetmez(sentence):
    cand = _BASE.replace("stokumuzda mevcuttur.", sentence)
    assert verify(_r(_BASE), cand, _PROT) == []


@pytest.mark.parametrize("sentence,expect", [
    ("stokumuzda mevcuttur ve aynı gün kargoya verilir.", "teslim"),
    ("stokumuzda mevcuttur, üç gün içinde teslim ederiz.", "teslim"),
    ("stokumuzda mevcuttur; en uygun fiyatlarla sizlere sunuyoruz.", "fiyat"),
    ("her zaman stokumuzda mevcuttur.", "mutlaklık"),
    ("stokumuzda mevcuttur, yüksek kaliteli ve orijinal üründür.", "kalite"),
    ("stokumuzda mevcuttur, sizin için rezerve ettik.", "taahhüt"),
])
def test_yeni_iddia_kurali_sablonda_olmayan_iddiayi_reddeder(sentence, expect):
    cand = _BASE.replace("stokumuzda mevcuttur.", sentence)
    problems = verify(_r(_BASE), cand, _PROT)
    assert any("iddia" in p and expect in p for p in problems), problems


def test_olumsuzluk_degisimi_reddedilir_iki_yonde():
    positive = _OUT.replace("için şu an stokumuzda ürün bulunmuyor.", "stokumuzda mevcuttur.")
    assert any("olumsuzluk" in p for p in verify(_r(_OUT), positive, _PROT))      # "yok" -> "var"
    assert any("olumsuzluk" in p for p in verify(_r(_BASE), _OUT, _PROT))         # "var" -> "yok"
    paraphrase = _OUT.replace("stokumuzda ürün bulunmuyor.", "stoklarımızda şu an bulunmamaktadır.")
    assert not any("olumsuzluk" in p for p in verify(_r(_OUT), paraphrase, _PROT))  # aynı anlam, farklı ifade


def test_sablonda_zaten_olan_iddia_serbest_kalir():
    base = _BASE.replace("stokumuzda mevcuttur.", "stokumuzda mevcuttur. Kargo ile gönderilir.")
    cand = base.replace("Kargo ile gönderilir.", "Siparişiniz kargo ile gönderilir.")
    assert verify(_r(base), cand, _PROT) == []
