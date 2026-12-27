from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from posta.api.app import COOKIE, create_app
from posta.api.auth import AdminAuth, AuthError, SetupError
from posta.db import connect
from posta.mail_io import OutgoingMail
from posta.outbox import Outbox

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
PASSWORD = "uzun-ve-guclu-parola-1"


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


@pytest.fixture
def env():
    conn, clock = connect(), Clock()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    app = create_app(conn, cookie_secure=False, clock=clock)
    return conn, clock, TestClient(app)


def login(client, password=PASSWORD, user="yonetici"):
    return client.post("/api/login", json={"username": user, "password": password})


# --- kurulum ---------------------------------------------------------------


def test_admin_setup_rules():
    auth = AdminAuth(connect())
    with pytest.raises(SetupError):
        auth.create_admin("ab", PASSWORD, T0)
    with pytest.raises(SetupError):
        auth.create_admin("yonetici", "kisa", T0)
    with pytest.raises(SetupError):
        auth.create_admin("yoneticiyoneticiyonetici", "yoneticiyoneticiyonetici", T0)
    assert not auth.has_admin()
    auth.create_admin("yonetici", PASSWORD, T0)
    with pytest.raises(SetupError, match="zaten"):
        auth.create_admin("baska", PASSWORD, T0)


def test_password_is_hashed_not_plain():
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    stored = conn.execute("SELECT password_hash FROM auth_user").fetchone()[0]
    assert stored.startswith("$argon2id$") and PASSWORD not in stored


def test_session_token_stored_only_as_digest(env):
    conn, _, client = env
    login(client)
    token = client.cookies.get(COOKIE)
    assert token and conn.execute("SELECT COUNT(*) FROM auth_session WHERE token_hash=?", (token,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM auth_session").fetchone()[0] == 1


# --- giriş ve oturum -------------------------------------------------------


def test_endpoints_need_login(env):
    _, _, client = env
    for path in ("/api/me", "/api/requests", "/api/outbox", "/api/queue", "/api/requests/x", "/api/conversations/x"):
        assert client.get(path).status_code == 401


def test_login_sets_secure_flags_and_opens_access():
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    client = TestClient(create_app(conn, clock=Clock()), base_url="https://testserver")
    r = login(client)
    assert r.status_code == 200
    header = r.headers["set-cookie"].lower()
    assert "httponly" in header and "secure" in header and "samesite=strict" in header
    assert client.get("/api/me").json()["username"] == "yonetici"


def test_wrong_password_and_unknown_user_look_the_same(env):
    _, _, client = env
    a, b = login(client, "yanlis-parola-123"), login(client, user="baskasi")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()
    assert client.get("/api/me").status_code == 401


def test_logout_closes_session(env):
    _, _, client = env
    login(client)
    assert client.post("/api/logout").status_code == 204
    assert client.get("/api/me").status_code == 401


def test_session_expires(env):
    _, clock, client = env
    login(client)
    clock.now = T0 + timedelta(hours=13)
    assert client.get("/api/me").status_code == 401


def test_login_rate_limit_locks_client_and_recovers(env):
    _, clock, client = env
    for _ in range(5):
        assert login(client, "yanlis-parola-123").status_code == 401
    locked = login(client, PASSWORD)  # doğru parola bile kilitliyken geçmez
    assert locked.status_code == 429 and int(locked.headers["Retry-After"]) > 0
    clock.now = T0 + timedelta(minutes=16)
    assert login(client, PASSWORD).status_code == 200


def test_change_password_closes_other_sessions():
    conn = connect()
    auth = AdminAuth(conn)
    auth.create_admin("yonetici", PASSWORD, T0)
    session = auth.login("yonetici", PASSWORD, "c", T0)
    other = auth.login("yonetici", PASSWORD, "c", T0)
    auth.change_password("yonetici", PASSWORD, "tamamen-yeni-parola-9", keep_token=other.token)
    assert auth.username_for(session.token, T0) is None  # diğer oturum kapandı
    assert auth.username_for(other.token, T0) == "yonetici"  # bu oturum açık kaldı
    with pytest.raises(AuthError):
        auth.login("yonetici", PASSWORD, "c", T0)
    assert auth.login("yonetici", "tamamen-yeni-parola-9", "c", T0)


def test_auth_tables_separate_from_business_schema():
    conn = connect()
    biz = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    AdminAuth(conn)
    after = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {t for t in after - biz} == {"auth_user", "auth_session", "auth_failure", "auth_reset", "auth_role"}


# --- okuma uçları ----------------------------------------------------------


def test_outbox_and_queue_endpoints(env):
    conn, _, client = env
    Outbox(conn).add_draft(OutgoingMail(to="a@x.com", subject="Konu", body="Merhaba", headers={}, message_id="<m@x>"),
                           T0, ["neden"], conv_key="k1")
    login(client)
    rows = client.get("/api/outbox", params={"kind": "draft"}).json()
    assert len(rows) == 1 and rows[0]["to"] == "a@x.com" and rows[0]["reasons"] == ["neden"]
    assert client.get("/api/outbox", params={"kind": "auto"}).json() == []
    assert client.get("/api/outbox", params={"status": "bozuk"}).status_code == 422
    assert client.get("/api/queue").json()["queued"] == 0


def test_missing_request_and_conversation_are_404(env):
    _, _, client = env
    login(client)
    assert client.get("/api/requests/yok").status_code == 404
    assert client.get("/api/conversations/yok").status_code == 404


# --- talep durumu (veri değiştiren uç, CSRF) -------------------------------------


def _save_request(conn, key="<k1@x>"):
    from datetime import date

    from posta.conversation import ContactInfo
    from posta.request import Request, RequestLine
    from posta.store import SqliteRequestStore

    SqliteRequestStore(conn).save(
        Request(key=key, contact=ContactInfo(email="a@x.com", name="Ali"), lines=[RequestLine(description="vida")],
                grand_total=None, created=date(2026, 12, 25)), T0)


def _csrf(client):
    return {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}


def test_status_change_needs_csrf_header(env):
    conn, _, client = env
    _save_request(conn)
    login(client)
    url = "/api/requests/<k1@x>/status"
    assert client.put(url, json={"status": "arandi"}).status_code == 403
    assert client.put(url, json={"status": "arandi"}, headers={"X-CSRF-Token": "uydurma"}).status_code == 403
    assert client.get("/api/requests/<k1@x>").json()["status"] == "yeni"


def test_status_change_works_with_csrf(env):
    conn, _, client = env
    _save_request(conn)
    login(client)
    r = client.put("/api/requests/<k1@x>/status", json={"status": "arandi"}, headers=_csrf(client))
    assert r.status_code == 200 and r.json()["status"] == "arandi"
    assert [x["key"] for x in client.get("/api/requests", params={"status": "arandi"}).json()] == ["<k1@x>"]


def test_status_change_rejects_bad_input_and_anonymous(env):
    conn, _, client = env
    _save_request(conn)
    assert client.put("/api/requests/<k1@x>/status", json={"status": "arandi"}).status_code == 401
    login(client)
    h = _csrf(client)
    assert client.put("/api/requests/<k1@x>/status", json={"status": "bozuk"}, headers=h).status_code == 422
    assert client.put("/api/requests/yok/status", json={"status": "arandi"}, headers=h).status_code == 404


def test_csrf_token_belongs_to_session(env):
    _, _, client = env
    login(client)
    first = client.get("/api/me").json()["csrf_token"]
    client.post("/api/logout")
    login(client)
    assert client.get("/api/me").json()["csrf_token"] != first


# --- giden kutusu eylemleri ve denetim kaydı ----------------------------------------


def _mail(mid="<m@x>"):
    return OutgoingMail(to="a@x.com", subject="Konu", body="Merhaba", headers={"Auto-Submitted": "auto-replied"},
                        message_id=mid)


def test_approve_and_discard_draft_with_audit(env):
    conn, _, client = env
    box = Outbox(conn)
    d1 = box.add_draft(_mail("<1@x>"), T0, ["neden"], conv_key="k")
    d2 = box.add_draft(_mail("<2@x>"), T0, ["neden"], conv_key="k")
    login(client)
    h = _csrf(client)
    assert client.post(f"/api/outbox/{d1}/approve").status_code == 403           # CSRF'siz
    ok = client.post(f"/api/outbox/{d1}/approve", headers=h)
    assert ok.status_code == 200 and ok.json()["kind"] == "auto"
    assert client.post(f"/api/outbox/{d1}/approve", headers=h).status_code == 409  # artık taslak değil
    assert client.post(f"/api/outbox/{d2}/discard", headers=h).json()["status"] == "cancelled"
    actions = [(a["action"], a["actor"]) for a in client.get("/api/audit").json()]
    assert ("outbox.approve", "yonetici") in actions and ("outbox.discard", "yonetici") in actions


def test_cancel_only_pending_auto(env):
    conn, _, client = env
    box = Outbox(conn)
    auto = box.add_auto(_mail("<a@x>"), T0, 180, conv_key="k")
    draft = box.add_draft(_mail("<d@x>"), T0, ["n"], conv_key="k")
    login(client)
    h = _csrf(client)
    assert client.post(f"/api/outbox/{draft}/cancel", headers=h).status_code == 409
    assert client.post(f"/api/outbox/{auto}/cancel", headers=h).json()["status"] == "cancelled"
    assert client.post("/api/outbox/999/cancel", headers=h).status_code == 404


def test_status_change_is_audited_without_customer_content(env):
    conn, _, client = env
    _save_request(conn)
    login(client)
    client.put("/api/requests/<k1@x>/status", json={"status": "kapandi"}, headers=_csrf(client))
    row = client.get("/api/audit").json()[0]
    assert (row["action"], row["old"], row["new"]) == ("request.status", "yeni", "kapandi")
    assert "a@x.com" not in str(row) and "Ali" not in str(row)


def test_audit_needs_login(env):
    _, _, client = env
    assert client.get("/api/audit").status_code == 401


# --- katalog uçları -----------------------------------------------------------------


@pytest.fixture
def cat_env():
    from pathlib import Path

    from posta.catalog_manager import ManagedCatalog
    from posta.profile import load_profile

    root = Path(__file__).resolve().parent.parent
    conn, clock = connect(), Clock()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    cat = ManagedCatalog(load_profile(root / "profiles" / "vida.yaml"), conn)
    client = TestClient(create_app(conn, catalog=cat, cookie_secure=False, clock=clock))
    login(client)
    sample = (root / "data" / "ornek" / "vida_katalog.csv").read_bytes()
    return conn, clock, client, cat, sample


def test_catalog_disabled_without_manager(env):
    _, _, client = env
    login(client)
    assert client.get("/api/catalog").status_code == 404


def test_catalog_read_endpoints(cat_env):
    _, _, client, _, _ = cat_env
    state = client.get("/api/catalog").json()
    assert state["active_id"] == 1 and state["versions"][0]["active"] and state["stale"] is False  # örnek katalog 24 gün önce
    items = client.get("/api/catalog/items", params={"q": "V-0210"}).json()
    assert [i["code"] for i in items] == ["V-0210"] and items[0]["price"]["currency"] == "TL"


def test_upload_apply_flow_with_audit(cat_env):
    _, _, client, cat, sample = cat_env
    h = _csrf(client)
    changed = sample.replace(b'"0,45"', b'"0,60"', 1)
    assert client.put("/api/catalog/upload", content=changed).status_code == 403  # CSRF'siz
    report = client.put("/api/catalog/upload", content=changed, headers=h).json()
    assert report["diff"]["price_changed"] == 1 and cat.active_id == 1
    assert client.post("/api/catalog/apply", json={"fingerprint": "yanlis"}, headers=h).status_code == 409
    assert client.post("/api/catalog/apply", json={"fingerprint": report["fingerprint"]}, headers=h).json() == {"active_id": 2}
    assert [a["action"] for a in client.get("/api/audit").json()][:2] == ["catalog.apply", "catalog.upload"]


def test_upload_rejects_bad_file(cat_env):
    _, _, client, _, _ = cat_env
    r = client.put("/api/catalog/upload", content=b"kod,tur\nV-1,vida\n", headers=_csrf(client))
    assert r.status_code == 422 and "eksik sütun" in r.json()["detail"]


def test_rollback_maintenance_and_checked(cat_env):
    _, clock, client, cat, sample = cat_env
    h = _csrf(client)
    rep = client.put("/api/catalog/upload", content=sample.replace(b'"0,45"', b'"0,60"', 1), headers=h).json()
    client.post("/api/catalog/apply", json={"fingerprint": rep["fingerprint"]}, headers=h)
    assert client.post("/api/catalog/rollback", json={"version_id": 1}, headers=h).json() == {"active_id": 1}
    assert client.post("/api/catalog/rollback", json={"version_id": 99}, headers=h).status_code == 404
    client.put("/api/catalog/maintenance", json={"on": True}, headers=h)
    assert client.get("/api/catalog").json()["maintenance"] is True
    client.put("/api/catalog/maintenance", json={"on": False}, headers=h)
    clock.now = datetime(2027, 3, 1, 10, 0, tzinfo=timezone.utc)
    login(client)  # üç ay sonra eski oturum zaten kapanmıştır
    assert client.get("/api/catalog").json()["stale"] is True
    client.post("/api/catalog/checked", headers=_csrf(client))
    state = client.get("/api/catalog").json()
    assert state["stale"] is False and state["checked_on"] == "2027-03-01"


def test_edit_item_endpoint(cat_env):
    _, _, client, _, _ = cat_env
    h = _csrf(client)
    r = client.put("/api/catalog/items/V-0210", json={"price": "0,55", "stock": "4000"}, headers=h)
    assert r.status_code == 200 and r.json()["price"]["amount"] == "0.55" and r.json()["stock"] == 4000
    assert client.put("/api/catalog/items/V-0210", json={}, headers=h).status_code == 422
    assert client.put("/api/catalog/items/V-0210", json={"price": "-1"}, headers=h).status_code == 422
    assert client.put("/api/catalog/items/YOK", json={"price": "1"}, headers=h).status_code == 404
    row = client.get("/api/audit").json()[0]
    assert row["action"] == "catalog.item" and "0.45" in row["old"] and "0.55" in row["new"]


def test_bulk_edit_endpoint_and_low_stock_threshold(cat_env):
    _, _, client, _, _ = cat_env
    h = _csrf(client)
    r = client.post("/api/catalog/items/bulk", json={"changes": [{"code": "V-0210", "price": "0,60"}, {"code": "V-0212", "stock": "7"}]}, headers=h)
    assert r.status_code == 200 and r.json()["updated"] == 2
    assert {i["code"]: i["stock"] for i in r.json()["items"]}["V-0212"] == 7
    assert client.post("/api/catalog/items/bulk", json={"changes": [{"code": "YOK", "stock": "1"}]}, headers=h).status_code == 404
    assert client.post("/api/catalog/items/bulk", json={"changes": [{"code": "V-0210", "stock": "-5"}]}, headers=h).status_code == 422
    assert client.post("/api/catalog/items/bulk", json={"changes": []}, headers=h).status_code == 422
    assert client.get("/api/audit").json()[0]["action"] == "catalog.bulk_edit"
    assert client.get("/api/catalog").json()["low_stock_threshold"] == 0
    assert client.put("/api/catalog/low-stock", json={"threshold": 100}, headers=h).status_code == 200
    assert client.get("/api/catalog").json()["low_stock_threshold"] == 100
    assert client.put("/api/catalog/low-stock", json={"threshold": -1}, headers=h).status_code == 422


# --- istatistik ve maliyet --------------------------------------------------------


def _seed_usage(conn):
    from posta.model_client import CallRecord
    from posta.stats import OutcomeLog, SqliteUsageLog

    SqliteUsageLog(conn).add(CallRecord(T0, "anlama", "m1", 1_000_000, 500_000, 0, None))
    out = OutcomeLog(conn)
    out.add(T0, result="auto", intent="stok_ozellik")
    out.add(T0, result="draft", intent="adet_teklif", handoff=True, reasons=["katalogda eşleşme yok"])


def test_stats_and_usage_endpoints(env):
    conn, _, client = env
    _seed_usage(conn)
    login(client)
    s = client.get("/api/stats").json()
    assert s["total"] == 2 and s["by_result"] == {"auto": 1, "draft": 1} and s["handoff"] == 1
    u = client.get("/api/usage").json()
    assert u["total"]["calls"] == 1 and u["total"]["unpriced_calls"] == 1 and u["cost_per_mail"] is None
    assert client.get("/api/usage", params={"days": 0}).status_code == 422


def test_pricing_flow_changes_cost_and_is_audited(env):
    conn, _, client = env
    _seed_usage(conn)
    login(client)
    h = _csrf(client)
    body = {"input_per_mtok": "3", "output_per_mtok": "15", "currency": "usd"}
    assert client.put("/api/pricing/m1", json=body).status_code == 403
    assert client.put("/api/pricing/m1", json=body, headers=h).status_code == 200
    u = client.get("/api/usage").json()
    assert u["total"]["cost"] == "10.5" and u["total"]["unpriced_calls"] == 0
    assert u["cost_per_mail"] == "5.2500" and u["currency"] == "USD"
    assert client.get("/api/pricing").json()[0]["model"] == "m1"
    assert client.put("/api/pricing/m1", json={**body, "input_per_mtok": "x"}, headers=h).status_code == 422
    assert client.delete("/api/pricing/m1", headers=h).status_code == 200
    assert client.delete("/api/pricing/m1", headers=h).status_code == 404
    assert client.get("/api/usage").json()["total"]["unpriced_calls"] == 1


def test_stats_need_login(env):
    _, _, client = env
    for path in ("/api/stats", "/api/usage", "/api/pricing"):
        assert client.get(path).status_code == 401


# --- ayarlar ve API anahtarı -----------------------------------------------------------


@pytest.fixture
def set_env():
    from posta.settings_store import generate_master_key

    conn, clock = connect(), Clock()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    calls = []

    def transport(url, headers, body, timeout):
        calls.append((url, dict(headers)))
        if "yanlis" in str(headers):
            return 401, b'{"error":{"message":"bad key yanlis-anahtar-1234"}}'
        return 200, b'{"content":[{"type":"text","text":"OK"}],"model":"claude-haiku-5-5","usage":{"input_tokens":5,"output_tokens":1}}'

    app = create_app(conn, cookie_secure=False, clock=clock, master_key=generate_master_key(),
                     provider_transport=transport, environ={})
    client = TestClient(app)
    login(client)
    return conn, client, calls


def test_settings_default_view(set_env):
    _, client, _ = set_env
    s = client.get("/api/settings").json()
    assert s["provider"] == "anthropic" and s["model"] == "claude-haiku-5-5" and s["secrets"]["ready"] is True
    assert s["auto_send"]["enabled"] is True and all(not p["key_set"] for p in s["providers"])


def test_auto_send_status_follows_environment():
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    client = TestClient(create_app(conn, cookie_secure=False, clock=Clock(), environ={"POSTA_OTOMATIK_GONDERIM": "0"}))
    login(client)
    assert client.get("/api/settings").json()["auto_send"]["enabled"] is False


def test_api_key_stored_encrypted_and_never_returned(set_env):
    conn, client, _ = set_env
    h = _csrf(client)
    secret = "sk-ant-cok-gizli-1234567890"
    assert client.put("/api/settings/key/anthropic", json={"api_key": secret}).status_code == 403
    r = client.put("/api/settings/key/anthropic", json={"api_key": secret}, headers=h)
    assert r.status_code == 200 and secret not in r.text
    prov = next(p for p in r.json()["providers"] if p["id"] == "anthropic")
    assert prov["key_set"] and prov["key_last4"] == "7890"
    raw = conn.execute("SELECT ciphertext FROM app_secret WHERE name='api_key:anthropic'").fetchone()[0]
    assert secret.encode() not in bytes(raw)
    assert secret not in str(client.get("/api/audit").json()) and secret not in client.get("/api/settings").text


def test_key_and_provider_validation(set_env):
    _, client, _ = set_env
    h = _csrf(client)
    assert client.put("/api/settings/key/anthropic", json={"api_key": "kisa"}, headers=h).status_code == 422
    assert client.put("/api/settings/key/anthropic", json={"api_key": "bosluk iceren anahtar"}, headers=h).status_code == 422
    assert client.put("/api/settings/key/yok", json={"api_key": "x" * 20}, headers=h).status_code == 422
    assert client.put("/api/settings/provider", json={"provider": "yok", "model": "m"}, headers=h).status_code == 422
    assert client.put("/api/settings/provider", json={"provider": "openai", "model": "iki kelime"}, headers=h).status_code == 422
    assert client.delete("/api/settings/key/openai", headers=h).status_code == 404


def test_provider_choice_and_connection_test(set_env):
    _, client, calls = set_env
    h = _csrf(client)
    assert client.post("/api/settings/test", headers=h).status_code == 409  # anahtar yok
    client.put("/api/settings/provider", json={"provider": "anthropic", "model": "claude-haiku-5-5"}, headers=h)
    client.put("/api/settings/key/anthropic", json={"api_key": "anahtar-dogru-12345"}, headers=h)
    ok = client.post("/api/settings/test", headers=h).json()
    assert ok["ok"] is True and len(calls) == 1
    client.put("/api/settings/key/anthropic", json={"api_key": "yanlis-anahtar-1234"}, headers=h)
    bad = client.post("/api/settings/test", headers=h).json()
    assert bad["ok"] is False and "yanlis-anahtar-1234" not in bad["message"]


def test_without_master_key_secrets_are_refused():
    import os

    os.environ.pop("POSTA_ANAHTAR", None)
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    client = TestClient(create_app(conn, cookie_secure=False, clock=Clock(), environ={}))
    login(client)
    s = client.get("/api/settings").json()
    assert s["secrets"]["ready"] is False and "POSTA_ANAHTAR" in s["secrets"]["problem"]
    assert client.put("/api/settings/key/openai", json={"api_key": "x" * 20}, headers=_csrf(client)).status_code == 503


def test_wrong_master_key_does_not_overwrite_stored_keys():
    from posta.settings_store import SettingsStore, generate_master_key

    conn = connect()
    right = SettingsStore(conn, generate_master_key())
    right.set_api_key("openai", "gercek-anahtar-12345")
    wrong = SettingsStore(conn, generate_master_key())
    assert not wrong.secrets_ready and "açmıyor" in wrong.problem
    assert right.api_key("openai") == "gercek-anahtar-12345"


# --- atama, kilit ve devralma (10.1) ------------------------------------------------------


def _conv(conn, key="<k1@x>"):
    from posta.conversation import Conversation
    from posta.store import SqliteConversationStore

    conv = Conversation(key)
    conv.auto_replies, conv.contact_requests = 3, 1
    SqliteConversationStore(conn).save(conv, T0)


def _h(client, cid):
    return {**_csrf(client), "X-Client-Id": cid}


def test_lock_is_per_tab_and_blocks_other_tab(env):
    conn, clock, client = env
    _save_request(conn)
    login(client)
    assert client.post("/api/lock/<k1@x>", headers=_csrf(client)).status_code == 422  # istemci kimliği şart
    assert client.post("/api/lock/<k1@x>", headers=_h(client, "sekme-1")).status_code == 200
    # aynı kullanıcı, başka sekme: çakışır
    r = client.post("/api/lock/<k1@x>", headers=_h(client, "sekme-2"))
    assert r.status_code == 423 and r.headers["X-Lock-Holder"] == "yonetici"
    # sahibi yenileyebilir
    assert client.post("/api/lock/<k1@x>", headers=_h(client, "sekme-1")).json()["lock"]["mine"] is True
    # diğer sekme veri değiştiremez, sahibi değiştirebilir
    body = {"status": "arandi"}
    assert client.put("/api/requests/<k1@x>/status", json=body, headers=_h(client, "sekme-2")).status_code == 423
    assert client.put("/api/requests/<k1@x>/status", json=body, headers=_h(client, "sekme-1")).status_code == 200


def test_lock_expires_and_can_be_released(env):
    conn, clock, client = env
    _save_request(conn)
    login(client)
    client.post("/api/lock/<k1@x>", headers=_h(client, "a"))
    clock.now = T0 + timedelta(minutes=3)  # süre doldu
    assert client.post("/api/lock/<k1@x>", headers=_h(client, "b")).status_code == 200
    assert client.delete("/api/lock/<k1@x>", headers=_h(client, "b")).json()["lock"] is None
    assert client.post("/api/lock/<k1@x>", headers=_h(client, "a")).status_code == 200


def test_unlocked_record_can_be_edited_by_anyone(env):
    conn, _, client = env
    _save_request(conn)
    login(client)
    assert client.put("/api/requests/<k1@x>/status", json={"status": "arandi"}, headers=_h(client, "x")).status_code == 200


def test_assignment_validated_and_shown_in_list(env):
    conn, _, client = env
    _save_request(conn)
    login(client)
    h = _h(client, "a")
    assert client.put("/api/assignee/<k1@x>", json={"assignee": "kimse"}, headers=h).status_code == 422
    assert client.put("/api/assignee/yok", json={"assignee": "yonetici"}, headers=h).status_code == 404
    r = client.put("/api/assignee/<k1@x>", json={"assignee": "yonetici"}, headers=h)
    assert r.status_code == 200 and r.json()["assignee"] == "yonetici"
    assert client.get("/api/requests").json()[0]["assignee"] == "yonetici"
    client.put("/api/assignee/<k1@x>", json={"assignee": ""}, headers=h)
    assert client.get("/api/requests").json()[0]["assignee"] == ""


def test_takeover_silences_assistant_and_giveback_restores(env):
    from posta.handoff import Action, gate
    from posta.store import SqliteConversationStore

    conn, _, client = env
    _conv(conn)
    login(client)
    h = _h(client, "a")
    r = client.post("/api/takeover/<k1@x>", json={"reason": "müşteri aradı"}, headers=h)
    assert r.status_code == 200 and r.json()["owner"] == "insan" and "müşteri aradı" in r.json()["owner_reason"]
    assert gate(SqliteConversationStore(conn).get("<k1@x>")).action is Action.SILENT
    r = client.post("/api/giveback/<k1@x>", headers=h)
    assert r.json()["owner"] == "asistan"
    conv = SqliteConversationStore(conn).get("<k1@x>")
    assert conv.auto_replies == 0 and conv.contact_requests == 0
    actions = [a["action"] for a in client.get("/api/audit").json()]
    assert actions[:2] == ["conversation.giveback", "conversation.takeover"]


def test_takeover_unknown_conversation_and_csrf(env):
    _, _, client = env
    login(client)
    assert client.post("/api/takeover/yok", json={}, headers=_h(client, "a")).status_code == 404
    assert client.post("/api/takeover/yok", json={}, headers={"X-Client-Id": "a"}).status_code == 403


def test_takeover_respects_other_tabs_lock(env):
    conn, _, client = env
    _conv(conn)
    login(client)
    client.post("/api/lock/<k1@x>", headers=_h(client, "a"))
    assert client.post("/api/takeover/<k1@x>", json={}, headers=_h(client, "b")).status_code == 423


# --- çok kullanıcılı yapı (10.3) -----------------------------------------------------------


def _login_as(client, username, password):
    r = client.post("/api/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": client.get("/api/me").json().get("csrf_token", ""), "X-Client-Id": "t"}


def _new_operator(client, name="ayse", role="operator"):
    h = _csrf(client)
    r = client.post("/api/users", json={"username": name, "role": role}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["temporary_password"]


def test_admin_creates_operator_with_temporary_password_and_must_change(env):
    conn, clock, client = env
    login(client)
    temp = _new_operator(client)
    assert len(temp) >= 12 and temp not in str(client.get("/api/audit").json())
    assert temp not in str(conn.execute("SELECT * FROM auth_user").fetchall())  # düz metin yok
    op = TestClient(client.app)
    assert op.post("/api/login", json={"username": "AYSE", "password": temp}).status_code == 200  # büyük/küçük harf farksız
    me = op.get("/api/me").json()
    assert me["role"] == "operator" and me["must_change"] is True
    # geçici parolayla başka hiçbir şey yapılamaz
    assert op.get("/api/requests").status_code == 403
    h = {"X-CSRF-Token": me["csrf_token"]}
    assert op.put("/api/me/password", json={"current": temp, "new": "kisa"}, headers=h).status_code == 422
    assert op.put("/api/me/password", json={"current": "yanlis-parola-123", "new": "yepyeni-parola-12"}, headers=h).status_code == 422
    assert op.put("/api/me/password", json={"current": temp, "new": temp}, headers=h).status_code == 422
    assert op.put("/api/me/password", json={"current": temp, "new": "yepyeni-parola-12"}, headers=h).status_code == 204
    assert op.get("/api/requests").status_code == 200 and op.get("/api/me").json()["must_change"] is False


def test_operator_cannot_reach_admin_endpoints(env):
    _, _, client = env
    login(client)
    temp = _new_operator(client)
    op = TestClient(client.app)
    op.post("/api/login", json={"username": "ayse", "password": temp})
    me = op.get("/api/me").json()
    op.put("/api/me/password", json={"current": temp, "new": "yepyeni-parola-12"}, headers={"X-CSRF-Token": me["csrf_token"]})
    h = {"X-CSRF-Token": op.get("/api/me").json()["csrf_token"], "X-Client-Id": "o"}
    for method, url, body in [("get", "/api/users", None), ("post", "/api/users", {"username": "x" * 5}),
                              ("put", "/api/pricing/m", {"input_per_million": "1", "output_per_million": "1", "currency": "USD"}),
                              ("put", "/api/settings/key/openai", {"api_key": "x" * 20}),
                              ("post", "/api/catalog/rollback", {"version_id": 1}), ("get", "/api/usage", None), ("get", "/api/customer-prices", None),
                              ("post", "/api/customer-prices", {"name": "x", "matches": ["a@b.com"], "discount": "5"}),
                              ("get", "/api/pricing", None)]:
        r = getattr(op, method)(url, headers=h, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (url, r.status_code)
    # operatör günlük işi yapabilir
    assert op.get("/api/requests").status_code == 200 and op.get("/api/stats").status_code == 200
    assert op.get("/api/settings").status_code == 200 and op.get("/api/audit").status_code == 200


def test_user_management_rules(env):
    _, _, client = env
    login(client)
    h = _csrf(client)
    _new_operator(client)
    assert client.post("/api/users", json={"username": "Ayse"}, headers=h).status_code == 409  # aynı ad (harf farksız)
    assert client.post("/api/users", json={"username": "ab"}, headers=h).status_code == 409
    assert client.post("/api/users", json={"username": "yeni kisi"}, headers=h).status_code == 409
    assert client.post("/api/users", json={"username": "baska", "role": "patron"}, headers=h).status_code == 409
    # son yönetici korunur
    assert client.put("/api/users/yonetici", json={"role": "operator"}, headers=h).status_code == 409
    assert client.put("/api/users/yonetici", json={"active": False}, headers=h).status_code == 409
    assert client.put("/api/users/yok", json={"active": False}, headers=h).status_code == 404
    assert {u["username"]: u["role"] for u in client.get("/api/users").json()} == {"yonetici": "admin", "ayse": "operator"}


def test_deactivated_user_loses_session_and_cannot_login(env):
    _, _, client = env
    login(client)
    h = _csrf(client)
    temp = _new_operator(client)
    op = TestClient(client.app)
    op.post("/api/login", json={"username": "ayse", "password": temp})
    assert client.put("/api/users/ayse", json={"active": False}, headers=h).status_code == 200
    assert op.get("/api/me").status_code == 401
    assert TestClient(client.app).post("/api/login", json={"username": "ayse", "password": temp}).status_code == 401
    assert "ayse" not in client.get("/api/claims/x").json()["users"]  # atanamaz
    assert client.put("/api/users/ayse", json={"active": True}, headers=h).status_code == 200
    assert TestClient(client.app).post("/api/login", json={"username": "ayse", "password": temp}).status_code == 200


def test_reset_password_forces_change_and_closes_sessions(env):
    _, _, client = env
    login(client)
    h = _csrf(client)
    temp = _new_operator(client)
    op = TestClient(client.app)
    op.post("/api/login", json={"username": "ayse", "password": temp})
    new_temp = client.post("/api/users/ayse/reset", headers=h).json()["temporary_password"]
    assert op.get("/api/me").status_code == 401
    again = TestClient(client.app)
    assert again.post("/api/login", json={"username": "ayse", "password": temp}).status_code == 401
    assert again.post("/api/login", json={"username": "ayse", "password": new_temp}).status_code == 200
    assert again.get("/api/me").json()["must_change"] is True
    assert client.post("/api/users/ayse/reset", headers={"X-Client-Id": "x"}).status_code == 403  # CSRF


def test_admin_cannot_deactivate_own_account(env):
    _, _, client = env
    login(client)
    h = _csrf(client)
    _new_operator(client, "ikinci", "admin")
    assert client.put("/api/users/yonetici", json={"active": False}, headers=h).status_code == 409


def test_legacy_single_admin_is_migrated():

    from posta.db import epoch

    conn = connect()
    hasher = __import__("argon2").PasswordHasher()
    conn.executescript("""CREATE TABLE auth_admin (id INTEGER PRIMARY KEY CHECK (id=1), username TEXT NOT NULL,
        password_hash TEXT NOT NULL, created_at INTEGER NOT NULL);
        CREATE TABLE auth_session (token_hash TEXT PRIMARY KEY, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL);""")
    conn.execute("INSERT INTO auth_admin VALUES (1,'eskiyonetici',?,?)", (hasher.hash(PASSWORD), epoch(T0)))
    conn.execute("INSERT INTO auth_session VALUES ('eski',?,?)", (epoch(T0), epoch(T0) + 99999))
    auth = AdminAuth(conn)
    assert auth.has_admin() and [u.role for u in auth.list_users()] == ["admin"]
    assert auth.login("eskiyonetici", PASSWORD, "c", T0)
    assert conn.execute("SELECT COUNT(*) FROM auth_session WHERE token_hash='eski'").fetchone()[0] == 0
    AdminAuth(conn)  # ikinci açılış yinelemez
    assert len(auth.list_users()) == 1


# --- bildirimler (10.2) ----------------------------------------------------------------------


def _seed_attention(conn):
    from posta.conversation import Conversation, Owner
    from posta.store import SqliteConversationStore

    _save_request(conn)
    box = Outbox(conn)
    box.add_draft(OutgoingMail("a@b.test", "Konu", "Gövde", {}, "<d1@x>"), T0, ["gönderen doğrulanamadı"], conv_key="<k1@x>")
    conv = Conversation("<k9@x>")
    conv.owner = Owner.HANDED_OFF
    SqliteConversationStore(conn).save(conv, T0)


def test_notifications_list_attention_items(env):
    conn, clock, client = env
    _seed_attention(conn)
    login(client)
    r = client.get("/api/notifications").json()
    kinds = sorted(i["kind"] for i in r["items"])
    assert kinds == ["draft", "handoff", "request"] and r["count"] == 3
    clock.now = T0 + timedelta(hours=5)  # talep eskidi: hatırlatma
    assert "stale" in {i["kind"] for i in client.get("/api/notifications").json()["items"]}


def test_notifications_clear_when_handled(env):
    conn, _, client = env
    _seed_attention(conn)
    login(client)
    h = _h(client, "a")
    client.put("/api/requests/<k1@x>/status", json={"status": "arandi"}, headers=h)
    assert "request" not in {i["kind"] for i in client.get("/api/notifications").json()["items"]}


def test_webhook_sends_summary_once_without_personal_data():
    from posta.notifications import Notifier

    conn = connect()
    _seed_attention(conn)
    calls = []

    def transport(url, headers, body, timeout):
        calls.append((url, body.decode()))
        return 200, b"ok"

    n = Notifier(conn)
    sent, _ = n.dispatch("https://hooks.example.com/T/secret", T0, transport)
    assert sent == 3 and len(calls) == 1
    text = calls[0][1]
    assert "1 yeni talep" in text and "1 onay bekleyen taslak" in text and "1 devirdeki görüşme" in text
    assert "a@b.test" not in text and "<k1@x>" not in text and "Gövde" not in text
    assert n.dispatch("https://hooks.example.com/T/secret", T0, transport)[0] == 0 and len(calls) == 1  # yinelenmez


def test_webhook_failure_is_retried_and_reminder_once_a_day():
    from posta.notifications import Notifier

    conn = connect()
    _save_request(conn)
    n = Notifier(conn)
    assert n.dispatch("https://x.example.com/h", T0, lambda *a: (500, b""))[0] == 0  # hata: işaretlenmedi
    assert n.dispatch("https://x.example.com/h", T0, lambda *a: (200, b""))[0] == 1
    later = T0 + timedelta(hours=5)
    assert n.dispatch("https://x.example.com/h", later, lambda *a: (200, b""))[0] == 1  # hatırlatma
    assert n.dispatch("https://x.example.com/h", later + timedelta(hours=1), lambda *a: (200, b""))[0] == 0  # aynı gün tekrar yok


def test_webhook_url_rules():
    from posta.notifications import validate_webhook_url

    assert validate_webhook_url("https://hooks.slack.com/services/T/B/x")
    for bad in ["http://hooks.example.com/x", "https://localhost/x", "https://127.0.0.1/x", "https://10.0.0.5/x",
                "https://user:pw@example.com/x", "https://printer.local/x", "ftp://x.example.com", "javascript:alert(1)"]:
        with pytest.raises(ValueError):
            validate_webhook_url(bad)


def test_webhook_settings_endpoints_admin_only_and_secret(set_env):
    conn, client, calls = set_env
    h = _csrf(client)
    url = "https://hooks.example.com/services/TOKEN-GIZLI"
    assert client.put("/api/settings/webhook", json={"url": "http://x.example.com"}, headers=h).status_code == 422
    r = client.put("/api/settings/webhook", json={"url": url}, headers=h)
    assert r.status_code == 200 and r.json()["webhook"] == {"set": True, "host": "hooks.example.com", "last": ""}
    assert "TOKEN-GIZLI" not in r.text and "TOKEN-GIZLI" not in str(client.get("/api/audit").json())
    raw = conn.execute("SELECT ciphertext FROM app_secret WHERE name='webhook_url'").fetchone()[0]
    assert b"TOKEN-GIZLI" not in bytes(raw)
    assert client.post("/api/settings/webhook/test", headers=h).json()["ok"] is True
    assert client.delete("/api/settings/webhook", headers=h).json()["webhook"]["set"] is False
    assert client.post("/api/settings/webhook/test", headers=h).status_code == 409


def test_webhook_baseline_skips_existing_backlog(set_env):
    conn, client, calls = set_env
    _seed_attention(conn)
    h = _csrf(client)
    client.put("/api/settings/webhook", json={"url": "https://hooks.example.com/x"}, headers=h)
    assert client.post("/api/notifications/dispatch", headers=h).json()["sent"] == 0  # birikim dökülmez
    _save_request(conn, "<yeni@x>")
    assert client.post("/api/notifications/dispatch", headers=h).json()["sent"] == 1
    assert "hooks.example.com" in client.get("/api/settings").json()["webhook"]["host"]


def test_provider_effort_and_layers(set_env):
    _, client, _ = set_env
    h = _csrf(client)
    put = lambda body: client.put("/api/settings/provider", json=body, headers=h)  # noqa: E731
    assert {p["id"] for p in client.get("/api/settings").json()["providers"]} == {"anthropic", "openai", "gemini", "groq", "deepseek"}
    # geçersiz efor reddedilir; geçerli efor saklanır
    assert put({"provider": "groq", "model": "llama-3.3-70b-versatile", "effort": "turbo"}).status_code == 422
    assert put({"provider": "anthropic", "model": "claude-haiku-5-5", "effort": "low"}).status_code == 200
    assert client.get("/api/settings").json()["effort"] == "low" and client.get("/api/settings").json()["base_url"] == ""
    # katman ayarları
    r = client.put("/api/settings/layers", json={"layers": {"cila": {"model": "claude-sonnet-5-5", "effort": "high"},
                                                           "anlama": {"model": "", "effort": ""}}}, headers=h)
    assert r.status_code == 200 and r.json()["layers"]["cila"] == {"provider": "", "model": "claude-sonnet-5-5", "effort": "high"}
    assert client.put("/api/settings/layers", json={"layers": {"yok": {"model": "m"}}}, headers=h).status_code == 422
    assert client.put("/api/settings/layers", json={"layers": {"cila": {"model": "iki kelime"}}}, headers=h).status_code == 422
    assert client.put("/api/settings/layers", json={"layers": {"cila": {"effort": "turbo"}}}, headers=h).status_code == 422
    assert client.put("/api/settings/layers", json={"layers": {"cila": {"model": "m"}}}).status_code == 403  # CSRF


def test_model_catalog_in_settings_and_live_list(set_env):
    _, client, calls = set_env
    h = _csrf(client)
    view = client.get("/api/settings").json()
    ids = {m["id"] for m in view["catalog"]["anthropic"]}
    assert {"claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"} <= ids
    opus = next(m for m in view["catalog"]["anthropic"] if m["id"] == "claude-opus-5-6")
    assert opus["price"] == "$4 / $20" and opus["can_disable_thinking"] is False
    assert client.get("/api/settings/models/live").status_code == 409  # anahtar yok
    client.put("/api/settings/provider", json={"provider": "anthropic", "model": "claude-haiku-5-5"}, headers=h)
    client.put("/api/settings/key/anthropic", json={"api_key": "anahtar-dogru-12345"}, headers=h)
    r = client.get("/api/settings/models/live")
    assert r.status_code == 200 and "models" in r.json() and calls[-1][0].endswith("/v1/models?limit=100")


def test_live_models_parsing_and_filtering():
    import json as _json

    from posta.model_catalog import live_models
    from posta.providers import ProviderConfig

    def openai_like(url, headers, body, timeout):
        assert url == "https://api.groq.com/openai/v1/models"
        data = {"data": [{"id": "llama-3.3-70b"}, {"id": "whisper-large-v3"}, {"id": "text-embedding-3-small"}, {"id": "openai/gpt-oss-20b"}]}
        return 200, _json.dumps(data).encode()

    got = live_models(ProviderConfig("groq", "x", "k"), openai_like)
    assert [m["id"] for m in got] == ["llama-3.3-70b", "openai/gpt-oss-20b"]

    def gemini(url, headers, body, timeout):
        data = {"models": [{"name": "models/gemini-4-neon", "displayName": "Gemini 4 Neon", "supportedGenerationMethods": ["generateContent"]},
                           {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]}]}
        return 200, _json.dumps(data).encode()

    assert live_models(ProviderConfig("gemini", "x", "k"), gemini) == [{"id": "gemini-4-neon", "label": "Gemini 4 Neon"}]


def test_layer_can_use_another_provider(set_env):
    _, client, _ = set_env
    h = _csrf(client)
    assert client.put("/api/settings/provider", json={"provider": "anthropic", "model": "claude-haiku-5-5"}, headers=h).status_code == 200
    r = client.put("/api/settings/layers", json={"layers": {"anlama": {"provider": "deepseek", "model": "deepseek-flash"}}}, headers=h)
    assert r.status_code == 200 and r.json()["layers"]["anlama"]["provider"] == "deepseek"
    assert client.put("/api/settings/layers", json={"layers": {"cila": {"provider": "yok"}}}, headers=h).status_code == 422
    assert client.post("/api/settings/test?provider=deepseek", headers=h).status_code == 409  # anahtar yok


def test_layer_configs_use_second_provider_and_stop_without_key():
    from posta.settings_store import SettingsStore, generate_master_key

    st = SettingsStore(connect(), generate_master_key())
    st.set_api_key("anthropic", "sk-ant-test")
    st.set_provider("anthropic", "claude-haiku-5-5")
    st.set_layers({"anlama": {"provider": "deepseek", "model": "", "effort": ""}, "cila": {"model": "claude-sonnet-5-6", "effort": "low"}})
    assert st.layer_configs() is None  # deepseek anahtarı yok: veri sessizce başka servise gitmez
    st.set_api_key("deepseek", "sk-ds-test")
    base, per = st.layer_configs()
    assert per["anlama"].provider == "deepseek" and per["anlama"].model == "deepseek-flash" and per["anlama"].api_key == "sk-ds-test"
    assert per["cila"].provider == "anthropic" and per["cila"].model == "claude-sonnet-5-6" and per["cila"].effort == "low"
    assert base.provider == "anthropic"


def test_catalog_prices_apply_without_manual_entry(env):
    from posta.stats import PriceTable
    from posta.model_catalog import catalog_prices

    conn, _, _ = env
    table = PriceTable(conn).all()
    assert table["claude-haiku-5-5"][0].input_per_mtok == catalog_prices()["claude-haiku-5-5"][0] and table["claude-haiku-5-5"][1] == "USD"
    assert PriceTable(conn).manual() == {}
    PriceTable(conn).set("claude-haiku-5-5", "9", "9")  # elle girilen katalogun önüne geçer
    assert str(PriceTable(conn).all()["claude-haiku-5-5"][0].input_per_mtok) == "9"


def test_every_catalog_model_has_a_price():
    from posta.model_catalog import CATALOG, catalog_prices

    prices = catalog_prices()
    missing = [e.id for entries in CATALOG.values() for e in entries if e.id not in prices]
    assert not missing, f"fiyatsız model: {missing}"


def test_catalog_add_item_and_template_endpoints(cat_env):
    _, _, client, _, _ = cat_env
    h = _csrf(client)
    body = {"values": {"kod": "V-0599", "tur": "vida", "cap_mm": "5", "boy_mm": "99", "malzeme": "çelik", "stok": "250",
                       "birim_fiyat": "1,25", "para_birimi": "TL", "kdv_durumu": "haric", "kdv_orani": "20"}}
    assert client.post("/api/catalog/items", json=body).status_code == 403  # CSRF'siz
    r = client.post("/api/catalog/items", json=body, headers=h)
    assert r.status_code == 200 and r.json()["item"]["code"] == "V-0599" and r.json()["warnings"] == []
    assert client.post("/api/catalog/items", json=body, headers=h).status_code == 422  # aynı kod
    assert client.get("/api/catalog").json()["columns"][0]["kind"] == "code"
    assert [a["action"] for a in client.get("/api/audit").json()][0] == "catalog.item_add"
    t = client.get("/api/catalog/template.csv")
    assert t.status_code == 200 and t.text.startswith("kod,tur,cap_mm")


def test_company_info_api_roundtrip(env):
    conn, _, client = env
    assert client.get("/api/company-info").status_code == 401
    login(client)
    topics = client.get("/api/company-info").json()["topics"]
    assert topics[0]["id"] == "hakkimizda" and all(t["answer"] == "" for t in topics) and topics[0]["hint"]
    topics[1]["answer"] = "Bursa, Atatürk Cad. No:5"
    topics.append({"id": "", "question": "Montaj yapıyor musunuz?", "answer": "Evet, ücretsiz.", "custom": True})
    assert client.put("/api/company-info", json={"topics": topics}).status_code == 403  # CSRF yok
    r = client.put("/api/company-info", json={"topics": topics}, headers=_csrf(client))
    assert r.status_code == 200
    saved = {t["id"]: t for t in r.json()["topics"]}
    assert saved["adres"]["answer"].startswith("Bursa") and saved["montaj_yapiyor_musunuz"]["custom"]
    assert client.get("/api/company-info").json() == r.json()
    bad = client.put("/api/company-info", json={"topics": [{"question": "", "answer": "x"}]}, headers=_csrf(client))
    assert bad.status_code == 422
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='company_info.save'").fetchone()[0] == 1


def test_outbox_rows_carry_the_incoming_mail_they_answer(env):
    from posta.mailqueue import MailQueue
    from posta.models import Email

    conn, _, client = env
    MailQueue(conn).enqueue(Email(message_id="<g1@musteri.com>", sender="ali@musteri.com", sender_name="Ali", subject="Fiyat",
                                  text="10 mm vida fiyatı nedir?"), T0)
    Outbox(conn).add_draft(OutgoingMail(to="ali@musteri.com", subject="Re: Fiyat", body="Cevap",
                                        headers={"In-Reply-To": "<g1@musteri.com>"}, message_id="<o1@x>"), T0, ["deneme"])
    Outbox(conn).add_draft(OutgoingMail(to="b@x.com", subject="Re: Yok", body="Cevap", headers={}, message_id="<o2@x>"),
                           T0, ["deneme"])
    login(client)
    rows = {r["to"]: r for r in client.get("/api/outbox").json()}
    assert rows["ali@musteri.com"]["incoming"]["text"] == "10 mm vida fiyatı nedir?"
    assert rows["ali@musteri.com"]["incoming"]["sender"] == "ali@musteri.com"
    assert rows["b@x.com"]["incoming"] is None


# --- özel roller ve alan yetkileri --------------------------------------------------------------


def _role(client, name="Satış", perms=None, description=""):
    perms = perms if perms is not None else {"talepler": "view", "katalog": "edit"}
    return client.post("/api/roles", json={"name": name, "description": description, "permissions": perms}, headers=_csrf(client))


def _login_custom(client, role_id, name="can"):
    r = client.post("/api/users", json={"username": name, "role_id": role_id}, headers=_csrf(client))
    assert r.status_code == 201, r.text
    temp = r.json()["temporary_password"]
    cu = TestClient(client.app)
    cu.post("/api/login", json={"username": name, "password": temp})
    me = cu.get("/api/me").json()
    h = {"X-CSRF-Token": me["csrf_token"], "X-Client-Id": "t"}
    cu.put("/api/me/password", json={"current": temp, "new": "yepyeni-parola-12"}, headers=h)
    return cu, {"X-CSRF-Token": cu.get("/api/me").json()["csrf_token"], "X-Client-Id": "t"}


def test_role_validation_and_listing(env):
    _, _, client = env
    login(client)
    assert _role(client).status_code == 201
    assert _role(client).status_code == 409                          # aynı ad
    assert _role(client, name="YÖNETİCİ").status_code == 409         # yerleşik ad
    assert _role(client, name="Boş", perms={}).status_code == 409    # izin yok
    assert _role(client, name="Hatalı", perms={"yok_alan": "edit"}).status_code == 409
    assert _role(client, name="Hatalı2", perms={"katalog": "sil"}).status_code == 409
    assert _role(client, name="x", perms={"katalog": "view"}).status_code == 409  # ad çok kısa
    body = client.get("/api/roles").json()
    assert {r["name"] for r in body["roles"]} == {"Yönetici", "Operatör", "Satış"}
    assert "kullanicilar" not in {a["key"] for a in body["areas"]}   # kullanıcı yönetimi devredilemez


def test_custom_role_gets_only_its_areas(env):
    conn, _, client = env
    login(client)
    rid = _role(client, perms={"talepler": "view", "katalog": "edit"}).json()["id"]
    cu, h = _login_custom(client, rid)
    me = cu.get("/api/me").json()
    assert me["role"] == "custom" and me["role_name"] == "Satış" and me["permissions"] == {"talepler": "view", "katalog": "edit"}
    assert cu.get("/api/requests").status_code == 200                       # görüntüle
    _save_request(conn)
    assert cu.put("/api/requests/<k1@x>/status", json={"status": "arandi"}, headers=h).status_code == 403  # düzenleme yok
    assert cu.get("/api/outbox").status_code == 403                         # alan verilmemiş
    assert cu.get("/api/settings").status_code == 403
    assert cu.get("/api/notifications").status_code == 200                  # açık uç
    assert cu.get("/api/catalog").status_code != 403                        # katalog alanı geçer (katalog yoksa 404 gelebilir)
    assert cu.put("/api/catalog/maintenance", json={"on": True}, headers=h).status_code != 403


def test_custom_role_can_never_manage_users_or_roles(env):
    _, _, client = env
    login(client)
    all_edit = {a["key"]: "edit" for a in client.get("/api/roles").json()["areas"]}
    rid = _role(client, name="Tam yetkili", perms=all_edit).json()["id"]
    cu, h = _login_custom(client, rid)
    assert cu.get("/api/users").status_code == 403
    assert cu.post("/api/users", json={"username": "x1y", "role": "admin"}, headers=h).status_code == 403
    assert cu.get("/api/roles").status_code == 403
    assert cu.post("/api/roles", json={"name": "Yeni", "permissions": {"katalog": "edit"}}, headers=h).status_code == 403
    assert cu.put("/api/users/can", json={"role": "admin"}, headers=h).status_code == 403
    assert cu.get("/api/settings").status_code == 200                      # kendi alanı


def test_role_change_applies_to_open_session_and_delete_rules(env):
    _, _, client = env
    login(client)
    rid = _role(client, perms={"talepler": "view"}).json()["id"]
    cu, _ = _login_custom(client, rid)
    assert cu.get("/api/requests").status_code == 200 and cu.get("/api/outbox").status_code == 403
    r = client.put(f"/api/roles/{rid}", json={"name": "Satış", "description": "", "permissions": {"giden": "view"}}, headers=_csrf(client))
    assert r.status_code == 200
    assert cu.get("/api/requests").status_code == 403 and cu.get("/api/outbox").status_code == 200  # oturum açıkken geçerli
    assert client.delete(f"/api/roles/{rid}", headers=_csrf(client)).status_code == 409               # kullanıcı var
    assert client.put("/api/users/can", json={"role": "operator"}, headers=_csrf(client)).status_code == 200
    assert client.delete(f"/api/roles/{rid}", headers=_csrf(client)).status_code == 204
    assert client.delete(f"/api/roles/{rid}", headers=_csrf(client)).status_code == 404


def test_builtin_operator_keeps_old_behaviour(env):
    _, _, client = env
    login(client)
    temp = _new_operator(client)
    op = TestClient(client.app)
    op.post("/api/login", json={"username": "ayse", "password": temp})
    me = op.get("/api/me").json()
    op.put("/api/me/password", json={"current": temp, "new": "yepyeni-parola-12"}, headers={"X-CSRF-Token": me["csrf_token"]})
    me = op.get("/api/me").json()
    assert me["role"] == "operator" and me["permissions"]["talepler"] == "edit" and "katalog" not in me["permissions"]
    assert op.get("/api/requests").status_code == 200
    assert op.put("/api/catalog/maintenance", json={"on": True}, headers={"X-CSRF-Token": me["csrf_token"]}).status_code == 403
    assert op.get("/api/users").status_code == 403


def test_old_database_without_role_column_is_migrated():
    import sqlite3
    from posta.api.auth import AdminAuth

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE auth_user (id INTEGER PRIMARY KEY, username TEXT NOT NULL, username_key TEXT NOT NULL UNIQUE,"
                 " password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('admin','operator')), active INTEGER NOT NULL DEFAULT 1,"
                 " must_change INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, email TEXT NOT NULL DEFAULT '', email_key TEXT NOT NULL DEFAULT '')")
    conn.execute("INSERT INTO auth_user(username, username_key, password_hash, role, created_at) VALUES ('eski','eski','x','admin',1)")
    auth = AdminAuth(conn)
    assert [(u.username, u.role, u.role_id) for u in auth.list_users()] == [("eski", "admin", None)]


def test_weekly_pdf_download_requires_login_and_is_a_pdf(env):
    _, _, client = env
    assert client.get("/api/measure/weekly.pdf").status_code == 401
    login(client)
    r = client.get("/api/measure/weekly.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and "haftalik-ozet-" in r.headers["content-disposition"]
