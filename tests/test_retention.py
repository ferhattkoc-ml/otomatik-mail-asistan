from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from posta.api.app import create_app
from posta.api.auth import AdminAuth
from posta.api.claims import Claims
from posta.conversation import ContactInfo, Conversation
from posta.db import connect, epoch
from posta.limits import RateLimiter
from posta.mail_io import OutgoingMail
from posta.mailqueue import MailQueue
from posta.models import Email
from posta.outbox import Outbox, OutboxStatus
from posta.request import Request, RequestLine, RequestStatus
from posta.retention import Retention, address_digest, validate_days
from posta.settings_store import generate_master_key
from posta.store import SqliteConversationStore, SqliteRequestStore

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
OLD = T0 - timedelta(days=40)


def seed(conn, who="ali@musteri.com", key="<m1@x>", when=T0, status=RequestStatus.NEW):
    """Bir müşterinin mail, görüşme, talep, giden mail, atama ve hız sınırı kayıtları."""
    q = MailQueue(conn)
    mail_id = q.enqueue(Email(message_id=key, sender=who, subject="Fiyat", text=f"gizli içerik {who} 0532 111 22 33"), when).id
    claimed = q.claim(when)
    q.complete(claimed.id, when, "auto")
    conv = Conversation(key.lower(), contact=ContactInfo(email=who, name="Ali"))
    SqliteConversationStore(conn).save(conv, when)
    req = Request(key=key.lower(), contact=ContactInfo(email=who, name="Ali"), lines=[RequestLine(description="vida")],
                  grand_total=None, created=date(2026, 12, 1))
    SqliteRequestStore(conn).save(req, when)
    if status is not RequestStatus.NEW:
        SqliteRequestStore(conn).set_status(req.key, status, when)
    box = Outbox(conn)
    sent = box.add_auto(OutgoingMail(who, "Re: Fiyat", f"cevap gövdesi {who}", {"In-Reply-To": key}, f"<o{key}>"), when, 0, conv_key=key.lower(), mail_id=mail_id)
    box._set(sent, OutboxStatus.SENT, when, "")
    box.add_draft(OutgoingMail(who, "Re: Fiyat 2", f"taslak gövdesi {who}", {}, f"<d{key}>"), when, ["neden"], conv_key=key.lower())
    Claims(conn).assign(key.lower(), "yonetici")
    RateLimiter(conn).check_incoming(who, when)
    return mail_id


def count(conn, table, where="1=1"):
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]


def test_purge_expired_blanks_content_but_keeps_statistics_rows():
    conn = connect()
    seed(conn, when=OLD, status=RequestStatus.CLOSED)
    n = Retention(conn).purge_expired(T0, 30)
    assert n.mails == 1 and count(conn, "mails") == 1 and count(conn, "mails", "email_json IS NOT NULL") == 0
    sent = conn.execute("SELECT to_addr, subject, body, headers, status FROM outbox WHERE status='sent'").fetchone()
    assert tuple(sent) == ("", "", "", "{}", "sent")  # satır kaldı, içerik gitti
    assert count(conn, "requests") == 0 and count(conn, "conversations") == 0 and count(conn, "conv_claim") == 0
    assert count(conn, "outbox", "status='pending'") == 1  # bekleyen taslağa dokunulmaz


def test_purge_keeps_recent_and_open_requests():
    conn = connect()
    seed(conn, "yeni@musteri.com", "<yeni@x>", T0)
    seed(conn, "acik@musteri.com", "<acik@x>", OLD)  # eski ama talep hâlâ açık
    n = Retention(conn).purge_expired(T0, 30)
    assert count(conn, "mails", "email_json IS NOT NULL") == 1  # yalnız yeni olanın içeriği duruyor
    assert count(conn, "requests") == 2 and n.requests == 0  # açık talep iş gereği korunur
    assert count(conn, "conversations") == 2  # talebi olan görüşme de korunur


def test_purge_deletes_old_rate_limit_events_only():
    conn = connect()
    seed(conn, when=OLD)
    seed(conn, "b@musteri.com", "<b@x>", T0)
    Retention(conn).purge_expired(T0, 30)
    assert count(conn, "events", f"at>{epoch(T0) - 100}") == 1 and count(conn, "events") == 1


def test_forget_sender_removes_everything_for_that_address_only():
    conn = connect()
    seed(conn, "ali@musteri.com", "<a@x>")
    seed(conn, "veli@musteri.com", "<v@x>")
    n = Retention(conn).forget_sender("  ALI@Musteri.com ", T0)
    assert n.mails == 1 and n.conversations == 1 and n.requests == 1 and n.outbox == 2 and n.events == 1
    dump = "\n".join(str(tuple(r)) for t in ("mails", "outbox", "conversations", "requests", "events", "conv_claim")
                     for r in conn.execute(f"SELECT * FROM {t}"))
    assert "ali@musteri.com" not in dump and "gizli içerik ali@" not in dump and "cevap gövdesi ali@" not in dump
    assert "veli@musteri.com" in dump
    assert count(conn, "requests") == 1 and count(conn, "conversations") == 1 and count(conn, "outbox") == 2  # veli'ye dokunulmadı
    assert count(conn, "mails", "email_json IS NOT NULL") == 1


def test_forget_cancels_pending_auto_reply_and_validates_input():
    conn = connect()
    seed(conn)
    Retention(conn).forget_sender("ali@musteri.com", T0)
    assert count(conn, "outbox", "status IN ('pending','sending')") == 0
    for bad in ["", "ali", "a b@c.com", "x" * 300 + "@a.com"]:
        with pytest.raises(ValueError):
            Retention(conn).forget_sender(bad, T0)


def test_tombstone_stores_only_salted_digest_and_reapplies_after_restore():
    conn = connect()
    seed(conn)
    r = Retention(conn)
    r.forget_sender("ali@musteri.com", T0)
    stored = [row[0] for row in conn.execute("SELECT digest FROM privacy_tombstone")]
    assert stored == [address_digest("ali@musteri.com")] and "ali" not in stored[0]
    exported = r.export_tombstones()
    # yedekten eski veri geri yüklendi (silme kaydı olmayan eski veritabanı)
    restored = connect()
    seed(restored)
    seed(restored, "veli@musteri.com", "<v@x>")
    r2 = Retention(restored)
    assert r2.import_tombstones(exported + ["bozuk", "ZZ" * 32], T0) == 1  # bozuk satırlar atlanır
    n = r2.apply_tombstones()
    assert n.conversations == 1 and count(restored, "requests") == 1 and count(restored, "mails", "email_json IS NOT NULL") == 1


def test_validate_days():
    assert validate_days(30) == 30
    for bad in (0, -1, 3651):
        with pytest.raises(ValueError):
            validate_days(bad)


@pytest.fixture
def api():
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", "uzun-ve-guclu-parola-1", T0)
    client = TestClient(create_app(conn, cookie_secure=False, clock=lambda: T0, master_key=generate_master_key(), environ={}))
    client.post("/api/login", json={"username": "yonetici", "password": "uzun-ve-guclu-parola-1"})
    return conn, client, {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}


def test_privacy_api_flow_and_audit_has_no_address(api):
    conn, client, h = api
    seed(conn)
    assert client.get("/api/privacy").json() == {"retention_days": 30, "memory_days": 180, "last_purge": "", "tombstones": 0}
    assert client.put("/api/privacy/retention", json={"days": 0}, headers=h).status_code == 422
    assert client.put("/api/privacy/retention", json={"days": 14}, headers=h).json() == {"retention_days": 14}
    assert client.post("/api/privacy/forget", json={"email": "yanlis"}, headers=h).status_code == 422
    r = client.post("/api/privacy/forget", json={"email": "ali@musteri.com"}, headers=h)
    assert r.status_code == 200 and r.json()["requests"] == 1 and r.json()["outbox"] == 2
    audit = str(client.get("/api/audit").json())
    assert "ali@musteri.com" not in audit and "privacy.forget" in audit
    assert client.get("/api/privacy").json()["tombstones"] == 1
    assert client.post("/api/privacy/purge", headers=h).status_code == 200


def test_privacy_endpoints_need_admin_and_csrf(api):
    conn, client, h = api
    assert client.post("/api/privacy/forget", json={"email": "a@b.com"}).status_code == 403
    temp = client.post("/api/users", json={"username": "ayse"}, headers=h).json()["temporary_password"]
    op = TestClient(client.app)
    op.post("/api/login", json={"username": "ayse", "password": temp})
    oh = {"X-CSRF-Token": op.get("/api/me").json()["csrf_token"]}
    op.put("/api/me/password", json={"current": temp, "new": "yepyeni-parola-12"}, headers=oh)
    assert op.get("/api/privacy").status_code == 403
    assert op.post("/api/privacy/forget", json={"email": "a@b.com"}, headers=oh).status_code == 403


def test_worker_purges_once_a_day():
    from pathlib import Path

    from posta.catalog_source import SqliteCatalog
    from posta.mail_io import SimulatedMailbox
    from posta.profile import load_profile
    from posta.templates import load_templates
    from posta.worker import Worker

    root = Path(__file__).resolve().parent.parent
    conn = connect()
    seed(conn, when=OLD, status=RequestStatus.CLOSED)
    profile = load_profile(root / "profiles" / "vida.yaml")
    box = SimulatedMailbox()
    w = Worker(conn, profile, load_templates(root / "templates" / "tr.yaml"), SqliteCatalog.from_profile(profile), environ={},
               master_key=generate_master_key(), source=box, sender=box, model=object(), clock=lambda: T0)
    w.settings.put("company_name", "Örnek A.Ş.")
    w.tick()
    assert count(conn, "requests") == 0 and w.settings.get("last_purge_day") == T0.date().isoformat()
    seed(conn, "b@musteri.com", "<b@x>", OLD, RequestStatus.CLOSED)
    w.tick()  # aynı gün: tekrar çalışmaz
    assert count(conn, "requests") == 1
