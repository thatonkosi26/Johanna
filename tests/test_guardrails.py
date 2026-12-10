"""Broker-verified history and the owner's daily guardrails (EdgeFlo gaps 1 and 3, 2026-12-10).

- History: positions are closed only when fully matched; results are the broker's own money
  (profit + swap + commission + fee); broker ids never leave the module (HMAC references);
  a failed read is an error, never "no trades"; imports are idempotent and immutable.
- Guardrails: an empty limit is not applied; a set limit that cannot be checked is unverified;
  a reached limit blocks until the stated reset; they can only restrict (WAIT), and with no
  guardrail source the final decision is byte-identical to before.

Synthetic deals only; no MT5, no network.
"""

from __future__ import annotations

import copy
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from johanna.backend.guardrails_service import GuardrailService
from johanna.execution.broker_history import (
    BrokerHistoryError,
    BrokerHistoryService,
    BrokerHistoryStore,
    reconstruct,
)
from johanna.intelligence.final_decision import REVIEW_MANUAL, WAIT, resolve
from johanna.risk import guardrails as g

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)  # 14:00 SAST, Thursday
IDENTITY = {"company": "Exness Technologies Ltd", "server": "Exness-MT5Trial9",
            "account_type": "demo"}  # fmt: skip


def deal(ticket, position, entry, kind, at, volume=0.1, price=1.1, profit=0.0, **money):
    return {
        "ticket": ticket, "order": ticket + 1000, "position_id": position, "time_utc": at,
        "type": kind, "entry": entry, "symbol": "EURUSDc", "volume": volume, "price": price,
        "profit": profit, "swap": money.get("swap", 0.0),
        "commission": money.get("commission", 0.0), "fee": money.get("fee", 0.0),
        "comment": "private comment", "magic": 99,
    }  # fmt: skip


def trade(position, opened, closed, net, *, start=1):
    """A closed BUY position: entry deal, exit deal with ``net`` profit."""
    return [
        deal(start, position, 0, 0, opened, commission=-0.5),
        deal(start + 1, position, 1, 1, closed, profit=net + 0.5),
    ]


class Live:
    def __init__(self, deals=None, error=None, identity=IDENTITY):
        self.deals, self.error, self.identity, self.calls = deals or [], error, identity, []

    def reconciliation_read(self, start, end):
        self.calls.append((start, end))
        if self.error:
            raise self.error
        return {"identity": self.identity, "value": {"deals": list(self.deals)}}


def service(tmp_path, live, **kwargs):
    store = BrokerHistoryStore(tmp_path / "history" / "broker_history.sqlite3")
    return BrokerHistoryService(live, store, clock=lambda: NOW, **kwargs)


# ====================================================================== reconstruction
def test_only_fully_closed_positions_count_with_the_brokers_money() -> None:
    t0 = NOW - timedelta(hours=3)
    deals = [
        *trade(7, t0, t0 + timedelta(minutes=30), -12.0),
        deal(10, 8, 0, 1, t0, volume=0.2),  # SELL 0.2, half closed: not completed
        deal(11, 8, 1, 0, t0 + timedelta(minutes=5), volume=0.1, profit=3.0),
        deal(12, 0, 0, 2, t0),  # a balance operation (type 2): ignored
    ]
    result = reconstruct(deals, lambda pid: f"ref-{pid}")
    assert [p["ref"] for p in result["closed"]] == ["ref-7"]
    closed = result["closed"][0]
    assert closed["net"] == -12.0 and closed["costs"] == -0.5 and closed["gross"] == -11.5
    assert closed["verified"] is True and closed["completed"] is True
    assert {e["ref"] for e in result["entries"]} == {"ref-7", "ref-8"}
    assert result["ignored"]["non_trade"] == 1
    # realised money by deal time includes the partial close and the entry commission
    assert round(sum(r["money"] for r in result["realised"]), 2) == -9.0


def test_broker_identifiers_and_comments_never_leave_the_module(tmp_path) -> None:
    t0 = NOW - timedelta(hours=1)
    svc = service(tmp_path, Live(trade(424242, t0, t0 + timedelta(minutes=9), 5.0)))
    imported = svc.import_history(days=1)
    rows = svc.store.closed()
    assert imported["added"] == 1 and len(rows) == 1
    text = repr(rows) + repr(svc.period(NOW - timedelta(days=1)))
    assert "424242" not in text and "private comment" not in text and "magic" not in text
    assert rows[0]["ref"].startswith("pos-")


def test_import_is_idempotent_and_rows_are_immutable(tmp_path) -> None:
    t0 = NOW - timedelta(hours=2)
    svc = service(tmp_path, Live(trade(5, t0, t0 + timedelta(minutes=9), 5.0)))
    assert svc.import_history(days=1)["added"] == 1
    again = svc.import_history(days=1)
    assert again["added"] == 0 and again["already_imported"] == 1
    with sqlite3.connect(svc.store.path) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE closed_position SET net = 0")
    with sqlite3.connect(svc.store.path) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM closed_position")


@pytest.mark.parametrize(
    "live, code",
    [
        (Live(error=RuntimeError("terminal closed")), "HISTORY_UNAVAILABLE"),
        (Live(identity={"company": "", "server": ""}), "ACCOUNT_UNIDENTIFIED"),
        (None, "NO_BROKER_CONNECTION"),
    ],
)
def test_a_failed_read_is_an_error_never_no_trades(tmp_path, live, code) -> None:
    svc = service(tmp_path, live)
    with pytest.raises(BrokerHistoryError) as caught:
        svc.period(NOW - timedelta(days=1))
    assert caught.value.code == code
    with pytest.raises(BrokerHistoryError):
        svc.import_history(days=1)
    assert svc.store.last_run()["status"] == code  # the failed attempt is recorded


def test_import_can_be_switched_off(tmp_path) -> None:
    svc = service(tmp_path, Live(), enabled=False)
    with pytest.raises(BrokerHistoryError) as caught:
        svc.import_history(days=1)
    assert caught.value.code == "IMPORT_DISABLED"


def test_a_position_opened_before_the_period_counts_when_closed_inside_it(tmp_path) -> None:
    opened = NOW - timedelta(days=9)
    live = Live(trade(3, opened, NOW - timedelta(hours=1), -40.0))
    view = service(tmp_path, live).period(g.week_start(NOW))
    assert [p["net"] for p in view["closed"]] == [-40.0]
    assert live.calls[0][0] <= opened  # the read looks back far enough to see the entry


# ====================================================================== guardrails (pure)
def saved(**restrictions):
    base = {
        "restrictions": {},
        "consecutive_loss": {"enabled": False},
        "sessions": {"london": {"enabled": True}, "new_york": {"enabled": True}},
    }
    for key, value in restrictions.items():
        if key == "consecutive":
            base["consecutive_loss"]["enabled"] = value
        else:
            base["restrictions"][key] = value
    return base  # fmt: skip


def history(*nets, at=NOW - timedelta(hours=1)):
    deals = []
    for i, net in enumerate(nets):
        deals += trade(100 + i, at - timedelta(minutes=30 - i), at + timedelta(minutes=i), net,
                       start=10 * i + 1)  # fmt: skip
    result = reconstruct(deals, lambda pid: f"r{pid}")
    return result


def checks(state):
    return {c["id"]: c for c in state["checks"]}


def test_empty_limits_are_not_applied_and_the_state_is_not_configured() -> None:
    state = g.evaluate(saved(), now=NOW, history=None, history_error="never read")
    assert state["status"] == g.NOT_CONFIGURED and state["restrictions"] == []
    assert all(c["status"] == g.NOT_SET for c in state["checks"])


def test_daily_loss_limit_blocks_at_the_limit_until_the_next_sast_day() -> None:
    state = g.evaluate(saved(daily_loss_limit_pct=1.0), now=NOW, history=history(-600.0, -400.0),
                       balance=99000.0)  # fmt: skip
    check = checks(state)["daily_loss"]
    assert check["status"] == g.BLOCKED  # start 100000, loss 1000 = 1%
    assert check["until_utc"] == "2026-12-10T22:00:00Z"
    assert state["restrictions"][0]["code"] == "GUARDRAIL_DAILY_LOSS"
    below = g.evaluate(saved(daily_loss_limit_pct=1.0), now=NOW, history=history(-500.0),
                       balance=99500.0)  # fmt: skip
    assert checks(below)["daily_loss"]["status"] == g.CLEAR


def test_daily_profit_target_and_max_trades() -> None:
    state = g.evaluate(saved(daily_profit_limit_pct=0.5, max_trades_per_day=2), now=NOW,
                       history=history(300.0, 300.0), balance=100600.0)  # fmt: skip
    assert checks(state)["daily_profit"]["status"] == g.BLOCKED
    assert checks(state)["max_trades"]["status"] == g.BLOCKED
    assert checks(state)["max_trades"]["value"] == 2


def test_a_set_limit_without_history_or_balance_is_unverified_never_clear() -> None:
    no_history = g.evaluate(saved(daily_loss_limit_pct=1.0), now=NOW, history=None,
                            history_error="MT5 closed", balance=100000.0)  # fmt: skip
    assert checks(no_history)["daily_loss"]["status"] == g.UNVERIFIED
    assert no_history["status"] == g.UNVERIFIED
    assert no_history["restrictions"][0]["code"] == "GUARDRAIL_UNVERIFIED"
    no_balance = g.evaluate(saved(daily_loss_limit_pct=1.0), now=NOW, history=history(-1.0),
                            balance=None)  # fmt: skip
    assert checks(no_balance)["daily_loss"]["status"] == g.UNVERIFIED


def test_third_consecutive_loss_blocks_until_sast_midnight() -> None:
    state = g.evaluate(saved(consecutive=True), now=NOW, history=history(-1.0, -1.0, -1.0))
    check = checks(state)["consecutive_losses"]
    assert check["status"] == g.BLOCKED and check["until_utc"] == "2026-12-10T22:00:00Z"
    two = g.evaluate(saved(consecutive=True), now=NOW, history=history(-1.0, -1.0))
    assert checks(two)["consecutive_losses"]["status"] == g.CLEAR


def test_trading_window_blocks_outside_enabled_sessions() -> None:
    night = datetime(2026, 12, 10, 23, 30, tzinfo=UTC)  # no London/NY session
    state = g.evaluate(saved(trading_window_enforced=True), now=night, history=None)
    assert checks(state)["trading_window"]["status"] == g.BLOCKED
    inside = g.evaluate(saved(trading_window_enforced=True), now=NOW, history=None)
    assert checks(inside)["trading_window"]["status"] == g.CLEAR
    none_enabled = copy.deepcopy(saved(trading_window_enforced=True))
    none_enabled["sessions"] = {"london": {"enabled": False}, "new_york": {"enabled": False}}
    assert (
        checks(g.evaluate(none_enabled, now=NOW, history=None))["trading_window"]["status"]
        == g.BLOCKED
    )


def test_an_invalid_saved_configuration_makes_every_set_guardrail_unverified() -> None:
    state = g.evaluate(saved(daily_loss_limit_pct=1.0), now=NOW, history=history(),
                       balance=1.0, config_error="saved configuration invalid")  # fmt: skip
    assert checks(state)["daily_loss"]["status"] == g.UNVERIFIED


# ====================================================================== guardrail service
class _Config:
    def __init__(self, config):
        self.config = config

    def latest(self):
        return None if self.config is None else {"config": self.config, "version": 1}


class _Account:
    def __init__(self, balance=100000.0, status="LIVE"):
        self.balance, self.status = balance, status

    def summary(self):
        return {"status": self.status, "account": {
            "balance": {"value": self.balance, "status": "verified"},
            "currency": {"value": "USC", "status": "verified"}}}  # fmt: skip


def test_service_reads_nothing_from_mt5_when_no_limit_is_set(tmp_path) -> None:
    from types import SimpleNamespace

    live = Live()
    app = SimpleNamespace(trading_config=_Config(None), account=_Account())
    state = GuardrailService(app, service(tmp_path, live), clock=lambda: NOW).evaluate()
    assert state["status"] == g.NOT_CONFIGURED and live.calls == []


def test_service_fails_closed_on_any_error(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    from johanna.persistence import trading_config

    app = SimpleNamespace(trading_config=_Config({"anything": 1}), account=_Account())
    monkeypatch.setattr(
        "johanna.backend.guardrails_service.validate",
        lambda cfg: (_ for _ in ()).throw(trading_config.ConfigError(["broken"])),
    )
    state = GuardrailService(app, service(tmp_path, Live()), clock=lambda: NOW).evaluate()
    assert state["status"] in (g.UNVERIFIED, g.NOT_CONFIGURED)
    app.trading_config = SimpleNamespace(latest=lambda: 1 / 0)
    failed = GuardrailService(app, service(tmp_path, Live()), clock=lambda: NOW).evaluate()
    assert failed["status"] == g.UNVERIFIED and failed["restrictions"]


# ====================================================================== final decision
def test_guardrail_restrictions_hold_an_actionable_opportunity_and_none_changes_nothing() -> None:
    from test_r45_final_decision import NOW as AT
    from test_r45_final_decision import _cal, _codes, _opp, _set

    opps = [_opp()]
    plain = resolve(_set(opps), _cal(opps), instant=AT)
    assert plain["state"] == REVIEW_MANUAL
    assert resolve(_set(opps), _cal(opps), instant=AT, guardrails=None) == plain
    assert resolve(_set(opps), _cal(opps), instant=AT, guardrails=[]) == plain
    for code in ("GUARDRAIL_DAILY_LOSS", "GUARDRAIL_UNVERIFIED", "GUARDRAIL_TRADING_WINDOW"):
        held = resolve(
            _set(opps), _cal(opps), instant=AT,
            guardrails=[{"code": code, "reason": "test guardrail"}],
        )  # fmt: skip
        assert held["state"] == WAIT, code
        assert code in _codes(held) or any(
            r["code"] == code for o in held["opportunities"] for r in o["restrictions"]
        )


def test_decision_cycle_turns_a_failing_guardrail_source_into_a_restriction() -> None:
    from johanna.intelligence.decision_cycle import DecisionCycleService

    cycles = DecisionCycleService(None, None, None, None, None, None, guardrails=lambda: 1 / 0)
    assert cycles._guardrail_restrictions()[0]["code"] == "GUARDRAIL_UNVERIFIED"
    cycles.guardrails = None
    assert cycles._guardrail_restrictions() is None
    cycles.guardrails = lambda: {"restrictions": [{"code": "GUARDRAIL_MAX_TRADES", "reason": "x"}]}
    assert cycles._guardrail_restrictions() == [{"code": "GUARDRAIL_MAX_TRADES", "reason": "x"}]
