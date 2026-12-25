from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from posta.catalog_manager import CatalogUpdateError, ManagedCatalog
from posta.db import connect
from posta.profile import load_profile

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 25)
SAMPLE = (ROOT / "data" / "ornek" / "vida_katalog.csv").read_bytes()


@pytest.fixture
def m():
    return ManagedCatalog(load_profile(ROOT / "profiles" / "vida.yaml"), connect())


def _csv(edit=lambda t: t) -> bytes:
    return edit(SAMPLE.decode("utf-8")).encode("utf-8")


def test_seeded_from_profile_file(m):
    assert m.active_id == 1 and len(m.items()) == 9 and m.versions()[0].actor == "kurulum"


def test_preview_reports_diff_and_does_not_activate(m):
    report = m.preview(_csv(lambda t: t.replace("V-0210,vida,2,10,çelik,5000,\"0,45\"", "V-0210,vida,2,10,çelik,4000,\"0,55\"")),
                       "ali", T0)
    assert report["diff"]["price_changed"] == 1 and report["diff"]["stock_changed"] == 1
    assert report["error_count"] == 0 and m.active_id == 1


def test_apply_swaps_atomically_and_changes_version(m):
    before = m.version
    report = m.preview(_csv(lambda t: t.replace('"0,45"', '"0,60"', 1)), "ali", T0)
    vid = m.apply_pending(report["fingerprint"], "ali", T0)
    assert m.active_id == vid == 2 and m.version != before
    item = next(i for i in m.items() if i.code == "V-0210")
    assert str(item.price.amount) == "0.60"
    assert m.conn.execute("SELECT COUNT(*) FROM catalog_pending").fetchone()[0] == 0


def test_rows_with_errors_need_explicit_acceptance(m):
    bad = _csv(lambda t: t + "V-9999,vida,x,10,çelik,10,\"1,0\",TL,haric,20,2026-12-01\n")
    report = m.preview(bad, "ali", T0)
    assert report["error_count"] == 1 and "satır" in report["errors"][0]
    with pytest.raises(CatalogUpdateError, match="onaylamadan"):
        m.apply_pending(report["fingerprint"], "ali", T0)
    m.apply_pending(report["fingerprint"], "ali", T0, accept_errors=True)
    assert len(m.items()) == 9  # hatalı satır atlandı


def test_file_level_errors_are_rejected_at_preview(m):
    for data in (b"", b"kod,tur\nV-1,vida\n"):
        with pytest.raises(CatalogUpdateError):
            m.preview(data, "ali", T0)
    with pytest.raises(CatalogUpdateError, match="çok büyük"):
        m.preview(b"x" * (6 * 1024 * 1024), "ali", T0)
    assert m.active_id == 1


def test_apply_needs_matching_pending_upload(m):
    with pytest.raises(CatalogUpdateError, match="bekleyen yükleme yok"):
        m.apply_pending("abc", "ali", T0)
    m.preview(SAMPLE, "ali", T0)
    with pytest.raises(CatalogUpdateError, match="değişmiş"):
        m.apply_pending("baska", "ali", T0)


def test_rollback_restores_previous_version(m):
    report = m.preview(_csv(lambda t: t.replace('"0,45"', '"0,60"', 1)), "ali", T0)
    m.apply_pending(report["fingerprint"], "ali", T0)
    m.rollback(1, "ali", T0)
    assert str(next(i for i in m.items() if i.code == "V-0210").price.amount) == "0.45"
    with pytest.raises(CatalogUpdateError):
        m.rollback(99, "ali", T0)


def test_second_process_sees_changes_through_database(m):
    other = ManagedCatalog(m.profile, m.conn)
    report = m.preview(_csv(lambda t: t.replace('"0,45"', '"0,60"', 1)), "ali", T0)
    m.apply_pending(report["fingerprint"], "ali", T0)
    assert other.active_id == 2 and other.version == m.version


def test_maintenance_mode_makes_catalog_stale(m):
    day = date(2026, 12, 2)
    assert not m.is_stale(day, 30)
    m.set_maintenance(True)
    assert m.is_stale(day, 30) and "guncelleniyor" in m.version
    m.set_maintenance(False)
    assert not m.is_stale(day, 30)


def test_marking_checked_clears_stale_warning_and_changes_version(m):
    late = date(2027, 3, 1)
    assert m.is_stale(late, 30)
    before = m.version
    m.mark_checked(late)
    assert not m.is_stale(late, 30) and m.version != before and m.updated_at == late


def test_edit_item_creates_version_and_updates_date(m):
    old, new = m.edit_item("V-0210", stock="4000", price="0,55", actor="ali", now=T0, today=TODAY)
    assert old.stock == 5000 and new.stock == 4000 and str(new.price.amount) == "0.55" and new.updated == TODAY
    assert m.active_id == 2 and "V-0210 düzenlendi" in m.versions()[0].note
    # diğer kayıtlar değişmedi
    assert next(i for i in m.items() if i.code == "V-0212").stock == 1200


@pytest.mark.parametrize("stock,price", [("-1", None), ("abc", None), (None, "-2"), (None, "1,23456"), (None, "")])
def test_edit_rejects_bad_numbers(m, stock, price):
    with pytest.raises(CatalogUpdateError):
        m.edit_item("V-0210", stock=stock, price=price, actor="ali", now=T0, today=TODAY)
    assert m.active_id == 1


def test_edit_unknown_code(m):
    with pytest.raises(CatalogUpdateError, match="bulunamadı"):
        m.edit_item("YOK", stock="1", price=None, actor="ali", now=T0, today=TODAY)


def test_three_decimal_price_is_written_unambiguously(m):
    _, new = m.edit_item("V-0210", stock=None, price="0,125", actor="ali", now=T0, today=TODAY)
    assert str(new.price.amount) == "0.1250"
