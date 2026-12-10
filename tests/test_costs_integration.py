"""The cost module is inert: nothing in production or replay uses it, replay results are
unchanged, and its research view never subtracts zero for unknown costs. Synthetic data only."""

from __future__ import annotations

import ast
import copy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from cost_fixtures import CONFIG, ENTRY, EXIT, SYMBOL, T0, full_evidence
from t6_fixtures import trend_bars

import johanna.persistence.replay_registry as registry_mod
import johanna.risk.risk_engine as risk_engine
from johanna.research.replay import (
    CostAssumptions,
    ExperimentConfig,
    SimulationAssumptions,
    run_replay,
)
from johanna.risk.costs.calculator import calculate
from johanna.risk.costs.research import cost_aware_view, request_for_replay_trade

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "johanna"
COSTS = SRC / "risk" / "costs"


def imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_nothing_outside_the_package_imports_it() -> None:
    offenders = [
        str(p.relative_to(ROOT))
        for p in [*SRC.rglob("*.py"), *(ROOT / "scripts").glob("*.py")]
        if COSTS not in p.parents and any(n.startswith("johanna.risk.costs") for n in imports(p))
    ]
    assert offenders == []


def test_package_has_no_database_broker_journal_or_replay_coupling() -> None:
    forbidden = (
        "sqlite3",
        "johanna.persistence.journal_store",
        "johanna.persistence.decision_journal",
        "johanna.persistence.app_store",
        "johanna.integrations.live_market",
        "johanna.integrations.adapters",
        "MetaTrader5",
        "johanna.backend.risk_service",
        "johanna.backend.application",
        "johanna.backend.api",
        "johanna.intelligence.shadow_evaluation",
        "johanna.research.replay.runner",
        "urllib",
        "socket",
        "requests",
    )
    for path in COSTS.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        for name in imports(path):
            assert not name.startswith(forbidden), (path.name, name)
        for call in ("register(", "claim_run(", "run_replay(", "record_result(", "datetime.now"):
            assert call not in source, (path.name, call)


def test_production_cost_terms_stay_empty() -> None:
    assert risk_engine.COST_TERMS.configured is False
    assert risk_engine.COST_TERMS.components == ()


def test_replay_fingerprint_and_identity_do_not_cover_the_cost_package() -> None:
    covered = {
        p.resolve()
        for pattern in registry_mod.IMPLEMENTATION_SOURCES
        for p in registry_mod.PACKAGE.glob(pattern)
    }
    assert not any(COSTS in p.parents for p in covered)


def synthetic_replay():
    candles = [
        {k: b[k] for k in ("t", "o", "h", "l", "c", "v")}
        for b in trend_bars(760, end=datetime(2020, 11, 11, 13, tzinfo=UTC))
    ]
    config = ExperimentConfig(
        "EURUSD",
        "H1",
        costs=CostAssumptions(0.00008, 0.0, 0.0, 0.0, 2),
        simulation=SimulationAssumptions(max_holding_candles=12),
    )
    return candles, config


def test_gross_replay_results_are_unchanged_by_the_cost_view() -> None:
    candles, config = synthetic_replay()
    result = run_replay(candles, config)
    frozen = copy.deepcopy(result)
    view = cost_aware_view(result)  # no estimates: inert
    assert result == frozen  # the replay result is never modified
    assert run_replay(candles, config) == frozen  # and replay output is unchanged
    assert view["gross"] == result["metrics"]["gross"]
    assert view["cost_status"] == "COSTS_NOT_SUPPLIED" and view["net"] is None
    assert "johanna.risk.costs" not in str(result)


def test_expired_evidence_makes_net_unavailable_for_real_replay_trades() -> None:
    candles, config = synthetic_replay()
    result = run_replay(candles, config)
    completed = [t for t in result["trades"] if t["outcome"] == "completed"]
    assert completed
    estimates = {}
    for t in completed:  # 2020 trades; the synthetic evidence is effective in 2026 only
        req = request_for_replay_trade(t, broker_symbol=SYMBOL, account_currency="USD", volume="1")
        estimates[t["decision_candle_t"]] = calculate(
            req, full_evidence(), CONFIG, calculated_at=T0
        )
    view = cost_aware_view(result, estimates)
    assert view["net"] is None and view["cost_status"] == "NET_UNAVAILABLE_COSTS_INCOMPLETE"
    assert view["gross"] == result["metrics"]["gross"]
    assert all(row["net_r"] is None for row in view["per_trade"])
    assert view["unknown_components"]


def fake_trade(key: str, gross_r: float, entry=ENTRY, exit_=EXIT) -> dict:
    return {
        "outcome": "completed",
        "decision_candle_t": key,
        "direction": "bullish",
        "entry_t": entry.isoformat().replace("+00:00", "Z"),
        "exit_close_utc": exit_.isoformat().replace("+00:00", "Z"),
        "fill": 1.1,
        "exit_price": 1.102,
        "risk_distance": 0.002,
        "gross_r": gross_r,
    }


def test_research_view_separates_gross_and_net() -> None:
    trades = [fake_trade("a", 1.0), fake_trade("b", -1.0)]
    result = {"metrics": {"gross": {"trades": 2}, "labels": ["gross_only"]}, "trades": trades}
    estimates = {}
    for t in trades:
        req = request_for_replay_trade(t, broker_symbol=SYMBOL, account_currency="USD", volume="1")
        estimates[t["decision_candle_t"]] = calculate(
            req, full_evidence(), CONFIG, calculated_at=T0
        )
    view = cost_aware_view(result, estimates)
    assert view["gross"] == {"trades": 2}
    assert view["cost_status"] == "NET_AVAILABLE"
    assert [row["net_r"] for row in view["per_trade"]] == ["0.74", "-1.26"]  # 0.26 R each
    assert view["net"]["cumulative_r"] == "-0.52"
    # one trade without complete costs: no net figures at all (never zero for the unknown)
    partial = dict(estimates)
    partial["b"] = calculate(
        request_for_replay_trade(trades[1], broker_symbol=SYMBOL, account_currency="USD",
                                 volume="1"),
        full_evidence()[:2], CONFIG, calculated_at=T0,
    )  # fmt: skip
    view = cost_aware_view(result, partial)
    assert view["net"] is None and view["cost_status"] == "NET_UNAVAILABLE_COSTS_INCOMPLETE"
    assert view["per_trade"][1]["net_r"] is None and view["unknown_components"]


def test_only_completed_trades_can_be_costed() -> None:
    import pytest

    with pytest.raises(ValueError, match="completed"):
        request_for_replay_trade(
            {**fake_trade("x", 0.0), "outcome": "unresolved"},
            broker_symbol=SYMBOL,
            account_currency="USD",
            volume="1",
        )
    assert Decimal("0.26") == calculate(
        request_for_replay_trade(fake_trade("y", 0.0), broker_symbol=SYMBOL,
                                 account_currency="USD", volume="1"),
        full_evidence(), CONFIG, calculated_at=T0 + timedelta(days=1),
    ).total_r  # fmt: skip
