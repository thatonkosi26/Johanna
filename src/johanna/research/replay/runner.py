"""Deterministic offline replay of the existing trend-continuation strategy.

For every decision candle ``i`` (once a full T6 window is available) the replay builds the T2
snapshot a live read taken just after that candle closed would have produced -- containing
**only candles ``<= i``** -- and runs the unchanged pipeline
``evaluate_market_snapshot_with_validation`` (T2 freshness, T3/T4 window validation, T5
analysis, T6 decision). Nothing after candle ``i`` can reach the decision. Then:

candidate (T6 R7) -> assessment (``replay.assessment``) -> hypothetical trade
(``replay.simulation``, from candle ``i + 1``) -> completed trade or recorded opportunity.

Period boundaries (``replay.periods``): only the warm-up before the first decision and the
candles closing at or before ``end_utc`` are read; a trade still open at the boundary is
``unresolved`` (censored). Decisions inside the frozen out-of-sample window -- and, since
2026-11-21, *reading* any candle that closes after the out-of-sample start (as warm-up,
decision, trade management or a boundary marker's prices) -- need a matching registered
out-of-sample run (``replay.identity``); otherwise the replay is refused before any price is
read. Only the open time of the first candle beyond ``end_utc`` may be read (coverage).

Snapshot construction (historical closed-candle read, stated in every result):
- the decision time is the close of candle ``i``; the tick is 0.5 s after it with bid = the
  close of candle ``i`` (bars are bid) and ask = bid + the assumed spread (bid if unknown);
- every window candle is labelled ``tick_observed``: it closed before the decision time by
  construction (historical data), which is what the live closure evidence establishes;
- no peer symbols are passed, exactly as the live analysis path does (T3 then treats an
  unexplained gap as unknown, i.e. the window is rejected: R1).

Pure and deterministic: no clock, no I/O, no MT5, no journal, no network; same input and
configuration give the same result.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from johanna.intelligence.analysis.decision import evaluate_market_snapshot_with_validation
from johanna.intelligence.analysis.features import required_candles
from johanna.intelligence.analysis.snapshot import build_snapshot
from johanna.research.replay.assessment import FEASIBLE, NOT_A_CANDIDATE, assess
from johanna.research.replay.config import REPLAY_VERSION, ExperimentConfig
from johanna.research.replay.dataset import iso_utc, parse_utc, validate_candles
from johanna.research.replay.identity import (
    RegisteredRun,
    check_authorisation,
    protected_decisions,
    reads_protected_candles,
)
from johanna.research.replay.metrics import summarise
from johanna.research.replay.periods import plan_period
from johanna.research.replay.simulation import simulate

LIMITATIONS = (
    "OHLC-only: the order of the stop and target inside one candle is unknown; the stop is "
    "assumed first (flagged ambiguous_intrabar).",
    "Bars are taken as bid prices; the ask is bid + the assumed spread (unknown spread: zero, "
    "and the result is labelled cost-incomplete).",
    "Entry at the next candle open (or, in the limit-entry variant, at the limit price when a "
    "candle reaches it); no partial fills, requotes or execution delay are modelled.",
    "Phase 4 account-level checks (sizing, margin, daily risk limit, account freshness, broker "
    "volume limits) are not simulated: results are in R, independent of position size.",
    "Closure of historical candles is by construction (closed before the decision time).",
    "Strict period boundaries: candles closing after end_utc are never read; trades open at "
    "the boundary are unresolved (censored) and excluded from completed-trade statistics.",
    "No peer symbols: unexplained gaps reject the window (R1), as in the live path.",
    "Results describe this dataset and configuration only; they are not validated strategy "
    "performance and authorise nothing.",
)


def replay_snapshot(
    window: Sequence[Mapping[str, Any]], config: ExperimentConfig, step_seconds: int
) -> tuple[dict[str, Any], datetime]:
    """The T2 snapshot of a read just after the last window candle closed, and its time."""
    instrument = config.resolved_instrument()
    last_open = parse_utc(window[-1]["t"])
    close = last_open + timedelta(seconds=step_seconds)
    tick_time = close + timedelta(seconds=0.5)
    read = tick_time + timedelta(seconds=1)
    bid = window[-1]["c"]
    spread = config.costs.spread if config.costs.spread is not None else 0.0
    bars = [
        {
            "t": c["t"],
            "o": c["o"],
            "h": c["h"],
            "l": c["l"],
            "c": c["c"],
            "v": c.get("v"),
            "spread_points": c.get("spread_points"),
            "close_t": None,
            "complete": True,
            "closure": "tick_observed",
            "valid": True,
            "issues": [],
        }
        for c in window
    ]
    payload = {
        "symbol": config.symbol,
        "broker_symbol": instrument.broker_symbol,
        "timeframe": config.timeframe,
        "digits": instrument.digits,
        "point": instrument.point,
        "pip_size": instrument.point * 10,
        "bars": bars,
        "rejected_bars": [],
        "quality": {
            "bars_received": len(bars),
            "bars_returned": len(bars),
            "invalid_bars": 0,
            "duplicates_rejected": 0,
            "out_of_order": 0,
        },
        "latest_tick_utc": iso_utc(tick_time),
        "tick": {
            "bid": bid,
            "ask": bid + spread,
            "time_utc": iso_utc(tick_time),
            "retrieved_at_utc": iso_utc(read),
        },
        "retrieved_at_utc": iso_utc(read + timedelta(seconds=0.2)),
        "requested_at_utc": iso_utc(read + timedelta(seconds=0.3)),
        "served_from_cache": False,
        "source": "mt5",  # the bar convention of the replayed data (MT5 history)
        "time_basis": "utc",
        "status": "LIVE",  # T2 input contract: a complete, closed-candle read
        "reason": None,
        "message": None,
    }
    snapshot = build_snapshot(
        payload,
        snapshot_id=f"replay-{config.symbol}-{config.timeframe}-{window[-1]['t']}",
        assembled_at=read + timedelta(seconds=0.5),
    )
    return snapshot, read + timedelta(seconds=0.6)


def _in_period(decision_at: datetime, config: ExperimentConfig) -> bool:
    start = parse_utc(config.start_utc) if config.start_utc else None
    end = parse_utc(config.end_utc) if config.end_utc else None
    return (start is None or decision_at >= start) and (end is None or decision_at < end)


def run_replay(
    candles: Sequence[Mapping[str, Any]],
    config: ExperimentConfig,
    *,
    authorisation: RegisteredRun | None = None,
) -> dict[str, Any]:
    """Replay ``candles`` under ``config`` inside its period (validated; never repaired).

    Only ``candles[plan.lo : plan.hi + 1]`` is read (``replay.periods``). ``authorisation``
    (a claimed out-of-sample registration) is required, and checked, when any readable candle
    closes after the frozen out-of-sample start -- as a decision, warm-up, trade-management or
    marker candle; the check uses open times only and runs before any price is read.
    """
    window_size = required_candles(config.parameters)
    plan = plan_period(candles, config.timeframe, config.start_utc, config.end_utc, window_size)
    step = plan.step_seconds
    # The out-of-sample guard runs on open times only, before any price is read.
    protected_reads = reads_protected_candles(candles, step, plan.lo, plan.hi)
    if protected_reads:
        check_authorisation(authorisation, config=config, candles=candles, plan=plan)
    view = list(candles[plan.lo : plan.hi + 1])  # nothing outside this slice is read below
    report = validate_candles(view, config.timeframe) if view else None
    first = None if plan.first_decision is None else plan.first_decision - plan.lo
    decisions = (
        []
        if first is None
        else [
            i
            for i in range(first, len(view))
            if _in_period(parse_utc(view[i]["t"]) + timedelta(seconds=step), config)
        ]
    )
    if not protected_reads and decisions and protected_decisions(view, step, decisions):
        check_authorisation(authorisation, config=config, candles=candles, plan=plan)
    censor = plan.censor_reason
    evaluations: list[dict[str, Any]] = []
    assessments: list[dict[str, Any]] = []
    opportunities: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    busy_until = -1  # index (in ``view``) of the last candle of the open simulated position
    for i in decisions:
        decision_at = parse_utc(view[i]["t"]) + timedelta(seconds=step)
        window = view[i - window_size + 1 : i + 1]
        snapshot, analysed_at = replay_snapshot(window, config, step)
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot, analysed_at=analysed_at, parameters=config.parameters
        )
        result = evaluated["result"]
        decision = result.get("decision") or {}
        opportunity = result.get("opportunity") or {}
        evaluations.append(
            {
                "candle_t": view[i]["t"],
                "decision_at_utc": iso_utc(decision_at),
                "rule": decision.get("rule"),
                "outcome": decision.get("outcome"),
                "direction": opportunity.get("direction"),
                "failed_conditions": list(opportunity.get("failed_conditions") or []),
                "reasons": list(decision.get("reasons") or []),
            }
        )
        if decision.get("rule") != "R7":
            continue
        assessment = assess(
            result,
            bid=view[i]["c"],
            instrument=config.resolved_instrument(),
            costs=config.costs,
            decision_at=decision_at,
            step_seconds=step,
            max_holding_candles=config.simulation.max_holding_candles,
            entry_mode=config.simulation.entry,
            min_stop_atr=config.simulation.min_stop_atr,
        )
        assessment = {"candle_t": view[i]["t"], **assessment}
        assessments.append(assessment)
        if assessment["status"] == NOT_A_CANDIDATE or assessment["status"] not in FEASIBLE:
            continue
        if not config.simulation.allow_overlap and i <= busy_until:
            opportunities.append({"candle_t": view[i]["t"], "outcome": "skipped_position_open"})
            continue
        trade = simulate(
            assessment,
            view,
            i + 1,
            step_seconds=step,
            costs=config.costs,
            max_holding_candles=config.simulation.max_holding_candles,
            censor_reason=censor,
            expiry_candles=config.simulation.entry_expiry_candles,
        )
        if trade["outcome"] in ("completed", "unresolved"):
            trade = {"decision_candle_t": view[i]["t"], **trade}
            trades.append(trade)
            busy_until = trade.get("exit_index", len(view) - 1)
        else:
            # a waiting limit order occupies the slot like an open position
            busy_until = max(busy_until, trade.pop("last_checked_index", busy_until))
            opportunities.append({"candle_t": view[i]["t"], **trade})
    metrics = summarise(
        evaluations=evaluations,
        assessments=assessments,
        opportunities=opportunities,
        trades=trades,
        costs_complete=config.costs.complete(),
    )
    return {
        "replay_version": REPLAY_VERSION,
        "config": config.describe(),
        "config_fingerprint": config.fingerprint(),
        "dataset": report,
        "period": plan.describe(candles),
        "authorisation": authorisation.experiment_id if authorisation is not None else None,
        "window_candles": window_size,
        "insufficient_history": plan.first_decision is None and plan.readable_count < window_size,
        "evaluations": evaluations,
        "assessments": assessments,
        "opportunities": opportunities,
        "trades": trades,
        "metrics": metrics,
        "limitations": list(LIMITATIONS),
        "note": "Offline historical replay. Hypothetical results only: not trades, not "
        "recommendations, not validated performance.",
    }
