from datetime import date
from decimal import Decimal

import pytest

from posta.conversation import ContactInfo, Conversation, Stage
from posta.query import query_items
from posta.request import RequestStatus, build_request

from test_compose import ITEM, custom, profile, source  # noqa: F401

TODAY = date(2026, 12, 25)
CONTACT = ContactInfo(email="ali@firma.com", name="Ali Yılmaz", phone="+905321234567")


def conv(stage=Stage.REQUEST_READY):
    return Conversation("<a@x>", contact=ContactInfo(**vars(CONTACT)), stage=stage, quote_intent=True)


def build(profile, source, items, stage=Stage.REQUEST_READY, stale=False):  # noqa: F811
    return build_request(profile, conv(stage), query_items(profile, source, items), today=TODAY, catalog_stale=stale)


def test_ready_request_has_lines_and_totals(profile, source):  # noqa: F811
    r = build(profile, source, [{**ITEM, "adet": "200"}])
    assert r.status is RequestStatus.NEW and r.created == TODAY and r.key == "<a@x>"
    (line,) = r.lines
    assert line.code == "V-0316" and line.quantity == Decimal("200") and line.in_stock is True
    assert line.total.amount == Decimal("240.00") and line.resolved
    assert r.grand_total is None  # tek kalemde genel toplam yok, kalem toplamı yeterli
    assert r.contact.email == "ali@firma.com" and r.notes == []


@pytest.mark.parametrize("stage", [s for s in Stage if s is not Stage.REQUEST_READY])
def test_not_ready_gives_none(profile, source, stage):  # noqa: F811
    assert build(profile, source, [{**ITEM, "adet": "5"}], stage=stage) is None


def test_no_items_or_overflow_gives_none(profile, source):  # noqa: F811
    assert build(profile, source, []) is None
    many = [{**ITEM, "adet": "1"}] * 60
    assert build(profile, source, many) is None


def test_contact_is_copied_not_shared(profile, source):  # noqa: F811
    c = conv()
    r = build_request(profile, c, query_items(profile, source, [{**ITEM, "adet": "5"}]), today=TODAY)
    c.contact.name = "Değişti"
    assert r.contact.name == "Ali Yılmaz"


def test_multi_item_grand_total(profile, source):  # noqa: F811
    r = build(profile, source, [{"tur": "vida", "cap_mm": "2", "boy_mm": "10", "adet": "1000"},
                                {"tur": "somun", "cap_mm": "6", "adet": "100"}])
    assert r.grand_total.amount == Decimal("480.00") and r.unresolved == 0


def test_unresolved_item_is_kept_and_blocks_grand_total(profile, source):  # noqa: F811
    r = build(profile, source, [{"tur": "vida", "cap_mm": "2", "boy_mm": "10", "adet": "1000"},
                                {"tur": "vida", "cap_mm": "99", "boy_mm": "99", "adet": "5"}])
    assert r.unresolved == 1 and r.grand_total is None
    bad = r.lines[1]
    assert not bad.resolved and bad.code is None and bad.note and bad.quantity == Decimal("5")
    assert any("çözülmemiş" in n for n in r.notes)


def test_stale_catalog_drops_price_and_stock(profile, source):  # noqa: F811
    r = build(profile, source, [{**ITEM, "adet": "200"}], stale=True)
    line = r.lines[0]
    assert line.code == "V-0316" and line.unit_price is None and line.total is None and line.in_stock is None
    assert r.catalog_stale and any("güncel değil" in n for n in r.notes)


def test_item_without_price_has_no_total(profile, tmp_path):  # noqa: F811
    src = custom(profile, tmp_path, "V-0316,vida,3,16,paslanmaz,300,,TL,haric,20,2026-12-01")
    r = build(profile, src, [{**ITEM, "adet": "200"}])
    assert r.lines[0].unit_price is None and r.lines[0].total is None


def test_as_dict_uses_customer_formatting(profile, source):  # noqa: F811
    d = build(profile, source, [{**ITEM, "adet": "200"}]).as_dict()
    line = d["lines"][0]
    assert line["total"] == "240,00 TL + %20 KDV" and line["unit_price"] == "1,20 TL + %20 KDV"
    assert line["quantity"] == "200" and d["status"] == "yeni" and d["contact"]["name"] == "Ali Yılmaz"
