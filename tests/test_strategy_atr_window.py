"""H-3: ATR window-start dependence and the applied convergence safeguard. Synthetic only.

Investigation (unchanged findings):
- the strategy context computes per-candle ATR with T5's own function and period
  (``indicators.atr_series``: Wilder, SMA seed of TR 1..14 at index 14); at the decision candle
  it equals T5's ATR reference exactly;
- Wilder ATR depends on where the window starts through its seed; for the same historical
  candle the difference between two windows is bounded by the seed weight ``(13/14)^(i - 14)``:
  large before T5's convergence point (index 77, seed weight < 0.01), negligible at the end of
  a 661-candle window;
- at an unconverged event candle, two windows over the same candles could disagree on a level's
  clustering tolerance and therefore its membership.

Safeguard (applied): ``strategy_context.window_candles`` keeps a candle's ATR only when it is
valid under T6's own per-candle rule (``features.atr_validity`` -> ``features.value_validity``:
present, finite, converged, positive). Otherwise the ATR is ``None`` and every dependent step
fails closed (``not_evaluable``).
"""

from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest
from strategy_fixtures import breakout_spec, context, flat, iso, level, sweep_spec, t

from johanna.intelligence.analysis import strategy_breakout as br
from johanna.intelligence.analysis import strategy_range as rr
from johanna.intelligence.analysis import strategy_sweep as ls
from johanna.intelligence.analysis.engine import DEFAULT_PARAMETERS as T5
from johanna.intelligence.analysis.features import atr_validity, value_validity
from johanna.intelligence.analysis.indicators import atr_series, seed_weight
from johanna.intelligence.analysis.strategy_context import levels_at, window_candles

PERIOD = T5.atr_period
ALPHA = 1.0 / PERIOD
CONVERGED_INDEX = 77  # first index with seed weight < T5 convergence tolerance (0.01)


def series(n: int = 900):
    """Deterministic synthetic OHLC. Ranges fall at candle 100, where window B starts, so the
    two windows' ATR seeds differ clearly."""
    out, price = [], 1.1000
    for i in range(n):
        rng = 0.0030 if i < 100 else 0.0008 + 0.0004 * ((i * 7) % 5) / 4
        o = price
        c = price + (rng / 3 if (i * 13) % 3 else -rng / 4)
        out.append((o, max(o, c) + rng / 2, min(o, c) - rng / 2, c))
        price = c
    return out


def raw(bars, offset: int = 0):
    """Window candles in the shape T6 hands over (times from ``offset``)."""
    return [
        {"t": iso(t(offset + i)), "o": o, "h": h, "l": low, "c": c, "closure": "tick_observed"}
        for i, (o, h, low, c) in enumerate(bars)
    ]


def window_atr(bars, start: int, length: int = 661):
    w = bars[start : start + length]
    return atr_series([b[1] for b in w], [b[2] for b in w], [b[3] for b in w], PERIOD)


def _norm(value) -> str:
    return json.dumps(value, sort_keys=True, default=str)


# ================================================================ investigation (unchanged)
def test_h3_seed_weight_profile_matches_t5_convergence() -> None:
    assert T5.convergence_tolerance == 0.01 and PERIOD == 14
    assert seed_weight(ALPHA, CONVERGED_INDEX - PERIOD) < 0.01
    assert seed_weight(ALPHA, CONVERGED_INDEX - PERIOD - 1) >= 0.01
    assert seed_weight(ALPHA, 660 - PERIOD) < 1e-20  # the decision candle of a 661 window


def test_h3_same_candle_different_window_starts() -> None:
    bars = series()
    a, b = window_atr(bars, 0), window_atr(bars, 100)  # window B starts 100 candles later
    diffs = {}
    for idx_b in (20, 50, CONVERGED_INDEX, 150, 300, 560):
        va, vb = a[idx_b + 100], b[idx_b]  # the same historical candle
        diffs[idx_b] = abs(va - vb) / va
        assert abs(va - vb) <= seed_weight(ALPHA, idx_b - PERIOD) * 0.01 + 1e-15
    assert diffs[20] > 0.05  # unconverged: materially different
    assert diffs[CONVERGED_INDEX] < 0.02  # T5-converged: within about the tolerance
    assert diffs[300] < 1e-9 and diffs[560] < 1e-12  # far from the start: negligible


def test_h3_context_atr_equals_t5_reference_at_the_decision_candle() -> None:
    from test_strategy_causality import suite_for_real  # noqa: PLC0415

    _, ctx, _ = suite_for_real()
    tolerances = {lvl["tolerance"] for side in ("support", "resistance") for lvl in
                  levels_at(ctx, side, ctx.as_of)}  # fmt: skip
    assert len(tolerances) == 1
    assert tolerances.pop() == ctx.sr_tolerance_atr * ctx.candles[-1].atr
    assert ctx.candles[-1].atr == ctx.atr  # T5/T6 latest ATR14 (same function, same window)


# ================================================================ the applied safeguard
def test_h3_the_rule_is_t6s_own_single_definition() -> None:
    """``window_candles`` and T6's features use the same function (no second formula)."""
    import inspect  # noqa: PLC0415

    from johanna.intelligence.analysis import features, strategy_context  # noqa: PLC0415

    assert "atr_validity(atr, i)" in inspect.getsource(strategy_context.window_candles)
    assert "return atr_validity(atr, j)" in inspect.getsource(features.compute_features)
    series_ = window_atr(series(), 0)
    for i in (0, 14, 50, 76, 77, 200, 660):
        assert atr_validity(series_, i) == value_validity(
            series_, i, ALPHA, PERIOD, T5.convergence_tolerance, positive=True
        )


def test_h3_unconverged_candles_carry_no_atr_converged_ones_are_unchanged() -> None:
    bars = series()[:661]
    candles = window_candles(raw(bars))
    reference = window_atr(bars, 0)
    for c in candles:
        if c.index < CONVERGED_INDEX:
            assert c.atr is None, c.index  # missing (< 14) or not converged (14..76)
        else:
            assert c.atr == reference[c.index]  # converged: the identical value


@pytest.mark.parametrize(
    ("label", "values", "index"),
    [
        ("missing", [None] * 100, 90),
        ("non-finite", [0.001] * 89 + [math.nan] + [0.001] * 10, 89),
        ("infinite", [0.001] * 89 + [math.inf] + [0.001] * 10, 89),
        ("zero", [0.001] * 89 + [0.0] + [0.001] * 10, 89),
        ("negative", [0.001] * 89 + [-0.001] + [0.001] * 10, 89),
        ("unconverged", [0.001] * 100, 40),
    ],
)
def test_h3_invalid_atr_values_are_rejected(label, values, index) -> None:
    ok, reason = atr_validity(values, index)
    assert ok is False and reason, label


def test_h3_zero_range_and_non_finite_candles_carry_no_atr() -> None:
    flat_bars = [(1.1, 1.1, 1.1, 1.1)] * 120  # zero true range: ATR 0
    assert all(c.atr is None for c in window_candles(raw(flat_bars)))
    nan_bars = series()[:120]
    nan_bars[60] = (1.1, math.nan, 1.09, 1.1)  # a non-finite high poisons the recursion
    assert all(c.atr is None for c in window_candles(raw(nan_bars))[60:])


# ---------------------------------------------------------------- consistency across windows
def flip_bars():
    bars = series()
    return bars, window_atr(bars, 0), window_atr(bars, 100)


def flip_contexts():
    """The demonstrated membership flip: the same two pivots and the same event candle (absolute
    candle 130) seen from window A (start 0, index 130, converged) and window B (start 100,
    index 30, unconverged)."""
    bars, a, b = flip_bars()
    tol_a, tol_b = 0.25 * a[130], 0.25 * b[30]
    gap = (tol_a + tol_b) / 2  # merged under one tolerance, split under the other
    pivots = [(1.1000, 102), (1.1000 + gap, 106)]  # absolute candle indices

    def ctx_for(start: int, length: int):
        w = bars[start : start + length]
        swings = tuple(
            {"type": "high", "price": p, "pivot_t": iso(t(i)), "confirmed_at_utc": iso(t(i + 3))}
            for p, i in pivots
        )
        base = context(w, swings=swings)
        cs = window_candles(raw(w, offset=start))
        return replace(base, candles=cs, as_of=t(start + length), as_of_utc=iso(t(start + length)))

    moment = t(131)  # close of absolute candle 130
    return ctx_for(0, 140), ctx_for(100, 40), moment, (a[130], b[30])


def test_h3_the_unconverged_window_rejects_instead_of_reclustering() -> None:
    ctx_a, ctx_b, moment, (atr_a, atr_b) = flip_contexts()
    assert abs(atr_a - atr_b) / atr_a > 0.05  # the raw values really disagree
    known_a = levels_at(ctx_a, "resistance", moment)
    assert [lvl["strength"] for lvl in known_a] == [2]  # converged: one strength-2 level
    assert levels_at(ctx_b, "resistance", moment) is None  # unconverged: refused, not [1, 1]


def test_h3_unconverged_event_atr_is_rejected_in_every_window_where_it_is_unconverged() -> None:
    bars = series()
    for start in (100, 110, 120, 125):  # absolute candle 130 at window index 30, 20, 10, 5
        w = bars[start : start + 40]
        cs = window_candles(raw(w, offset=start))
        assert cs[130 - start].atr is None, start
    for start in (0, 20, 40, 53):  # index 130, 110, 90, 77: converged
        w = bars[start : start + 140]
        cs = window_candles(raw(w, offset=start))
        assert cs[130 - start].atr is not None, start


def breakout_windows(warmup: int):
    """The breakout scenario after ``warmup`` flat candles, with real per-candle ATRs."""
    spec = flat(warmup) + breakout_spec()
    resistance = [level(1.1048, 1.1050, [2 + warmup, 6 + warmup]),
                  level(1.1100, 1.1102, [1 + warmup, 4 + warmup])]  # fmt: skip
    base = context(spec, resistance=resistance)
    cs = window_candles(raw(spec))
    return replace(base, candles=cs, atr=cs[-1].atr)


def test_h3_breakout_never_qualifies_on_an_unconverged_composition() -> None:
    converged = br.evaluate(breakout_windows(100))  # events at indices >= 100
    unconverged = br.evaluate(breakout_windows(10))  # the same events at indices 10..44
    assert converged["setup_status"] == "qualified", converged["reason_codes"]
    assert unconverged["setup_status"] == "not_evaluable"
    assert "br_input_unavailable" in unconverged["reason_codes"]


def sweep_window(warmup: int):
    spec = flat(warmup) + sweep_spec()
    base = context(
        spec,
        resistance=[level(1.1048, 1.1050, [2 + warmup, 6 + warmup])],
        support=[level(1.0993, 1.0995, [3 + warmup, 8 + warmup])],
    )
    cs = window_candles(raw(spec))
    return replace(base, candles=cs, atr=cs[-1].atr)


def test_h3_sweep_returns_not_evaluable_when_its_event_atr_is_unconverged() -> None:
    converged = ls.evaluate(sweep_window(100))
    unconverged = ls.evaluate(sweep_window(10))
    assert converged["setup_status"] == "qualified", converged["reason_codes"]
    assert unconverged["setup_status"] == "not_evaluable"
    assert "ls_input_unavailable" in unconverged["reason_codes"]


@pytest.mark.parametrize("strategy", ["breakout", "sweep"])
def test_h3_an_invalid_event_atr_inside_a_converged_window_fails_closed(strategy) -> None:
    ctx = breakout_windows(100) if strategy == "breakout" else sweep_window(100)
    evaluate = br.evaluate if strategy == "breakout" else ls.evaluate
    code = "br_input_unavailable" if strategy == "breakout" else "ls_input_unavailable"
    event = len(ctx.candles) - 2  # inside the break/sweep and confirmation candles
    broken = replace(ctx, candles=tuple(replace(c, atr=None) if c.index == event else c
                                        for c in ctx.candles))  # fmt: skip
    r = evaluate(broken)
    assert r["setup_status"] == "not_evaluable" and code in r["reason_codes"], r["reason_codes"]


def test_h3_the_status_distinctions_are_preserved() -> None:
    """Unconverged ATR gives not_evaluable; regime still gives range not_applicable; a clean
    converged market without a setup is still not_qualified."""
    ctx = breakout_windows(10)
    assert rr.evaluate(ctx)["setup_status"] == "not_applicable"  # trending: regime decides
    quiet = replace(breakout_windows(100), candles=window_candles(raw(flat(135))))
    quiet = replace(quiet, atr=quiet.candles[-1].atr)
    assert br.evaluate(quiet)["setup_status"] == "not_qualified"
    assert ls.evaluate(quiet)["setup_status"] == "not_qualified"


# ---------------------------------------------------------------- decision time unchanged
def test_h3_decision_time_suite_is_byte_identical_with_and_without_the_safeguard() -> None:
    """On a real pipeline window, the whole four-strategy suite (trend continuation, breakout,
    range, sweep) is identical whether candle ATRs are masked by T6's rule or raw: decision-time
    events only use converged candles."""
    from t6_fixtures import FRESH, trend_bars  # noqa: PLC0415
    from test_window_validation import snapshot  # noqa: PLC0415

    from johanna.intelligence.analysis.decision import (  # noqa: PLC0415
        capture_analysis,
        evaluate_market_snapshot_with_validation,
    )
    from johanna.intelligence.analysis.strategies import trend_continuation  # noqa: PLC0415
    from johanna.intelligence.analysis.strategy_context import build_context  # noqa: PLC0415

    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=FRESH
        )
    result = evaluated["result"]
    ctx = build_context(result, cap.get("t6"), cap.get("analysis"))
    assert len(ctx.candles) == 661
    assert all(c.atr is not None for c in ctx.candles[CONVERGED_INDEX:])
    raw_atr = atr_series([c.h for c in ctx.candles], [c.low for c in ctx.candles],
                         [c.c for c in ctx.candles], PERIOD)  # fmt: skip
    unmasked = replace(
        ctx,
        candles=tuple(
            replace(c, atr=a if a is not None and a > 0 else None)
            for c, a in zip(ctx.candles, raw_atr, strict=True)
        ),
    )
    assert any(c.atr is None for c in ctx.candles[:CONVERGED_INDEX])
    assert all(c.atr is not None for c in unmasked.candles[PERIOD:CONVERGED_INDEX])
    for evaluate in (br.evaluate, rr.evaluate, ls.evaluate):
        assert _norm(evaluate(ctx)) == _norm(evaluate(unmasked))
    assert _norm(trend_continuation(result, ctx)) == _norm(trend_continuation(result, unmasked))
