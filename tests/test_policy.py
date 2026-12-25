from datetime import datetime, timedelta, timezone

import pytest

from posta.db import connect
from posta.limits import RateLimiter, RateLimits, RateRule
from posta.model_client import BudgetExceeded
from posta.policy import (
    AutoSendSettings, FailureAction, RetryPolicy, SendAction, classify_failure, decide_send,
)
from posta.providers import ProviderError
from posta.understanding import Intent

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


# --- yeniden deneme -----------------------------------------------------


def test_retryable_provider_error_retries_with_backoff():
    d = classify_failure(ProviderError("x", status=503, retryable=True), 1, T0)
    assert d.action is FailureAction.RETRY and d.retry_at == T0 + timedelta(seconds=60)
    assert classify_failure(ProviderError("x", retryable=True), 2, T0).retry_at == T0 + timedelta(seconds=300)
    assert classify_failure(ProviderError("x", retryable=True), 9, T0).retry_at == T0 + timedelta(seconds=900)


def test_budget_exceeded_hands_off_without_retry():
    d = classify_failure(BudgetExceeded(), 1, T0)
    assert d.action is FailureAction.HANDOFF and d.retry_at is None and "bütçe" in d.reason


def test_permanent_provider_error_hands_off():
    d = classify_failure(ProviderError("401", status=401, retryable=False), 1, T0)
    assert d.action is FailureAction.HANDOFF and d.retry_at is None


def test_unexpected_error_hands_off_and_names_type_only():
    d = classify_failure(ValueError("müşteri@x.com gizli"), 1, T0)
    assert d.action is FailureAction.HANDOFF and "ValueError" in d.reason and "gizli" not in d.reason


@pytest.mark.parametrize("bad", [(), (0,), (60, -1)])
def test_retry_policy_validates(bad):
    with pytest.raises(ValueError):
        RetryPolicy(bad)


# --- otomatik gönderim --------------------------------------------------


def send(**kw):
    args = dict(intent=Intent.STOCK_OR_SPEC, waited_seconds=10)
    args.update(kw)
    return decide_send(kw.pop("settings", AutoSendSettings()), **{k: v for k, v in args.items() if k != "settings"})


def test_default_sends_with_delay():
    d = send()
    assert d.action is SendAction.SEND and d.delay_seconds == 180 and d.reasons == []


def test_disabled_goes_to_draft():
    d = decide_send(AutoSendSettings(enabled=False), intent=Intent.PRICE, waited_seconds=0)
    assert d.action is SendAction.DRAFT and d.delay_seconds == 0 and "kapalı" in d.reasons[0]


@pytest.mark.parametrize("intent", [Intent.COMPLAINT, Intent.OTHER, None])
def test_unlisted_or_unknown_intent_goes_to_draft(intent):
    assert send(intent=intent).action is SendAction.DRAFT


def test_long_waiting_mail_goes_to_draft():
    assert send(waited_seconds=2 * 3600).action is SendAction.SEND
    d = send(waited_seconds=2 * 3600 + 1)
    assert d.action is SendAction.DRAFT and "uzun süre" in d.reasons[0]


def test_limits_go_to_draft_and_all_reasons_listed():
    d = send(sender_allowed=False, daily_cap_ok=False, waited_seconds=99999)
    assert d.action is SendAction.DRAFT and len(d.reasons) == 3


@pytest.mark.parametrize("value,enabled", [("0", False), ("false", False), (" Kapalı ", False),
                                           ("1", True), ("", True), ("evet", True)])
def test_env_switch(value, enabled):
    env = {"POSTA_OTOMATIK_GONDERIM": value} if value != "" else {}
    assert AutoSendSettings.from_env(env).enabled is enabled


def test_custom_intent_allowlist():
    s = AutoSendSettings(intents=frozenset({Intent.PRICE}))
    assert decide_send(s, intent=Intent.PRICE, waited_seconds=0).action is SendAction.SEND
    assert decide_send(s, intent=Intent.STOCK_OR_SPEC, waited_seconds=0).action is SendAction.DRAFT


# --- hız sınırı ---------------------------------------------------------


def limiter(**kw):
    return RateLimiter(connect(), RateLimits(**kw))


def test_sender_limit_blocks_after_n_and_counts_blocked():
    rl = limiter(per_sender=RateRule(3, 3600))
    assert [rl.check_incoming("A@x.com", T0).allowed for _ in range(3)] == [True] * 3
    v = rl.check_incoming("a@x.com", T0)  # büyük/küçük harf aynı kişi
    assert not v.allowed and "gönderen" in v.reason


def test_window_expires():
    rl = limiter(per_sender=RateRule(1, 60))
    assert rl.check_incoming("a@x.com", T0).allowed
    assert not rl.check_incoming("a@x.com", T0 + timedelta(seconds=30)).allowed
    assert rl.check_incoming("a@x.com", T0 + timedelta(seconds=200)).allowed


def test_domain_limit_across_senders():
    rl = limiter(per_sender=RateRule(10, 3600), per_domain=RateRule(2, 3600))
    assert rl.check_incoming("a@x.com", T0).allowed and rl.check_incoming("b@x.com", T0).allowed
    v = rl.check_incoming("c@x.com", T0)
    assert not v.allowed and "alan adı" in v.reason
    assert rl.check_incoming("d@y.com", T0).allowed


def test_daily_auto_send_cap():
    rl = limiter(daily_auto_sends=2)
    assert rl.try_reserve_auto_send("a@x.com", T0).allowed and rl.try_reserve_auto_send("b@x.com", T0).allowed
    v = rl.try_reserve_auto_send("c@x.com", T0)
    assert not v.allowed and "tavan" in v.reason and rl.auto_sends_today(T0) == 2
    assert rl.try_reserve_auto_send("c@x.com", T0 + timedelta(hours=25)).allowed


def test_limits_persist_in_file_db(tmp_path):
    path = tmp_path / "l.db"
    RateLimiter(connect(path), RateLimits(per_sender=RateRule(1, 3600))).check_incoming("a@x.com", T0)
    assert not RateLimiter(connect(path), RateLimits(per_sender=RateRule(1, 3600))).check_incoming("a@x.com", T0).allowed


def test_purge_old_events():
    rl = limiter()
    rl.check_incoming("a@x.com", T0)
    assert rl.purge(T0 + timedelta(days=1)) == 1


def test_invalid_rules():
    with pytest.raises(ValueError):
        RateRule(0, 60)
    with pytest.raises(ValueError):
        RateLimits(daily_auto_sends=0)
