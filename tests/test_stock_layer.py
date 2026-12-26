from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from posta.catalog_source import CatalogSource, SqliteCatalog
from posta.db import connect
from posta.profile import load_profile
from posta.stock_layer import StockOverlay, StockRejected, StockStore

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def base():
    return SqliteCatalog.from_profile(load_profile(ROOT / "profiles" / "vida.yaml"))


@pytest.fixture()
def store():
    return StockStore(connect())


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def overlay(base, store, clock, minutes=15):
    return StockOverlay(base, store, max_age_minutes=minutes, clock=clock)


def test_implements_protocol(base, store):
    s: CatalogSource = overlay(base, store, Clock(T0))
    assert s.version


def test_never_synced_means_stock_unknown(base, store):
    o = overlay(base, store, Clock(T0))
    assert o.stock_stale() is True
    assert all(i.stock is None for i in o.search({}))


def test_fresh_stock_overrides_catalog_value(base, store):
    store.replace({"V-0210": 7, "V-0212": 0}, T0)
    o = overlay(base, store, Clock(T0 + timedelta(minutes=5)))
    by = {i.code: i.stock for i in o.search({})}
    assert o.stock_stale() is False
    assert by["V-0210"] == 7.0
    assert by["V-0212"] == 0.0
    assert by["V-0310"] is None  # katmanda kaydı olmayan ürün: bilinmiyor


def test_stale_stock_is_not_given(base, store):
    store.replace({"V-0210": 7}, T0)
    o = overlay(base, store, Clock(T0 + timedelta(minutes=16)))
    assert o.stock_stale() is True
    assert all(i.stock is None for i in o.search({}))


def test_exact_threshold_is_still_fresh(base, store):
    store.replace({"V-0210": 7}, T0)
    assert overlay(base, store, Clock(T0 + timedelta(minutes=15))).stock_stale() is False


def test_version_changes_with_sync_and_staleness(base, store):
    clock = Clock(T0)
    o = overlay(base, store, clock)
    v_none = o.version
    store.replace({"V-0210": 1}, T0)
    v_fresh = o.version
    clock.now = T0 + timedelta(minutes=20)
    v_old = o.version
    store.replace({"V-0210": 2}, T0 + timedelta(minutes=20))
    assert len({v_none, v_fresh, v_old, o.version}) == 4


def test_search_criteria_still_apply(base, store):
    store.replace({"C-0620": 3}, T0)
    o = overlay(base, store, Clock(T0))
    assert [i.code for i in o.search({"tur": "civata"})] == ["C-0620", "C-0825"]


def test_other_catalog_members_pass_through(base, store):
    o = overlay(base, store, Clock(T0))
    assert len(o.all_items()) == len(base.all_items())


@pytest.mark.parametrize("bad", [{"A": -1}, {"A": float("nan")}, {"A": float("inf")}, {"A": "5"}, {"A": True}, {"": 1}, {"A": 2e9}])
def test_bad_values_rejected_and_previous_kept(store, bad):
    store.replace({"X": 4}, T0)
    with pytest.raises(StockRejected):
        store.replace(bad, T0 + timedelta(minutes=1))
    assert store.levels() == {"X": 4.0}
    assert store.synced_at() == T0


def test_sudden_drop_in_stocked_items_is_rejected(store):
    store.replace({f"P{i}": 5 for i in range(20)}, T0)
    with pytest.raises(StockRejected):
        store.replace({f"P{i}": (5 if i < 5 else 0) for i in range(20)}, T0 + timedelta(minutes=1))
    assert len(store.levels()) == 20 and store.levels()["P10"] == 5.0
    assert store.synced_at() == T0  # reddedilen senkron "taze" saymaz


def test_small_catalog_drop_is_allowed(store):
    store.replace({f"P{i}": 5 for i in range(5)}, T0)
    store.replace({f"P{i}": 0 for i in range(5)}, T0 + timedelta(minutes=1))
    assert set(store.levels().values()) == {0.0}


def test_replace_removes_codes_not_in_new_sync(store):
    store.replace({"A": 1, "B": 2}, T0)
    store.replace({"A": 3}, T0 + timedelta(minutes=1))
    assert store.levels() == {"A": 3.0}


def test_clear_makes_stock_unknown_again(base, store):
    store.replace({"V-0210": 7}, T0)
    store.clear()
    assert overlay(base, store, Clock(T0)).stock_stale() is True


def test_invalid_max_age(base, store):
    with pytest.raises(ValueError):
        overlay(base, store, Clock(T0), minutes=0)
