from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from posta.model_client import (
    BudgetExceeded,
    MeteredClient,
    ModelRequest,
    ModelResponse,
    Pricing,
    RecordingClient,
    ReplayClient,
    ReplayMiss,
    UsageLog,
    request_key,
)

REQ = ModelRequest(layer="anlama", system="sistem", user="2 mm vida var mı?")
PRICE = Pricing(Decimal("1"), Decimal("5"), Decimal("0.1"))


def resp(model="kucuk", i=1000, o=100, cached=0, text="{}"):
    return ModelResponse(text=text, model=model, input_tokens=i, output_tokens=o, cached_input_tokens=cached)


class Stub:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    def complete(self, request):
        self.calls += 1
        return self.responses.pop(0)


# --- fiyat ---------------------------------------------------------------


def test_cost_plain():
    # 1000 giriş * 1 + 100 çıkış * 5 = 1500 / 1e6
    assert PRICE.cost(resp()) == Decimal("1500") / Decimal(1_000_000)


def test_cost_cached_input_is_discounted():
    # 400 taze * 1 + 600 önbellek * 0.1 + 100 * 5 = 400 + 60 + 500
    assert PRICE.cost(resp(cached=600)) == Decimal("960") / Decimal(1_000_000)


def test_cost_without_cache_rate_uses_full_input_price():
    p = Pricing(Decimal("1"), Decimal("5"))
    assert p.cost(resp(cached=600)) == p.cost(resp(cached=0))


def test_cached_tokens_never_exceed_input():
    assert PRICE.cost(resp(i=100, o=0, cached=999)) == Decimal("10") / Decimal(1_000_000)


# --- ölçüm ---------------------------------------------------------------


def make_metered(stub, **kw):
    log = UsageLog()
    return MeteredClient(stub, log, {"kucuk": PRICE}, **kw), log


def test_metered_logs_each_call_with_layer_and_cost():
    client, log = make_metered(Stub(resp(), resp(o=200)))
    client.complete(REQ)
    client.complete(ModelRequest("cila", "s", "u"))
    totals = log.totals()
    assert totals.calls == 2
    assert totals.input_tokens == 2000
    assert totals.output_tokens == 300
    assert totals.cost == Decimal("1500") / Decimal(10**6) + Decimal("2000") / Decimal(10**6)
    by = log.by_layer()
    assert set(by) == {"anlama", "cila"}
    assert by["anlama"].calls == 1


def test_unknown_model_is_not_priced_as_zero():
    client, log = make_metered(Stub(resp(model="bilinmeyen")))
    client.complete(REQ)
    t = log.totals()
    assert t.calls == 1 and t.unpriced_calls == 1
    assert t.cost == Decimal(0)
    assert log.records[0].cost is None


def test_daily_budget_blocks_before_calling_model():
    now = datetime(2026, 12, 25, 10, 0)
    stub = Stub(resp(i=1_000_000, o=0), resp())
    client, log = make_metered(stub, daily_budget=Decimal("1"), clock=lambda: now)
    client.complete(REQ)  # maliyet tam 1
    with pytest.raises(BudgetExceeded):
        client.complete(REQ)
    assert stub.calls == 1  # ikinci çağrı modele gitmedi


def test_daily_budget_resets_next_day():
    clock = {"now": datetime(2026, 12, 25, 10, 0)}
    stub = Stub(resp(i=1_000_000, o=0), resp())
    client, _ = make_metered(stub, daily_budget=Decimal("1"), clock=lambda: clock["now"])
    client.complete(REQ)
    clock["now"] += timedelta(days=1)
    client.complete(REQ)
    assert stub.calls == 2


def test_no_budget_means_no_limit():
    client, _ = make_metered(Stub(*[resp(i=10**9) for _ in range(3)]))
    for _ in range(3):
        client.complete(REQ)


# --- kayıt ve oynatma ----------------------------------------------------


def test_request_key_depends_on_all_fields():
    keys = {
        request_key(REQ),
        request_key(ModelRequest("cila", "sistem", REQ.user)),
        request_key(ModelRequest("anlama", "baska", REQ.user)),
        request_key(ModelRequest("anlama", "sistem", "baska")),
    }
    assert len(keys) == 4
    assert request_key(REQ) == request_key(ModelRequest("anlama", "sistem", REQ.user, max_output_tokens=9))


def test_record_then_replay_roundtrip(tmp_path):
    path = tmp_path / "kayit" / "yanit.jsonl"
    recorded = resp(text='{"niyet": "stok"}', cached=300)
    RecordingClient(Stub(recorded), path).complete(REQ)
    replay = ReplayClient.from_file(path)
    assert replay.complete(REQ) == recorded


def test_recording_does_not_store_request_text(tmp_path):
    path = tmp_path / "y.jsonl"
    RecordingClient(Stub(resp()), path).complete(REQ)
    content = path.read_text(encoding="utf-8")
    assert "2 mm vida" not in content and "sistem" not in content


def test_recording_appends(tmp_path):
    path = tmp_path / "y.jsonl"
    rec = RecordingClient(Stub(resp(text="a"), resp(text="b")), path)
    rec.complete(REQ)
    rec.complete(ModelRequest("anlama", "sistem", "baska"))
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2


def test_replay_miss_raises_instead_of_inventing(tmp_path):
    path = tmp_path / "y.jsonl"
    RecordingClient(Stub(resp()), path).complete(REQ)
    with pytest.raises(ReplayMiss):
        ReplayClient.from_file(path).complete(ModelRequest("anlama", "sistem", "kayıtta olmayan"))


def test_replay_in_memory():
    replay = ReplayClient()
    replay.add(REQ, resp(text="x"))
    assert replay.complete(REQ).text == "x"


def test_replay_rejects_corrupt_file(tmp_path):
    path = tmp_path / "y.jsonl"
    path.write_text('{"key": "a"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="1. satır"):
        ReplayClient.from_file(path)


def test_replay_skips_blank_lines(tmp_path):
    path = tmp_path / "y.jsonl"
    RecordingClient(Stub(resp()), path).complete(REQ)
    path.write_text(path.read_text(encoding="utf-8") + "\n\n", encoding="utf-8")
    assert ReplayClient.from_file(path).complete(REQ).model == "kucuk"


def test_metered_over_replay_costs_nothing_extra_and_logs(tmp_path):
    replay = ReplayClient()
    replay.add(REQ, resp())
    client, log = make_metered(replay)
    client.complete(REQ)
    assert log.totals().calls == 1
