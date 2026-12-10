"""Owner risk policy, drawdown references and the new manual-order checks (Risk Engine
programme, 2026-12-10).

- The policy store: nothing pre-filled, strict validation, append-only versions, owner-only API.
- References: the daily reference is derived from broker history (restart-proof); the
  high-water mark is persisted and never lowered by a restart.
- Engine: daily drawdown (including open/pending risk), the expected account profile (M-6),
  guardrails and the economic-calendar window are mandatory manual checks; each fails closed.
- The v9 strategy path is unchanged by any of it.

Synthetic data and test-only policy values (never production values). No MT5, no network.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from test_risk_manual_order import CLEAR_EVENTS, CLEAR_GUARDRAILS, DECIDED, _risk, manual
from workspace_fixtures import Env

from johanna.backend.risk_policy_service import RiskPolicyService
from johanna.persistence.risk_policy_store import (
    EMPTY,
    PolicyError,
    RiskPolicyStore,
    to_policy,
    validate,
)
from johanna.risk.manual_order import (
    MANUAL_ORDER_POLICY,
    DrawdownLimit,
    ManualOrderPolicy,
    open_decisions,
)
from johanna.risk.risk_engine import APPROVED, MANUAL_REQUIRED_CHECKS, REJECTED, UNVERIFIED

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
FULL = {
    "daily_drawdown_pct": 3.0,
    "overall_drawdown_pct": 10.0,
    "overall_reference": "high_water_mark",
    "max_spread_points": {"EURUSDc": 20, "GBPUSDc": 25, "USDJPYc": 25},
    "max_deviation_points": 10,
    "confirmation_ttl_seconds": 15,
    "account_type_confirmed": True,
    "expected_account": {"company": "Exness Technologies Ltd", "server": "Exness-MT5Trial9",
                         "account_type": "demo", "currency": "USC"},
}  # fmt: skip


def checks(result, area="manual"):
    return {c["id"]: c for c in (result["validations"].get(area) or {}).get("checks", [])}


# ====================================================================== store and validation
def test_nothing_is_prefilled_and_every_decision_starts_open(tmp_path) -> None:
    assert validate({}) == EMPTY and all(v is None for v in EMPTY.values())
    assert open_decisions(to_policy(validate({}))) == ["M-1", "M-2", "M-3", "M-5", "M-6"]
    assert open_decisions(to_policy(validate(FULL))) == []
    assert RiskPolicyStore(tmp_path / "p.sqlite3").latest() is None
    assert not (tmp_path / "p.sqlite3").exists()  # nothing created by reading


@pytest.mark.parametrize(
    "change",
    [
        {"daily_drawdown_pct": 0},
        {"daily_drawdown_pct": 75},
        {"overall_drawdown_pct": 10, "overall_reference": None},
        {"overall_reference": "fixed_amount", "overall_reference_amount": None},
        {"overall_reference": "high_water_mark", "overall_reference_amount": 1000},
        {"max_spread_points": {"XAUUSD": 10}},
        {"max_spread_points": {"EURUSDc": -1}},
        {"max_deviation_points": 1.5},
        {"max_deviation_points": True},
        {"confirmation_ttl_seconds": 300},
        {"account_type_confirmed": "yes"},
        {"expected_account": {"company": "Exness"}},
        {"unknown_field": 1},
    ],
)
def test_invalid_values_are_refused_whole(change) -> None:
    with pytest.raises(PolicyError):
        validate({**FULL, **change})


def test_versions_are_append_only_with_actor_reason_and_fingerprint(tmp_path) -> None:
    store = RiskPolicyStore(tmp_path / "p.sqlite3")
    first = store.save(FULL, actor_id="1", actor_username="owner", reason="initial", at="t1")
    second = store.save({**FULL, "daily_drawdown_pct": 2.0}, actor_id="1",
                        actor_username="owner", reason="tighter", at="t2")  # fmt: skip
    assert (first["version"], second["version"]) == (1, 2)
    assert store.latest()["policy"]["daily_drawdown_pct"] == 2.0
    assert first["fingerprint"] != second["fingerprint"]
    with pytest.raises(PolicyError):
        store.save(FULL, actor_id="1", actor_username="owner", reason="", at="t3")
    with sqlite3.connect(store.path) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE policy_version SET reason = 'x'")
    with sqlite3.connect(store.path) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM policy_version")


def test_only_the_owner_can_save_the_policy_through_the_api(tmp_path) -> None:
    env = Env(tmp_path)
    trader = env.client(trader=True)
    status, payload, _ = trader.get("/api/workspace/risk/policy")
    assert status == 200 and payload["open_decisions"] == ["M-1", "M-2", "M-3", "M-5", "M-6"]
    status, _, _ = trader.post("/api/workspace/risk/policy",
                               {"policy": FULL, "reason": "trader attempt"})  # fmt: skip
    assert status == 403
    admin = env.client()
    status, payload, _ = admin.post("/api/workspace/risk/policy",
                                    {"policy": FULL, "reason": "owner decisions"})  # fmt: skip
    assert status == 200 and payload["open_decisions"] == []
    assert payload["saved"]["version"] == 1
    status, payload, _ = admin.post(
        "/api/workspace/risk/policy", {"policy": {"daily_drawdown_pct": 99}, "reason": "bad"}
    )
    assert status == 400  # fmt: skip
    records = [r for r in env.auth.store.audit_records() if r["action"] == "RISK_POLICY_SAVED"]
    assert len(records) == 1 and env.auth.store.verify_audit_chain()[0]


def test_the_saved_policy_feeds_the_engine_and_an_unreadable_policy_is_all_open(tmp_path) -> None:
    svc = RiskPolicyService(RiskPolicyStore(tmp_path / "p.sqlite3"), None, None)
    assert svc.policy() == ManualOrderPolicy()
    svc.store.save(FULL, actor_id="1", actor_username="o", reason="decided", at="t")
    assert svc.policy().daily_drawdown.max_fraction == pytest.approx(0.03)
    assert svc.policy().expected_account["currency"] == "USC"
    svc.store.latest = lambda: {"policy": {"daily_drawdown_pct": "corrupt"}, "version": 9,
                                "saved_at": "t"}  # fmt: skip
    assert svc.policy() == ManualOrderPolicy() and svc.view()["error"]


# ====================================================================== references
class _Account:
    def __init__(self, equity=100000.0, balance=100000.0, status="LIVE"):
        self.equity, self.balance, self.status = equity, balance, status

    def summary(self):
        v = lambda x: {"value": x, "status": "verified"}  # noqa: E731
        return {"status": self.status,
                "provenance": {"company": "Exness Technologies Ltd", "server": "S",
                               "account_type": "demo"},
                "account": {"equity": v(self.equity), "balance": v(self.balance)}}  # fmt: skip


class _History:
    def __init__(self, realised=(), error=None):
        self.realised, self.error = list(realised), error

    def period(self, start):
        if self.error:
            from johanna.execution.broker_history import BrokerHistoryError

            raise BrokerHistoryError("HISTORY_UNAVAILABLE", "closed")
        return {"realised": [{"at": "x", "money": m} for m in self.realised]}


def test_daily_reference_is_the_day_start_balance_from_broker_history(tmp_path) -> None:
    store = RiskPolicyStore(tmp_path / "p.sqlite3")
    svc = RiskPolicyService(store, _Account(balance=99000.0), _History([-600.0, -400.0]),
                            clock=lambda: NOW)  # fmt: skip
    assert svc.daily_reference() == 100000.0
    svc.history = _History(error=True)
    assert svc.daily_reference() is None  # unavailable, never assumed
    svc.history, svc.account = _History(), _Account(status="CACHED")
    assert svc.daily_reference() is None


def test_high_water_mark_survives_a_restart_and_never_drops(tmp_path) -> None:
    path = tmp_path / "p.sqlite3"
    clock = [NOW]
    account = _Account(equity=100000.0)
    svc = RiskPolicyService(RiskPolicyStore(path), account, _History(), clock=lambda: clock[0])
    svc.store.save(
        FULL, actor_id="1", actor_username="o", reason="decided", at="2026-12-10T00:00:00+00:00"
    )
    assert svc.overall_reference() == 100000.0
    account.equity = 104000.0
    clock[0] += timedelta(minutes=5)
    assert svc.overall_reference() == 104000.0
    # restart: a new service over the same file, equity has fallen
    restarted = RiskPolicyService(RiskPolicyStore(path), _Account(equity=95000.0), _History(),
                                  clock=lambda: NOW + timedelta(hours=1))  # fmt: skip
    assert restarted.overall_reference() == 104000.0
    fixed = {**FULL, "overall_reference": "fixed_amount", "overall_reference_amount": 120000.0}
    restarted.store.save(fixed, actor_id="1", actor_username="o", reason="fixed", at="t9")
    assert restarted.overall_reference() == 120000.0


# ====================================================================== engine checks
def test_every_new_manual_check_is_mandatory() -> None:
    assert {"daily_drawdown", "account_identity", "guardrails", "event_risk"} <= set(
        MANUAL_REQUIRED_CHECKS
    )
    result = manual()
    assert result["status"] == APPROVED, (result["rejection_reasons"], result["unverified"])
    found = checks(result)
    for name in ("daily_drawdown", "account_identity", "guardrails", "event_risk"):
        assert found[name]["outcome"] == "passed", name


@pytest.mark.parametrize(
    "kwargs, check",
    [
        ({"guardrails": None}, "guardrails"),
        ({"events": None}, "event_risk"),
        ({"daily_reference": None}, "daily_drawdown_reference"),
        ({"policy": replace(DECIDED, daily_drawdown=None)}, "daily_drawdown"),
        ({"policy": replace(DECIDED, expected_account=None)}, "account_identity"),
        ({"guardrails": {"status": "unverified", "checks": [], "restrictions": [],
                         "blocking": [{"status": "unverified", "label": "Daily loss limit",
                                       "detail": "cannot be checked"}]}}, "guardrails"),
        ({"events": {"restrictions": [{"code": "CALENDAR_STALE", "reason": "stale"}]}},
         "event_risk"),
    ],
)  # fmt: skip
def test_a_missing_or_unverifiable_input_blocks(kwargs, check) -> None:
    result = manual(**kwargs)
    assert result["status"] == UNVERIFIED
    assert check in {r["id"] for r in result["unverified"]}


def test_a_reached_guardrail_or_an_event_window_rejects() -> None:
    blocked = {"status": "blocked", "checks": [], "restrictions": [],
               "blocking": [{"status": "blocked", "label": "Daily loss limit",
                             "detail": "realised -1000 against a 1% limit"}]}  # fmt: skip
    result = manual(guardrails=blocked)
    assert result["status"] == REJECTED
    assert ("manual", "guardrails") in {(r["area"], r["id"]) for r in result["rejection_reasons"]}
    window = {"restrictions": [{"code": "CALENDAR_EVENT_WINDOW", "reason": "US CPI in 10 min"}]}
    result = manual(events=window)
    assert result["status"] == REJECTED
    assert "US CPI" in next(r["reason"] for r in result["rejection_reasons"]
                            if r["id"] == "event_risk")  # fmt: skip


def test_a_different_account_than_the_expected_profile_rejects() -> None:
    other = replace(DECIDED, expected_account={**DECIDED.expected_account,
                                                "server": "Exness-MT5Real8"})  # fmt: skip
    result = manual(policy=other)
    assert result["status"] == REJECTED
    reason = next(r for r in result["rejection_reasons"] if r["id"] == "account_identity")
    assert "Exness-MT5Real8" in reason["reason"]
    cent = replace(DECIDED, expected_account={**DECIDED.expected_account, "currency": "USD"})
    assert manual(policy=cent)["status"] == REJECTED  # a label never makes it cent


def test_daily_drawdown_counts_this_order_and_fails_beyond_the_limit() -> None:
    tight = replace(DECIDED, daily_drawdown=DrawdownLimit(0.0001, "test day start"))
    result = manual(policy=tight)
    assert result["status"] == REJECTED
    assert "daily_drawdown" in {r["id"] for r in result["rejection_reasons"]}
    assert result["manual_drawdown"]["daily_limit"] == 0.0001
    # an already-fallen day: the reference is above equity by more than the limit
    result = manual(daily_reference=110000.0)
    assert result["status"] == REJECTED
    assert "daily_drawdown" in {r["id"] for r in result["rejection_reasons"]}


def test_production_policy_still_never_approves() -> None:
    result = manual(policy=MANUAL_ORDER_POLICY)
    assert result["status"] == UNVERIFIED
    ids = {r["id"] for r in result["unverified"]}
    assert {"drawdown", "daily_drawdown", "account_identity"} <= ids


def test_the_strategy_path_has_no_manual_area_and_reports_version_9() -> None:
    result = _risk(guardrails=CLEAR_GUARDRAILS, events=CLEAR_EVENTS).proposal("EURUSD", "H1")
    assert result["risk_engine_version"] == 9
    assert "manual" not in result["validations"] and "manual_drawdown" not in result


def test_a_policy_change_invalidates_the_order_fingerprint() -> None:
    from johanna.execution.manual_orders import order_fingerprint

    a = order_fingerprint(manual())
    b = order_fingerprint(manual(policy=replace(DECIDED, confirmation_ttl_seconds=20)))
    assert a != b


def test_risk_service_policy_source_failure_is_the_all_open_policy() -> None:
    risk = _risk()
    risk.manual_policy_source = lambda: 1 / 0
    assert risk.current_manual_policy() == MANUAL_ORDER_POLICY
    risk.manual_policy_source = lambda: SimpleNamespace()
    assert risk.current_manual_policy() == MANUAL_ORDER_POLICY
