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


# --- elle ekleme, başlık toleransı, başka sektör ---------------------------------------


NEW = {"kod": "V-0599", "tur": "vida", "cap_mm": "5", "boy_mm": "99", "malzeme": "çelik", "stok": "250",
       "birim_fiyat": "1,25", "para_birimi": "TL", "kdv_durumu": "haric", "kdv_orani": "20"}


def test_add_item_creates_new_version_and_is_searchable(m):
    item, warnings = m.add_item(NEW, actor="ali", now=T0, today=TODAY)
    assert item.code == "V-0599" and str(item.price.amount) == "1.25" and item.stock == 250 and item.updated == TODAY
    assert warnings == [] and m.active_id == 2 and len(m.items()) == 10
    assert m.versions()[0].note == "V-0599 eklendi" and m.search({"boy_mm": 99.0})[0].code == "V-0599"
    m.rollback(1, "ali", T0)
    assert len(m.items()) == 9  # geri alınabilir


@pytest.mark.parametrize("change,message", [
    ({"kod": ""}, "boş"),
    ({"kod": "v-0210"}, "zaten var"),
    ({"cap_mm": ""}, "boş olamaz"),
    ({"cap_mm": "abc"}, "sayı"),
    ({"stok": "-3"}, "negatif"),
    ({"birim_fiyat": "1.250"}, "belirsiz"),
    ({"para_birimi": ""}, "para birimi"),
    ({"kdv_durumu": ""}, "para birimi"),
])
def test_add_item_rejects_bad_input(m, change, message):
    with pytest.raises(CatalogUpdateError, match=message):
        m.add_item({**NEW, **change}, actor="ali", now=T0, today=TODAY)
    assert m.active_id == 1


def test_add_item_warns_when_text_value_is_not_in_profile_dictionary(m):
    _, warnings = m.add_item({**NEW, "tur": "rondela"}, actor="ali", now=T0, today=TODAY)
    assert len(warnings) == 1 and "sözlüğünde yok" in warnings[0]


def test_csv_headers_tolerate_case_turkish_letters_and_spaces(m):
    text = SAMPLE.decode("utf-8").replace("kod,tur,cap_mm,boy_mm,malzeme,stok,birim_fiyat,para_birimi,kdv_durumu,kdv_orani,guncelleme",
                                          "KOD,Tür,Cap MM,boy-mm,Malzeme,Stok,Birim Fiyat,Para Birimi,KDV Durumu,KDV Oranı,Güncelleme", 1)
    report = m.preview(text.encode("utf-8"), "ali", T0)
    assert report["error_count"] == 0 and report["item_count"] == 9


def test_template_and_columns_follow_profile(m):
    assert m.template_csv().decode().strip() == "kod,tur,cap_mm,boy_mm,malzeme,stok,birim_fiyat,para_birimi,kdv_durumu,kdv_orani,guncelleme"
    kinds = [c["kind"] for c in m.columns()]
    assert kinds[0] == "code" and {"stock", "price", "currency", "vat_status", "vat_rate"} <= set(kinds)


def test_automotive_profile_loads_and_accepts_egea_part():
    car = ManagedCatalog(load_profile(ROOT / "profiles" / "oto_yedek_parca.yaml"), connect())
    assert len(car.items()) == 6 and car.search({"model": "egea", "parca": "Rüzgarlık"})[0].code == "EGE-RZG-01"
    item, warnings = car.add_item({"kod": "EGE-SPR-01", "marka": "Fiat", "model": "Egea", "parca": "spoyler", "stok": "4",
                                   "birim_fiyat": "2.350,00", "para_birimi": "TL", "kdv_durumu": "dahil", "kdv_orani": "20"},
                                  actor="ali", now=T0, today=TODAY)
    assert warnings == [] and [i.code for i in car.search({"model": "Egea", "parca": "spoyler"})] == ["EGE-SPR-01"]
    assert [c["name"] for c in car.columns()][:4] == ["kod", "marka", "model", "parca"]


def test_bulk_edit_is_one_version_and_changes_only_the_listed_items(m):
    pairs = m.edit_items([("V-0210", None, "0,60"), ("V-0212", "0", None)], actor="ali", now=T0, today=TODAY, note="zam")
    assert m.active_id == 2 and len(m.versions()) == 2 and m.versions()[0].note == "zam"
    (o1, n1), (o2, n2) = pairs
    assert str(n1.price.amount) == "0.6" or str(n1.price.amount) == "0.60"
    assert o1.stock == n1.stock == 5000 and n2.stock == 0 and o2.stock == 1200
    assert next(i for i in m.items() if i.code == "V-0310").stock == 8000  # listede olmayan değişmedi


def test_bulk_edit_is_all_or_nothing(m):
    with pytest.raises(CatalogUpdateError, match="YOK"):
        m.edit_items([("V-0210", "1", None), ("YOK", "1", None)], actor="ali", now=T0, today=TODAY, note="x")
    with pytest.raises(CatalogUpdateError):
        m.edit_items([("V-0210", "1", None), ("V-0212", "abc", None)], actor="ali", now=T0, today=TODAY, note="x")
    with pytest.raises(CatalogUpdateError, match="birden çok"):
        m.edit_items([("V-0210", "1", None), ("V-0210", "2", None)], actor="ali", now=T0, today=TODAY, note="x")
    assert m.active_id == 1 and next(i for i in m.items() if i.code == "V-0210").stock == 5000
