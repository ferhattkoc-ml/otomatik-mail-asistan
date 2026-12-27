"""E-posta kodu: parolamı unuttum ve davet. Gönderim sahte kutuyla; adresler example.com."""

import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from posta.api.app import create_app
from posta.api.auth import AdminAuth, SetupError
from posta.db import connect
from posta.mail_io import SimulatedMailbox
from posta.settings_store import generate_master_key

T0 = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
PASSWORD = "uzun-ve-guclu-parola-1"
NEW = "yepyeni-guclu-parola-22"
MAIL = {"imap_host": "imap.example.com", "smtp_host": "smtp.example.com", "username": "destek@example.com",
        "password": "ornek-parola-123456"}


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


def build(with_mailbox=True):
    conn, clock, box = connect(), Clock(), SimulatedMailbox()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    app = create_app(conn, cookie_secure=False, clock=clock, master_key=generate_master_key(),
                     code_sender_factory=lambda config: box)
    client = TestClient(app)
    if with_mailbox:
        r = client.post("/api/login", json={"username": "yonetici", "password": PASSWORD})
        assert r.status_code == 200
        h = {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}
        assert client.put("/api/settings/mailbox", json=MAIL, headers=h).status_code == 200
        client.headers.update(h)
        assert client.put("/api/users/yonetici", json={"email": "yonetici@example.com"}).status_code == 200
        client.post("/api/logout")
        client.cookies.clear()
        client.headers.pop("X-CSRF-Token")
    return conn, clock, box, client


def code_from(box, to):
    mails = box.sent_to(to)
    assert mails, "kod maili gitmedi"
    return re.search(r"\b(\d{6})\b", mails[-1].body).group(1)


def test_options_follow_mailbox():
    *_, client = build(with_mailbox=False)
    assert client.get("/api/login/options").json() == {"reset_by_mail": False}
    assert client.post("/api/password/forgot", json={"email": "yonetici@example.com"}).status_code == 409
    *_, client = build()
    assert client.get("/api/login/options").json() == {"reset_by_mail": True}


def test_forgot_then_reset_with_code_and_login_by_email():
    conn, clock, box, client = build()
    assert client.post("/api/password/forgot", json={"email": "Yonetici@Example.com"}).json() == {"ok": True}
    code = code_from(box, "Yonetici@Example.com")
    r = client.post("/api/password/reset", json={"email": "yonetici@example.com", "code": code, "new": NEW})
    assert r.status_code == 204
    assert client.post("/api/login", json={"username": "yonetici", "password": PASSWORD}).status_code == 401
    assert client.post("/api/login", json={"username": "yonetici@example.com", "password": NEW}).status_code == 200
    # aynı kod ikinci kez işlemez
    r = client.post("/api/password/reset", json={"email": "yonetici@example.com", "code": code, "new": NEW + "x"})
    assert r.status_code == 422


def test_unknown_address_gets_same_answer_and_no_mail():
    _, _, box, client = build()
    assert client.post("/api/password/forgot", json={"email": "yok@example.com"}).json() == {"ok": True}
    assert box.sent == []


def test_code_is_stored_hashed_and_expires():
    conn, clock, box, client = build()
    client.post("/api/password/forgot", json={"email": "yonetici@example.com"})
    code = code_from(box, "yonetici@example.com")
    stored = conn.execute("SELECT code_hash FROM auth_reset").fetchone()[0]
    assert stored.startswith("$argon2id$") and code not in stored
    clock.now = T0 + timedelta(minutes=16)
    r = client.post("/api/password/reset", json={"email": "yonetici@example.com", "code": code, "new": NEW})
    assert r.status_code == 422


def test_five_wrong_tries_burn_the_code():
    from posta.api.auth import AuthError

    auth = AdminAuth(connect())
    auth.create_admin("yonetici", PASSWORD, T0)
    auth.set_email("yonetici", "yonetici@example.com")
    code, _ = auth.issue_code("yonetici@example.com", T0)
    wrong = "000000" if code != "000000" else "111111"
    for i in range(5):  # her deneme ayrı istemciden: istemci kilidi değil, kodun kendi sayacı ölçülür
        with pytest.raises(AuthError):
            auth.reset_with_code("yonetici@example.com", wrong, NEW, f"istemci-{i}", T0)
    with pytest.raises(AuthError):
        auth.reset_with_code("yonetici@example.com", code, NEW, "istemci-yeni", T0)
    with pytest.raises(AuthError):
        auth.login("yonetici", NEW, "istemci-yeni", T0)


def test_at_most_three_codes_per_hour():
    _, clock, box, client = build()
    for _ in range(5):
        assert client.post("/api/password/forgot", json={"email": "yonetici@example.com"}).json() == {"ok": True}
    assert len(box.sent_to("yonetici@example.com")) == 3
    clock.now = T0 + timedelta(hours=1, minutes=1)
    client.post("/api/password/forgot", json={"email": "yonetici@example.com"})
    assert len(box.sent_to("yonetici@example.com")) == 4


def test_weak_new_password_keeps_code_usable():
    _, _, box, client = build()
    client.post("/api/password/forgot", json={"email": "yonetici@example.com"})
    code = code_from(box, "yonetici@example.com")
    r = client.post("/api/password/reset", json={"email": "yonetici@example.com", "code": code, "new": "kisa"})
    assert r.status_code == 422
    r = client.post("/api/password/reset", json={"email": "yonetici@example.com", "code": code, "new": NEW})
    assert r.status_code == 204


def test_reset_closes_existing_sessions():
    conn, _, box, client = build()
    other = TestClient(client.app)
    assert other.post("/api/login", json={"username": "yonetici", "password": PASSWORD}).status_code == 200
    client.post("/api/password/forgot", json={"email": "yonetici@example.com"})
    client.post("/api/password/reset", json={"email": "yonetici@example.com", "code": code_from(box, "yonetici@example.com"), "new": NEW})
    assert other.get("/api/me").status_code == 401


def test_invite_sends_code_instead_of_temporary_password():
    _, _, box, client = build()
    client.post("/api/login", json={"username": "yonetici", "password": PASSWORD})
    client.headers["X-CSRF-Token"] = client.get("/api/me").json()["csrf_token"]
    r = client.post("/api/users", json={"username": "ayse", "role": "operator", "email": "ayse@example.com"})
    assert r.status_code == 201 and r.json()["invited"] is True and "temporary_password" not in r.json()
    code = code_from(box, "ayse@example.com")
    assert "ayse" in box.sent_to("ayse@example.com")[-1].body
    anon = TestClient(client.app)
    assert anon.post("/api/password/reset", json={"email": "ayse@example.com", "code": code, "new": NEW}).status_code == 204
    assert anon.post("/api/login", json={"username": "ayse", "password": NEW}).status_code == 200


def test_invite_falls_back_to_temporary_password_without_mailbox():
    _, _, box, client = build(with_mailbox=False)
    client.post("/api/login", json={"username": "yonetici", "password": PASSWORD})
    client.headers["X-CSRF-Token"] = client.get("/api/me").json()["csrf_token"]
    r = client.post("/api/users", json={"username": "ayse", "role": "operator", "email": "ayse@example.com"})
    assert r.json()["invited"] is False and r.json()["temporary_password"]
    assert box.sent == []


def test_email_rules():
    auth = AdminAuth(connect())
    auth.create_admin("yonetici", PASSWORD, T0)
    auth.create_user("ayse", "operator", T0, "ayse@example.com")
    with pytest.raises(SetupError, match="geçersiz"):
        auth.create_user("veli", "operator", T0, "adres-degil")
    with pytest.raises(SetupError, match="başka bir hesapta"):
        auth.create_user("veli", "operator", T0, "AYSE@example.com")
    with pytest.raises(SetupError, match="başka bir hesapta"):
        auth.set_email("yonetici", "ayse@example.com")
    auth.set_email("ayse", "")
    assert auth.email_of("ayse") == ""
    assert auth.issue_code("ayse@example.com", T0) is None


def test_old_database_gets_email_column():
    conn = connect()
    conn.executescript("""CREATE TABLE auth_user (id INTEGER PRIMARY KEY, username TEXT NOT NULL, username_key TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL, role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, must_change INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL);""")
    auth = AdminAuth(conn)
    auth.create_admin("yonetici", PASSWORD, T0)
    auth.set_email("yonetici", "yonetici@example.com")
    assert auth.email_of("yonetici") == "yonetici@example.com"
