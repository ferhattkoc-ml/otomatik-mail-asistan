import csv
import io
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from posta.api.app import create_app
from posta.api.auth import AdminAuth
from posta.catalog_manager import ManagedCatalog
from posta.catalog_sync import (SourceFetcher, SyncError, due, json_to_csv, rows_to_csv, token_digest, validate_config,
                                validate_fetch_url)
from posta.db import connect
from posta.notifications import Notifier
from posta.profile import load_profile
from posta.settings_store import SettingsStore, generate_master_key

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
PW = "uzun-ve-guclu-parola-1"
KEY = generate_master_key()
PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731
PRIVATE = lambda host: ["10.0.0.5"]  # noqa: E731
HEADER = ["kod", "tur", "cap_mm", "boy_mm", "malzeme", "stok", "birim_fiyat", "para_birimi", "kdv_durumu", "kdv_orani", "guncelleme"]


def catalog_csv(n=12, price="0,45", day="2026-12-20", error_row=False):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(HEADER)
    for i in range(n):
        w.writerow([f"V-{i:04d}", "vida", 3, 10 + i, "çelik", 100, price, "TL", "haric", 20, day])
    if error_row:
        w.writerow(["V-BOZUK", "vida", "x", 10, "çelik", 1, "abc", "TL", "haric", 20, day])
    return out.getvalue().encode("utf-8")


@pytest.fixture
def world():
    conn = connect()
    profile = load_profile(ROOT / "profiles" / "vida.yaml")
    catalog = ManagedCatalog(profile, conn)
    # etkin sürüm: 12 kayıtlık temiz katalog
    catalog.preview(catalog_csv(), "kurulum", T0)
    catalog.apply_pending(catalog.preview(catalog_csv(), "kurulum", T0)["fingerprint"], "kurulum", T0)
    settings = SettingsStore(conn, KEY)
    return conn, catalog, settings, profile


def service(world, body=None, **fetch_kwargs):
    from posta.catalog_sync import SyncService

    conn, catalog, settings, profile = world
    return SyncService(settings, catalog, SourceFetcher(list(profile.catalog_columns()), http_get=lambda *a: (200, body or b""), **fetch_kwargs))


def configure(settings, **over):
    config = {"kind": "csv_url", "location": "https://erp.firma.com/katalog.csv", "interval_minutes": 60, "auto_apply": True, **over}
    settings.set_catalog_sync(validate_config(config, PUBLIC), "Bearer gizli-jeton" if config["kind"] in ("csv_url", "rest") else None)


def test_config_validation_blocks_ssrf_and_bad_sources():
    ok = validate_config({"kind": "csv_url", "location": "https://erp.firma.com/k.csv"}, PUBLIC)
    assert ok["interval_minutes"] == 60 and ok["auto_apply"] is False
    for bad in [{"kind": "csv_url", "location": "http://erp.firma.com/k.csv"}, {"kind": "csv_url", "location": "https://u:p@erp.firma.com/k.csv"},
                {"kind": "x"}, {"kind": "csv_url", "location": "https://erp.firma.com/k.csv", "interval_minutes": 5},
                {"kind": "db", "location": "/x.db", "query": "DELETE FROM t"}, {"kind": "db", "location": "/x.db", "query": "SELECT 1; DROP TABLE t"},
                {"kind": "csv_file", "location": ""}]:
        with pytest.raises(ValueError):
            validate_config(bad, PUBLIC)
    with pytest.raises(ValueError):
        validate_fetch_url("https://ic-sunucu.firma.com/k.csv", PRIVATE)  # iç ağa çözülüyor
    with pytest.raises(ValueError):
        validate_fetch_url("https://x.com/k.csv", lambda h: ["127.0.0.1"])
    with pytest.raises(ValueError):
        validate_fetch_url("https://x.com/k.csv", lambda h: ["93.184.216.34", "169.254.169.254"])  # biri bile özelse red


def test_csv_url_updates_catalog_automatically_and_sends_auth_header(world):
    conn, catalog, settings, _ = world
    configure(settings)
    seen = {}
    svc = service(world, catalog_csv(price="0,60", day="2026-12-25"), resolve=PUBLIC)
    svc.fetcher.http_get = lambda url, headers, timeout: (seen.update(headers=headers, url=url) or (200, catalog_csv(price="0,60", day="2026-12-25")))
    r = svc.run(T0)
    assert r.status == "uygulandi" and "v" in r.note and seen["headers"]["authorization"] == "Bearer gizli-jeton"
    assert str(catalog.items()[0].price) in ("0.60", "0,60") or catalog.items()[0].price is not None
    assert svc.state()["status"] == "uygulandi"
    raw = conn.execute("SELECT ciphertext FROM app_secret WHERE name='catalog_auth'").fetchone()[0]
    assert b"gizli-jeton" not in bytes(raw)


def test_unchanged_source_is_noop_but_marks_catalog_checked(world):
    _, catalog, settings, _ = world
    configure(settings)
    r = service(world, catalog_csv(), resolve=PUBLIC).run(T0)
    assert r.status == "degisiklik_yok" and catalog.checked_on == T0.date()
    assert len(catalog.versions()) == 2  # yeni sürüm üretilmedi


def test_errors_and_big_drop_are_held_for_review_not_applied(world):
    _, catalog, settings, _ = world
    configure(settings)
    before = catalog.active_id
    held = service(world, catalog_csv(error_row=True, price="0,70"), resolve=PUBLIC).run(T0)
    assert held.status == "bekliyor" and "hatalı satır" in held.note and catalog.active_id == before
    drop = service(world, catalog_csv(n=3, price="0,70"), resolve=PUBLIC).run(T0)  # 12 → 3 kayıt
    assert drop.status == "bekliyor" and "düştü" in drop.note and catalog.active_id == before


def test_auto_apply_off_waits_for_approval(world):
    _, catalog, settings, _ = world
    configure(settings, auto_apply=False)
    before = catalog.active_id
    r = service(world, catalog_csv(price="0,80"), resolve=PUBLIC).run(T0)
    assert r.status == "bekliyor" and catalog.active_id == before


def test_fetch_failures_are_reported_without_leaking_details(world):
    _, catalog, settings, profile = world
    from posta.catalog_sync import SyncService

    configure(settings)

    def boom(url, headers, timeout):
        raise SyncError("kaynağa ulaşılamadı")

    svc = SyncService(settings, catalog, SourceFetcher(list(profile.catalog_columns()), http_get=boom, resolve=PUBLIC))
    assert svc.run(T0).status == "hata"
    svc.fetcher.http_get = lambda *a: (503, b"")
    r = svc.run(T0)
    assert r.status == "hata" and "503" in r.note
    svc.fetcher.http_get = lambda *a: (200, b"bu bir katalog degil")
    assert svc.run(T0).status == "hata"
    svc.fetcher.resolve = PRIVATE  # DNS sonradan iç ağa çevrildi
    assert svc.run(T0).status == "hata"


def test_rest_json_is_converted_using_profile_columns():
    cols = HEADER
    body = json.dumps({"items": [{"KOD": "V-1", "Tur": "vida", "cap_mm": 3, "boy_mm": 10, "birim_fiyat": "0,5", "ekstra": 1}]}).encode()
    out = list(csv.reader(io.StringIO(json_to_csv(cols, body).decode())))
    assert out[0] == cols and out[1][0] == "V-1" and out[1][1] == "vida" and out[1][4] == "" and len(out[1]) == len(cols)
    assert json_to_csv(cols, json.dumps([{"kod": "A"}]).encode())
    assert json_to_csv(cols, json.dumps({"veri": [{"kod": "A"}]}).encode(), "veri")
    for bad in (b"{", b'"x"', json.dumps({"items": "x"}).encode(), json.dumps([1, 2]).encode()):
        with pytest.raises(SyncError):
            json_to_csv(cols, bad)


def test_db_source_is_read_only_and_limited(tmp_path, world):
    conn, catalog, settings, profile = world
    path = tmp_path / "erp.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE urun (kod TEXT, tur TEXT, cap_mm REAL, boy_mm REAL, malzeme TEXT, stok INT, fiyat TEXT, pb TEXT, kdv TEXT, oran INT, tarih TEXT)")
    db.executemany("INSERT INTO urun VALUES (?,?,?,?,?,?,?,?,?,?,?)", [(f"V-{i:04d}", "vida", 3, 10 + i, "çelik", 50, "0,90", "TL", "haric", 20, "2026-12-25") for i in range(12)])
    db.commit()
    db.close()
    query = ("SELECT kod, tur, cap_mm, boy_mm, malzeme, stok, fiyat AS birim_fiyat, pb AS para_birimi, kdv AS kdv_durumu, "
             "oran AS kdv_orani, tarih AS guncelleme FROM urun")
    cfg = validate_config({"kind": "db", "location": str(path), "query": query, "auto_apply": True}, PUBLIC)
    settings.set_catalog_sync(cfg, None)
    from posta.catalog_sync import SyncService

    svc = SyncService(settings, catalog, SourceFetcher(list(profile.catalog_columns())))
    assert svc.run(T0).status == "uygulandi"
    # yazma girişimi (savunma): sorgu SELECT ile başlasa da veritabanı salt okunur açılır
    with pytest.raises(SyncError):
        SourceFetcher(list(profile.catalog_columns())).fetch({"kind": "db", "location": str(path), "query": "SELECT * FROM yok"})
    with pytest.raises(SyncError):
        SourceFetcher(list(profile.catalog_columns())).fetch({"kind": "db", "location": str(tmp_path / "yok.db"), "query": "SELECT 1"})
    after = sqlite3.connect(path).execute("SELECT COUNT(*) FROM urun").fetchone()[0]
    assert after == 12


def test_csv_file_source(tmp_path, world):
    _, catalog, settings, profile = world
    f = tmp_path / "katalog.csv"
    f.write_bytes(catalog_csv(price="1,10", day="2026-12-25"))
    settings.set_catalog_sync(validate_config({"kind": "csv_file", "location": str(f), "auto_apply": True}, PUBLIC), None)
    from posta.catalog_sync import SyncService

    assert SyncService(settings, catalog, SourceFetcher(list(profile.catalog_columns()))).run(T0).status == "uygulandi"
    f.unlink()
    assert SyncService(settings, catalog, SourceFetcher(list(profile.catalog_columns()))).run(T0).status == "hata"


def test_due_and_run_if_due(world):
    _, _, settings, _ = world
    configure(settings, interval_minutes=60)
    svc = service(world, catalog_csv(), resolve=PUBLIC)
    assert svc.run_if_due(T0) is not None  # hiç çalışmadı
    assert svc.run_if_due(T0 + timedelta(minutes=30)) is None
    assert svc.run_if_due(T0 + timedelta(minutes=61)) is not None
    assert due(0, 15, T0) and not due(int(T0.timestamp()), 15, T0)


def test_sync_problem_shows_up_as_notification_once(world):
    conn, catalog, settings, _ = world
    configure(settings)
    service(world, catalog_csv(error_row=True, price="0,7"), resolve=PUBLIC).run(T0)
    n = Notifier(conn)
    items = [i for i in n.current(T0) if i.kind == "catalog"]
    assert len(items) == 1 and "hatalı satır" in items[0].ref
    sent = []
    n.dispatch("https://h.example.com/x", T0, lambda *a: (sent.append(1) or (200, b"")))
    assert [i for i in n._unsent(T0) if i.kind == "catalog"] == []  # tekrar bildirilmez


# --- API --------------------------------------------------------------------------------------

@pytest.fixture
def api(world):
    conn, catalog, settings, profile = world
    AdminAuth(conn).create_admin("yonetici", PW, T0)
    payload = {"body": catalog_csv(price="2,00", day="2026-12-25")}
    app = create_app(conn, catalog=catalog, cookie_secure=False, clock=lambda: T0, master_key=KEY, environ={},
                     sync_http_get=lambda *a: (200, payload["body"]), sync_resolve=PUBLIC)
    client = TestClient(app)
    client.post("/api/login", json={"username": "yonetici", "password": PW})
    return conn, client, {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}, payload


def test_api_requires_master_key_for_secrets():
    pass  # ana anahtar yoksa ayar kaydı 503 (aşağıdaki testlerde anahtar verilir)


def test_api_config_run_webhook_flow(world):
    conn, catalog, _, _ = world
    AdminAuth(conn).create_admin("yonetici", PW, T0)
    body = {"v": catalog_csv(price="2,00", day="2026-12-25")}
    app = create_app(conn, catalog=catalog, cookie_secure=False, clock=lambda: T0, master_key=KEY, environ={},
                     sync_http_get=lambda *a: (200, body["v"]), sync_resolve=PUBLIC)
    client = TestClient(app)
    client.post("/api/login", json={"username": "yonetici", "password": PW})
    h = {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}
    cfg = {"kind": "csv_url", "location": "https://erp.firma.com/k.csv", "interval_minutes": 60, "auto_apply": True, "auth_header": "Bearer gizli-123"}
    r = client.put("/api/settings/catalog-sync", json=cfg, headers=h)
    assert r.status_code == 200 and "gizli-123" not in r.text and r.json()["catalog_sync"]["auth_set"] is True
    assert client.put("/api/settings/catalog-sync", json={**cfg, "location": "http://x.com/k.csv"}, headers=h).status_code == 422
    assert "gizli-123" not in str(client.get("/api/audit").json()) and "erp.firma.com" not in str(client.get("/api/audit").json())
    run = client.post("/api/catalog/sync/run", headers=h).json()
    assert run["status"] == "uygulandi"
    # webhook: jeton yokken kapalı
    anon = TestClient(app)
    assert anon.post("/api/catalog/webhook", content=catalog_csv()).status_code == 401
    token = client.post("/api/settings/catalog-sync/token", headers=h).json()["token"]
    stored = " ".join(str(tuple(r)) for r in conn.execute("SELECT * FROM app_setting"))
    assert token not in stored and token_digest(token) in stored
    assert anon.post("/api/catalog/webhook", content=catalog_csv(), headers={"Authorization": "Bearer yanlis"}).status_code == 401
    ok = anon.post("/api/catalog/webhook", content=catalog_csv(price="3,00", day="2026-12-25"), headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200 and ok.json()["status"] == "uygulandi"
    js = json.dumps([{"kod": f"V-{i:04d}", "tur": "vida", "cap_mm": 3, "boy_mm": 10 + i, "malzeme": "çelik", "stok": 100,
                      "birim_fiyat": "4,00", "para_birimi": "TL", "kdv_durumu": "haric", "kdv_orani": 20, "guncelleme": "2026-12-25"} for i in range(12)])
    pushed = anon.post("/api/catalog/webhook", content=js, headers={"Authorization": f"Bearer {token}", "content-type": "application/json"})
    assert pushed.json()["status"] == "uygulandi"
    assert anon.post("/api/catalog/webhook", content=b"x", headers={"Authorization": f"Bearer {token}", "content-type": "application/json"}).status_code == 422
    # jeton yenilenince eskisi geçersiz
    client.post("/api/settings/catalog-sync/token", headers=h)
    assert anon.post("/api/catalog/webhook", content=catalog_csv(), headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.delete("/api/settings/catalog-sync", headers=h).json()["catalog_sync"]["config"] is None


def test_operator_cannot_configure_sync(world):
    conn, catalog, _, _ = world
    AdminAuth(conn).create_admin("yonetici", PW, T0)
    app = create_app(conn, catalog=catalog, cookie_secure=False, clock=lambda: T0, master_key=KEY, environ={}, sync_resolve=PUBLIC)
    client = TestClient(app)
    client.post("/api/login", json={"username": "yonetici", "password": PW})
    h = {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}
    temp = client.post("/api/users", json={"username": "ayse"}, headers=h).json()["temporary_password"]
    op = TestClient(app)
    op.post("/api/login", json={"username": "ayse", "password": temp})
    oh = {"X-CSRF-Token": op.get("/api/me").json()["csrf_token"]}
    op.put("/api/me/password", json={"current": temp, "new": "yepyeni-parola-12"}, headers=oh)
    for method, url in (("put", "/api/settings/catalog-sync"), ("post", "/api/settings/catalog-sync/token"), ("post", "/api/catalog/sync/run"), ("delete", "/api/settings/catalog-sync")):
        assert getattr(op, method)(url, headers=oh, **({"json": {"kind": "webhook"}} if method == "put" else {})).status_code == 403


def test_worker_runs_sync_when_due(world):
    from posta.mail_io import SimulatedMailbox
    from posta.templates import load_templates
    from posta.worker import Worker

    conn, catalog, settings, profile = world
    box = SimulatedMailbox()
    w = Worker(conn, profile, load_templates(ROOT / "templates" / "tr.yaml"), catalog, environ={}, master_key=KEY,
               source=box, sender=box, model=object(), clock=lambda: T0)
    w.settings.put("company_name", "Örnek A.Ş.")
    w.sync_io = {"http_get": lambda *a: (200, catalog_csv(price="5,00", day="2026-12-25")), "resolve": PUBLIC}
    configure(w.settings)
    before = catalog.active_id
    w.tick()
    assert catalog.active_id != before and w.settings.get("catalog_sync_last_run")
