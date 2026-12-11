"""Trader risk overview and positions (Risk Engine programme, 2026-12-10).

The overview is never "clear" while anything applicable is unverified; an unprotected
position or an unresolved order is a restriction; figures that cannot be verified are null
with a reason (never zero); broker tickets are never shown.
"""

from __future__ import annotations

import json

from workspace_fixtures import Env

API = "/api/workspace"


class Exposure:
    def __init__(self, positions=(), orders=(), error=None):
        self.positions, self.orders, self.error = list(positions), list(orders), error

    def exposure_read(self, day_start):
        if self.error:
            raise self.error
        return {"value": {"positions": self.positions, "orders": self.orders}}


def pos(ticket=987654, sl=1.08, tp=1.10, risk=12.5, comment="JH-abc"):
    return {"ticket": ticket, "symbol": "EURUSDc", "side": "buy", "volume": 0.1,
            "price_open": 1.09, "price_current": 1.091, "sl": sl, "tp": tp, "profit": 1.0,
            "swap": 0.0, "comment": comment,
            "risk_to_stop": {"status": "verified", "amount": risk} if sl else
            {"status": "unbounded"}}  # fmt: skip


def overview(env):
    status, payload, _ = env.client(trader=True).get(f"{API}/risk/overview")
    assert status == 200, payload
    return payload


def test_with_open_decisions_and_unverified_costs_the_verdict_is_never_clear(tmp_path) -> None:
    env = Env(tmp_path)
    data = overview(env)
    assert data["verdict"] != "clear"
    titles = {i["title"] for i in data["issues"]}
    assert "Risk policy incomplete" in titles and "Trading costs not verified" in titles
    assert data["open_risk"] is None and data["open_risk_note"]
    assert data["drawdown"]["daily"]["status"] == "not_decided"
    assert data["execution"]["submission"] == "not activated"


def test_an_unprotected_position_restricts_and_tickets_are_never_shown(tmp_path) -> None:
    env = Env(tmp_path)
    env.app.live_market = Exposure([pos(), pos(ticket=555111, sl=0, tp=0, comment="")])
    data = overview(env)
    assert data["verdict"] == "restricted"
    assert any(i["title"] == "Position without a stop-loss" for i in data["issues"])
    positions = data["positions"]["positions"]
    assert {p["protection"] for p in positions} == {"protected", "unprotected"}
    assert {p["origin"] for p in positions} == {"Johanna manual order", "placed outside Johanna"}
    assert all(p["modify_available"] is False and p["close_available"] is False
               for p in positions)  # fmt: skip
    assert data["open_risk"] is None  # one position's risk is unbounded: not summed
    text = json.dumps(data)
    assert "987654" not in text and "555111" not in text


def test_verified_open_risk_is_summed_and_margin_use_is_reported(tmp_path) -> None:
    env = Env(tmp_path)
    env.app.live_market = Exposure([pos(risk=12.5), pos(ticket=2, risk=7.5)])
    data = overview(env)
    assert data["open_risk"] == 20.0
    assert data["margin_use_pct"] == 0.0


def test_an_unreadable_exposure_is_unavailable_not_empty(tmp_path) -> None:
    env = Env(tmp_path)
    env.app.live_market = Exposure(error=RuntimeError("terminal closed"))
    data = overview(env)
    assert data["positions"]["status"] == "unavailable" and data["open_risk"] is None


def test_an_unverified_account_blocks(tmp_path) -> None:
    env = Env(tmp_path)
    env.app.account.summary_value = {**env.app.account.summary_value, "status": "UNAVAILABLE",
                                     "message": "MT5 not running"}  # fmt: skip
    data = overview(env)
    assert data["verdict"] == "restricted" and data["account"]["equity"] is None
    assert any("MT5 not running" in i["detail"] for i in data["issues"])
