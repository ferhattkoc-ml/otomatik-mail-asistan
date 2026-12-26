import importlib.util
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from posta.catalog_manager import ManagedCatalog
from posta.catalog_source import SqliteCatalog
from posta.compose import ReplyMode, ReplySettings, compose_reply
from posta.connector import ConnectorConfig
from posta.db import connect
from posta.profile import load_profile
from posta.query import query_items
from posta.stock_layer import StockOverlay, StockStore
from posta.templates import load_templates
from posta.worker import Worker

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 1)
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
PROFILE = load_profile(ROOT / "profiles" / "vida.yaml")
TPL = load_templates(ROOT / "templates" / "tr.yaml")
ITEM = {"tur": "vida", "cap_mm": "2", "boy_mm": "10", "malzeme": "çelik", "adet": "200"}


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def reply(source, asked=False):
    res = query_items(PROFILE, source, [ITEM])
    return compose_reply(PROFILE, TPL, source, res, settings=ReplySettings("Örnek A.Ş."), today=TODAY,
                         customer_name="Ali Yılmaz", asked_price=[asked])


@pytest.fixture()
def parts():
    base = SqliteCatalog.from_profile(PROFILE)   # katalogdaki V-0210 stoku: 5000
    store = StockStore(connect())
    clock = Clock(T0)
    return base, store, clock


def overlay(parts, **kw):
    base, store, clock = parts
    return StockOverlay(base, store, clock=clock, **kw)


def test_fresh_layer_stock_is_used_not_catalog_value(parts):
    parts[1].replace({"V-0210": 150}, T0)
    r = reply(overlay(parts))
    assert "stokumuzda 150 adet" in r.text and "5000" not in r.text
    assert r.facts["stocks"] == ["150"]


def test_stale_layer_says_will_confirm_and_gives_no_number(parts):
    parts[1].replace({"V-0210": 150}, T0)
    parts[2].now = T0 + timedelta(minutes=30)
    r = reply(overlay(parts), asked=True)
    assert "güncel stok bilgisini teyit edip size dönüş yapacağız" in r.text
    assert "150" not in r.text and "5000" not in r.text and "stokumuzda" not in r.text
    assert "stok bilgisi güncel değil" in r.reasons and r.mode is ReplyMode.HANDOFF
    assert r.facts["stocks"] == []
    assert "Birim fiyat" in r.text        # fiyat katalogdan gelir, stok eskimesi fiyatı engellemez


def test_never_synced_layer_behaves_as_stale(parts):
    r = reply(overlay(parts))
    assert "teyit edip" in r.text and "5000" not in r.text


def test_disabled_layer_uses_catalog_stock_as_before(parts):
    r = reply(overlay(parts, enabled=lambda: False))
    assert "5000" in r.text or "karşılanabilir" in r.text
    assert "stok bilgisi güncel değil" not in r.reasons
    assert r.mode in (ReplyMode.AUTO_ELIGIBLE, ReplyMode.HANDOFF)


def test_item_missing_from_fresh_layer_is_only_listed_not_confirmed(parts):
    parts[1].replace({"V-9999": 1}, T0)
    r = reply(overlay(parts))
    assert "kataloğumuzda yer alıyor" in r.text and "teyit" not in r.text and "5000" not in r.text


# --- çalıştırıcı bağlantısı -----------------------------------------------------------------------

def _fake_program(path):
    spec = importlib.util.spec_from_file_location("sahte", ROOT / "scripts" / "sahte_stok_programi.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.olustur(path)


def test_worker_tick_syncs_connector_and_serves_layer_stock(tmp_path):
    db = tmp_path / "sahte.db"
    _fake_program(db)
    conn = connect()
    worker = Worker(conn, PROFILE, TPL, ManagedCatalog(PROFILE, conn), environ={"POSTA_BAGLAYICILAR": str(ROOT / "connectors")},
                    master_key="x" * 44, clock=Clock(T0))
    worker.settings.put("connector", __import__("json").dumps(
        ConnectorConfig.parse({"name": "ornek_stok", "options": {"veritabani": str(db)}, "auto_apply": True}).dump()))
    worker._sync_connector(T0)
    assert worker.stock.levels()["V-0210"] == 4500.0
    assert [i.code for i in worker.catalog.search({})][:1] == ["C-0620"]          # ürünler katalog kapısından geçti
    served = {i.code: i.stock for i in worker._served.search({})}
    assert served["V-0210"] == 4500.0                                           # müşteriye giden kaynak stok katmanından okur


def test_worker_without_connector_serves_catalog_stock(tmp_path):
    conn = connect()
    catalog = SqliteCatalog.from_profile(PROFILE)
    worker = Worker(conn, PROFILE, TPL, catalog, environ={}, master_key="x" * 44)
    assert {i.code: i.stock for i in worker._served.search({})}["V-0210"] == 5000.0
