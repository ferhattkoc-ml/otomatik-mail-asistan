import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from posta.catalog_source import SqliteCatalog
from posta.compose import ReplySettings
from posta.conversation import ConversationSettings, Owner, Stage
from posta.db import connect
from posta.handoff import Limits, take_over
from posta.limits import RateLimiter, RateLimits, RateRule
from posta.mail_io import SimulatedMailbox
from posta.mailqueue import MailQueue
from posta.model_client import BudgetExceeded, ModelResponse
from posta.models import Attachment, Email
from posta.outbox import Outbox, OutboxKind, OutboxStatus
from posta.pipeline import Pipeline, PipelineConfig, Result
from posta.policy import AutoSendSettings
from posta.profile import load_profile
from posta.providers import ProviderError
from posta.runner import Runner
from posta.store import SqliteConversationStore, SqliteRequestStore
from posta.templates import load_templates

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
GOOD_AUTH = {"Authentication-Results": "mx.firma.com; spf=pass; dkim=pass; dmarc=pass"}


def understanding(intent="stok_ozellik", items=None, asked_price=False):
    items = items if items is not None else [{"tur": "vida", "cap_mm": "3", "boy_mm": "16"}]
    return json.dumps({"intent": intent, "items": [{"fields": f, "asked_price": asked_price} for f in items]})


class ScriptedModel:
    """Katmana göre cevap verir: anlama için kuyruktaki JSON, cila için verilen davranış."""

    def __init__(self, understand_json=None, polish=None, exc=None):
        self.understand_json = understand_json
        self.polish = polish          # None: cila hata verir; "echo": aynen döndürür
        self.exc = exc
        self.calls = []

    def complete(self, request):
        self.calls.append(request)
        if self.exc and request.layer == "anlama":
            raise self.exc
        if request.layer == "anlama":
            return ModelResponse(self.understand_json, "m", 10, 5)
        if self.polish == "echo":
            text = request.user.split("<cevap>")[1].split("</cevap>")[0].strip()
            return ModelResponse(text, "m", 10, 5)
        raise ProviderError("cila kapalı", retryable=True)


def mail(text="3 mm 16 mm paslanmaz vida var mı?", mid="<a@x>", sender="ali@firma.com", name="Ali Yılmaz",
         headers=None, **kw):
    return Email(message_id=mid, sender=sender, sender_name=name, subject="Stok", text=text,
                 headers={**GOOD_AUTH, **(headers or {})}, **kw)


class World:
    def __init__(self, model, config=None, limits=None):
        self.conn = connect()
        self.profile = load_profile(ROOT / "profiles" / "vida.yaml")
        self.tpl = load_templates(ROOT / "templates" / "tr.yaml")
        self.catalog = SqliteCatalog.from_profile(self.profile)
        self.model = model
        self.box = SimulatedMailbox()
        self.cfg = config or PipelineConfig(domain="firma.com", reply=ReplySettings("Örnek A.Ş."),
                                            own_addresses=("destek@firma.com",), polish=False)
        self.convs, self.reqs = SqliteConversationStore(self.conn), SqliteRequestStore(self.conn)
        self.outbox = Outbox(self.conn)
        self.limiter = RateLimiter(self.conn, limits or RateLimits())
        self.pipeline = Pipeline(self.profile, self.tpl, self.catalog, model, conversations=self.convs,
                                 requests=self.reqs, outbox=self.outbox, limiter=self.limiter, config=self.cfg)
        self.queue = MailQueue(self.conn)
        self.runner = Runner(self.pipeline, self.queue, self.box, self.box)


@pytest.fixture
def world():
    return World(ScriptedModel(understanding(asked_price=True)))


# --- mutlu yol ----------------------------------------------------------


def test_catalog_question_gets_delayed_auto_reply(world):
    out = world.pipeline.process(mail(), T0)
    assert out.result is Result.AUTO and out.intent.value == "stok_ozellik"
    assert "V-0316" in out.reply_text and "Birim fiyat: 1,20 TL + %20 KDV" in out.reply_text
    e = world.outbox.get(out.outbox_id)
    assert e.kind is OutboxKind.AUTO and e.send_at == int(T0.timestamp()) + 180
    assert e.mail.to == "ali@firma.com" and e.mail.headers["Auto-Submitted"] == "auto-replied"
    assert e.mail.headers["In-Reply-To"] == "<a@x>"


def test_only_one_model_call_without_polish(world):
    world.pipeline.process(mail(), T0)
    assert [c.layer for c in world.model.calls] == ["anlama"]


def test_model_never_sees_phone_or_email(world):
    world.pipeline.process(mail("Ali Yılmaz, tel 0532 123 45 67, ali@firma.com, 3 mm 16 mm vida var mı?"), T0)
    sent_to_model = world.model.calls[0].user
    assert "0532" not in sent_to_model and "ali@firma.com" not in sent_to_model and "Ali Yılmaz" not in sent_to_model


def test_polish_applied_when_verified():
    w = World(ScriptedModel(understanding(), polish="echo"),
              PipelineConfig(domain="firma.com", reply=ReplySettings("Örnek A.Ş."), polish=True))
    out = w.pipeline.process(mail(), T0)
    assert out.polished and [c.layer for c in w.model.calls] == ["anlama", "cila"]


def test_polish_failure_falls_back_to_template(world):
    world.cfg.polish = True  # model cila çağrısında hata verir
    out = world.pipeline.process(mail(), T0)
    assert out.result is Result.AUTO and not out.polished and "V-0316" in out.reply_text


def test_delivered_end_to_end_through_runner(world):
    world.box.deliver(mail())
    s1 = world.runner.run_once(T0)
    assert s1.fetched == 1 and s1.results == {"auto": 1} and s1.sent == 0  # iptal penceresi
    s2 = world.runner.run_once(T0 + timedelta(seconds=181))
    assert s2.sent == 1 and world.box.sent[0].to == "ali@firma.com"
    assert world.queue.counts()["done"] == 1


# --- atlananlar ve sessizlik --------------------------------------------


@pytest.mark.parametrize("kwargs", [
    {"headers": {"Auto-Submitted": "auto-replied"}},
    {"sender": "destek@firma.com"},
    {"sender": "no-reply@firma.com"},
])
def test_prefilter_skips_without_model_call(world, kwargs):
    out = world.pipeline.process(mail(**kwargs), T0)
    assert out.result is Result.SKIPPED and world.model.calls == [] and world.outbox.list() == []


def test_rate_limited_sender_is_silent_and_free():
    w = World(ScriptedModel(understanding()), limits=RateLimits(per_sender=RateRule(2, 3600)))
    results = [w.pipeline.process(mail(mid=f"<{i}@x>"), T0).result for i in range(4)]
    assert results == [Result.AUTO, Result.AUTO, Result.RATE_LIMITED, Result.RATE_LIMITED]
    assert len(w.model.calls) == 2


def test_human_takeover_silences_assistant(world):
    first = world.pipeline.process(mail(), T0)
    conv = world.convs.get("<a@x>")
    take_over(conv, "Ayşe devraldı")
    world.convs.save(conv, T0)
    out = world.pipeline.process(mail(mid="<b@x>", headers={"References": "<a@x>"}), T0)
    assert out.result is Result.SILENT and out.reasons == ["Ayşe devraldı"]
    assert len(world.outbox.list()) == 1 and len(world.model.calls) == 1 and first.result is Result.AUTO


# --- sabit cevaplar -----------------------------------------------------


def test_attachment_gets_ack_and_handoff(world):
    m = mail("ekte listem var", attachments=[Attachment(filename="liste.xlsx", content_type="application/x", size=10)])
    out = world.pipeline.process(m, T0)
    assert out.result is Result.AUTO and out.handoff and world.model.calls == []
    assert "ek" in out.reply_text.lower()


def test_masking_failure_never_reaches_model():
    w = World(ScriptedModel(understanding()))
    w.cfg.masking = True
    out = w.pipeline.process(mail("kartım 4111 1111 1111 1111 ve 3 mm vida"), T0)
    # kart numarası maskelenir ve model çağrısı yapılır, ham numara asla gitmez
    assert all("4111" not in c.user for c in w.model.calls)
    assert out.result in (Result.AUTO, Result.DRAFT)


def test_unparseable_model_output_hands_off_with_fixed_reply():
    w = World(ScriptedModel("bu json değil"))
    out = w.pipeline.process(mail(), T0)
    assert out.result is Result.AUTO and out.handoff and "V-0316" not in out.reply_text
    assert any("anlaşılamadı" in r for r in out.reasons)


def test_ungrounded_item_value_is_not_answered():
    w = World(ScriptedModel(understanding(items=[{"tur": "vida", "cap_mm": "M99"}])))
    out = w.pipeline.process(mail("sadece vida lazım"), T0)
    assert out.handoff and "M99" not in out.reply_text


def test_complaint_gets_fixed_handoff_and_no_catalog_query():
    w = World(ScriptedModel(understanding(intent="sikayet", items=[])))
    out = w.pipeline.process(mail("siparişim hâlâ gelmedi"), T0)
    assert out.handoff and out.result is Result.AUTO  # sabit "ekibimize iletildi" cevabı beklemez
    assert "V-0316" not in out.reply_text and world_calls(w) == ["anlama"]


def world_calls(w):
    return [c.layer for c in w.model.calls]


# --- gönderim kararları -------------------------------------------------


def test_auto_send_disabled_makes_draft():
    cfg = PipelineConfig(domain="firma.com", reply=ReplySettings("Örnek A.Ş."), polish=False,
                         send=AutoSendSettings(enabled=False))
    w = World(ScriptedModel(understanding()), cfg)
    out = w.pipeline.process(mail(), T0)
    assert out.result is Result.DRAFT and "otomatik gönderim kapalı" in out.reasons
    assert len(w.outbox.drafts()) == 1


def test_unverified_sender_goes_to_draft(world):
    out = world.pipeline.process(mail(headers={"Authentication-Results": "mx.firma.com; spf=fail; dkim=none"}), T0)
    assert out.result is Result.DRAFT and any("gönderen" in r for r in out.reasons)


def test_long_waiting_mail_goes_to_draft(world):
    out = world.pipeline.process(mail(), T0, waited_seconds=3 * 3600)
    assert out.result is Result.DRAFT and any("uzun süre" in r for r in out.reasons)


def test_daily_cap_turns_later_replies_into_drafts():
    w = World(ScriptedModel(understanding()), limits=RateLimits(daily_auto_sends=1))
    a = w.pipeline.process(mail(mid="<1@x>", sender="a@x.com"), T0)
    b = w.pipeline.process(mail(mid="<2@x>", sender="b@y.com"), T0)
    assert (a.result, b.result) == (Result.AUTO, Result.DRAFT) and any("tavan" in r for r in b.reasons)


# --- görüşme ve talep ---------------------------------------------------


def test_quote_request_becomes_request_card_when_contact_complete():
    w = World(ScriptedModel(understanding(intent="adet_teklif",
                                          items=[{"tur": "vida", "cap_mm": "3", "boy_mm": "16", "adet": "200"}],
                                          asked_price=True)))
    out = w.pipeline.process(mail("200 adet 3 mm 16 mm vida teklif verir misiniz?"), T0)
    assert out.stage is Stage.REQUEST_READY and out.request is not None
    saved = w.reqs.get("<a@x>")
    assert saved["lines"][0]["total"] == "240,00 TL + %20 KDV" and saved["contact"]["email"] == "ali@firma.com"
    assert "200 adet için toplam: 240,00 TL + %20 KDV." in out.reply_text


def test_conversation_stops_after_reply_cap():
    w = World(ScriptedModel(understanding()))
    w.cfg.limits = Limits(max_auto_replies=2)
    ref = {"References": "<m0@x>"}
    results = [w.pipeline.process(mail(mid=f"<m{i}@x>", headers=ref if i else None), T0).result for i in range(5)]
    assert results[:2] == [Result.AUTO, Result.AUTO]
    assert results[2] is Result.AUTO  # devir cevabı bir kez gider
    assert results[3:] == [Result.SILENT, Result.SILENT]
    assert w.convs.get("<m0@x>").owner is Owner.HANDED_OFF


# --- hata yönetimi (runner) ---------------------------------------------


def test_transient_provider_error_retries_then_succeeds():
    w = World(ScriptedModel(understanding(), exc=ProviderError("503", status=503, retryable=True)))
    w.box.deliver(mail())
    s = w.runner.run_once(T0)
    assert s.retried == 1 and s.processed == 0 and w.queue.counts()["queued"] == 1
    w.model.exc = None
    assert w.runner.run_once(T0 + timedelta(seconds=30)).processed == 0   # bekleme süresi dolmadı
    assert w.runner.run_once(T0 + timedelta(seconds=61)).processed == 1


def test_permanent_provider_error_hands_off_with_draft_and_mail_not_lost():
    w = World(ScriptedModel(understanding(), exc=ProviderError("401", status=401, retryable=False)))
    w.box.deliver(mail())
    s = w.runner.run_once(T0)
    assert s.handed_off == 1 and w.queue.counts()["done"] == 1
    (d,) = w.outbox.drafts()
    assert "reddetti" in d.reasons[0] and d.mail.to == "ali@firma.com"
    assert w.box.sent == [] and "V-0316" not in d.mail.body


def test_budget_exceeded_gives_fixed_handoff_reply_and_no_catalog_answer():
    w = World(ScriptedModel(understanding(), exc=BudgetExceeded()))
    out = w.pipeline.process(mail(), T0)
    assert out.handoff and "V-0316" not in out.reply_text and any("budget" in r for r in out.reasons)


def test_duplicate_delivery_processed_once(world):
    world.box.deliver(mail())
    world.box.deliver(mail())
    s = world.runner.run_once(T0)
    assert s.fetched == 2 and s.duplicates == 1 and s.processed == 1 and len(world.outbox.list()) == 1


def test_send_failure_is_retried_not_lost(world):
    world.box.deliver(mail())
    world.runner.run_once(T0)
    world.box.fail_next_send(retryable=True)
    s = world.runner.run_once(T0 + timedelta(seconds=200))
    assert s.send_retry == 1 and world.box.sent == []
    assert world.runner.run_once(T0 + timedelta(seconds=300)).sent == 1


def test_cancel_during_delay_prevents_send(world):
    out = world.pipeline.process(mail(), T0)
    assert world.outbox.cancel(out.outbox_id, T0 + timedelta(seconds=30))
    assert world.outbox.flush(world.box, T0 + timedelta(hours=1))["sent"] == 0
    assert world.outbox.get(out.outbox_id).status is OutboxStatus.CANCELLED


# --- iletişim bilgisi isteme ve çok uzun mail ------------------------------------


def _quote_world():
    return World(ScriptedModel(understanding(intent="adet_teklif",
                                             items=[{"tur": "vida", "cap_mm": "3", "boy_mm": "16", "adet": "200"}],
                                             asked_price=True)))


def test_quote_without_name_asks_for_name():
    w = _quote_world()
    out = w.pipeline.process(mail("200 adet 3 mm 16 mm vida teklif verir misiniz?", name=""), T0)
    assert out.stage is Stage.CONTACT_REQUESTED and out.request is None
    assert "adınızı ve soyadınızı paylaşır mısınız?" in out.reply_text
    assert "telefon" not in out.reply_text


def test_phone_asked_only_when_required():
    cfg = PipelineConfig(domain="firma.com", reply=ReplySettings("Örnek A.Ş."), own_addresses=("destek@firma.com",),
                         polish=False, conversation=ConversationSettings(phone_required=True))
    w = World(ScriptedModel(understanding(intent="adet_teklif",
                                          items=[{"tur": "vida", "cap_mm": "3", "boy_mm": "16", "adet": "200"}],
                                          asked_price=True)), config=cfg)
    out = w.pipeline.process(mail("200 adet 3 mm 16 mm vida teklif verir misiniz?"), T0)
    assert "telefon numaranızı paylaşır mısınız?" in out.reply_text and "adınızı" not in out.reply_text


def test_no_contact_ask_for_plain_stock_question(world):
    out = world.pipeline.process(mail(name=""), T0)
    assert "paylaşır mısınız" not in out.reply_text


def test_too_long_mail_gets_fixed_reply_and_no_model_call():
    w = World(ScriptedModel(understanding()))
    out = w.pipeline.process(mail("3 mm vida var mı? " + "dolgu " * 1500), T0)
    assert out.handoff and not w.model.calls
    assert "mail çok uzun" in out.reasons


def test_runner_records_outcomes_for_statistics():
    from posta.stats import OutcomeLog

    w = World(ScriptedModel(understanding(asked_price=True)))
    log = OutcomeLog(w.conn)
    runner = Runner(w.pipeline, w.queue, w.box, w.box, outcomes=log)
    w.box.deliver(mail())
    runner.run_once(T0)
    s = log.summary(T0 - timedelta(days=1))
    assert s["total"] == 1 and s["by_result"] == {"auto": 1} and s["by_intent"] == {"stok_ozellik": 1}
