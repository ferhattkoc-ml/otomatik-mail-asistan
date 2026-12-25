import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from posta.conversation import ContactInfo, Conversation, Owner, Stage
from posta.db import SCHEMA_VERSION, connect, epoch
from posta.mailqueue import MailQueue, MailStatus, dedupe_key
from posta.models import Email
from posta.query import query_items
from posta.request import RequestStatus, build_request
from posta.store import SqliteConversationStore, SqliteRequestStore

from test_compose import ITEM, profile, source  # noqa: F401

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def mail(mid="<a@x>", text="merhaba"):
    return Email(message_id=mid, sender="ali@firma.com", subject="s", text=text)


@pytest.fixture
def conn():
    return connect()


@pytest.fixture
def q(conn):
    return MailQueue(conn, max_attempts=3, lease_seconds=300)


# --- db -----------------------------------------------------------------


def test_naive_time_rejected():
    with pytest.raises(ValueError):
        epoch(datetime(2026, 1, 1))


def test_newer_schema_refused(tmp_path):
    path = tmp_path / "x.db"
    c = sqlite3.connect(path)
    c.execute(f"PRAGMA user_version={SCHEMA_VERSION + 1}")
    c.close()
    with pytest.raises(RuntimeError):
        connect(path)


def test_file_db_persists_across_connections(tmp_path):
    path = tmp_path / "p.db"
    MailQueue(connect(path)).enqueue(mail(), T0)
    assert MailQueue(connect(path)).counts()["queued"] == 1


# --- kuyruk -------------------------------------------------------------


def test_enqueue_and_claim_fifo(q):
    a, b = q.enqueue(mail("<a@x>"), T0), q.enqueue(mail("<b@x>"), T0)
    assert not a.duplicate and not b.duplicate
    first = q.claim(T0)
    assert first.email.message_id == "<a@x>" and first.attempts == 1
    assert q.claim(T0).email.message_id == "<b@x>"
    assert q.claim(T0) is None


def test_duplicate_message_id_not_enqueued_twice(q):
    a = q.enqueue(mail("<A@X>"), T0)
    b = q.enqueue(mail("<a@x>", text="başka"), T0 + timedelta(minutes=1))
    assert b.duplicate and b.id == a.id and q.counts()["queued"] == 1


def test_duplicate_after_done_still_ignored(q):
    m = q.claim(T0) or (q.enqueue(mail(), T0), q.claim(T0))[1]
    q.complete(m.id, T0, "cevap gitti")
    assert q.enqueue(mail(), T0).duplicate and q.counts()["done"] == 1 and q.claim(T0) is None


def test_missing_message_id_uses_content_hash():
    assert dedupe_key(mail("", "a")) == dedupe_key(mail("", "a"))
    assert dedupe_key(mail("", "a")) != dedupe_key(mail("", "b"))
    assert dedupe_key(mail("", "a")).startswith("h:")


def test_claimed_mail_not_given_twice(q):
    q.enqueue(mail(), T0)
    assert q.claim(T0) is not None and q.claim(T0 + timedelta(seconds=10)) is None


def test_crashed_processing_mail_is_reclaimed_after_lease(q):
    q.enqueue(mail(), T0)
    q.claim(T0)
    again = q.claim(T0 + timedelta(seconds=301))
    assert again is not None and again.attempts == 2


def test_crash_loop_ends_in_failed(q):
    q.enqueue(mail(), T0)
    now = T0
    for _ in range(3):
        assert q.claim(now) is not None
        now += timedelta(seconds=301)
    assert q.claim(now) is None and q.counts()["failed"] == 1


def test_fail_requeues_then_fails_after_max_attempts(q):
    q.enqueue(mail(), T0)
    for i in range(2):
        m = q.claim(T0)
        assert q.fail(m.id, T0, "sağlayıcı kapalı") is MailStatus.QUEUED
    m = q.claim(T0)
    assert m.attempts == 3 and q.fail(m.id, T0, "sağlayıcı kapalı") is MailStatus.FAILED
    assert q.claim(T0) is None and q.counts()["failed"] == 1


def test_retry_at_delays_mail(q):
    q.enqueue(mail(), T0)
    m = q.claim(T0)
    q.fail(m.id, T0, "yavaş", retry_at=T0 + timedelta(minutes=5))
    assert q.claim(T0 + timedelta(minutes=4)) is None
    assert q.claim(T0 + timedelta(minutes=5)) is not None


def test_waited_seconds(q):
    q.enqueue(mail(), T0)
    m = q.claim(T0 + timedelta(minutes=90))
    assert m.waited(T0 + timedelta(minutes=90)) == 5400


def test_error_note_is_truncated_and_has_no_mail_body(q, conn):
    q.enqueue(mail(text="GİZLİ İÇERİK"), T0)
    m = q.claim(T0)
    q.fail(m.id, T0, "x" * 1000)
    err = conn.execute("SELECT last_error FROM mails").fetchone()[0]
    assert len(err) == 200 and "GİZLİ" not in err


def test_purge_content_only_finished_old_mails(q, conn):
    q.enqueue(mail("<a@x>"), T0)
    q.enqueue(mail("<b@x>"), T0)
    a = q.claim(T0)
    q.complete(a.id, T0)
    assert q.purge_content(T0 + timedelta(days=1)) == 1
    assert q.counts() == {"queued": 1, "processing": 0, "done": 1, "failed": 0}
    assert q.claim(T0).email.message_id == "<b@x>"  # bekleyen mailin içeriği silinmedi


def test_complete_unknown_id(q):
    with pytest.raises(KeyError):
        q.complete(999, T0)


# --- görüşme ------------------------------------------------------------


def test_conversation_roundtrip(conn):
    s = SqliteConversationStore(conn)
    c = Conversation("<a@x>", contact=ContactInfo("a@b.com", "Ali", "+90", "Firma"), stage=Stage.CONTACT_REQUESTED,
                     quote_intent=True, message_ids=["<a@x>", "<b@x>"], auto_replies=2, contact_requests=1,
                     offtopic_streak=1, owner=Owner.HUMAN, owner_reason="Ayşe yazdı")
    s.save(c, T0)
    assert s.get("<a@x>") == c and len(s) == 1


def test_get_or_create_returns_existing_and_new(conn):
    s = SqliteConversationStore(conn)
    e = Email(message_id="<a@x>", sender="a@b.com")
    c = s.get_or_create(e)
    c.auto_replies = 3
    s.save(c, T0)
    assert s.get_or_create(e).auto_replies == 3
    assert s.get_or_create(Email(message_id="<z@x>")).auto_replies == 0 and len(s) == 1


def test_save_overwrites(conn):
    s = SqliteConversationStore(conn)
    c = Conversation("k")
    s.save(c, T0)
    c.stage = Stage.ANSWERED
    s.save(c, T0)
    assert s.get("k").stage is Stage.ANSWERED and len(s) == 1


# --- talep --------------------------------------------------------------


def make_request(profile, source, adet="200"):  # noqa: F811
    c = Conversation("<a@x>", contact=ContactInfo("a@b.com", "Ali"), stage=Stage.REQUEST_READY, quote_intent=True)
    return build_request(profile, c, query_items(profile, source, [{**ITEM, "adet": adet}]), today=date(2026, 12, 25))


def test_request_save_get_list(conn, profile, source):  # noqa: F811
    s = SqliteRequestStore(conn)
    s.save(make_request(profile, source), T0)
    got = s.get("<a@x>")
    assert got["status"] == "yeni" and got["lines"][0]["total"] == "240,00 TL + %20 KDV"
    assert len(s.list()) == 1 and s.list(RequestStatus.CLOSED) == []


def test_human_status_survives_resave(conn, profile, source):  # noqa: F811
    s = SqliteRequestStore(conn)
    s.save(make_request(profile, source), T0)
    s.set_status("<a@x>", RequestStatus.CALLED, T0)
    s.save(make_request(profile, source, adet="300"), T0)  # müşteri adedi değiştirdi
    got = s.get("<a@x>")
    assert got["status"] == "arandi" and got["lines"][0]["quantity"] == "300"


def test_set_status_unknown_key(conn):
    with pytest.raises(KeyError):
        SqliteRequestStore(conn).set_status("yok", RequestStatus.CLOSED, T0)


def test_status_filter(conn, profile, source):  # noqa: F811
    s = SqliteRequestStore(conn)
    s.save(make_request(profile, source), T0)
    s.set_status("<a@x>", RequestStatus.QUOTED, T0)
    assert len(s.list(RequestStatus.QUOTED)) == 1 and s.list(RequestStatus.NEW) == []
