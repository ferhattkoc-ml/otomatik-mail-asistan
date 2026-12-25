from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from posta.db import connect
from posta.model_client import BudgetExceeded, CallRecord, MeteredClient, ModelRequest, ModelResponse, Pricing
from posta.stats import OutcomeLog, PriceTable, SqliteUsageLog

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def call(model="m1", layer="anlama", i=1000, o=100, cached=0, at=T0):
    return CallRecord(at, layer, model, i, o, cached, None)


def test_usage_survives_new_instance_and_cost_uses_price_table():
    conn = connect()
    log = SqliteUsageLog(conn)
    log.add(call(i=1_000_000, o=500_000))
    again = SqliteUsageLog(conn)  # yeni süreç gibi
    t = again.totals()
    assert (t.calls, t.input_tokens, t.output_tokens, t.cost, t.unpriced_calls) == (1, 1_000_000, 500_000, 0, 1)
    again.prices.set("m1", "3", "15")
    t = again.totals()
    assert t.cost == Decimal("10.5") and t.unpriced_calls == 0  # sonradan girilen fiyat geçmişe de uygulanır


def test_cached_tokens_use_cached_rate():
    log = SqliteUsageLog(connect())
    log.prices.set("m1", "10", "20", "1")
    log.add(call(i=1_000_000, o=0, cached=500_000))
    assert log.totals().cost == Decimal("5.5")


def test_breakdowns_by_layer_model_day():
    log = SqliteUsageLog(connect())
    log.prices.set("m1", "1", "1")
    log.add(call(layer="anlama", at=T0))
    log.add(call(layer="cila", model="m2", at=T0 - timedelta(days=1)))
    since = T0 - timedelta(days=3)
    assert set(log.breakdown(since, "layer")) == {"anlama", "cila"}
    assert log.breakdown(since, "model")["m2"].unpriced_calls == 1
    assert list(log.breakdown(since, "day")) == ["2026-12-24", "2026-12-25"]
    assert log.breakdown(T0 + timedelta(days=1), "layer") == {}


def test_metered_client_budget_works_with_sqlite_log():
    class Fake:
        def complete(self, request):
            return ModelResponse("x", "m1", 1_000_000, 0)

    log = SqliteUsageLog(connect())
    log.prices.set("m1", "5", "0")
    client = MeteredClient(Fake(), log, {"m1": Pricing(Decimal(5), Decimal(0))}, daily_budget=Decimal(5),
                           clock=lambda: datetime.now())  # saat dilimsiz yerel saat
    client.complete(ModelRequest("anlama", "s", "u"))
    with pytest.raises(BudgetExceeded):
        client.complete(ModelRequest("anlama", "s", "u"))


@pytest.mark.parametrize("bad", [("", "1", "1"), ("m", "abc", "1"), ("m", "-1", "1"), ("m", "1", ""), ("m", "1", "999999")])
def test_price_validation(bad):
    with pytest.raises(ValueError):
        PriceTable(connect()).set(*bad)


def test_outcome_summary_counts_without_customer_data():
    log = OutcomeLog(connect())
    log.add(T0, result="auto", intent="stok_ozellik", handoff=False, polished=True)
    log.add(T0, result="draft", intent="adet_teklif", handoff=True, reasons=["katalogda eşleşme yok"])
    log.add(T0 - timedelta(days=40), result="auto", intent="fiyat")
    s = log.summary(T0 - timedelta(days=7))
    assert s["total"] == 2 and s["by_result"] == {"auto": 1, "draft": 1} and s["handoff"] == 1 and s["polished"] == 1
    assert s["top_reasons"] == [{"reason": "katalogda eşleşme yok", "count": 1}]
    assert s["daily"] == {"2026-12-25": 2}
