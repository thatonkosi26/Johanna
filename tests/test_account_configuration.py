"""Dynamic account configuration and multi-currency support (USC first, ZAR by fixture).

The broker is authoritative for account facts; user values are labelled; conflicts and stale
reads are visible and blocking; material changes are refused while AUTONOMOUS is active,
invalidate readiness and are recorded with the actor; the account identifier is never stored in
clear. Currency conversions use timestamped rates and fail closed. Fixtures only.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from workspace_fixtures import USC_PROFILE, Env, account_summary

from johanna.backend.account_config import AccountConfigError
from johanna.backend.control import ControlError
from johanna.risk.account_profile import ProfileError, validate_manual
from johanna.risk.currency import (
    CurrencyConversionError,
    ExchangeRate,
    Money,
    convert,
    percent_of,
    r_multiple,
)

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
ZAR_PROFILE = {
    **USC_PROFILE,
    "account_type": "Standard",
    "account_currency": "ZAR",
    "instruments": ["EURUSD", "USDJPY"],
}


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


# ------------------------------------------------------------------ currency maths
def test_cent_units_convert_by_definition_without_a_rate() -> None:
    result = convert(Money.of("12345", "USC"), "USD", [], now=NOW)
    assert result.result.amount == Decimal("123.45")
    assert result.original.currency == "USC"  # the original value is preserved
    assert result.steps[0]["step"] == "unit"


def test_zar_conversion_uses_a_fresh_timestamped_rate() -> None:
    rate = ExchangeRate.of("USD", "ZAR", "18.25", NOW - timedelta(seconds=10), "fixture")
    result = convert(Money.of("100", "USD"), "ZAR", [rate], now=NOW)
    assert result.result.amount == Decimal("1825.00")
    assert result.steps[0]["observed_at"] == rate.observed_at.isoformat()
    inverse = convert(Money.of("1825", "ZAR"), "USD", [rate], now=NOW)
    assert inverse.result.amount.quantize(Decimal("0.01")) == Decimal("100.00")
    usc_to_zar = convert(Money.of("10000", "USC"), "ZAR", [rate], now=NOW)
    assert usc_to_zar.result.amount == Decimal("1825.00")


def test_conversion_fails_closed_on_missing_or_stale_rates() -> None:
    with pytest.raises(CurrencyConversionError, match="no exchange rate"):
        convert(Money.of("1", "USD"), "ZAR", [], now=NOW)
    stale = ExchangeRate.of("USD", "ZAR", "18", NOW - timedelta(minutes=5), "fixture")
    with pytest.raises(CurrencyConversionError, match="stale"):
        convert(Money.of("1", "USD"), "ZAR", [stale], now=NOW)
    future = ExchangeRate.of("USD", "ZAR", "18", NOW + timedelta(minutes=5), "fixture")
    with pytest.raises(CurrencyConversionError):
        convert(Money.of("1", "USD"), "ZAR", [future], now=NOW)


def test_normalised_metrics_are_currency_independent() -> None:
    usc = percent_of(Money.of("500", "USC"), Money.of("100000", "USC"))
    zar = percent_of(Money.of("90", "ZAR"), Money.of("18000", "ZAR"))
    assert usc == zar == Decimal("0.5")
    assert r_multiple("1.1000", "1.1100", "1.0950", "BUY") == Decimal("2")
    assert r_multiple("1.1000", "1.0950", "1.1050", "SELL") == Decimal("1")
    with pytest.raises(Exception):  # noqa: B017 - money in different currencies never mixes
        Money.of("1", "USC") + Money.of("1", "ZAR")


# ------------------------------------------------------------------ validation
def test_manual_values_are_validated() -> None:
    assert validate_manual({"account_currency": "ZAR", "leverage": 200})["leverage"] == 200
    for bad in (
        {"account_currency": "usc"},
        {"leverage": 0},
        {"leverage": True},
        {"instruments": []},
        {"trade_allowed": True},
        {"unknown": 1},
        {"max_risk_per_trade_pct": 9},
    ):
        with pytest.raises(ProfileError):
            validate_manual(bad)


# ------------------------------------------------------------------ reconciliation
def test_setup_required_without_profile(env) -> None:
    effective = env.workspace.account.effective()
    assert effective["setup_required"] and effective["status"] == "not_verified"
    assert effective["broker_detected"]["account_currency"] == "USC"


def test_usc_profile_verified_against_the_broker(env) -> None:
    result = env.setup_profile()
    assert result["status"] == "verified", result["blocking"]
    assert result["account_currency"] == "USC" and result["currency_kind"] == "cent"
    fields = result["fields"]
    assert fields["leverage"]["source"] == "broker" and fields["leverage"]["status"] == "verified"
    assert fields["account_type"]["source"] == "user"  # labelled user-provided
    assert result["balances"]["balance"]["unit"] == "USC"


def test_zar_account_detected_from_the_broker(env) -> None:
    env.app.account.summary_value = account_summary(env.clock, currency="ZAR", balance=18000.0)
    env.app.account.symbols = ["EURUSD", "USDJPY"]
    result = env.setup_profile(ZAR_PROFILE)
    assert result["status"] == "verified", result["blocking"]
    assert result["account_currency"] == "ZAR" and result["currency_kind"] == "standard"
    assert result["balances"]["equity"]["unit"] == "ZAR"


def test_currency_conflict_is_a_blocking_discrepancy(env) -> None:
    result = env.setup_profile({**USC_PROFILE, "account_currency": "ZAR"})
    assert result["status"] == "not_verified"
    [discrepancy] = [d for d in result["discrepancies"] if d["field"] == "account_currency"]
    assert discrepancy["user_value"] == "ZAR" and discrepancy["broker_value"] == "USC"
    assert result["fields"]["account_currency"]["value"] == "USC"  # the broker wins


def test_leverage_conflict_is_reported(env) -> None:
    result = env.setup_profile({**USC_PROFILE, "leverage": 1000})
    assert any(d["field"] == "leverage" for d in result["discrepancies"])
    assert result["fields"]["leverage"]["value"] == 500


def test_unknown_instrument_is_critical(env) -> None:
    result = env.setup_profile({**USC_PROFILE, "instruments": ["EURUSDc", "XAUUSDx"]})
    assert result["status"] == "not_verified"
    assert any(
        d["field"] == "instruments" and d["severity"] == "critical" for d in result["discrepancies"]
    )


def test_stale_broker_read_fails_closed(env) -> None:
    env.setup_profile()
    stale = account_summary(env.clock, age=timedelta(minutes=10))
    stale["fixed_time"] = True
    env.app.account.summary_value = stale
    result = env.workspace.account.effective()
    assert result["status"] == "not_verified"
    assert result["fields"]["account_currency"]["status"] == "stale"


def test_broker_unavailable_is_not_verified(env) -> None:
    env.setup_profile()
    env.app.account.summary_value = {"status": "UNAVAILABLE", "reason": "terminal closed"}
    result = env.workspace.account.effective()
    assert result["status"] == "not_verified" and result["blocking"]


# ------------------------------------------------------------------ changes
def test_material_change_invalidates_readiness_and_records_history(env) -> None:
    env.setup_profile()
    env.clock.advance(seconds=5)
    assert env.workspace.control.run_readiness(env.admin_user)["passed"]
    assert env.workspace.control.state()["readiness"]["valid_for_autonomous"]
    profile = env.workspace.account.effective()["profile"]
    env.clock.advance(seconds=5)
    result = env.workspace.account.update(
        env.admin_user,
        profile["id"],
        {"expected_version": profile["version"], "fields": {"leverage": 200}},
    )
    assert result["material_changes"] == ["leverage"]
    assert result["recalibration_required"]
    assert env.app.account.invalidated >= 1  # a fresh broker read was forced
    assert not env.workspace.control.state()["readiness"]["valid_for_autonomous"]
    history = env.workspace.account.history()
    assert history[0]["action"] == "PROFILE_UPDATED"
    assert history[0]["changes"]["diff"]["leverage"] == {"from": 500, "to": 200}
    assert history[0]["actor_username"] == env.admin_user.username


def test_currency_change_requires_fresh_verification_before_autonomy(env) -> None:
    env.setup_profile()
    env.clock.advance(seconds=5)
    env.workspace.control.run_readiness(env.admin_user)
    profile = env.workspace.account.effective()["profile"]
    env.clock.advance(seconds=5)
    env.workspace.account.update(
        env.admin_user,
        profile["id"],
        {"expected_version": profile["version"], "fields": {"account_currency": "ZAR"}},
    )
    with pytest.raises(ControlError):
        env.workspace.control.set_mode(env.admin_user, "AUTONOMOUS")
    # the broker still reports USC: readiness now fails on the conflict
    env.clock.advance(seconds=5)
    assert not env.workspace.control.run_readiness(env.admin_user)["passed"]


def test_material_change_refused_while_autonomous(env) -> None:
    env.setup_profile()
    env.clock.advance(seconds=5)
    env.workspace.control.run_readiness(env.admin_user)
    env.workspace.control.set_mode(env.admin_user, "AUTONOMOUS")
    profile = env.workspace.account.effective()["profile"]
    with pytest.raises(AccountConfigError) as refused:
        env.workspace.account.update(
            env.admin_user,
            profile["id"],
            {"expected_version": profile["version"], "fields": {"account_currency": "ZAR"}},
        )
    assert refused.value.code == "autonomy_active"
    # a non-material change (risk preference) is allowed
    env.workspace.account.update(
        env.admin_user,
        profile["id"],
        {"expected_version": profile["version"], "fields": {"restrictions": "No NFP trading"}},
    )


def test_version_conflict(env) -> None:
    env.setup_profile()
    profile = env.workspace.account.effective()["profile"]
    env.workspace.account.update(
        env.admin_user,
        profile["id"],
        {"expected_version": profile["version"], "fields": {"leverage": 200}},
    )
    with pytest.raises(AccountConfigError) as conflict:
        env.workspace.account.update(
            env.admin_user,
            profile["id"],
            {"expected_version": profile["version"], "fields": {"leverage": 100}},
        )
    assert conflict.value.code == "version_conflict"


def test_identifier_is_stored_as_digest_and_never_returned(env) -> None:
    secret_identifier = "87654321"
    env.workspace.account.create(
        env.admin_user,
        {"label": "Cent", "fields": USC_PROFILE, "account_identifier": secret_identifier},
    )
    effective = env.workspace.account.effective()
    dump = json.dumps(
        [effective, env.workspace.account.history(), env.workspace.account.profiles()]
    )
    assert secret_identifier not in dump
    assert effective["profile"]["identifier_hint"].endswith("321")
    raw = env.workspace.store.path.read_bytes()
    assert secret_identifier.encode() not in raw
    audit = json.dumps(env.auth.audit(env.admin_user)["records"])
    assert secret_identifier not in audit


def test_history_preserves_previous_profiles(env) -> None:
    env.setup_profile()
    first = env.workspace.account.effective()["profile"]
    env.workspace.account.create(
        env.admin_user, {"label": "Rand", "fields": ZAR_PROFILE, "activate": True}
    )
    profiles = env.workspace.account.profiles()
    assert {p["label"] for p in profiles} == {"Exness cent", "Rand"}
    assert (
        next(p for p in profiles if p["id"] == first["id"])["fields"]["account_currency"] == "USC"
    )


def test_traders_cannot_change_configuration(env) -> None:
    trader = env.client(trader=True)
    assert trader.get("/api/workspace/account")[0] == 200
    status, _, _ = trader.post(
        "/api/workspace/account/profiles", {"label": "x", "fields": USC_PROFILE}
    )
    assert status == 403
    assert env.workspace.store.profiles() == []
