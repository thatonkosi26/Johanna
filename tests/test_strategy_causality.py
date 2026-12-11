"""Strategy causality (verification corrections D-2, D-3, D-4). Synthetic data only.

- D-2: breakout and sweep levels are reconstructed **as they stood at the event time**; a
  pivot confirmed later can never change a historical level's membership, strength, edges or
  eligibility.
- D-3: the sweep's initial breach, furthest penetration, reclaim and confirmation are recorded
  in chronological order; the structure reference remains the furthest extreme.
- D-4: prefix invariance -- a strategy evaluated at T on the prefix equals the same strategy
  evaluated explicitly at T (``context_at``) on a longer sequence.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from strategy_fixtures import (
    HIGHER_RESISTANCE,
    RESISTANCE,
    SUPPORT_BELOW,
    breakout_spec,
    context,
    flat,
    iso,
    level,
    range_spec,
    sweep_spec,
    swing_record,
    swings_from,
    t,
    t6_market,
)

from johanna.intelligence.analysis import strategy_breakout as br
from johanna.intelligence.analysis import strategy_range as rr
from johanna.intelligence.analysis import strategy_sweep as ls
from johanna.intelligence.analysis.strategy_context import (
    build_context,
    context_at,
    historical_market,
    level_before,
    levels_at,
)


def _norm(result: dict) -> str:
    return json.dumps(result, sort_keys=True, default=str)


def composition(levels) -> list[tuple]:
    return [
        (lvl["low"], lvl["high"], lvl["strength"], tuple(p["pivot_t"] for p in lvl["pivots"]))
        for lvl in levels
    ]


# ================================================================ D-2: causal level composition
# Resistance pivots A (1.1048, candle 2) and B (1.1050, candle 6) are confirmed early and form
# one strength-2 level. C (1.1046) is confirmed later (candle 23, after the breakout search
# window opened at candle 15). With C, full-window clustering regroups: {C, A} and {B}.
PIVOT_A = swing_record("high", 1.1048, 2)
PIVOT_B = swing_record("high", 1.1050, 6)
PIVOT_C = swing_record("high", 1.1046, 20)  # confirmed at candle 23's close


def probe_spec():
    spec = breakout_spec()
    o, h, low, c = spec[20]
    spec[20] = (o, 1.1046, low, c)  # the candle carrying the later pivot C
    return spec


def probe_context(spec=None, extra=()):
    swings = swings_from(resistance=[HIGHER_RESISTANCE]) + (PIVOT_A, PIVOT_B, PIVOT_C, *extra)
    ctx = context(spec or probe_spec(), swings=swings)
    full = levels_at(ctx, "resistance", ctx.as_of)  # what T5 reports at the decision candle
    return replace(ctx, levels={"support": (), "resistance": tuple(full)})


def test_d2_probe_full_window_clustering_regroups_the_early_pivots() -> None:
    ctx = probe_context()
    window_open = ctx.candles[len(ctx.candles) - 20].open_t
    full = [lvl for lvl in ctx.levels["resistance"] if lvl["low"] < 1.11]
    assert composition(full) == [
        (1.1046, 1.1048, 2, (iso(t(2)), iso(t(20)))),
        (1.1050, 1.1050, 1, (iso(t(6)),)),
    ]
    # the old method (filter today's clusters) loses the historical strength-2 level
    filtered = [level_before(lvl, window_open) for lvl in full]
    assert [k["strength"] for k in filtered] == [1, 1]
    # the causal reconstruction keeps the level as it stood when the window opened
    causal = [lvl for lvl in levels_at(ctx, "resistance", window_open) if lvl["low"] < 1.11]
    assert composition(causal) == [(1.1048, 1.1050, 2, (iso(t(2)), iso(t(6))))]


def test_d2_breakout_keeps_the_historical_level_composition() -> None:
    r = br.evaluate(probe_context())
    assert r["setup_status"] == "qualified", r["reason_codes"]
    zone = next(a for a in r["annotations"] if a["role"] == "broken_level")
    assert (zone["low"], zone["high"], zone["from_t"]) == (1.1048, 1.1050, iso(t(2)))
    assert r["events"][0]["kind"] == "accepted_break"
    # identical to the same market without the later pivot C at all
    without_c = context(probe_spec(), swings=swings_from(resistance=[HIGHER_RESISTANCE])
                        + (PIVOT_A, PIVOT_B))  # fmt: skip
    without_c = replace(without_c, levels=probe_context().levels)
    assert _norm(br.evaluate(without_c)) == _norm(r)


@pytest.mark.parametrize("price", [1.1044, 1.1046, 1.1049, 1.1050, 1.1051, 1.1053])
def test_d2_no_later_pivot_alters_the_event_time_levels(price) -> None:
    base = probe_context()
    window_open = base.candles[len(base.candles) - 20].open_t
    later = swing_record("high", price, 18)  # confirmed at candle 21 > window open (15)
    ctx = probe_context(extra=(later,))
    assert composition(levels_at(ctx, "resistance", window_open)) == composition(
        levels_at(base, "resistance", window_open)
    )
    assert br.evaluate(ctx)["events"] == br.evaluate(base)["events"]


def test_d2_candles_after_the_event_cannot_alter_its_levels() -> None:
    ctx = probe_context()
    window_open = ctx.candles[15].open_t
    before = composition(levels_at(ctx, "resistance", window_open))
    # later candles with a very different ATR (would change a tolerance read at the end)
    wild = tuple(replace(c, atr=0.01) if c.index >= 15 else c for c in ctx.candles)
    assert composition(levels_at(replace(ctx, candles=wild), "resistance", window_open)) == before


def test_d2_sweep_keeps_the_historical_reference_composition() -> None:
    spec = sweep_spec()
    swings = swings_from(support=[SUPPORT_BELOW]) + (PIVOT_A, PIVOT_B)
    base = context(spec, swings=swings, support=[SUPPORT_BELOW])
    later = swing_record("high", 1.1046, 27)  # confirmed at candle 30 > window open (26)
    probed = context(spec, swings=swings + (later,), support=[SUPPORT_BELOW])
    r_base, r_probe = ls.evaluate(base), ls.evaluate(probed)
    assert r_base["setup_status"] == r_probe["setup_status"] == "qualified"
    assert r_probe["events"] == r_base["events"]
    assert r_probe["structure_reference"] == r_base["structure_reference"]
    zone = next(a for a in r_probe["annotations"] if a["role"] == "swept_reference")
    assert (zone["low"], zone["high"], zone["from_t"]) == (1.1048, 1.1050, iso(t(2)))


def test_d2_the_sweep_last_swing_is_the_one_known_at_the_window_open() -> None:
    spec = sweep_spec()
    early = swing_record("high", 1.1050, 6)
    late = swing_record("high", 1.1036, 26)  # confirmed at candle 29, after the open (26)
    ctx = context(spec, swings=(early, late), support=[SUPPORT_BELOW])
    r = ls.evaluate(ctx)
    assert r["setup_status"] == "qualified"
    swept = next(a for a in r["annotations"] if a["role"] == "swept_reference")
    assert swept["price"] == 1.1050 and swept["from_t"] == iso(t(6))


@pytest.mark.parametrize(
    "corrupt",
    [
        lambda s: {**s, "confirmed_at_utc": None},
        lambda s: {**s, "confirmed_at_utc": "not-a-time"},
        lambda s: {**s, "price": float("nan")},
        lambda s: {**s, "type": "middle"},
        lambda s: {k: v for k, v in s.items() if k != "pivot_t"},
    ],
)
def test_d2_invalid_pivot_records_fail_closed(corrupt) -> None:
    swings = list(swings_from(resistance=[RESISTANCE, HIGHER_RESISTANCE]))
    swings[0] = corrupt(swings[0])
    ctx = context(breakout_spec(), swings=swings, resistance=[RESISTANCE, HIGHER_RESISTANCE])
    assert levels_at(ctx, "resistance", ctx.as_of) is None
    r = br.evaluate(ctx)
    assert r["setup_status"] == "not_evaluable" and "br_input_unavailable" in r["reason_codes"]
    s = ls.evaluate(context(sweep_spec(), swings=swings, support=[SUPPORT_BELOW]))
    assert s["setup_status"] == "not_evaluable" and "ls_input_unavailable" in s["reason_codes"]


def test_d2_unknown_atr_or_step_at_the_event_fails_closed() -> None:
    ctx = context(breakout_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE])
    moment = ctx.candles[15].open_t
    no_atr = replace(ctx, candles=tuple(replace(c, atr=None) if c.index == 14 else c
                                        for c in ctx.candles))  # fmt: skip
    assert levels_at(no_atr, "resistance", moment) is None
    assert br.evaluate(no_atr)["setup_status"] == "not_evaluable"
    assert levels_at(replace(ctx, step_seconds=None), "resistance", moment) is None
    assert levels_at(ctx, "middle", moment) is None


def test_d2_reconstruction_at_the_decision_candle_equals_t5() -> None:
    """On a real pipeline window, ``levels_at`` at the evaluated close reproduces T5's own
    levels exactly (same pivots, same clustering, same tolerance)."""
    _, ctx, _ = suite_for_real()
    for side in ("support", "resistance"):
        mine = levels_at(ctx, side, ctx.as_of)
        assert mine is not None
        assert composition(mine) == composition(ctx.levels[side])


def suite_for_real():
    from t6_fixtures import (
        FRESH,  # noqa: PLC0415
        trend_bars,  # noqa: PLC0415
    )
    from test_window_validation import snapshot  # noqa: PLC0415

    from johanna.intelligence.analysis.decision import (  # noqa: PLC0415
        capture_analysis,
        evaluate_market_snapshot_with_validation,
    )

    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=FRESH
        )
    ctx = build_context(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    assert ctx.available and ctx.levels["support"] and ctx.levels["resistance"]
    return None, ctx, None


# ================================================================ D-3: sweep chronology
def chronology_context():
    """The verification probe: breach + reclaim at 06:00 (candle 30), a further penetration
    at 07:00 (candle 31) that also closes inside, confirmation at 08:00 (candle 32)."""
    spec = flat(30)
    spec.append((1.1035, 1.1055, 1.1035, 1.1040))  # 30: breach to 1.1055, closes inside
    spec.append((1.1040, 1.1062, 1.1034, 1.1045))  # 31: furthest 1.1062, closes inside
    spec.append((1.1045, 1.1046, 1.1020, 1.1025))  # 32: closes below candle 31's low
    return context(spec, resistance=[RESISTANCE], support=[SUPPORT_BELOW])


def test_d3_events_are_chronological_and_breach_is_distinct_from_the_extreme() -> None:
    r = ls.evaluate(chronology_context())
    assert r["setup_status"] == "qualified" and r["direction"] == "bearish"
    events = r["events"]
    assert [(e["kind"], e["t"]) for e in events] == [
        ("sweep", iso(t(30))),
        ("reclaim", iso(t(30))),
        ("furthest_penetration", iso(t(31))),
        ("confirmation", iso(t(32))),
    ]
    times = [e["t"] for e in events]
    assert times == sorted(times)
    sweep = events[0]
    assert sweep["breach"] == 1.1055 and sweep["extreme"] == 1.1062
    assert sweep["extreme_t"] == iso(t(31)) and events[2]["after_reclaim"] is True
    assert iso(t(30)).endswith("T06:00:00Z") and iso(t(32)).endswith("T08:00:00Z")


def test_d3_the_structure_reference_is_still_the_furthest_extreme() -> None:
    r = ls.evaluate(chronology_context())
    assert r["structure_reference"]["kind"] == "sweep_extreme"
    assert r["structure_reference"]["price"] == 1.1062
    assert r["structure_reference"]["t"] == iso(t(31))


def test_d3_annotations_and_evidence_agree_with_the_events() -> None:
    r = ls.evaluate(chronology_context())
    by_kind = {e["kind"]: e for e in r["events"]}
    marks = {a["role"]: a for a in r["annotations"] if a["kind"] == "marker"}
    assert (marks["breach"]["t"], marks["breach"]["price"]) == (by_kind["sweep"]["t"], 1.1055)
    assert (marks["sweep"]["t"], marks["sweep"]["price"]) == (
        by_kind["furthest_penetration"]["t"],
        1.1062,
    )
    assert marks["reclaim"]["t"] == by_kind["reclaim"]["t"]
    assert marks["confirmation"]["t"] == by_kind["confirmation"]["t"]
    evidence = {e["id"]: e for e in r["evidence"]}
    assert evidence["LS2_sweep"]["t"] == by_kind["sweep"]["t"]
    assert evidence["LS2_sweep"]["extreme_t"] == by_kind["furthest_penetration"]["t"]
    assert evidence["LS3_reclaim"]["t"] == by_kind["reclaim"]["t"]
    assert evidence["LS4_confirmation"]["t"] == by_kind["confirmation"]["t"]


def test_d3_breach_and_extreme_on_different_candles_before_the_reclaim() -> None:
    spec = flat(30)
    spec.append((1.1035, 1.1053, 1.1035, 1.1052))  # 30: breach, closes beyond (1 close)
    spec.append((1.1052, 1.1060, 1.1038, 1.1041))  # 31: furthest 1.1060, closes back inside
    spec.append((1.1041, 1.1042, 1.1030, 1.1032))  # 32: below candle 31's low
    r = ls.evaluate(context(spec, resistance=[RESISTANCE], support=[SUPPORT_BELOW]))
    assert r["setup_status"] == "qualified", r["reason_codes"]
    assert [(e["kind"], e["t"]) for e in r["events"]] == [
        ("sweep", iso(t(30))),
        ("furthest_penetration", iso(t(31))),
        ("reclaim", iso(t(31))),
        ("confirmation", iso(t(32))),
    ]
    assert r["events"][1]["after_reclaim"] is False
    assert r["structure_reference"]["price"] == 1.1060


def test_d3_a_single_candle_sweep_has_no_separate_extreme_event() -> None:
    r = ls.evaluate(context(sweep_spec(), resistance=[RESISTANCE], support=[SUPPORT_BELOW]))
    assert [e["kind"] for e in r["events"]] == ["sweep", "reclaim", "confirmation"]
    assert r["events"][0]["breach"] == r["events"][0]["extreme"] == 1.1060


# ================================================================ D-4: prefix invariance
# Each scenario: the prefix ends at T (the base scenario's last close). The longer sequence
# adds candles after T (that would change the outcome) and pivots confirmed after T (that
# would regroup levels); evaluated explicitly at T it must equal the prefix evaluation.
RANGE_SUPPORT_T5 = level(1.0998, 1.1000, [4, 12])
RANGE_RESISTANCE_T5 = level(1.1040, 1.1042, [6, 16])


def causal(spec, swings, **kw):
    """A context whose levels are T5's clustering at its own last close (prefix evaluation)."""
    ctx = context(spec, swings=swings, **kw)
    return replace(
        ctx,
        levels={
            "support": tuple(levels_at(ctx, "support", ctx.as_of)),
            "resistance": tuple(levels_at(ctx, "resistance", ctx.as_of)),
        },
    )


SCENARIOS = {
    "breakout_retest": (
        br.evaluate,
        breakout_spec(),
        swings_from(resistance=[RESISTANCE, HIGHER_RESISTANCE]),
        {},
        [(1.1068, 1.1069, 1.1030, 1.1032)] * 4,  # collapses back through the level
        [swing_record("high", 1.1046, 33), swing_record("high", 1.1101, 34)],
    ),
    "range_reversal": (
        rr.evaluate,
        range_spec(),
        swings_from(support=[RANGE_SUPPORT_T5], resistance=[RANGE_RESISTANCE_T5]),
        {"regime": "ranging", "bias": "neutral"},
        [(1.1015, 1.1016, 1.0980, 1.0981)] * 4,  # breaks the range afterwards
        [swing_record("low", 1.1002, 30), swing_record("high", 1.1038, 30)],
    ),
    "liquidity_sweep_reversal": (
        ls.evaluate,
        sweep_spec(),
        swings_from(resistance=[RESISTANCE], support=[SUPPORT_BELOW]),
        {},
        [(1.1030, 1.1070, 1.1029, 1.1068)] * 4,  # accepted back above afterwards
        [swing_record("high", 1.1046, 30), swing_record("low", 1.0997, 30)],
    ),
}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_d4_prefix_invariance(name) -> None:
    evaluate, spec, swings, kw, after, later_pivots = SCENARIOS[name]
    prefix = causal(spec, swings, **kw)
    at_t = evaluate(prefix)
    assert at_t["setup_status"] == "qualified", (name, at_t["reason_codes"])
    longer = causal(spec + after, swings + tuple(later_pivots), **kw)
    T = prefix.as_of
    explicit = evaluate(context_at(longer, T, t6_market(T, **kw)))
    for key in (
        "setup_status",
        "direction",
        "events",
        "structure_reference",
        "selected_level",
        "evidence",
        "level_check",
        "reason_codes",
        "annotations",
    ):
        assert explicit[key] == at_t[key], (name, key)
    assert _norm(explicit) == _norm(at_t)
    # the later information is real: at the longer sequence's own close the outcome differs
    assert _norm(evaluate(longer)) != _norm(at_t)


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_d4_a_pivot_confirmed_after_t_has_no_influence(name) -> None:
    evaluate, spec, swings, kw, _, later_pivots = SCENARIOS[name]
    longer = causal(spec + flat(6), swings + tuple(later_pivots), **kw)
    clean = causal(spec + flat(6), swings, **kw)
    T = causal(spec, swings, **kw).as_of
    states = t6_market(T, **kw)
    assert _norm(evaluate(context_at(longer, T, states))) == _norm(
        evaluate(context_at(clean, T, states))
    )
    view = context_at(longer, T, states)
    assert all(
        p["confirmed_at_utc"] <= iso(T) for p in view.swings
    )  # nothing confirmed after T survives
    for side in ("support", "resistance"):
        assert composition(view.levels[side]) == composition(
            causal(spec, swings, **kw).levels[side]
        )


def test_d4_context_at_fails_closed_off_a_candle_close() -> None:
    ctx = context(breakout_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE])
    from datetime import timedelta  # noqa: PLC0415

    off = ctx.candles[20].open_t + timedelta(minutes=30)
    assert context_at(ctx, off, t6_market(off)).available is False
    before_window = ctx.candles[0].open_t
    assert context_at(ctx, before_window, t6_market(before_window)).available is False


def test_d4_context_at_the_decision_close_reproduces_the_context() -> None:
    _, ctx, _ = suite_for_real()
    same = context_at(ctx, ctx.as_of)
    assert same.candles == ctx.candles and same.price == ctx.price
    for side in ("support", "resistance"):
        assert composition(same.levels[side]) == composition(ctx.levels[side])
    assert {k: (v["price"], v["pivot_t"]) for k, v in same.last_pivots.items()} == {
        k: (v["price"], v["pivot_t"]) for k, v in ctx.last_pivots.items() if k in same.last_pivots
    }


# ================================================================ H-2: historical T6 states
def range_case():
    """Range reversal qualified at T (the prefix's close) in a ``ranging`` market; the longer
    sequence's *current* states (at its own, later close) are ``trending``."""
    evaluate, spec, swings, kw, after, later = SCENARIOS["range_reversal"]
    T = causal(spec, swings, **kw).as_of
    longer = causal(spec + after, swings + tuple(later))  # current regime: trending (default)
    assert longer.regime == "trending" and kw["regime"] == "ranging"
    return evaluate, longer, T, kw


def test_h2_missing_historical_states_fail_closed() -> None:
    evaluate, longer, T, _ = range_case()
    view = context_at(longer, T)
    assert view.available is False and "historical T6 market-condition states" in view.reason
    for strategy in (br.evaluate, rr.evaluate, ls.evaluate):
        r = strategy(view)
        assert r["setup_status"] == "not_evaluable", r["reason_codes"]


def test_h2_current_states_never_leak_into_an_earlier_evaluation() -> None:
    evaluate, longer, T, kw = range_case()
    # without historical states it is NOT "not applicable because trending" (a leak of the
    # later state) -- it is not evaluable
    assert evaluate(context_at(longer, T))["setup_status"] == "not_evaluable"
    # with T6's states for T the earlier ranging market is used
    r = evaluate(context_at(longer, T, t6_market(T, **kw)))
    assert r["setup_status"] == "qualified" and r["market_context"]["trend_regime"] == "ranging"


def test_h2_explicit_historical_states_are_used() -> None:
    _, longer, T, _ = range_case()
    states = t6_market(
        T,
        regime="transitional",
        bias="neutral",
        swing="lower_highs_lower_lows",
        momentum="oversold",
        volatility="high",
        trend_strength="weak",
    )
    view = context_at(longer, T, states)
    assert view.available and view.market_as_of_utc == iso(T)
    assert (
        view.regime,
        view.bias,
        view.swing_state,
        view.momentum,
        view.volatility,
        view.trend_strength,
    ) == ("transitional", "neutral", "lower_highs_lower_lows", "oversold", "high", "weak")
    assert longer.regime == "trending"  # the source context is not modified


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        (lambda T: {**t6_market(T), "as_of_utc": iso(t(40))}, "not for the evaluation time"),
        (lambda T: {**t6_market(T), "as_of_utc": None}, "no evaluated candle time"),
        (lambda T: {**t6_market(T), "dimensions": None}, "malformed"),
        (lambda T: "trending", "malformed"),
        (
            lambda T: {
                **t6_market(T),
                "dimensions": {
                    k: v for k, v in t6_market(T)["dimensions"].items() if k != "momentum"
                },
            },
            "incomplete: momentum",
        ),
        (
            lambda T: {
                **t6_market(T),
                "dimensions": {**t6_market(T)["dimensions"], "trend_regime": {"state": ""}},
            },
            "incomplete: trend_regime",
        ),
        (
            lambda T: {
                **t6_market(T),
                "dimensions": {**t6_market(T)["dimensions"], "volatility": "high"},
            },
            "incomplete: volatility",
        ),
    ],
)
def test_h2_incomplete_or_inconsistent_states_fail_closed(states, expected) -> None:
    evaluate, longer, T, _ = range_case()
    view = context_at(longer, T, states(T))
    assert view.available is False and expected in view.reason, view.reason
    assert evaluate(view)["setup_status"] == "not_evaluable"


def test_h2_states_stamped_for_the_current_candle_cannot_serve_an_earlier_one() -> None:
    _, longer, T, _ = range_case()
    current = t6_market(longer.as_of)  # genuine states, but for the later decision candle
    view = context_at(longer, T, current)
    assert view.available is False and "not for the evaluation time" in view.reason


def test_h2_decision_time_evaluation_remains_compatible() -> None:
    for name, (evaluate, spec, swings, kw, _, _) in SCENARIOS.items():
        ctx = causal(spec, swings, **kw)
        assert _norm(evaluate(context_at(ctx, ctx.as_of))) == _norm(evaluate(ctx)), name
        stamped = context_at(ctx, ctx.as_of, t6_market(ctx.as_of, **kw))
        assert _norm(evaluate(stamped)) == _norm(evaluate(ctx)), name


def test_h2_historical_market_reads_a_real_t6_result() -> None:
    from t6_fixtures import FRESH, trend_bars  # noqa: PLC0415
    from test_window_validation import snapshot  # noqa: PLC0415

    from johanna.intelligence.analysis.decision import (  # noqa: PLC0415
        capture_analysis,
        evaluate_market_snapshot_with_validation,
    )

    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=FRESH
        )
    result = evaluated["result"]
    ctx = build_context(result, cap.get("t6"), cap.get("analysis"))
    market = historical_market(result)
    view = context_at(ctx, ctx.as_of, market)
    assert view.available and view.market_as_of_utc == result["as_of_utc"]
    dims = result["market_condition"]["dimensions"]
    assert view.regime == dims["trend_regime"]["state"]
    assert view.bias == dims["directional_bias"]["state"]
    # the same real states offered for an earlier candle are refused
    earlier = ctx.candles[-5].open_t
    assert context_at(ctx, earlier, market).available is False
