import json
import pytest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from posta.api.app import create_app
from posta.api.auth import AdminAuth
from posta.catalog_source import SqliteCatalog
from posta.db import connect
from posta.health import STALE_AFTER, WorkerStatus
from posta.mail_io import SimulatedMailbox
from posta.mailbox import MailboxError
from posta.model_client import ModelResponse
from posta.models import Email
from posta.notifications import Notifier
from posta.profile import load_profile
from posta.settings_store import generate_master_key
from posta.templates import load_templates
from posta.worker import Worker

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
GOOD_AUTH = {"Authentication-Results": "mx.firma.com; dmarc=pass header.from=firma.com"}


class Model:
    def __init__(self):
        self.calls = 0

    def complete(self, request):
        self.calls += 1
        return ModelResponse(json.dumps({"intent": "stok_ozellik", "items": [{"fields": {"tur": "vida", "cap_mm": "3", "boy_mm": "16"}, "asked_price": True}]}), "m", 10, 5)


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


def make_worker(conn=None, *, box=None, model=None, key=None, clock=None, ready=True):
    conn = conn or connect()
    profile = load_profile(ROOT / "profiles" / "vida.yaml")
    clock = clock or Clock()
    worker = Worker(conn, profile, load_templates(ROOT / "templates" / "tr.yaml"), SqliteCatalog.from_profile(profile),
                    environ={}, master_key=key or generate_master_key(), source=box, sender=box, model=model, clock=clock)
    if ready:
        worker.settings.put("company_name", "Örnek A.Ş.")
    return worker, clock


def customer_mail(mid="<c1@x>"):
    return Email(message_id=mid, sender="ali@musteri.com", sender_name="Ali Yılmaz", subject="Stok",
                 text="3 mm 16 mm paslanmaz vida var mı?", headers=GOOD_AUTH)


def test_tick_processes_mail_and_records_heartbeat():
    box = SimulatedMailbox()
    worker, clock = make_worker(box=box, model=Model())
    box.deliver(customer_mail())
    summary = worker.tick()
    assert summary.fetched == 1 and summary.processed == 1
    h = worker.status.read(T0)
    assert h.state == "calisiyor" and h.runs == 1 and h.processed == 1 and h.last_mail_at > 0
    clock.now = T0 + timedelta(seconds=200)
    worker.tick()  # gönderim zamanı geldi
    assert len(box.sent) == 1 and box.sent[0].to == "ali@musteri.com"


def test_tick_reports_missing_settings_and_touches_nothing():
    box = SimulatedMailbox()
    box.deliver(customer_mail())
    worker, _ = make_worker(box=box, model=Model(), ready=False)  # firma adı yok
    assert worker.tick() is None
    h = worker.status.read(T0)
    assert h.state == "ayar_eksik" and "firma adı" in h.note and box.inbox and h.processed == 0


def test_tick_without_mailbox_or_key_lists_both():
    worker, _ = make_worker()
    worker.tick()
    note = worker.status.read(T0).note
    assert "mail kutusu" in note and "model API anahtarı" in note


def test_unreachable_mailbox_keeps_worker_alive_and_is_reported():
    class Down:
        def fetch(self, limit=50):
            raise MailboxError("IMAP bağlantı hatası (ConnectionRefusedError)")

        def send(self, mail):
            raise AssertionError

    down = Down()
    worker, _ = make_worker(box=down, model=Model())
    worker.tick()
    h = worker.status.read(T0)
    assert h.state == "calisiyor" and h.fetch_error.startswith("IMAP bağlantı hatası")
    kinds = {i.kind for i in Notifier(worker.conn).current(T0)}
    assert "mailbox" in kinds


def test_crashing_tick_does_not_kill_the_process():
    class Boom:
        def fetch(self, limit=50):
            raise RuntimeError("beklenmeyen: ali@musteri.com")

        def send(self, mail):
            return ""

    worker, _ = make_worker(box=Boom(), model=Model())
    assert worker.tick() is None
    h = worker.status.read(T0)
    assert h.state == "hata" and "RuntimeError" in h.note and "musteri" not in h.note  # müşteri verisi yazılmaz


def test_stalled_worker_is_reported_as_down_and_notified_once():
    worker, _ = make_worker(box=SimulatedMailbox(), model=Model())
    worker.tick()
    later = T0 + timedelta(seconds=STALE_AFTER + 60)
    assert worker.status.read(later).state == "durdu"
    n = Notifier(worker.conn)
    assert "worker" in {i.kind for i in n.current(later)}
    sent = []
    assert n.dispatch("https://h.example.com/x", later, lambda *a: (sent.append(1) or (200, b"")))[0] >= 1
    assert n.dispatch("https://h.example.com/x", later + timedelta(minutes=30), lambda *a: (sent.append(1) or (200, b"")))[0] == 0


def test_status_never_started_is_ok_and_not_a_notification():
    conn = connect()
    assert WorkerStatus(conn).read(T0).state == "baslamadi"
    assert "worker" not in {i.kind for i in Notifier(conn).current(T0)}


def test_settings_picked_up_without_restart():
    """Panelden mail kutusu ve anahtar girilince aynı süreç bir sonraki turda çalışır."""
    from posta.mailbox import MailboxConfig  # noqa: F401

    worker, _ = make_worker()
    worker.tick()
    assert worker.status.read(T0).state == "ayar_eksik"
    worker.settings.set_mailbox({"imap_host": "imap.firma.com", "smtp_host": "smtp.firma.com", "username": "satis@firma.com"}, "parola-123456")
    worker.settings.set_api_key("anthropic", "anahtar-12345678")
    runner, problem = worker.build_runner(T0)
    assert runner is not None and problem == ""
    assert runner.p.cfg.own_addresses == ("satis@firma.com", "satis@firma.com") and runner.p.cfg.domain == "firma.com"


def test_company_name_and_health_endpoints():
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", "uzun-ve-guclu-parola-1", T0)
    clock = Clock()
    app = create_app(conn, cookie_secure=False, clock=clock, master_key=generate_master_key(), environ={})
    client = TestClient(app)
    r = client.get("/saglik")
    assert r.status_code == 200 and r.json() == {"api": "ok", "asistan": "baslamadi"}  # kimlik gerekmez
    client.post("/api/login", json={"username": "yonetici", "password": "uzun-ve-guclu-parola-1"})
    h = {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}
    detail = client.get("/api/health").json()
    assert detail["state"] == "baslamadi" and set(detail["missing_settings"]) == {"mail kutusu", "model API anahtarı", "firma adı"}
    body = {"imap_host": "imap.firma.com", "smtp_host": "smtp.firma.com", "username": "satis@firma.com", "password": "parola-123456",
            "company_name": "Örnek A.Ş."}
    assert client.put("/api/settings/mailbox", json=body, headers=h).json()["company_name"] == "Örnek A.Ş."
    assert "firma adı" not in client.get("/api/health").json()["missing_settings"]
    WorkerStatus(conn).beat(T0, "calisiyor", ran=True)
    clock.now = T0 + timedelta(seconds=STALE_AFTER + 1)
    down = client.get("/saglik")
    assert down.status_code == 503 and down.json()["asistan"] == "durdu"  # izleme araçları 503 görür
    assert client.get("/api/health").json()["state"] == "durdu"


def test_takeover_during_processing_is_not_overwritten_and_no_auto_reply():
    """Model çağrısı sürerken ekip görüşmeyi devralırsa asistan sessiz kalır, devir ezilmez."""
    from posta.conversation import Owner
    from posta.pipeline import Result
    from posta.store import SqliteConversationStore

    box = SimulatedMailbox()
    worker, _ = make_worker(box=box)
    conn = worker.conn

    class TakeoverDuringModel(Model):
        def complete(self, request):
            SqliteConversationStore(conn).update("<c1@x>", lambda c: setattr(c, "owner", Owner.HUMAN), T0)
            return super().complete(request)

    worker._model = TakeoverDuringModel()
    SqliteConversationStore(conn).save(__import__("posta.conversation", fromlist=["Conversation"]).Conversation("<c1@x>"), T0)
    runner, _ = worker.build_runner(T0)
    outcome = runner.p.process(customer_mail(), T0)
    assert outcome.result is Result.SILENT and "devredildi" in outcome.reasons[0]
    assert SqliteConversationStore(conn).get("<c1@x>").owner is Owner.HUMAN
    assert runner.p.outbox.list() == []


@pytest.mark.parametrize("value,ok", [("2026-12-25T20:00+03:00", True), ("2026-12-25T20:00", False), ("bugun 20", False), ("", True)])
def test_not_before_env_is_validated_never_silently_ignored(value, ok):
    worker, _ = make_worker(box=SimulatedMailbox(), model=Model())
    worker.env["POSTA_SADECE_SONRASI"] = value
    missing, _ = worker._missing()
    assert (not any("POSTA_SADECE_SONRASI" in m for m in missing)) is ok


def test_cevap_ayarlari_panelden_okunur_varsayilan_bant():
    from posta.compose import StockDisplay

    worker, _ = make_worker()
    s = worker._reply_settings()
    assert s.stock_display is StockDisplay.BAND and s.low_stock == 10
    worker.settings.set_stock_display("kesin", 3)
    s = worker._reply_settings()
    assert s.stock_display is StockDisplay.EXACT and s.low_stock == 3
