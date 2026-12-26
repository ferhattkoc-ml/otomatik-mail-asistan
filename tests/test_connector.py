import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from posta.catalog_manager import ManagedCatalog
from posta.catalog_sync import CatalogSync
from posta.connector import (
    ConnectorConfig, ConnectorError, ConnectorService, list_connectors, load_connector,
    read_products, read_stock,
)
from posta.connector import _call
from posta.db import connect
from posta.profile import load_profile
from posta.settings_store import SettingsStore, generate_master_key
from posta.stock_layer import StockStore

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
PROFILE = load_profile(ROOT / "profiles" / "vida.yaml")


def _fake_program(path: Path) -> None:
    spec = importlib.util.spec_from_file_location("sahte_stok_programi", ROOT / "scripts" / "sahte_stok_programi.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.olustur(path)


def _write(directory: Path, name: str, body: str) -> None:
    directory.mkdir(exist_ok=True)
    (directory / f"{name}.py").write_text(body, encoding="utf-8")


@pytest.fixture()
def connectors(tmp_path):
    d = tmp_path / "connectors"
    d.mkdir()
    (d / "ornek_stok.py").write_text((ROOT / "connectors" / "ornek_stok.py").read_text(encoding="utf-8"), encoding="utf-8")
    return d


@pytest.fixture()
def program(tmp_path):
    path = tmp_path / "sahte.db"
    _fake_program(path)
    return path


# --- yükleme -------------------------------------------------------------------------------------

def test_list_connectors(connectors):
    _write(connectors, "Buyuk_Harf", "x = 1")
    (connectors / "not.txt").write_text("x")
    assert list_connectors(connectors) == ["ornek_stok"]
    assert list_connectors(connectors / "yok") == []


@pytest.mark.parametrize("name", ["", "../ornek_stok", "Ornek", "a/b", "1abc", "a" * 41, "ornek-stok"])
def test_bad_names_rejected(connectors, name):
    with pytest.raises(ConnectorError):
        load_connector(connectors, name, {})


def test_missing_file(connectors):
    with pytest.raises(ConnectorError, match="bulunamadı"):
        load_connector(connectors, "yok", {})


def test_symlink_outside_directory_rejected(connectors, tmp_path):
    outside = tmp_path / "disarida.py"
    outside.write_text("def create(o):\n    class C:\n        def stock(self): return {}\n    return C()\n")
    (connectors / "kacak.py").symlink_to(outside)
    with pytest.raises(ConnectorError, match="bulunamadı"):
        load_connector(connectors, "kacak", {})


def test_module_without_create(connectors):
    _write(connectors, "bos", "x = 1")
    with pytest.raises(ConnectorError, match="create"):
        load_connector(connectors, "bos", {})


def test_module_with_import_error_does_not_leak_message(connectors):
    _write(connectors, "bozuk", "raise RuntimeError('parola=gizli123')")
    with pytest.raises(ConnectorError) as exc:
        load_connector(connectors, "bozuk", {})
    assert "gizli123" not in str(exc.value) and "RuntimeError" in str(exc.value)


def test_create_failure_does_not_leak_message(connectors):
    _write(connectors, "kurulamaz", "def create(o):\n    raise ValueError('host=10.0.0.1 parola=gizli123')\n")
    with pytest.raises(ConnectorError) as exc:
        load_connector(connectors, "kurulamaz", {})
    assert "gizli123" not in str(exc.value)


def test_object_without_methods(connectors):
    _write(connectors, "yarim", "def create(o):\n    return object()\n")
    with pytest.raises(ConnectorError, match="products"):
        load_connector(connectors, "yarim", {})


# --- okuma ---------------------------------------------------------------------------------------

def test_example_connector_reads_products_and_stock(connectors, program):
    c = load_connector(connectors, "ornek_stok", {"veritabani": str(program)})
    csv = read_products(c, list(PROFILE.catalog_columns())).decode("utf-8")
    assert csv.splitlines()[0].split(",")[0] == "kod"
    assert "V-0210" in csv
    stock = read_stock(c)
    assert stock["V-0210"] == 4500.0       # eldeki 5000 - rezerve 500 (merkez 3500-500 + şube 1500)
    assert stock["V-0420"] == 0.0


def test_stock_errors_do_not_leak_message(connectors):
    _write(connectors, "patlar", "class C:\n    def stock(self):\n        raise OSError('sifre=gizli123')\n\ndef create(o):\n    return C()\n")
    c = load_connector(connectors, "patlar", {})
    with pytest.raises(ConnectorError) as exc:
        read_stock(c)
    assert "gizli123" not in str(exc.value) and "OSError" in str(exc.value)


def test_call_timeout(connectors):
    _write(connectors, "takilir", "import time\nclass C:\n    def stock(self):\n        time.sleep(2)\n        return {}\n\ndef create(o):\n    return C()\n")
    c = load_connector(connectors, "takilir", {})
    with pytest.raises(ConnectorError, match="zaman aşımı"):
        _call(c.stock, "stok okuma", timeout=0.05)


def test_product_row_limit(connectors, monkeypatch):
    monkeypatch.setattr("posta.connector.MAX_DB_ROWS", 3)
    _write(connectors, "cok", "class C:\n    def products(self):\n        return ({'kod': str(i)} for i in range(10))\n\ndef create(o):\n    return C()\n")
    c = load_connector(connectors, "cok", {})
    with pytest.raises(ConnectorError):
        read_products(c, ["kod"])


def test_connector_without_stock_cannot_be_read_for_stock(connectors):
    _write(connectors, "sadeceurun", "class C:\n    def products(self):\n        return []\n\ndef create(o):\n    return C()\n")
    with pytest.raises(ConnectorError, match="stok vermiyor"):
        read_stock(load_connector(connectors, "sadeceurun", {}))


# --- ayar ----------------------------------------------------------------------------------------

def test_config_roundtrip_and_validation():
    c = ConnectorConfig.parse({"name": "ornek_stok", "options": {"veritabani": "/x.db"}, "stock_every": 2})
    assert ConnectorConfig.parse(c.dump()) == c
    for bad in (
        {"name": "../x"}, {"name": "a", "options": {"BÜYÜK": "x"}}, {"name": "a", "options": {"k": "x" * 501}},
        {"name": "a", "products_every": 5}, {"name": "a", "stock_every": 20000},
        {"name": "a", "stock_every": 10, "stock_max_age": 5},
    ):
        with pytest.raises(ValueError):
            ConnectorConfig.parse(bad)


# --- servis --------------------------------------------------------------------------------------

@pytest.fixture()
def service(connectors, program):
    conn = connect()
    settings = SettingsStore(conn, generate_master_key())
    catalog = ManagedCatalog(PROFILE, conn)
    stock = StockStore(conn)
    svc = ConnectorService(settings, CatalogSync(catalog), stock, connectors, list(PROFILE.catalog_columns()))
    svc.set_config(ConnectorConfig.parse({"name": "ornek_stok", "options": {"veritabani": str(program)}, "auto_apply": True}))
    return svc, catalog, stock, conn


def test_run_stock_fills_stock_layer(service):
    svc, _catalog, stock, _ = service
    status, note = svc.run_stock(T0)
    assert status == "uygulandi" and "9 ürün" in note
    assert stock.levels()["V-0210"] == 4500.0 and stock.synced_at() == T0
    assert svc.state()["stock"]["status"] == "uygulandi"


def test_run_products_goes_through_catalog_gate(service):
    svc, catalog, _stock, _ = service
    result = svc.run_products(T0)
    assert result.status == "uygulandi", result.note
    codes = [i.code for i in catalog.search({})]
    assert "V-0210" in codes and len(codes) == 9


def test_all_zero_stock_is_accepted_on_small_catalog(service, program):
    svc, _catalog, stock, _ = service
    svc.run_stock(T0)
    import sqlite3
    db = sqlite3.connect(program)
    db.execute("UPDATE depo_stok SET eldeki = 0")
    db.commit(); db.close()
    status, _ = svc.run_stock(T0 + timedelta(minutes=5))   # 9 ürün: ani düşüş koruması devreye girmez
    assert status == "uygulandi" and set(stock.levels().values()) == {0.0}


def test_sudden_drop_is_rejected_and_reported(connectors, tmp_path):
    state = tmp_path / "durum.txt"
    state.write_text("tam")
    _write(connectors, "oynak", (
        "from pathlib import Path\n"
        "class C:\n"
        "    def stock(self):\n"
        f"        full = Path({str(state)!r}).read_text() == 'tam'\n"
        "        return {f'P{i}': (5 if full or i < 3 else 0) for i in range(20)}\n"
        "def create(o):\n    return C()\n"))
    conn = connect()
    settings = SettingsStore(conn, generate_master_key())
    stock = StockStore(conn)
    svc = ConnectorService(settings, CatalogSync(ManagedCatalog(PROFILE, conn)), stock, connectors, ["kod"])
    svc.set_config(ConnectorConfig.parse({"name": "oynak"}))
    assert svc.run_stock(T0)[0] == "uygulandi"
    state.write_text("bozuk")
    status, note = svc.run_stock(T0 + timedelta(minutes=5))
    assert status == "hata" and "düştü" in note
    assert stock.levels()["P10"] == 5.0 and stock.synced_at() == T0


def test_connector_failure_leaves_stock_to_age_out(service, program):
    svc, _catalog, stock, _ = service
    svc.run_stock(T0)
    program.unlink()
    status, note = svc.run_stock(T0 + timedelta(minutes=5))
    assert status == "hata" and "stok okuma" in note
    assert stock.synced_at() == T0           # başarısız çekme "taze" saymaz
    assert svc.state()["stock"]["status"] == "hata"


def test_unconfigured_service(connectors):
    conn = connect()
    settings = SettingsStore(conn, generate_master_key())
    svc = ConnectorService(settings, CatalogSync(ManagedCatalog(PROFILE, conn)), StockStore(conn), connectors, ["kod"])
    assert svc.config() is None
    assert svc.run_stock(T0)[0] == "hata"
    svc.run_if_due(T0)  # sessizce çıkar


def test_run_if_due_schedules_separately(service):
    svc, _catalog, stock, _ = service
    svc.run_if_due(T0)
    assert stock.synced_at() == T0 and svc.state()["products"]["status"] == "uygulandi"
    svc.run_if_due(T0 + timedelta(minutes=3))       # stok aralığı (5) dolmadı
    assert stock.synced_at() == T0
    svc.run_if_due(T0 + timedelta(minutes=6))       # stok doldu, ürün (60) dolmadı
    assert stock.synced_at() == T0 + timedelta(minutes=6)
    assert svc.state()["products"]["at"] == int(T0.timestamp())
    svc.run_if_due(T0 + timedelta(minutes=61))
    assert svc.state()["products"]["at"] == int((T0 + timedelta(minutes=61)).timestamp())


def test_missing_connector_file_is_recorded(service, connectors):
    svc, *_ = service
    (connectors / "ornek_stok.py").unlink()
    svc.run_if_due(T0)
    assert svc.state()["load"]["status"] == "hata"


def test_state_is_json_without_secrets(service):
    svc, *_ = service
    svc.run_stock(T0)
    raw = svc.settings.get("connector_state")
    assert "veritabani" not in raw and json.loads(raw)
