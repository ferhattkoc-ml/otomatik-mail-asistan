"""Firma bilgileri: yönetici soruların cevabını yazar; müşteriye yazılan cevap aynen gider, model yalnız konuyu seçer."""

import json
from datetime import datetime, timezone

import pytest

from posta import company_info as ci
from posta.compose import ReplySettings
from posta.pipeline import PipelineConfig, Result
from posta.understanding import build_system_prompt, understand
from tests.test_pipeline import ScriptedModel, World, mail
from tests.test_understanding import Script, out
from posta.profile import load_profile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
VIDA = load_profile(ROOT / "profiles" / "vida.yaml")
ADDRESS = "Atatürk Cad. No:5 Bursa. Hafta içi 09:00-18:00."


def topics(**answers):
    return [ci.InfoTopic(i, q, answers.get(i, "")) for i, q, _ in ci.DEFAULTS]


def test_defaults_have_questions_and_no_answers():
    ts = ci.load("")
    assert [t.id for t in ts][:3] == ["hakkimizda", "adres", "saatler"] and ci.answerable(ts) == {}


def test_only_answered_topics_are_offered_to_the_model():
    answered = ci.answerable(topics(adres=ADDRESS))
    assert list(answered) == ["adres"]
    prompt = build_system_prompt(VIDA, {k: t.question for k, t in answered.items()})
    assert '"adres": Neredesiniz' in prompt and "saatler" not in prompt and '"topics"' in prompt


def test_prompt_is_unchanged_without_topics():
    assert '"topics"' not in build_system_prompt(VIDA) and build_system_prompt(VIDA) == build_system_prompt(VIDA, {})


def test_validate_rules():
    ok = ci.validate([{"id": "", "question": "Montaj yapıyor musunuz?", "answer": "Evet."}])
    assert ok[0].id == "montaj_yapiyor_musunuz" and ok[0].custom
    for bad in ([{"question": "", "answer": "x"}], [{"question": "q", "answer": "x" * 2000}],
                [{"id": "a", "question": "q"}, {"id": "a", "question": "r"}],
                [{"question": "iki\nsatır", "answer": ""}], [{"id": "Büyük Harf", "question": "q"}]):
        with pytest.raises(ci.InfoError):
            ci.validate(bad)


def test_understanding_keeps_only_offered_topic_ids():
    model = Script(out("genel_bilgi", []).replace('"items": []', '"items": [], "topics": ["adres", "uydurma", "adres"]'))
    r = understand(model, VIDA, "Neredesiniz?", topics={"adres": "Neredesiniz?"})
    assert r.ok and r.understanding.topics == ("adres",)
    # liste verilmediyse model konu yazsa bile yok sayılır
    model2 = Script(out("genel_bilgi", []).replace('"items": []', '"items": [], "topics": ["adres"]'))
    assert understand(model2, VIDA, "Neredesiniz?").understanding.topics == ()


def _world(answers, understand_json, polish=False):
    cfg = PipelineConfig(domain="firma.com", reply=ReplySettings("Örnek A.Ş."), own_addresses=("destek@firma.com",),
                         polish=polish, info=ci.answerable(topics(**answers)))
    return World(ScriptedModel(understand_json, polish="echo" if polish else None), cfg)


def _json(intent, items, topics_):
    return json.dumps({"intent": intent, "items": items, "topics": topics_})


def test_info_question_is_answered_with_the_written_text_verbatim():
    w = _world({"adres": ADDRESS}, _json("genel_bilgi", [], ["adres"]))
    o = w.pipeline.process(mail("Merhaba, neredesiniz?"), T0)
    assert o.result is Result.AUTO and not o.handoff
    assert ADDRESS in o.reply_text and "çözüm uzmanlarımız" not in o.reply_text
    assert [c.layer for c in w.model.calls] == ["anlama"]
    assert '"adres"' in w.model.calls[0].system


def test_two_topics_get_question_headings():
    w = _world({"adres": ADDRESS, "saatler": "Hafta içi 09-18."}, _json("genel_bilgi", [], ["adres", "saatler"]))
    text = w.pipeline.process(mail("Adresiniz ve saatleriniz?"), T0).reply_text
    assert "Neredesiniz, adresiniz nedir?\n" + ADDRESS in text and "Çalışma saatleriniz nedir?\nHafta içi 09-18." in text


def test_info_and_product_question_in_one_mail():
    w = _world({"adres": ADDRESS}, _json("stok_ozellik", [{"fields": {"tur": "vida", "cap_mm": "3", "boy_mm": "16"},
                                                       "asked_price": False}], ["adres"]))
    text = w.pipeline.process(mail("3 mm 16 mm vida var mı? Neredesiniz?"), T0).reply_text
    assert "V-0316" in text and ADDRESS in text


def test_unanswered_topic_is_never_offered_and_mail_goes_to_a_human():
    w = _world({}, _json("genel_bilgi", [], []))
    o = w.pipeline.process(mail("Neredesiniz?"), T0)
    assert o.handoff and "Talebiniz ekibimize iletildi" in o.reply_text and "paylaşırsanız" not in o.reply_text
    assert '"topics"' not in w.model.calls[0].system


def test_info_text_survives_polish_untouched():
    w = _world({"adres": ADDRESS}, _json("genel_bilgi", [], ["adres"]), polish=True)
    assert ADDRESS in w.pipeline.process(mail("Neredesiniz?"), T0).reply_text
