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
from posta.settings_store import generate_master_key  # noqa: E402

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


# --- OAuth (12.1, 12.2) ----------------------------------------------------------------------

import json as _json  # noqa: E402
from urllib.parse import parse_qs, urlparse  # noqa: E402

from posta.oauth import (OAuthClient, OAuthError, OAuthStates, PROVIDERS, TokenProvider, authorization_url, pkce_pair,  # noqa: E402
                         validate_public_url, validate_tenant, xoauth2_string)


class TokenEndpoint:
    """Sağlayıcının jeton ucunu taklit eder; çağrıları kaydeder."""

    def __init__(self):
        self.calls = []
        self.fail = None

    def __call__(self, url, headers, body, timeout):
        fields = {k: v[0] for k, v in parse_qs(body.decode()).items()}
        self.calls.append((url, fields))
        if self.fail:
            return 400, _json.dumps({"error": self.fail, "error_description": "gizli ayrıntı"}).encode()
        if fields["grant_type"] == "authorization_code":
            return 200, _json.dumps({"access_token": "acc-1", "refresh_token": "ref-1", "expires_in": 3600}).encode()
        return 200, _json.dumps({"access_token": f"acc-{len(self.calls)}", "expires_in": 3600}).encode()


def test_pkce_pair_and_authorization_url():
    verifier, challenge = pkce_pair()
    assert len(verifier) >= 43 and challenge != verifier and "=" not in challenge
    url = authorization_url(PROVIDERS["google"], client_id="cid-12345678", redirect_uri="https://panel.firma.com/api/oauth/callback",
                            state="s1", challenge=challenge, login_hint="satis@gmail.com")
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert url.startswith("https://accounts.google.com/") and q["code_challenge_method"] == "S256" and q["access_type"] == "offline"
    assert q["scope"] == "https://mail.google.com/" and q["state"] == "s1" and q["login_hint"] == "satis@gmail.com"
    ms = authorization_url(PROVIDERS["microsoft"], client_id="cid-12345678", redirect_uri="https://p.f.com/cb", state="s", challenge="c",
                           tenant="contoso.onmicrosoft.com")
    assert "contoso.onmicrosoft.com" in ms and "IMAP.AccessAsUser.All" in ms and "offline_access" in ms


def test_tenant_and_public_url_validation():
    assert validate_tenant("") == "organizations" and validate_tenant("contoso.onmicrosoft.com")
    for bad in ["a/b", "x y", "../x", "a?b=c"]:
        with pytest.raises(ValueError):
            validate_tenant(bad)
    assert validate_public_url("https://panel.firma.com/") == "https://panel.firma.com"
    assert validate_public_url("http://localhost:3000") == "http://localhost:3000"
    for bad in ["http://panel.firma.com", "https://u:p@panel.firma.com", "https://panel.firma.com/yol", "https://panel.firma.com?x=1", "javascript:1"]:
        with pytest.raises(ValueError):
            validate_public_url(bad)


def test_xoauth2_string_format():
    assert xoauth2_string("a@b.com", "tok") == b"user=a@b.com\x01auth=Bearer tok\x01\x01"


def test_token_provider_caches_refreshes_and_persists_rotated_refresh_token():
    from datetime import timedelta

    endpoint, now, saved = TokenEndpoint(), [T0], []
    client = OAuthClient(PROVIDERS["google"], "cid", "sec", transport=endpoint)
    provider = TokenProvider(client, "ref-0", on_new_refresh=saved.append, clock=lambda: now[0])
    assert provider() == "acc-1" and provider() == "acc-1" and len(endpoint.calls) == 1  # önbellek
    now[0] = T0 + timedelta(seconds=3600 - 30)  # süre dolmak üzere (güvenlik payı)
    assert provider() == "acc-2" and len(endpoint.calls) == 2
    assert endpoint.calls[1][1]["refresh_token"] == "ref-0" and saved == []  # sağlayıcı yeni vermedi: eskisi kalır


def test_token_errors_are_classified_without_leaking_provider_text():
    endpoint = TokenEndpoint()
    endpoint.fail = "invalid_grant"
    client = OAuthClient(PROVIDERS["microsoft"], "cid", "cok-gizli-sir", transport=endpoint)
    with pytest.raises(OAuthError) as err:
        client.refresh("ref")
    assert err.value.permanent and "gizli" not in str(err.value) and "cok-gizli-sir" not in str(err.value)
    endpoint.fail = "temporarily_unavailable"
    with pytest.raises(OAuthError) as err:
        client.refresh("ref")
    assert not err.value.permanent


def test_oauth_state_is_single_use_expires_and_bound_to_user():
    from datetime import timedelta

    states = OAuthStates(connect())
    s = states.create("yonetici", "google", "verif", T0)
    pending = states.consume(s, T0)
    assert (pending.user, pending.provider, pending.verifier) == ("yonetici", "google", "verif")
    assert states.consume(s, T0) is None  # ikinci kullanım yok
    s2 = states.create("yonetici", "google", "v", T0)
    assert states.consume(s2, T0 + timedelta(minutes=11)) is None  # süresi doldu
    assert states.consume("uydurma", T0) is None


class FakeImapOAuth(FakeImap):
    def authenticate(self, mechanism, authobject):
        assert mechanism == "XOAUTH2"
        self.auth_blob = authobject(b"")


class FakeSmtpOAuth(FakeSmtp):
    def auth(self, mechanism, authobject, initial_response_ok=True):
        assert mechanism == "XOAUTH2"
        self.auth_blob = authobject()


def test_imap_and_smtp_use_xoauth2_with_fresh_token_instead_of_password():
    cfg = MailboxConfig(imap_host="imap.gmail.com", smtp_host="smtp.gmail.com", username="satis@gmail.com", password="",
                        token_provider=lambda: "TAZE-JETON")
    imap = FakeImapOAuth({b"1": raw_mail()})
    assert len(ImapSource(cfg, lambda h, p, t: imap).fetch()) == 1
    assert imap.auth_blob == b"user=satis@gmail.com\x01auth=Bearer TAZE-JETON\x01\x01" and not hasattr(imap, "password")
    smtp = FakeSmtpOAuth()
    SmtpSender(cfg, lambda h, p, t: smtp).send(MAIL)
    assert smtp.auth_blob == "user=satis@gmail.com\x01auth=Bearer TAZE-JETON\x01\x01" and smtp.sent
    assert "TAZE-JETON" not in repr(cfg)


def test_revoked_oauth_grant_is_permanent_mailbox_error_and_check_reports_it():
    def revoked():
        raise OAuthError("jeton alınamadı (invalid_grant)", permanent=True)

    cfg = MailboxConfig(imap_host="imap.gmail.com", smtp_host="smtp.gmail.com", username="s@gmail.com", password="", token_provider=revoked)
    with pytest.raises(Exception) as err:
        ImapSource(cfg, lambda h, p, t: FakeImapOAuth({})).fetch()
    assert err.value.retryable is False
    ok, msg = check_mailbox(cfg, lambda h, p, t: FakeImapOAuth({}), lambda h, p, t: FakeSmtpOAuth())
    assert not ok and "invalid_grant" in msg


@pytest.fixture
def oauth_env():
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", PW, T0)
    endpoint = TokenEndpoint()
    app = create_app(conn, cookie_secure=False, clock=lambda: T0, master_key=generate_master_key(), oauth_transport=endpoint,
                     mailbox_imap=lambda h, p, t: FakeImapOAuth({b"1": raw_mail()}), mailbox_smtp=lambda h, p, t: FakeSmtpOAuth(), environ={})
    client = TestClient(app)
    client.post("/api/login", json={"username": "yonetici", "password": PW})
    return conn, client, {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}, endpoint


OAUTH_BODY = {"provider": "google", "client_id": "client-id-12345678", "client_secret": "cok-gizli-istemci-sirri",
              "public_url": "https://panel.firma.com", "username": "satis@gmail.com", "company_name": "Örnek A.Ş."}


def test_oauth_connect_flow_end_to_end(oauth_env):
    conn, client, h, endpoint = oauth_env
    assert client.post("/api/oauth/start", headers=h).status_code == 409  # önce ayar
    r = client.put("/api/settings/oauth", json=OAUTH_BODY, headers=h)
    assert r.status_code == 200 and "cok-gizli-istemci-sirri" not in r.text
    view = r.json()["oauth"]
    assert view["connected"] is False and view["client_secret_set"] is True and view["values"]["provider"] == "google"
    assert r.json()["mailbox"]["values"]["imap_host"] == "imap.gmail.com" and r.json()["mailbox"]["values"]["smtp_port"] == 465
    url = client.post("/api/oauth/start", headers=h).json()["url"]
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert q["redirect_uri"] == "https://panel.firma.com/api/oauth/callback" and q["login_hint"] == "satis@gmail.com"
    # sağlayıcıdan dönüş: çerez YOK (SameSite=Strict), kimlik state ile
    anon = TestClient(client.app)
    back = anon.get("/api/oauth/callback", params={"state": q["state"], "code": "kod-123"})
    assert back.status_code == 200 and "oauth=tamam" in back.text and "no-referrer" in back.headers["referrer-policy"]
    exchange = endpoint.calls[0][1]
    assert exchange["grant_type"] == "authorization_code" and exchange["code"] == "kod-123" and exchange["code_verifier"]
    assert client.get("/api/settings").json()["oauth"]["connected"] is True
    raw = conn.execute("SELECT ciphertext FROM app_secret WHERE name='oauth_refresh'").fetchone()[0]
    assert b"ref-1" not in bytes(raw)
    assert "ref-1" not in str(client.get("/api/audit").json()) and "ref-1" not in client.get("/api/settings").text
    # aynı state ikinci kez kullanılamaz
    assert anon.get("/api/oauth/callback", params={"state": q["state"], "code": "kod-123"}).status_code == 400
    # bağlantı denemesi taze jetonla (refresh) yapılır
    ok = client.post("/api/settings/mailbox/test", headers=h).json()
    assert ok["ok"] is True and endpoint.calls[-1][1]["grant_type"] == "refresh_token" and endpoint.calls[-1][1]["refresh_token"] == "ref-1"


def test_oauth_callback_rejects_forged_state_and_handles_denial(oauth_env):
    _, client, h, endpoint = oauth_env
    client.put("/api/settings/oauth", json=OAUTH_BODY, headers=h)
    anon = TestClient(client.app)
    assert anon.get("/api/oauth/callback", params={"state": "uydurma", "code": "x"}).status_code == 400
    assert anon.get("/api/oauth/callback", params={"code": "x"}).status_code == 400
    state = parse_qs(urlparse(client.post("/api/oauth/start", headers=h).json()["url"]).query)["state"][0]
    denied = anon.get("/api/oauth/callback", params={"state": state, "error": "access_denied"})
    assert "oauth=red" in denied.text and endpoint.calls == []
    state = parse_qs(urlparse(client.post("/api/oauth/start", headers=h).json()["url"]).query)["state"][0]
    endpoint.fail = "invalid_grant"
    assert "oauth=hata" in anon.get("/api/oauth/callback", params={"state": state, "code": "x"}).text
    assert client.get("/api/settings").json()["oauth"]["connected"] is False


def test_oauth_settings_validation_and_operator_cannot_start(oauth_env):
    _, client, h, _ = oauth_env
    for bad in ({"provider": "yahoo"}, {"public_url": "http://panel.firma.com"}, {"client_id": "kisa"}, {"tenant": "a/b"},
                {"username": "localhost"}, {"client_secret": ""}):
        assert client.put("/api/settings/oauth", json={**OAUTH_BODY, **bad}, headers=h).status_code == 422, bad
    assert client.post("/api/oauth/start").status_code == 403  # CSRF yok


def test_switching_to_password_mode_clears_oauth(oauth_env):
    _, client, h, _ = oauth_env
    client.put("/api/settings/oauth", json=OAUTH_BODY, headers=h)
    body = {"imap_host": "imap.firma.com", "smtp_host": "smtp.firma.com", "username": "satis@firma.com", "password": "parola-123456"}
    view = client.put("/api/settings/mailbox", json=body, headers=h).json()
    assert view["oauth"]["values"] is None and view["oauth"]["client_secret_set"] is False and view["mailbox"]["password_set"] is True


def test_worker_uses_oauth_config_and_refreshes_cached_source_on_reconnect():
    from pathlib import Path

    from posta.catalog_source import SqliteCatalog
    from posta.profile import load_profile
    from posta.templates import load_templates
    from posta.worker import Worker

    root = Path(__file__).resolve().parent.parent
    conn, key, endpoint = connect(), generate_master_key(), TokenEndpoint()
    profile = load_profile(root / "profiles" / "vida.yaml")
    worker = Worker(conn, profile, load_templates(root / "templates" / "tr.yaml"), SqliteCatalog.from_profile(profile),
                    environ={}, master_key=key, oauth_transport=endpoint, model=object(), clock=lambda: T0)
    st = worker.settings
    st.put("company_name", "Örnek A.Ş.")
    st.set_oauth(provider="microsoft", client_id="client-id-12345678", client_secret="sir-12345678", tenant="contoso.onmicrosoft.com",
                 public_url="https://panel.firma.com", username="satis@firma.com")
    assert worker.build_runner(T0)[0] is None and "mail kutusu" in worker.build_runner(T0)[1]  # henüz bağlanılmadı
    st.set_oauth_refresh("ref-A")
    runner, problem = worker.build_runner(T0)
    assert runner is not None and problem == "" and runner.p.cfg.domain == "firma.com"
    first = worker._imap_cache[1]
    worker.build_runner(T0)
    assert worker._imap_cache[1] is first  # aynı kimlik: kaynak (ve okundu kuyruğu) korunur
    st.set_oauth_refresh("ref-B")  # yeniden bağlanıldı
    worker.build_runner(T0)
    assert worker._imap_cache[1] is not first
    cfg = st.mailbox_config(oauth_transport=endpoint, clock=lambda: T0)
    assert cfg.smtp_host == "smtp.office365.com" and cfg.smtp_port == 587 and cfg.token_provider() == "acc-1"
    assert endpoint.calls[0][0] == "https://login.microsoftonline.com/contoso.onmicrosoft.com/oauth2/v2.0/token"


def test_only_from_filter_searches_server_side_and_leaves_other_mail_alone():
    from posta.mailbox import MailboxConfig, _search_criteria

    assert _search_criteria(()) == ("UNSEEN",)
    assert _search_criteria(("a@x.com",)) == ("UNSEEN", "FROM", '"a@x.com"')
    assert _search_criteria(("a@x.com", "b@y.com", "c@z.com")) == (
        "UNSEEN", "OR", "FROM", '"a@x.com"', "OR", "FROM", '"b@y.com"', "FROM", '"c@z.com"')
    for bad in ('x" OR ALL', "a b@x.com", "a@x.com\r\nA1 DELETE", "yok"):
        with pytest.raises(ValueError):
            MailboxConfig("imap.x.com", "smtp.x.com", "u@x.com", "pw", only_from=(bad,))


def test_fetch_sends_the_filter_to_the_server():
    """Süzgeç sunucuya gider; sunucunun döndürmediği (başka gönderenin) mail alınmaz, okundu da yapılmaz."""
    seen_args = []

    class Filtering(FakeImap):
        def uid(self, command, *args):
            if command == "SEARCH":
                seen_args.append(args)
                return "OK", [b"1"]  # sunucu yalnız 1 numaralı (süzgece uyan) maili döndürür
            return super().uid(command, *args)

    fake = Filtering({b"1": raw_mail(), b"2": raw_mail(msgid="<baska@x>")})
    cfg = MailboxConfig("imap.x.com", "smtp.x.com", "destek@firma.com", "pw", only_from=("test@ornek.com",))
    src = ImapSource(cfg, factory=lambda *a: fake)
    assert len(src.fetch()) == 1
    assert seen_args == [(None, "UNSEEN", "FROM", '"test@ornek.com"')]
    src.fetch()  # bir sonraki turda yalnız işlenen okundu olur
    assert fake.seen == [b"1"]


def test_not_before_skips_older_mail_without_marking_it_seen():
    """Saat süzgeci: önce gelen mail alınmaz ve okundu yapılmaz; sonra gelen alınır."""
    from datetime import datetime, timedelta, timezone

    from posta.mailbox import _search_criteria

    tr = timezone(timedelta(hours=3))
    limit = datetime(2026, 12, 25, 20, 0, tzinfo=tr)
    assert _search_criteria((), limit) == ("UNSEEN", "SINCE", "24-Dec-2026")
    assert _search_criteria(("a@x.com",), limit) == ("UNSEEN", "SINCE", "24-Dec-2026", "FROM", '"a@x.com"')

    arrival = {b"1": "25-Dec-2026 16:59:59 +0000", b"2": "25-Dec-2026 17:00:00 +0000", b"3": "25-Dec-2026 21:30:00 +0300",
               b"4": "25-Dec-2026 19:59:00 +0300"}

    class Timed(FakeImap):
        def uid(self, command, *args):
            if command == "FETCH" and args[1] == "(INTERNALDATE)":
                return "OK", [b'1 (UID %s INTERNALDATE "%s")' % (args[0], arrival[args[0]].encode())]
            return super().uid(command, *args)

    fake = Timed({u: raw_mail(msgid=f"<m{u.decode()}@x>") for u in arrival})
    cfg = MailboxConfig("imap.x.com", "smtp.x.com", "destek@firma.com", "pw", not_before=limit)
    src = ImapSource(cfg, factory=lambda *a: fake)
    assert [e.message_id for e in src.fetch()] == ["<m2@x>", "<m3@x>"]
    src.fetch()
    assert sorted(fake.seen) == [b"2", b"3"]  # 1 ve 4 okunmamış kaldı
    with pytest.raises(ValueError):
        MailboxConfig("imap.x.com", "smtp.x.com", "u@x.com", "pw", not_before=datetime(2026, 12, 25, 20, 0))
