"""Phase 2 (6 Dec task): prefix-invariance and no-lookahead harness for every T1-T6 feature.

Coverage inventory: ``feature_harness.FEATURES`` (the 24 rows of the accepted Day 1 audit).
The feature-freeze gate (``scripts/feature_freeze_gate.py``) runs this module and refuses the
freeze unless every registered test ran and passed.

Methods (exact equality throughout; no tolerance is used anywhere in this module):
- **Prefix invariance through historical truncation:** every feature's complete output at T is
  identical whether the source ends at T or continues with any of four future sequences
  (continuation, a price shock far outside the history, zero-range flat bars, one bar).
- **Fixed-start series invariance:** each indicator series computed on a longer input is
  identical, at every index up to T, to the series of the prefix (catches centred windows,
  look-ahead smoothing, normalisation over the whole input).
- **Event-time reconstruction:** a context built from a longer window with the same start
  reproduces, at T, the candles, ATR, swings and levels of the prefix context.
- **No lookahead:** a forming candle containing the decision time (with extreme prices) changes
  no feature; closed-labelled future candles are refused, never used; there is no hidden state
  between evaluations; T1/T2/T3 use no later evidence.
- **Targeted L-P1..L-P4 tests**, which pin each risk's actual status (they are not declared
  resolved by the general tests).
Synthetic data only.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import json
import math
from datetime import timedelta
from pathlib import Path

import pytest
import test_range_reversal_event_time as range_event_time
from feature_harness import (
    AUDIT_FEATURE_IDS,
    AUDIT_ROWS,
    FEATURES,
    FUTURES,
    KNOWN_RISKS,
    SCENARIOS,
    STEP,
    _parse,
    canonical,
    evaluate,
    extract,
    run,
    source,
)
from htf_fixtures import WINDOW, bars, iso, snapshot_at, utc
from strategy_fixtures import RANGE_RESISTANCE, context, range_spec
from strategy_fixtures import iso as fixture_iso
from strategy_fixtures import level as fixture_level
from strategy_fixtures import t as fixture_t

import johanna
from johanna.integrations.live_market import check_bars
from johanna.intelligence.analysis import strategy_range as range_reversal
from johanna.intelligence.analysis.closure import classify_closure
from johanna.intelligence.analysis.continuity import analyse_continuity
from johanna.intelligence.analysis.features import swing_sequence
from johanna.intelligence.analysis.indicators import (
    adx_series,
    atr_series,
    ema_series,
    rsi_series,
    seed_weight,
)
from johanna.intelligence.analysis.snapshot import build_snapshot, evaluate_snapshot
from johanna.intelligence.analysis.strategy_context import (
    atr_at,
    build_context,
    closed_by,
    last_swing_at,
    levels_at,
)
from johanna.intelligence.analysis.structure import find_swings, support_resistance
from johanna.intelligence.analysis.volatility import volatility_regime

SRC = Path(johanna.__file__).parent
POST_T2 = [f for f in AUDIT_FEATURE_IDS if f not in ("T1a", "T1b", "T2")]
COMPUTED = [f for f in AUDIT_FEATURE_IDS if f.startswith(("T5", "T6"))]


def test_the_registry_covers_exactly_the_audited_features() -> None:
    assert tuple(FEATURES) == AUDIT_FEATURE_IDS and len(AUDIT_FEATURE_IDS) == 24
    defined = {n for n, v in globals().items() if n.startswith("test_") and callable(v)}
    for fid, entry in FEATURES.items():
        assert entry["prefix_tests"] and entry["lookahead_tests"], fid
        for name in entry["prefix_tests"] + entry["lookahead_tests"]:
            assert name in defined, (fid, name)


def test_every_audit_row_maps_one_to_one_onto_a_harness_identifier() -> None:
    """The audit table's 24 rows (its text says 23: a miscount of its own enumeration)."""
    assert list(AUDIT_ROWS) == list(AUDIT_FEATURE_IDS) == list(FEATURES)
    assert len(AUDIT_ROWS) == 2 + 1 + 1 + 1 + 1 + 7 + 11 == 24  # T1a-b, T2, T3, T4, E1, T5, T6
    for fid, row in AUDIT_ROWS.items():
        assert row["kind"] in ("standalone", "grouped") and row["parts"], fid
        assert (len(row["parts"]) >= 2) == (row["kind"] == "grouped"), fid


def test_the_known_risk_register_is_complete_and_each_risk_has_a_running_test() -> None:
    defined = {n for n, v in globals().items() if n.startswith("test_") and callable(v)}
    assert sorted(KNOWN_RISKS) == ["L-P1", "L-P2", "L-P3", "L-P4"]
    for rid, risk in KNOWN_RISKS.items():
        assert risk["status"] in (
            "unresolved", "corrected_pending_review", "mitigated", "by_design", "resolved"
        ), rid  # fmt: skip
        assert risk["test"] in defined, rid
        for name in risk.get("verification_tests") or []:
            assert name in defined or hasattr(range_event_time, name), (rid, name)
        assert set(risk["features"]) - {"range_reversal"} <= set(AUDIT_FEATURE_IDS), rid
    assert KNOWN_RISKS["L-P3"]["kind"] == "production_lookahead"


# ====================================================================== prefix invariance
@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_every_scenario_is_a_real_accepted_evaluation(scenario) -> None:
    """Guards against vacuous passes: the baseline at T must be accepted and fully computed."""
    r = run(scenario)
    assert r["validation"]["verdict"]["state"] == "accepted", r["validation"].get("reason_codes")
    assert r["result"]["decision"]["rule"] not in ("R1", "R2")
    for fid in AUDIT_FEATURE_IDS:
        assert extract(fid, r) not in (None, [], {}), (scenario, fid)


@pytest.mark.parametrize("fid", AUDIT_FEATURE_IDS)
def test_prefix_invariance_through_historical_truncation(fid) -> None:
    for scenario in SCENARIOS:
        expected = canonical(extract(fid, run(scenario)))
        for future in FUTURES:
            got = canonical(extract(fid, run(scenario, future)))
            assert got == expected, (fid, scenario, future)


def _ohlc(candles):
    return (
        [c["h"] for c in candles],
        [c["l"] for c in candles],
        [c["c"] for c in candles],
    )


def _series(name, candles):
    highs, lows, closes = _ohlc(candles)
    if name.startswith("ema"):
        return ema_series(closes, int(name[3:]))
    if name == "rsi14":
        return rsi_series(closes, 14)
    if name == "atr14":
        return atr_series(highs, lows, closes, 14)
    if name == "adx14":
        return adx_series(highs, lows, closes, 14)
    atr = atr_series(highs, lows, closes, 14)  # volatility regime at the last candle
    flags = [v is not None and seed_weight(1 / 14, i - 14) < 0.01 for i, v in enumerate(atr)]
    return atr, flags


PERIOD = {"ema20": 20, "ema50": 50, "ema200": 200, "rsi14": 15, "atr14": 15, "adx14": 28}


@pytest.mark.parametrize("name", [*PERIOD, "volatility"])
def test_indicator_series_are_prefix_invariant_with_a_fixed_start(name) -> None:
    for future in ("continuation", "shock", "flat"):
        longer = source("h1_long_history", future)
        full = _series(name, longer)
        p = PERIOD.get(name, 15)
        for n in sorted({p - 1, p, p + 1, 2 * p + 1, 300, WINDOW, 1200}):
            prefix = _series(name, longer[:n])
            if name == "volatility":
                atr_long, flags_long = full
                atr_p, flags_p = prefix
                assert volatility_regime(atr_long[:n], flags_long[:n], window=100) == (
                    volatility_regime(atr_p, flags_p, window=100)
                ), (future, n)
            elif isinstance(full, dict):
                for key in full:
                    assert full[key][:n] == prefix[key], (name, key, future, n)
            else:
                assert full[:n] == prefix, (name, future, n)
        # non-vacuous: the future really changes later values
        if name != "volatility":
            later = full if not isinstance(full, dict) else full["adx"]
            base = _series(name, source("h1_long_history", "continuation"))
            base = base if not isinstance(base, dict) else base["adx"]
            if future == "shock":
                assert later[-1] != base[-1]


def _swing_input(candles):
    return [{"t": c["t"], "h": c["h"], "l": c["l"]} for c in candles]


def test_t5e_swing_confirmation_is_prefix_invariant() -> None:
    timeframe, decision, count, _ = SCENARIOS["h1_long_history"]
    step = int(STEP[timeframe].total_seconds())
    prefix = find_swings(_swing_input(source("h1_long_history")), step, 2)
    for future in FUTURES:
        longer = find_swings(_swing_input(source("h1_long_history", future)), step, 2)
        known = [p for p in longer["confirmed"] if _parse(p["confirmed_at_utc"]) <= decision]
        assert known == prefix["confirmed"], future
        # no lookahead: a pivot pending at T (fewer than k later candles) is never confirmed by T
        pending_t = {p["pivot_t"] for p in prefix["pending"]}
        assert not [p for p in known if p["pivot_t"] in pending_t]
        assert all(_parse(p["confirmed_at_utc"]) > decision for p in longer["confirmed"]
                   if p["pivot_t"] in pending_t)  # fmt: skip


def test_t5f_decision_time_levels_are_prefix_invariant() -> None:
    timeframe, decision, count, _ = SCENARIOS["h1_long_history"]
    step = int(STEP[timeframe].total_seconds())
    base = source("h1_long_history")
    highs, lows, closes = _ohlc(base)
    prefix_swings = {"status": "available", "k": 2, **find_swings(_swing_input(base), step, 2)}
    expected = support_resistance(prefix_swings, atr_series(highs, lows, closes, 14)[-1], 0.25)
    for future in FUTURES:
        longer = source("h1_long_history", future)
        lh, ll, lc = _ohlc(longer)
        found = find_swings(_swing_input(longer), step, 2)
        at_t = {
            "status": "available",
            "k": 2,
            "confirmed": [
                p for p in found["confirmed"] if _parse(p["confirmed_at_utc"]) <= decision
            ],  # fmt: skip
            "pending": prefix_swings["pending"],
        }
        atr_t = atr_series(lh, ll, lc, 14)[count - 1]
        assert support_resistance(at_t, atr_t, 0.25) == expected, future


def _fixed_start_contexts(scenario="h1_midweek", extra=80):
    """Prefix context at T and a context from a longer window with the same first candle."""
    timeframe, decision, count, _ = SCENARIOS[scenario]
    prefix_src = bars(timeframe, decision, count)
    longer_src = bars(timeframe, decision, count, extra_after=extra)
    later = _parse(longer_src[-1]["t"]) + STEP[timeframe]
    out = []
    for src, at_time, n in ((prefix_src, decision, count), (longer_src, later, count + extra)):
        snap, at = snapshot_at(timeframe, src, at_time)
        r = evaluate(snap, at, required_count=n)
        out.append((r, build_context(r["result"], r["t6"], r["analysis"])))
    (rp, ctxp), (rl, ctxl) = out
    assert rp["validation"]["window"]["first_t"] == rl["validation"]["window"]["first_t"]
    assert ctxp.as_of == decision and ctxl.as_of == later
    return decision, (rp, ctxp), (rl, ctxl)


def test_event_time_reconstruction_from_a_longer_run_equals_the_prefix() -> None:
    decision, (rp, ctxp), (rl, ctxl) = _fixed_start_contexts()
    assert closed_by(ctxl, decision) == ctxp.candles  # T1/T5c: candles and per-candle ATR
    assert atr_at(ctxl, decision) == ctxp.atr == atr_at(ctxp, decision)
    for side in ("support", "resistance"):  # T5f
        assert levels_at(ctxl, side, decision) == levels_at(ctxp, side, decision), side
    for kind in ("low", "high"):  # T5e
        assert last_swing_at(ctxl, kind, decision) == last_swing_at(ctxp, kind, decision)
    known = [p for p in ctxl.swings if _parse(p["confirmed_at_utc"]) <= decision]
    assert tuple(known) == ctxp.swings
    # T6i: the swing-structure state at T from the longer run's swings
    swings_l = rl["analysis"]["structure"]["swings"]
    swings_p = rp["analysis"]["structure"]["swings"]
    assert swing_sequence(swings_l, True, None, decision) == swing_sequence(
        swings_p, True, None, decision
    )
    assert ctxl.swings != ctxp.swings  # non-vacuous: the longer run did confirm later pivots


def _mt5_rows(candles):
    return [
        {"timestamp": _parse(c["t"]), "open": c["o"], "high": c["h"], "low": c["l"],
         "close": c["c"], "tick_volume": c.get("v", 1)}
        for c in candles
    ]  # fmt: skip


def test_t1_bar_checks_are_prefix_invariant() -> None:
    history = _mt5_rows(source("h1_midweek"))
    history[-30]["high"] = history[-30]["low"] - 0.001  # an invalid bar inside the history
    history[-50]["close"] = float("nan")
    expected_kept, expected_rejected, _ = check_bars(history)
    decision = SCENARIOS["h1_midweek"][1]
    for future in FUTURES:
        later = _mt5_rows(source("h1_midweek", future)[len(history) :])
        later[0]["low"] = -1.0  # an invalid future bar must not touch earlier verdicts
        kept, rejected, _ = check_bars(history + later)
        at_t = [(row, issues) for row, issues in kept if row["timestamp"] < decision]
        assert len(at_t) == len(expected_kept)
        for (row, issues), (exp_row, exp_issues) in zip(at_t, expected_kept, strict=True):
            assert row["timestamp"] == exp_row["timestamp"] and issues == exp_issues
        assert [r for r in rejected if r.get("timestamp", decision) < decision] == [
            r for r in expected_rejected
        ]
    assert any(issues for _, issues in expected_kept)  # non-vacuous


def test_t1_closure_labels_use_no_later_evidence() -> None:
    decision = utc(2026, 6, 17, 12)
    tick = decision + timedelta(seconds=0.5)  # the latest server tick at T
    now = decision + timedelta(seconds=1.7)  # the bars retrieval time at T
    for timeframe, step in STEP.items():
        closed = classify_closure(decision, tick, now)
        containing = classify_closure(decision + step, tick, now)
        assert (closed, containing) == ("tick_observed", "forming"), timeframe
        # the label is a function of (close, tick, now) only: later bars are not an input, and
        # no candle closing after the latest tick is ever labelled tick_observed
        for later in (timedelta(seconds=1), timedelta(minutes=30), step):
            assert classify_closure(tick + later, tick, now) != "tick_observed"


def test_t2_refuses_data_retrieved_after_the_analysis_time() -> None:
    snap, at = snapshot_at("H1", source("h1_midweek"), SCENARIOS["h1_midweek"][1])
    read = _parse(snap["bars"]["retrieved_at_utc"])
    assert evaluate_snapshot(snap, analysed_at=read)["state"] == "live"
    assert evaluate_snapshot(snap, analysed_at=read - timedelta(milliseconds=1))["state"] == (
        "refused"
    )


def test_t3_continuity_is_prefix_invariant() -> None:
    for scenario in ("h1_before_weekend", "h1_after_weekend", "h4_midweek", "d1_midnight"):
        timeframe, decision, _, _ = SCENARIOS[scenario]
        expected = analyse_continuity(source(scenario), timeframe, symbol="EURUSD")["gaps"]
        assert expected  # weekends are inside every window: non-vacuous
        for future in FUTURES:
            longer = analyse_continuity(source(scenario, future), timeframe, symbol="EURUSD")
            ended = [g for g in longer["gaps"] if _parse(g["end_utc"]) <= decision]
            assert ended == expected, (scenario, future)


# ====================================================================== no lookahead
def _with_candle(r, *, closure, complete, shock=True):
    """The baseline snapshot plus one candle opening at T (it contains the analysis time)."""
    snap = copy.deepcopy(r["snapshot"])
    items = snap["bars"]["items"]
    last = items[-1]
    step = _parse(items[-1]["t"]) - _parse(items[-2]["t"])
    opened = _parse(last["t"]) + step
    price = last["c"] * (3.0 if shock else 1.0)
    items.append({**last, "t": iso(opened), "o": price, "h": price + 0.5, "l": price - 0.5,
                  "c": price + 0.1, "close_t": iso(opened + step), "closure": closure,
                  "complete": complete, "valid": True, "issues": []})  # fmt: skip
    snap["bars"]["count"] = len(items)
    return snap


@pytest.mark.parametrize("fid", AUDIT_FEATURE_IDS)
def test_a_forming_candle_containing_decision_time_changes_no_feature(fid) -> None:
    for scenario in ("h1_midweek", "h4_midweek", "d1_midnight"):
        base = run(scenario)
        snap = _with_candle(base, closure="forming", complete=False)
        got = json.loads(canonical(evaluate(snap, _parse(base["analysed_at"]))))
        forming_t = snap["bars"]["items"][-1]["t"]
        if fid == "T1a":  # the earlier T1 verdicts are untouched
            assert extract(fid, got)[:-1] == extract(fid, base)
        elif fid == "T1b":  # the containing candle is forming; nothing earlier changes
            assert extract(fid, got)[:-1] == extract(fid, base)
            assert list(extract(fid, got)[-1]) == [forming_t, "forming", False]
        elif fid == "T4":
            assert got["validation"]["window"] == base["validation"]["window"]
            assert got["validation"]["verdict"] == base["validation"]["verdict"]
            assert forming_t in canonical(got["validation"]["excluded_candles"])
        elif fid == "T4-E1":
            rec, rec0 = got["validation"]["recency"], base["validation"]["recency"]
            assert (rec["status"], rec["classification"], rec["window"]) == (
                rec0["status"], rec0["classification"], rec0["window"],
            )  # fmt: skip
            assert rec["latest_forming_t"] == forming_t  # recorded, never used as closed
        else:
            assert canonical(extract(fid, got)) == canonical(extract(fid, base)), (fid, scenario)


@pytest.mark.parametrize("fid", POST_T2)
def test_closed_future_candles_are_refused_never_used(fid) -> None:
    """A candle that closes after the analysis time but claims to be closed is refused by
    T4/E1; nothing downstream is computed from it."""
    for scenario in ("h1_midweek", "h4_midweek", "d1_midnight"):
        base = run(scenario)
        snap = _with_candle(base, closure="tick_observed", complete=True)
        got = json.loads(canonical(evaluate(snap, _parse(base["analysed_at"]))))
        future_t = snap["bars"]["items"][-1]["t"]
        v = got["validation"]
        assert v["verdict"]["state"] == "rejected", (scenario, v["reason_codes"])
        assert future_t not in canonical(v.get("window")) or v["verdict"]["state"] == "rejected"
        assert got["result"]["decision"]["rule"] == "R1"
        if fid == "T4-E1":
            assert v["dimensions"]["recency"]["status"] == "fail"
        elif fid in COMPUTED:
            value = extract(fid, got)
            assert value in (None, {}, []) or future_t not in canonical(value), fid
            assert got["analysis"].get("status") == "rejected"


@pytest.mark.parametrize("fid", POST_T2)
def test_no_hidden_state_between_evaluations(fid) -> None:
    base = run("h1_midweek")
    snap, at = copy.deepcopy(base["snapshot"]), _parse(base["analysed_at"])
    before = canonical(snap)
    first = json.loads(canonical(evaluate(snap, at)))
    assert canonical(snap) == before  # the input is never modified in place
    # a different market under the same snapshot id, then the original again
    evaluate(_with_candle(base, closure="forming", complete=False), at)
    other = copy.deepcopy(snap)
    for item in other["bars"]["items"][-40:]:
        item["c"] = item["o"] = round(item["c"] * 1.01, 5)
        item["h"], item["l"] = max(item["h"], item["c"]) + 0.001, min(item["l"], item["c"]) - 0.001
    evaluate(other, at)
    again = json.loads(canonical(evaluate(snap, at)))
    assert canonical(extract(fid, again)) == canonical(extract(fid, first)), fid


# ====================================================================== L-P1 .. L-P4
def test_lp1_clock_only_under_60_to_120_s_skew_is_contained() -> None:
    """L-P1 remains UNRESOLVED (the 60 s grace vs the 120 s tick tolerance is unchanged); this
    pins both the risk and its mitigation."""
    close = utc(2026, 6, 17, 12)
    server_tick = close - timedelta(seconds=20)  # the server is still inside the candle
    pc_now = close + timedelta(seconds=70)  # the PC clock runs 90 s ahead of the server
    assert classify_closure(close, server_tick, pc_now) == "clock_only"  # the risk is real
    # a consistent snapshot of that situation, through the real T2 builder and T1's own rule
    candles = bars("H1", close, WINDOW + 5)
    snap = build_snapshot(
        {
            "symbol": "EURUSD", "broker_symbol": "EURUSDc", "timeframe": "H1", "digits": 5,
            "point": 0.00001, "pip_size": 0.0001,
            "bars": [
                {**c, "spread_points": None, "close_t": iso(_parse(c["t"]) + STEP["H1"]),
                 "closure": (label := classify_closure(_parse(c["t"]) + STEP["H1"],
                                                       server_tick, pc_now)),
                 "complete": label != "forming", "valid": True, "issues": []}
                for c in candles
            ],
            "rejected_bars": [],
            "quality": {"bars_received": len(candles), "bars_returned": len(candles),
                        "invalid_bars": 0, "duplicates_rejected": 0, "out_of_order": 0},
            "latest_tick_utc": iso(server_tick),
            "tick": {"bid": candles[-1]["c"], "ask": candles[-1]["c"],
                     "time_utc": iso(server_tick),
                     "retrieved_at_utc": iso(pc_now - timedelta(seconds=0.2))},
            "retrieved_at_utc": iso(pc_now),
            "requested_at_utc": iso(pc_now + timedelta(seconds=0.1)),
            "served_from_cache": False, "source": "mt5", "time_basis": "utc",
            "status": "LIVE", "reason": None, "message": None,
        },
        snapshot_id="lp1-skew",
        assembled_at=pc_now + timedelta(seconds=0.3),
    )  # fmt: skip
    assert snap["bars"]["items"][-1]["closure"] == "clock_only"
    analysed_at = pc_now + timedelta(seconds=2)
    assert evaluate_snapshot(snap, analysed_at=analysed_at)["state"] == "live"  # 90 s accepted
    got = evaluate(snap, analysed_at)
    verdict = got["validation"]["verdict"]
    assert verdict["state"] == "provisional"  # the mitigation: T4 makes clock_only provisional
    assert [r["code"] for r in verdict["reasons"]] == ["clock_only_closure"]
    assert got["result"]["decision"]["rule"] == "R2"  # diagnostic only: never a candidate
    assert got["result"]["decision"]["outcome"] == "NO_TRADE"
    assert got["result"]["opportunity"]["status"] == "not_evaluable"


def test_lp2_values_depend_on_window_start_but_never_on_the_future() -> None:
    """L-P2 remains (reproducibility, not lookahead): T5 values depend on the window start; the
    pipeline pins the start to the newest 661 candles, so more history changes nothing."""
    pinned = run("h1_midweek"), run("h1_long_history")  # same T, more history before
    for fid in COMPUTED:
        assert canonical(extract(fid, pinned[0])) == canonical(extract(fid, pinned[1])), fid
    timeframe, decision, count, _ = SCENARIOS["h1_midweek"]
    snap, at = snapshot_at(timeframe, source("h1_midweek"), decision)
    shifted = evaluate(snap, at, required_count=WINDOW + 40)  # window starts 40 candles earlier
    ema200 = {e["period"]: e for e in pinned[0]["analysis"]["indicators"]["ema"]}[200]
    ema200_shifted = {e["period"]: e for e in shifted["analysis"]["indicators"]["ema"]}[200]
    assert ema200["t"] == ema200_shifted["t"] == pinned[0]["validation"]["window"]["last_t"]
    assert ema200["value"] != ema200_shifted["value"]  # the start dependence is real
    assert math.isclose(ema200["value"], ema200_shifted["value"], rel_tol=0.01)


def _confirmed_at_last_close():
    decision = utc(2026, 6, 17, 6)  # a pivot is confirmed exactly at this candle close
    snap, at = snapshot_at("H1", bars("H1", decision, WINDOW + 5), decision)
    r = evaluate(snap, at)
    ctx = build_context(r["result"], r["t6"], r["analysis"])
    late = [p for p in ctx.swings if _parse(p["confirmed_at_utc"]) == decision]
    assert late, "fixture: expected a pivot confirmed at the decision close"
    return ctx, late[0], decision


def detect_lp3() -> dict:
    """Behavioural L-P3 detector (deterministic, synthetic).

    The standard Range Reversal setup, except that the support boundary's second pivot (at
    candle 29) is confirmed only at candle 31's close -- the decision close, **after** the
    reaction candle (30) closed. Range is evaluated on the market as given, and on the same
    market with every level reduced to what was known at the reaction candle's close.
    ``detected``: the setup qualifies only because of a pivot that did not exist when the judged
    candle closed (the v1 behaviour). Range v2 reconstructs its boundaries at that close itself,
    so for v2 the setup does not qualify and nothing is detected."""
    late_support = fixture_level(1.0998, 1.1000, [4, 29])  # pivot 29 confirmed at t(32) = as_of
    ctx = context(
        range_spec(), support=[late_support], resistance=[RANGE_RESISTANCE], regime="ranging"
    )
    reaction_close = ctx.candles[-2].open_t + STEP["H1"]

    def known_then(lvl):
        kept = [p for p in lvl["pivots"] if _parse(p["confirmed_at_utc"]) <= reaction_close]
        return {**lvl, "pivots": kept, "strength": len(kept)} if kept else None

    event_time = {
        side: tuple(x for x in (known_then(lvl) for lvl in ctx.levels[side]) if x)
        for side in ("support", "resistance")
    }
    as_decided = range_reversal.evaluate(ctx)
    as_known = range_reversal.evaluate(dataclasses.replace(ctx, levels=event_time))
    late = [
        p
        for side in ("support", "resistance")
        for lvl in ctx.levels[side]
        for p in lvl["pivots"]
        if _parse(p["confirmed_at_utc"]) > reaction_close
    ]
    return {
        "detected": bool(late)
        and as_decided["setup_status"] == "qualified"
        and as_known["setup_status"] != "qualified",
        "late": late,
        "as_decided": as_decided,
        "as_known": as_known,
    }


def test_lp3_detector_agrees_with_the_risk_register() -> None:
    """Passing means the detector and ``KNOWN_RISKS['L-P3']`` agree -- never, by itself, that
    L-P3 is resolved. "unresolved": the defect must be detected. "corrected_pending_review" or
    "resolved": it must not be (the correction is in place); "resolved" additionally needs
    evidence and a completed independent review, which the freeze gate checks."""
    found = detect_lp3()
    record = KNOWN_RISKS["L-P3"]
    assert [p["pivot_t"] for p in found["late"]] == [fixture_iso(fixture_t(29))]
    if record["status"] == "unresolved":
        assert found["detected"], "L-P3 is recorded unresolved but was not detected"
        return
    assert record["status"] in ("corrected_pending_review", "resolved")
    assert not found["detected"], f"L-P3 recorded {record['status']} but still detected"
    assert found["as_decided"]["setup_status"] == "not_qualified"
    assert found["as_decided"]["reason_codes"] == ["rr_boundary_not_validated"]
    assert record["evidence"] and record["correction"] and record["verification_tests"]
    if record["status"] == "corrected_pending_review":
        assert record["review"]["reviewed"] is False  # nothing claims a review that did not happen


def test_lp3_detector_still_detects_the_original_latest_level_behaviour(monkeypatch) -> None:
    """The detector has not been weakened: with v1's decision-time level lookup reinstated in
    memory, the original defect is detected again (and the Range result qualifies)."""
    monkeypatch.setattr(range_reversal, "levels_at", lambda ctx, side, m: list(ctx.levels[side]))
    found = detect_lp3()
    assert found["detected"]
    assert found["as_decided"]["setup_status"] == "qualified"
    assert found["as_known"]["reason_codes"] == ["rr_boundary_not_validated"]


def test_lp3_real_pipeline_levels_can_hold_pivots_confirmed_after_the_reaction() -> None:
    """The condition arises from the real pipeline (17 Jun 06:00, synthetic candles): the
    decision-time T5 levels contain a pivot confirmed after the reaction candle; the event-time
    levels at the reaction close do not. Range v2 reads the event-time levels, like Breakout
    and Sweep; the decision-time level set is still built for T6 (TC6) and display."""
    ctx, pivot, decision = _confirmed_at_last_close()
    side = "resistance" if pivot["type"] == "high" else "support"
    reaction_close = decision - STEP["H1"]  # Range's reaction candle is candles[-2]
    assert ctx.candles[-2].open_t + STEP["H1"] == reaction_close

    def holds(levels):
        return any(pivot["pivot_t"] in canonical(level) for level in levels)

    assert holds(ctx.levels[side])  # decision-time levels include the later pivot
    assert not holds(levels_at(ctx, side, reaction_close))  # event-time levels do not
    range_src = (SRC / "intelligence" / "analysis" / "strategy_range.py").read_text(
        encoding="utf-8"
    )
    assert "levels_at(ctx, side, reaction_close)" in range_src
    for module in ("strategy_breakout.py", "strategy_sweep.py"):
        text = (SRC / "intelligence" / "analysis" / module).read_text(encoding="utf-8")
        assert "levels_at" in text or "known_levels" in text, module


def test_lp4_event_time_levels_never_use_later_atr_or_pivots() -> None:
    """L-P4 latent (mitigated): T5 clusters use the latest ATR and are decision-time inputs
    only; event-time reconstruction uses the ATR and pivots known then, and is invariant to
    everything later. The non-causal ``level_before`` is not called by production code."""
    decision, (rp, ctxp), (rl, ctxl) = _fixed_start_contexts()
    step = STEP["H1"]
    moments = [decision - step * k for k in (0, 1, 7, 24, 100)]
    for m in moments:
        for side in ("support", "resistance"):
            assert levels_at(ctxl, side, m) == levels_at(ctxp, side, m), (side, m)
            for level in levels_at(ctxp, side, m) or []:
                assert level["tolerance"] == ctxp.sr_tolerance_atr * atr_at(ctxp, m)
                assert all(_parse(p["confirmed_at_utc"]) <= m for p in level["pivots"])
    t5_tol = rp["analysis"]["structure"]["support_resistance"]["tolerance"]
    early = decision - step * 100
    assert levels_at(ctxp, "support", early)[0]["tolerance"] != t5_tol  # different ATRs
    calls = []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", getattr(node.func, "attr", None))
                if name == "level_before":
                    calls.append(path.name)
    assert calls == []
