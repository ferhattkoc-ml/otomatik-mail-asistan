import imaplib
import smtplib
from email.message import EmailMessage

import pytest

from posta.mail_io import MailSendError, OutgoingMail
from posta.mailbox import (ImapSource, MailboxConfig, SmtpSender, build_message, check_mailbox, parse_message, validate_host)

CFG = MailboxConfig(imap_host="imap.firma.com", smtp_host="smtp.firma.com", username="satis@firma.com", password="cok-gizli-parola")


def raw_mail(subject="Fiyat", sender="Ali Veli <ali@musteri.com>", body="10 mm vida fiyatı?", msgid="<m1@musteri.com>", extra=None):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, "satis@firma.com", subject, msgid
    for k, v in (extra or {}).items():
        m[k] = v
    m.set_content(body)
    return m.as_bytes()


class FakeImap:
    """imaplib.IMAP4 yüzeyinin gerekli kısmı."""

    def __init__(self, mails, fail_login=False):
        self.mails = mails  # {uid(bytes): raw bytes}
        self.seen = []
        self.fail_login = fail_login
        self.logged_out = False

    def login(self, user, password):
        if self.fail_login:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED " + password)  # ham metin sızmamalı
        self.user, self.password = user, password

    def select(self, folder, readonly=False):
        return "OK", [b"1"]

    def uid(self, command, *args):
        if command == "SEARCH":
            return "OK", [b" ".join(u for u in self.mails if u not in self.seen)]
        if command == "STORE":
            self.seen.append(args[0])
            return "OK", [b""]
        if command == "FETCH":
            uid, spec = args
            raw = self.mails[uid]
            if "RFC822.SIZE" in spec:
                return "OK", [b"1 (UID %s RFC822.SIZE %d)" % (uid, len(raw))]
            if "HEADER" in spec:
                raw = raw.split(b"\n\n", 1)[0] + b"\n\n"
            return "OK", [(b"1 (UID %s BODY[] {%d}" % (uid, len(raw)), raw), b")"]
        raise AssertionError(command)

    def logout(self):
        self.logged_out = True


def test_parse_message_basic_fields():
    e = parse_message(raw_mail(extra={"Authentication-Results": "mx.firma.com; dmarc=pass"}))
    assert e.sender == "ali@musteri.com" and e.sender_name == "Ali Veli" and e.message_id == "<m1@musteri.com>"
    assert "10 mm vida" in e.text and e.recipients == ["satis@firma.com"] and e.subject == "Fiyat"
    assert e.header("authentication-results").startswith("mx.firma.com") and e.attachments == []


def test_parse_takes_topmost_authentication_results():
    raw = (b"Authentication-Results: mx.firma.com; dmarc=fail\r\nAuthentication-Results: sahte.example; dmarc=pass\r\n"
           b"From: a@b.com\r\nTo: s@f.com\r\nMessage-ID: <x@b.com>\r\n\r\nmerhaba")
    assert parse_message(raw).header("Authentication-Results") == "mx.firma.com; dmarc=fail"


def test_parse_attachments_and_missing_message_id():
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "a@b.com", "s@f.com", "ek"
    m.set_content("bakınız")
    m.add_attachment(b"%PDF-1.4 ...", maintype="application", subtype="pdf", filename="teklif.pdf")
    e = parse_message(m.as_bytes())
    assert [a.filename for a in e.attachments] == ["teklif.pdf"] and e.attachments[0].size > 0
    assert e.message_id.startswith("<noid-") and parse_message(m.as_bytes()).message_id == e.message_id  # kararlı


def test_parse_survives_garbage():
    e = parse_message(b"\x00\xff garbage without headers")
    assert e.message_id.startswith("<noid-")


def test_imap_fetch_marks_seen_next_round_and_closes():
    fake = FakeImap({b"1": raw_mail(msgid="<a@x>"), b"2": raw_mail(msgid="<b@x>")})
    src = ImapSource(CFG, lambda h, p, t: fake)
    got = src.fetch()
    assert [e.message_id for e in got] == ["<a@x>", "<b@x>"] and fake.seen == [] and fake.logged_out
    assert src.fetch() == [] and fake.seen == [b"1", b"2"]  # önceki tur şimdi okundu işaretlendi


def test_imap_skips_own_mail_but_marks_it_seen():
    fake = FakeImap({b"1": raw_mail(sender="Satış <satis@firma.com>"), b"2": raw_mail(msgid="<b@x>")})
    src = ImapSource(CFG, lambda h, p, t: fake)
    assert [e.message_id for e in src.fetch()] == ["<b@x>"] and src.skipped_own == 1
    src.fetch()
    assert b"1" in fake.seen


def test_imap_respects_limit():
    fake = FakeImap({b"%d" % i: raw_mail(msgid=f"<{i}@x>") for i in range(1, 6)})
    assert len(ImapSource(CFG, lambda h, p, t: fake).fetch(2)) == 2


def test_imap_oversize_mail_fetches_headers_only_as_big_attachment():
    fake = FakeImap({b"1": raw_mail(body="x" * 5000)})
    e = ImapSource(CFG, lambda h, p, t: fake, max_raw_bytes=1000).fetch()[0]
    assert e.attachments and e.attachments[0].size > 5000 and "xxxx" not in e.text


def test_imap_auth_failure_is_permanent_and_leaks_nothing():
    src = ImapSource(CFG, lambda h, p, t: FakeImap({}, fail_login=True))
    with pytest.raises(Exception) as err:
        src.fetch()
    assert err.value.retryable is False and "cok-gizli-parola" not in str(err.value)


def test_imap_network_error_is_retryable():
    def boom(h, p, t):
        raise ConnectionRefusedError("x")

    with pytest.raises(Exception) as err:
        ImapSource(CFG, boom).fetch()
    assert err.value.retryable is True


class FakeSmtp:
    def __init__(self, fail=None):
        self.sent, self.fail, self.quit_called = [], fail, False

    def login(self, user, password):
        self.login_args = (user, password)

    def send_message(self, msg, from_addr, to_addrs):
        if self.fail:
            raise self.fail
        self.sent.append((msg, from_addr, to_addrs))

    def noop(self):
        return 250, b"ok"

    def quit(self):
        self.quit_called = True


MAIL = OutgoingMail("ali@musteri.com", "Re: Fiyat", "Merhaba,\nFiyat 0,45 TL + KDV.", {
    "In-Reply-To": "<m1@musteri.com>", "References": "<m1@musteri.com>", "Auto-Submitted": "auto-replied", "To": "x@y.com"}, "<out1@firma.com>")


def test_smtp_sends_with_thread_headers_and_returns_message_id():
    fake = FakeSmtp()
    assert SmtpSender(CFG, lambda h, p, t: fake).send(MAIL) == "<out1@firma.com>"
    msg, from_addr, to = fake.sent[0]
    assert from_addr == "satis@firma.com" and to == ["ali@musteri.com"] and msg["To"] == "ali@musteri.com"
    assert msg["In-Reply-To"] == "<m1@musteri.com>" and msg["Auto-Submitted"] == "auto-replied" and msg["Message-ID"] == "<out1@firma.com>"
    assert "0,45 TL" in msg.get_content() and fake.quit_called


def test_smtp_header_injection_is_rejected():
    bad = OutgoingMail("ali@musteri.com", "Konu\r\nBcc: kurban@x.com", "gövde", {}, "<o@f.com>")
    with pytest.raises(MailSendError) as err:
        build_message(bad, CFG)
    assert err.value.retryable is False


@pytest.mark.parametrize("exc,retryable", [
    (smtplib.SMTPAuthenticationError(535, b"bad"), False),
    (smtplib.SMTPRecipientsRefused({"a@b.com": (550, b"no")}), False),
    (smtplib.SMTPDataError(452, b"insufficient storage"), True),
    (smtplib.SMTPDataError(554, b"rejected"), False),
    (smtplib.SMTPServerDisconnected("gone"), True),
    (TimeoutError(), True),
])
def test_smtp_error_classification(exc, retryable):
    with pytest.raises(MailSendError) as err:
        SmtpSender(CFG, lambda h, p, t: FakeSmtp(fail=exc)).send(MAIL)
    assert err.value.retryable is retryable and "cok-gizli-parola" not in str(err.value)


def test_check_mailbox_reports_without_sending_or_reading():
    ok, msg = check_mailbox(CFG, lambda h, p, t: FakeImap({b"1": raw_mail()}), lambda h, p, t: FakeSmtp())
    assert ok and "çalışıyor" in msg
    ok, msg = check_mailbox(CFG, lambda h, p, t: FakeImap({}, fail_login=True), lambda h, p, t: FakeSmtp())
    assert not ok and "IMAP" in msg and "cok-gizli-parola" not in msg


def test_config_and_host_validation():
    for bad in ["localhost", "127.0.0.1", "169.254.169.254", "0.0.0.0", "a b", "", "x/../y", "-bad.com"]:
        with pytest.raises(ValueError):
            validate_host(bad)
    assert validate_host("IMAP.Firma.com") == "imap.firma.com" and validate_host("10.0.0.5") == "10.0.0.5"
    with pytest.raises(ValueError):
        MailboxConfig("imap.f.com", "smtp.f.com", "satis@f.com", "")
    with pytest.raises(ValueError):
        MailboxConfig("imap.f.com", "smtp.f.com", "satis@f.com", "p", from_address="a@b.com\r\nBcc: x@y.com")
    assert "cok-gizli-parola" not in repr(CFG)


# --- panel ayarları ve çalıştırıcı -----------------------------------------------------------

from datetime import datetime, timezone  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from posta.api.app import create_app  # noqa: E402
from posta.api.auth import AdminAuth  # noqa: E402
from posta.db import connect  # noqa: E402
from posta.settings_store import SettingsStore, generate_master_key  # noqa: E402

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
PW = "uzun-ve-guclu-parola-1"
BODY = {"imap_host": "imap.firma.com", "smtp_host": "smtp.firma.com", "username": "satis@firma.com",
        "password": "cok-gizli-parola", "from_name": "Firma Satış"}


@pytest.fixture
def app_env():
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", PW, T0)
    probes = {}

    def imap(h, p, t):
        probes["imap"] = (h, p)
        return FakeImap({b"1": raw_mail()}, fail_login=probes.get("fail", False))

    app = create_app(conn, cookie_secure=False, clock=lambda: T0, master_key=generate_master_key(),
                     mailbox_imap=imap, mailbox_smtp=lambda h, p, t: FakeSmtp(), environ={})
    client = TestClient(app)
    client.post("/api/login", json={"username": "yonetici", "password": PW})
    return conn, client, {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}, probes


def test_mailbox_settings_are_stored_encrypted_and_never_returned(app_env):
    conn, client, h, _ = app_env
    r = client.put("/api/settings/mailbox", json=BODY, headers=h)
    assert r.status_code == 200 and "cok-gizli-parola" not in r.text
    view = r.json()["mailbox"]
    assert view["password_set"] is True and view["values"]["imap_host"] == "imap.firma.com" and "password" not in view["values"]
    raw = conn.execute("SELECT ciphertext FROM app_secret WHERE name='mailbox_password'").fetchone()[0]
    assert b"cok-gizli-parola" not in bytes(raw)
    assert "cok-gizli-parola" not in str(conn.execute("SELECT * FROM app_setting").fetchall())
    assert "cok-gizli-parola" not in str(client.get("/api/audit").json())


def test_mailbox_update_without_password_keeps_the_old_one(app_env):
    conn, client, h, _ = app_env
    client.put("/api/settings/mailbox", json=BODY, headers=h)
    client.put("/api/settings/mailbox", json={**BODY, "password": "", "folder": "Satis"}, headers=h)
    assert client.get("/api/settings").json()["mailbox"]["values"]["folder"] == "Satis"
    assert client.get("/api/settings").json()["mailbox"]["password_set"] is True


def test_mailbox_validation_and_first_save_needs_password(app_env):
    _, client, h, _ = app_env
    assert client.put("/api/settings/mailbox", json={**BODY, "password": ""}, headers=h).status_code == 422
    for bad in ({"imap_host": "localhost"}, {"smtp_host": "169.254.169.254"}, {"imap_port": 0}, {"from_address": "a@b.com\r\nBcc: x@y.com"}):
        assert client.put("/api/settings/mailbox", json={**BODY, **bad}, headers=h).status_code == 422, bad


def test_mailbox_test_endpoint_reports_without_leaking(app_env):
    _, client, h, probes = app_env
    assert client.post("/api/settings/mailbox/test", headers=h).status_code == 409
    client.put("/api/settings/mailbox", json=BODY, headers=h)
    assert client.post("/api/settings/mailbox/test", headers=h).json()["ok"] is True and probes["imap"] == ("imap.firma.com", 993)
    probes["fail"] = True
    bad = client.post("/api/settings/mailbox/test", headers=h).json()
    assert bad["ok"] is False and "cok-gizli-parola" not in bad["message"]
    assert "cok-gizli-parola" not in client.get("/api/settings").text
    assert client.delete("/api/settings/mailbox", headers=h).json()["mailbox"]["password_set"] is False


def test_runner_survives_unreachable_mailbox_and_still_flushes():
    from posta.mailbox import MailboxError
    from posta.mailqueue import MailQueue
    from posta.runner import Runner

    class Down:
        def fetch(self, limit=50):
            raise MailboxError("IMAP bağlantı hatası (ConnectionRefusedError)")

    class P:  # kuyrukta iş yok, giden kutusu boş
        class outbox:
            @staticmethod
            def recover_stuck(now):
                return 0

            @staticmethod
            def flush(sender, now):
                return {"sent": 0, "retry": 0, "failed": 0}

    conn = connect()
    summary = Runner(P, MailQueue(conn), Down(), None).run_once(T0)
    assert summary.fetch_error.startswith("IMAP bağlantı hatası") and summary.fetched == 0
