"""Fix A: strict replay period boundaries (synthetic data only; no real data, no I/O).

The 760-candle synthetic path has a genuine T6 R7 long decided at index 666 and entered at
index 667 (``replay_fixtures``). Placing index 667 at 2023-08-31T23:00Z makes its entry candle
the last candle of the development period (it closes exactly at 2023-09-01T00:00Z); index 668
is then the first out-of-sample candle.
"""

from __future__ import annotations

import copy

import pytest
from replay_fixtures import DECISION, ENTRY, Sealed, bars_with

from johanna.research.replay import (
    FROZEN_PROTOCOL,
    CostAssumptions,
    ExperimentConfig,
    ProtectedPeriodError,
    plan_period,
    run_replay,
)
from johanna.research.replay.metrics import summarise
from johanna.research.replay.simulation import simulate

DEV = FROZEN_PROTOCOL.development
OOS = FROZEN_PROTOCOL.out_of_sample


@pytest.fixture(scope="module")
def dev_bars():
    return bars_with(ENTRY, "2023-08-31T23:00:00Z")


def dev_config(**kw):
    return ExperimentConfig("EURUSD", "H1", start_utc=DEV[0], end_utc=DEV[1], **kw)


@pytest.fixture(scope="module")
def dev_result(dev_bars):
    return run_replay(dev_bars, dev_config())


# 1. a trade opened immediately before the development boundary
def test_trade_opened_just_before_the_development_boundary_is_censored(dev_bars, dev_result):
    assert dev_bars[ENTRY + 1]["t"] == "2023-09-01T00:00:00Z"  # first out-of-sample candle
    (trade,) = dev_result["trades"]
    assert trade["decision_candle_t"] == dev_bars[DECISION]["t"]
    assert trade["entry_t"] == dev_bars[ENTRY]["t"] == trade["last_observed_t"]
    assert trade["outcome"] == "unresolved" and trade["censor_reason"] == "period_end"
    assert trade["gross_r"] is None and trade["net_r"] is None and "exit_reason" not in trade
    period = dev_result["period"]
    assert period["last_readable_candle_t"] == "2023-08-31T23:00:00Z"
    assert period["input_extends_beyond_end"] is True and period["reaches_period_end"] is True
    assert all(e["decision_at_utc"] < DEV[1] for e in dev_result["evaluations"])


# 2. a trade that would otherwise exit using the first out-of-sample candle
def test_first_out_of_sample_candle_cannot_complete_a_development_trade(dev_bars, dev_result):
    crash = copy.deepcopy(dev_bars)
    stop = dev_result["trades"][0]["stop"]
    first_oos = crash[ENTRY + 1]
    first_oos.update(o=stop - 0.001, h=stop - 0.0005, l=stop - 0.002, c=stop - 0.0015)
    # Without a boundary the simulation would finish the trade on that candle (a stop gap) ...
    assessment = next(a for a in dev_result["assessments"] if a["status"].endswith("unknown"))
    unbounded = simulate(
        assessment,
        crash,
        ENTRY,
        step_seconds=3600,
        costs=CostAssumptions(),
        max_holding_candles=None,
    )
    assert unbounded["outcome"] == "completed" and unbounded["exit_t"] == "2023-09-01T00:00:00Z"
    # ... but the development replay never reads it: the result is unchanged and unresolved.
    bounded = run_replay(crash, dev_config())
    assert bounded["trades"] == dev_result["trades"]
    assert bounded["metrics"]["completed_trades"] == 0
    assert bounded["metrics"]["unresolved_trades"] == 1


# 3. a trade still open at the end of the out-of-sample period
def test_trade_open_at_the_out_of_sample_end_is_unresolved() -> None:
    candles = bars_with(ENTRY, "2026-10-30T19:00:00Z")  # Friday: the last trading hours
    plan = plan_period(candles, "H1", OOS[0], OOS[1], 661)
    assert plan.reaches_period_end is True and plan.censor_reason == "period_end"
    assert candles[plan.hi]["t"] == "2026-10-30T20:00:00Z"  # weekly close; nothing later read
    # The replay itself needs a registered run here (Fix B, tests/test_replay_registration.py);
    # the simulation on the planned slice shows the censoring.
    view = candles[plan.lo : plan.hi + 1]
    trade = simulate(
        {"direction": "bullish", "stop": 1.0, "target": 9.0},
        view,
        ENTRY - plan.lo,
        step_seconds=3600,
        costs=CostAssumptions(),
        max_holding_candles=None,
        censor_reason=plan.censor_reason,
    )
    assert trade["outcome"] == "unresolved" and trade["censor_reason"] == "period_end"
    assert trade["last_observed_t"] == "2026-10-30T20:00:00Z"
    with pytest.raises(ProtectedPeriodError):
        run_replay(candles, ExperimentConfig("EURUSD", "H1", start_utc=OOS[0], end_utc=OOS[1]))


def test_input_ending_before_the_period_end_is_censored_as_data_end(dev_bars) -> None:
    short = dev_bars[: ENTRY + 1]  # stops exactly at the boundary: reaches it
    assert plan_period(short, "H1", DEV[0], DEV[1], 661).censor_reason == "period_end"
    shorter = dev_bars[:ENTRY]  # one candle short of the boundary
    plan = plan_period(shorter, "H1", DEV[0], DEV[1], 661)
    assert plan.reaches_period_end is False and plan.censor_reason == "data_end"


# 4. warm-up candles feed the indicators but are never evaluated
def test_warmup_is_read_for_indicators_but_never_evaluated(dev_bars, dev_result) -> None:
    start = dev_result["evaluations"][3]["decision_at_utc"]
    cfg = ExperimentConfig("EURUSD", "H1", start_utc=start, end_utc=DEV[1])
    plan = plan_period(dev_bars, "H1", start, DEV[1], 661)
    assert plan.first_decision - plan.lo == 660  # exactly the 660-candle warm-up
    sealed = [Sealed(c, allow_t=True) if i < plan.lo else c for i, c in enumerate(dev_bars)]
    res = run_replay(sealed, cfg)
    assert res["evaluations"] == dev_result["evaluations"][3:]  # same decisions: warm-up used
    assert res["period"]["warmup_candles"] == 660
    assert res["period"]["first_readable_candle_t"] == dev_bars[plan.lo]["t"]
    assert res["metrics"]["evaluated_candles"] == len(dev_result["evaluations"]) - 3
    assert all(set(c.reads) <= {"t"} for c in sealed[: plan.lo])  # only scanned for time


# 5. nothing after the boundary is accessed
def test_no_candle_after_the_boundary_is_accessed(dev_bars, dev_result) -> None:
    beyond = ENTRY + 1
    sealed = list(dev_bars[:beyond])
    sealed.append(Sealed(dev_bars[beyond], allow_t=True))  # its time shows it is beyond
    sealed += [Sealed(c, allow_t=False) for c in dev_bars[beyond + 1 :]]
    res = run_replay(sealed, dev_config())
    assert res["trades"] == dev_result["trades"]
    assert res["evaluations"] == dev_result["evaluations"]
    assert set(sealed[beyond].reads) == {"t"}
    assert all(c.reads == [] for c in sealed[beyond + 1 :])


def test_decisions_use_only_information_up_to_their_time(dev_bars, dev_result) -> None:
    altered = copy.deepcopy(dev_bars)
    for c in altered[ENTRY + 1 :]:
        c.update(o=c["o"] * 2, h=c["h"] * 2, l=c["l"] * 2, c=c["c"] * 2)
    assert run_replay(altered, dev_config()) == dev_result


# 6. unresolved trades in the metrics
def test_unresolved_trades_are_excluded_from_completed_statistics() -> None:
    completed = [
        {
            "outcome": "completed",
            "gross_r": r,
            "net_r": None,
            "exit_reason": "target" if r > 0 else "stop",
            "candles_held": 3,
            "holding_hours": 3.0,
            "ambiguous_intrabar": False,
        }
        for r in (2.0, -1.0)
    ]
    unresolved = [
        {"outcome": "unresolved", "censor_reason": "period_end", "gross_r": None, "net_r": None},
        {"outcome": "unresolved", "censor_reason": "data_end", "gross_r": None, "net_r": None},
    ]
    m = summarise(
        evaluations=[],
        assessments=[],
        opportunities=[],
        trades=completed + unresolved,
        costs_complete=False,
    )
    assert m["completed_trades"] == 2 and m["gross"]["trades"] == 2
    assert m["gross"]["wins"] == 1 and m["gross"]["losses"] == 1  # unresolved: neither
    assert m["gross"]["cumulative_r"] == 1.0
    assert m["unresolved_trades"] == 2
    assert m["unresolved_by_reason"] == {"data_end": 1, "period_end": 1}
    assert (
        m["statistics_reportable"] is False
        and "not statistical significance" in (m["statistics_rule"])
    )
    thirty = completed * 15
    assert (
        summarise(
            evaluations=[], assessments=[], opportunities=[], trades=thirty, costs_complete=False
        )["statistics_reportable"]
        is True
    )


def test_dev_result_reports_the_unresolved_trade(dev_result) -> None:
    m = dev_result["metrics"]
    assert m["completed_trades"] == 0 and m["gross"]["trades"] == 0
    assert m["unresolved_trades"] == 1 and m["unresolved_by_reason"] == {"period_end": 1}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"start_utc": "2019-01-01T00:30:00Z"},
        {"end_utc": "2023-09-01"},
        {"start_utc": "2023-09-01T00:00:00Z", "end_utc": "2019-01-01T00:00:00Z"},
    ],
)
def test_invalid_period_boundaries_are_refused(kwargs) -> None:
    with pytest.raises(ValueError):
        ExperimentConfig("EURUSD", "H1", **kwargs)


def test_exploratory_run_overlapping_out_of_sample_is_refused(dev_bars) -> None:
    # no end: decisions would continue into the frozen window -> refused before evaluating
    with pytest.raises(ProtectedPeriodError):
        run_replay(dev_bars, ExperimentConfig("EURUSD", "H1"))
