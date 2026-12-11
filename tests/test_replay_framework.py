"""Offline historical replay framework: data validation, determinism, no look-ahead, Phase 4
equivalence of the structural construction, OHLC simulation rules, metrics and safety.

Synthetic data only (``t6_fixtures.trend_bars`` and hand-built candles). Nothing here reads the
production ``data/`` directory, MT5, the journal or the network.
"""

from __future__ import annotations

import ast
import copy
import json
import math
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from risk_fixtures import (
    BUY_LEVEL,
    BUY_SYMBOLS,
    SELL_LEVEL,
    SELL_SYMBOLS,
    envelope,
    make_fake,
    propose,
    synthetic_terms,
)
from t6_fixtures import trend_bars

import johanna.research.replay as replay_pkg
from johanna.research.replay import (
    CostAssumptions,
    DatasetError,
    ExperimentConfig,
    SimulationAssumptions,
    aggregate,
    run_replay,
    validate_candles,
)
from johanna.research.replay.assessment import GROSS_FEASIBLE, NET_FEASIBLE, REJECTED, assess
from johanna.research.replay.config import DEFAULT_INSTRUMENTS
from johanna.research.replay.metrics import _r_stats
from johanna.research.replay.simulation import UNFILLED, simulate

ROOT = Path(__file__).resolve().parent.parent


# Exploratory replays may not read any candle from the frozen out-of-sample period
# (2023-09-01 .. 2026-11-01), so the synthetic replay data end in 2020. 2020 has the same weekday
# and US-DST calendar as 2026 from March onwards (DST ends Sunday 1 November in both), so the
# synthetic sessions are unchanged.
REPLAY_END = datetime(2020, 11, 11, 13, 0, tzinfo=UTC)


def bars(count=720, **kw):
    kw.setdefault("end", REPLAY_END)
    return [{k: b[k] for k in ("t", "o", "h", "l", "c", "v")} for b in trend_bars(count, **kw)]


@pytest.fixture(scope="module")
def synthetic():
    return bars(720)


@pytest.fixture(scope="module")
def baseline(synthetic):
    return run_replay(synthetic, ExperimentConfig("EURUSD", "H1"))


# ---------------------------------------------------------------- 1. dataset validation
def test_valid_dataset_report(synthetic) -> None:
    report = validate_candles(synthetic, "H1")
    assert report["count"] == 720 and report["first_t"] == synthetic[0]["t"]
    assert report["fingerprint"].startswith("sha256:")
    assert report["gaps"]["count"] >= 1  # weekends are reported, never filled
    assert "UTC" in report["time_basis"] and "bid" in report["time_basis"]


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (lambda c: c[5].update(t=c[4]["t"]), "duplicate"),
        (lambda c: c.insert(3, c.pop(6)), "out of order"),
        (lambda c: c[2].update(c=float("nan")), "finite positive"),
        (lambda c: c[2].update(o=True), "finite positive"),
        (lambda c: c[2].update(h=c[2]["l"] - 0.001), "inconsistent OHLC"),
        (lambda c: c[2].update(l=max(c[2]["o"], c[2]["c"]) + 0.001), "inconsistent OHLC"),
        (lambda c: c[2].update(t="2026-11-10T10:00:00"), "UTC"),
        (lambda c: c[2].update(t="2026-11-10T10:00:00+02:00"), "UTC"),
        (lambda c: c[2].update(t=c[2]["t"].replace(":00:00Z", ":30:00Z")), "aligned"),
        (lambda c: c[2].pop("c"), "missing"),
        (lambda c: c[2].update(v=-1), "non-negative"),
        (lambda c: c.__setitem__(2, "x"), "not a mapping"),
    ],
)
def test_invalid_datasets_are_rejected_never_repaired(mutate, fragment) -> None:
    candles = copy.deepcopy(bars(30))
    mutate(candles)
    before = copy.deepcopy(candles)
    with pytest.raises(DatasetError) as info:
        validate_candles(candles, "H1")
    assert any(fragment in p for p in info.value.problems), info.value.problems
    assert candles == before  # input untouched


def test_unsupported_timeframe_and_empty_dataset() -> None:
    with pytest.raises(DatasetError):
        validate_candles(bars(10), "M15")
    with pytest.raises(DatasetError):
        validate_candles([], "H1")


def test_insufficient_history_evaluates_nothing() -> None:
    result = run_replay(bars(300), ExperimentConfig("EURUSD", "H1"))
    assert result["insufficient_history"] is True
    assert result["evaluations"] == [] and result["metrics"]["evaluated_candles"] == 0


# ---------------------------------------------------------------- 2. determinism and leakage
def test_replay_uses_the_real_t6_pipeline_and_is_deterministic(synthetic, baseline) -> None:
    again = run_replay(synthetic, ExperimentConfig("EURUSD", "H1"))
    assert json.dumps(again, sort_keys=True, allow_nan=False) == json.dumps(
        baseline, sort_keys=True, allow_nan=False
    )
    rules = baseline["metrics"]["rules"]
    assert set(rules) <= {"R1", "R2", "R3", "R4", "R5", "R6", "R7"} and sum(rules.values()) == 60
    assert rules.get("R7", 0) > 0  # the synthetic trend yields genuine T6 candidates
    assert baseline["window_candles"] == 661


def test_no_future_data_reaches_a_decision(synthetic, baseline) -> None:
    # decisions on a prefix are identical when later candles are removed or altered
    prefix = run_replay(synthetic[:690], ExperimentConfig("EURUSD", "H1"))
    assert prefix["evaluations"] == baseline["evaluations"][:30]
    altered = copy.deepcopy(synthetic)
    for c in altered[690:]:
        c.update(o=c["o"] * 1.5, h=c["h"] * 1.5, l=c["l"] * 1.5, c=c["c"] * 1.5)
    changed = run_replay(altered, ExperimentConfig("EURUSD", "H1"))
    assert changed["evaluations"][:30] == baseline["evaluations"][:30]


def test_period_filter_and_config_fingerprint(synthetic) -> None:
    cfg = ExperimentConfig("EURUSD", "H1", start_utc="2020-11-09T12:00:00Z")
    res = run_replay(synthetic, cfg)
    assert all(e["decision_at_utc"] >= "2020-11-09T12:00:00Z" for e in res["evaluations"])
    assert (
        cfg.fingerprint()
        == ExperimentConfig("EURUSD", "H1", start_utc="2020-11-09T12:00:00Z").fingerprint()
    )
    assert cfg.fingerprint() != ExperimentConfig("EURUSD", "H1").fingerprint()
    assert ExperimentConfig("EURUSD", "H1", costs=CostAssumptions(spread=0.0001)).fingerprint() != (
        ExperimentConfig("EURUSD", "H1").fingerprint()
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"symbol": "XAUUSD", "timeframe": "H1"},
        {"symbol": "EURUSD", "timeframe": "M5"},
        {"symbol": "EURUSD", "timeframe": "H1", "strategy_id": "breakout_retest"},
        {
            "symbol": "EURUSD",
            "timeframe": "H1",
            "simulation": SimulationAssumptions(max_holding_candles=0),
        },
    ],
)
def test_invalid_configurations_are_refused(kwargs) -> None:
    with pytest.raises(ValueError):
        ExperimentConfig(**kwargs)


# ---------------------------------------------------------------- 3. Phase 4 equivalence
@pytest.mark.parametrize(
    ("direction", "symbols", "level", "symbol", "extra"),
    [
        ("bullish", BUY_SYMBOLS, BUY_LEVEL, "EURUSD", {}),
        ("bearish", SELL_SYMBOLS, SELL_LEVEL, "EURUSD", {}),
        ("bullish", BUY_SYMBOLS, (161.000, 161.100), "USDJPY", {"pivot": 158.300, "atr": 0.32}),
    ],
    ids=["buy-eurusd", "sell-eurusd", "buy-usdjpy"],
)
def test_construction_matches_the_real_phase4(direction, symbols, level, symbol, extra) -> None:
    env = envelope(direction, level=level, symbol=symbol, **extra)
    quote = symbols[f"{symbol}c"]
    phase4 = propose(make_fake(symbols), env, symbol=symbol, costs=synthetic_terms())
    ours = assess(
        env["result"],
        bid=quote["bid"],
        instrument=DEFAULT_INSTRUMENTS[symbol],
        costs=CostAssumptions(spread=round(quote["ask"] - quote["bid"], 6)),
        decision_at=__import__("datetime").datetime(
            2026, 11, 18, 12, tzinfo=__import__("datetime").UTC
        ),
        step_seconds=3600,
        max_holding_candles=None,
    )
    p = phase4["proposal"]
    assert ours["status"] == GROSS_FEASIBLE
    assert ours["entry_reference"] == pytest.approx(p["entry_price"])
    assert ours["stop"] == pytest.approx(p["stop_loss"])
    assert ours["target"] == pytest.approx(p["take_profit"])
    assert round(ours["gross_reward_risk"], 3) == pytest.approx(p["gross_reward_risk"])


@pytest.mark.parametrize(
    ("env_kwargs", "check"),
    [
        ({"level": (1.23900, 1.24000)}, "reward_risk"),  # target too close for 1:2
        ({"selected_level": __import__("risk_fixtures").NO_TARGET}, "target_structure"),
        ({"level": (1.20000, 1.20100)}, "target_direction"),  # below the ask for a BUY
    ],
)
def test_rejections_match_phase4_check_ids(env_kwargs, check) -> None:
    env = envelope(**env_kwargs)
    phase4 = propose(make_fake(), env, costs=synthetic_terms())
    ours = assess(
        env["result"],
        bid=BUY_SYMBOLS["EURUSDc"]["bid"],
        instrument=DEFAULT_INSTRUMENTS["EURUSD"],
        costs=CostAssumptions(spread=0.00008),
        decision_at=__import__("datetime").datetime(
            2026, 11, 18, 12, tzinfo=__import__("datetime").UTC
        ),
        step_seconds=3600,
        max_holding_candles=None,
    )
    assert ours["status"] == REJECTED and ours["reasons"][0]["id"] == check
    assert check in [r["id"] for r in phase4["rejection_reasons"]]


def test_a_non_candidate_is_never_assessed(baseline) -> None:
    assert len(baseline["assessments"]) == baseline["metrics"]["strategy_candidates"]
    assert all(a["status"] != "approved" for a in baseline["assessments"])
    assert baseline["metrics"]["approved_under_assumptions"] == 0  # costs unknown


def test_complete_cost_assumptions_give_a_net_gate() -> None:
    env = envelope(level=BUY_LEVEL)
    common = {
        "bid": BUY_SYMBOLS["EURUSDc"]["bid"],
        "instrument": DEFAULT_INSTRUMENTS["EURUSD"],
        "decision_at": __import__("datetime").datetime(
            2026, 11, 18, 12, tzinfo=__import__("datetime").UTC
        ),
        "step_seconds": 3600,
    }
    cheap = CostAssumptions(0.00008, 0.0, 0.0, 0.0, 2)
    ok = assess(env["result"], costs=cheap, max_holding_candles=24, **common)
    assert ok["status"] == NET_FEASIBLE and ok["net_reward_risk"] == pytest.approx(
        ok["gross_reward_risk"]
    )
    dear = CostAssumptions(0.00008, 0.0004, 0.0001, 0.0, 2)
    bad = assess(env["result"], costs=dear, max_holding_candles=24, **common)
    assert bad["status"] == REJECTED and bad["reasons"][0]["id"] == "net_reward_risk"
    swap = CostAssumptions(0.00008, 0.0, 0.0, 0.00001, 2)
    unbounded = assess(env["result"], costs=swap, max_holding_candles=None, **common)
    assert (
        unbounded["status"] == GROSS_FEASIBLE and unbounded["reasons"][0]["id"] == "holding_unknown"
    )


# ---------------------------------------------------------------- 4. simulation rules
def candle(t, o, h, low, c):
    return {"t": t, "o": o, "h": h, "l": low, "c": c}


T = [f"2026-11-10T{h:02d}:00:00Z" for h in range(24)]
LONG = {"direction": "bullish", "stop": 1.0950, "target": 1.1100}
SHORT = {"direction": "bearish", "stop": 1.1050, "target": 1.0900}
NO_COSTS = CostAssumptions()


def sim(assessment, candles, **kw):
    return simulate(
        assessment,
        candles,
        0,
        step_seconds=3600,
        costs=kw.pop("costs", NO_COSTS),
        max_holding_candles=kw.pop("hold", None),
    )


def test_long_target_and_stop() -> None:
    win = sim(
        LONG,
        [
            candle(T[0], 1.1000, 1.1050, 1.0990, 1.1040),
            candle(T[1], 1.1040, 1.1110, 1.1030, 1.1100),
        ],
    )
    assert win["exit_reason"] == "target" and win["gross_r"] == pytest.approx(2.0)
    assert win["candles_held"] == 2 and win["holding_hours"] == pytest.approx(2.0)
    loss = sim(LONG, [candle(T[0], 1.1000, 1.1010, 1.0940, 1.0960)])
    assert loss["exit_reason"] == "stop" and loss["gross_r"] == pytest.approx(-1.0)


def test_stop_and_target_in_one_candle_is_a_flagged_loss() -> None:
    both = sim(LONG, [candle(T[0], 1.1000, 1.1120, 1.0940, 1.1000)])
    assert both["exit_reason"] == "stop" and both["ambiguous_intrabar"] is True
    assert both["gross_r"] == pytest.approx(-1.0)


def test_gaps_are_filled_conservatively() -> None:
    through_stop = sim(
        LONG,
        [
            candle(T[0], 1.1000, 1.1010, 1.0990, 1.0995),
            candle(T[1], 1.0900, 1.0920, 1.0880, 1.0910),
        ],
    )
    assert through_stop["exit_reason"] == "stop_gap" and through_stop["gross_r"] == pytest.approx(
        -2.0
    )
    through_target = sim(
        LONG,
        [
            candle(T[0], 1.1000, 1.1010, 1.0990, 1.0995),
            candle(T[1], 1.1200, 1.1210, 1.1190, 1.1200),
        ],
    )
    assert through_target["exit_reason"] == "target_gap" and through_target[
        "gross_r"
    ] == pytest.approx(2.0)


def test_unfillable_entry_is_an_opportunity_not_a_trade() -> None:
    out = sim(LONG, [candle(T[0], 1.0940, 1.0960, 1.0930, 1.0950)])
    assert out["outcome"] == UNFILLED


def test_time_exit_and_open_at_end() -> None:
    flat = [candle(T[i], 1.1000, 1.1010, 1.0990, 1.1005) for i in range(5)]
    timed = sim(LONG, flat, hold=3)
    assert timed["exit_reason"] == "time_exit" and timed["candles_held"] == 3
    assert timed["gross_r"] == pytest.approx(0.1)
    assert sim(LONG, flat)["outcome"] == "unresolved"


def test_short_exits_trigger_on_the_ask() -> None:
    costs = CostAssumptions(spread=0.0004)
    # bid high 1.1048 + spread 0.0004 = ask 1.1052 >= stop 1.1050: stopped although bid < stop
    out = sim(SHORT, [candle(T[0], 1.1000, 1.1048, 1.0990, 1.1000)], costs=costs)
    assert out["exit_reason"] == "stop" and out["fill"] == 1.1000
    win = sim(SHORT, [candle(T[0], 1.1000, 1.1010, 1.0890, 1.0900)], costs=costs)
    assert win["exit_reason"] == "target" and win["gross_r"] == pytest.approx(0.01 / 0.005)
    assert win["net_r"] is None  # other cost components unknown


def test_net_r_only_with_complete_costs() -> None:
    costs = CostAssumptions(0.0, 0.0002, 0.0001, 0.0, 2)
    win = sim(LONG, [candle(T[0], 1.1000, 1.1110, 1.0990, 1.1100)], costs=costs)
    assert win["gross_r"] == pytest.approx(2.0) and win["net_r"] == pytest.approx(
        (0.01 - 0.0004) / 0.005
    )


# ---------------------------------------------------------------- 5. metrics
def test_r_statistics() -> None:
    s = _r_stats([2.0, -1.0, -1.0, 2.0, -1.0])
    assert s["win_rate"] == pytest.approx(0.4) and s["expectancy_r"] == pytest.approx(0.2)
    assert s["profit_factor"] == pytest.approx(4 / 3)
    assert s["average_win_r"] == 2.0 and s["average_loss_r"] == -1.0
    assert s["max_drawdown_r"] == pytest.approx(2.0)  # 2 -> 0 after two losses
    assert s["cumulative_return_pct_at_policy_risk"] == pytest.approx(1.0 * 0.5)
    assert _r_stats([1.0])["profit_factor"] is None and _r_stats([])["win_rate"] is None


def test_gross_only_labels_when_costs_are_unknown(baseline) -> None:
    m = baseline["metrics"]
    assert m["labels"] == ["gross_only_cost_incomplete"] and m["net"] is None
    assert m["gross"]["trades"] == m["completed_trades"]
    json.dumps(baseline, allow_nan=False)


def test_end_to_end_with_a_completed_trade_and_aggregation() -> None:
    candles = bars(760)
    cfg = ExperimentConfig(
        "EURUSD",
        "H1",
        costs=CostAssumptions(0.00008, 0.0, 0.0, 0.0, 2),
        simulation=SimulationAssumptions(max_holding_candles=12),
    )
    res = run_replay(candles, cfg)
    m = res["metrics"]
    assert m["labels"] == ["gross_and_net_under_assumptions"]
    assert m["completed_trades"] >= 1 and m["net"]["trades"] == m["completed_trades"]
    assert all(
        t["exit_reason"] in ("stop", "target", "time_exit", "stop_gap", "target_gap")
        for t in res["trades"]
        if t["outcome"] == "completed"
    )
    table = aggregate([res, run_replay(bars(720), ExperimentConfig("EURUSD", "H1"))])
    assert len(table["rows"]) == 2 and {r["timeframe"] for r in table["rows"]} == {"H1"}
    json.dumps(res, allow_nan=False)


# ---------------------------------------------------------------- 6. safety
FORBIDDEN_IMPORTS = (
    "johanna.integrations.live_market",
    "johanna.integrations.adapters",
    "johanna.persistence.journal_store",
    "johanna.persistence.decision_journal",
    "johanna.backend.api",
    "johanna.backend.application",
    "johanna.intelligence.shadow_evaluation",
    "johanna.persistence.app_store",
    "johanna.persistence.market_data",
    "MetaTrader5",
    "socket",
    "urllib",
    "requests",
)


def test_replay_package_is_pure_and_isolated() -> None:
    for path in Path(replay_pkg.__file__).parent.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                assert not name.startswith(FORBIDDEN_IMPORTS), (path.name, name)
        for call in ("datetime.now", "time.time", "open(", "write_text", "order_send", "Path("):
            assert call not in source, (path.name, call)


def test_script_refuses_the_protected_data_directory(tmp_path) -> None:
    script = ROOT / "scripts" / "run_replay.py"
    target = ROOT / "data" / "anything.json"  # never created or read: refused before reading
    out = subprocess.run(
        [
            sys.executable,
            str(script),
            "--candles",
            str(target),
            "--symbol",
            "EURUSD",
            "--timeframe",
            "H1",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.returncode == 2 and "refused" in out.stderr


def test_script_runs_on_an_explicit_synthetic_file(tmp_path) -> None:
    source = tmp_path / "candles.json"
    meta = {"instrument": {"broker_symbol": "EURUSDc", "price_family": "EURUSD"}}
    source.write_text(json.dumps({"metadata": meta, "candles": bars(670)}), encoding="utf-8")
    result = tmp_path / "result.json"
    out = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "run_replay.py"),
            "--candles",
            str(source),
            "--symbol",
            "EURUSD",
            "--broker-symbol",
            "EURUSDc",
            "--timeframe",
            "H1",
            "--out",
            str(result),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["metrics"]["evaluated_candles"] == 10 and not math.isnan(data["window_candles"])
