"""Phase 2 Day 3: higher-timeframe (HTF) context -- closed bars only, explicit unknowns.

Rules A1-A12 / M1-M5 are those of docs/phase2-multi-timeframe-interface-design.md. All data is
synthetic (``htf_fixtures``): these tests prove software behaviour, not market coverage.
"""

from __future__ import annotations

import copy
import dataclasses
from datetime import timedelta

import pytest
from htf_fixtures import UTC_CLOCK, WINDOW, bars, base_context, iso, snapshot_at, utc
from strategy_fixtures import RESISTANCE, breakout_spec, context

import johanna.intelligence.analysis.strategy_interface as si
import johanna.intelligence.analysis.timeframes as tf
from johanna.integrations.adapters.mt5 import ServerClock
from johanna.intelligence.analysis.strategy_context import FrozenMap, levels_at
from johanna.intelligence.analysis.strategy_contract import NOT_APPLICABLE_STATUS, NOT_EVALUABLE
from johanna.intelligence.analysis.timeframes import (
    HTF_ALIGNMENT_INVALID,
    HTF_NOT_DECLARED,
    HTF_PARTIAL_SESSION,
    HTF_STALE,
    HTF_VIEW_MISSING,
    TimeframeRelationError,
    TimeframeRequirement,
    Unavailable,
    build_multi_timeframe_context,
    build_timeframe_view,
    check_relation,
    htf_closed_by,
    htf_last_swing_at,
    htf_levels_at,
    htf_state,
    is_higher,
    is_unavailable,
    multi_timeframe_context_id,
    nests,
)
from johanna.intelligence.strategy_coordination import coordinate

WED_12 = utc(2026, 6, 17, 12)  # H1 and H4 close together (A9)
WED_13 = utc(2026, 6, 17, 13)
MON_05 = utc(2026, 6, 15, 5)  # the newest D1 is Sunday's partial-session candle
MON_02 = utc(2026, 6, 15, 2)  # the newest H4 is Sunday 20:00 (partial); Friday's is older
SID = "breakout_retest"
DIRECTIONAL_DEFAULTS = ("bullish", "bearish", "neutral", 0, 0.0, None, "")


def req(timeframe="H4", base="H1", role="gate", needs=("conditions.trend_regime",), lag=0,
        partial=False) -> TimeframeRequirement:  # fmt: skip
    return TimeframeRequirement(base, timeframe, role, needs, lag, partial)


def view(timeframe, decision, source=None, *, base="H1", count=WINDOW, analysed_at=None):
    source = bars(timeframe, decision, count + 5) if source is None else source
    snap, at = snapshot_at(timeframe, source, decision)
    return build_timeframe_view(
        snap,
        base_timeframe=base,
        decision_time=decision,
        analysed_at=at if analysed_at is None else analysed_at,
        required_count=count,
        server_clock=UTC_CLOCK,
    )


def mctx_for(decision, views, requirements, *, base="H1"):
    ctx, at = base_context(decision, base)
    return build_multi_timeframe_context(ctx, views, requirements, analysed_at=at), ctx


@pytest.fixture(scope="module")
def wed12():
    return mctx_for(WED_12, [view("H4", WED_12)], {SID: (req(),)})


def assert_unknown(value) -> None:
    """M1: an unavailable value is an explicit Unavailable, never a default."""
    assert isinstance(value, Unavailable) and value.reasons
    assert not value  # cannot pass a truthiness test
    assert all(value is not d and value != d for d in DIRECTIONAL_DEFAULTS)


# ====================================================================== A. relations
# M15 base (2026-12-03): H4 -> M15 is the approved pairing; H1 and D1 also nest M15.
@pytest.mark.parametrize(
    ("htf", "base"),
    [("H4", "H1"), ("D1", "H1"), ("D1", "H4"), ("H4", "M15"), ("H1", "M15"), ("D1", "M15")],
)
def test_supported_higher_timeframes_are_valid(htf, base) -> None:
    assert is_higher(htf, base) and nests(htf, base, UTC_CLOCK)
    check_relation(htf, base, UTC_CLOCK)  # no exception


@pytest.mark.parametrize(
    ("htf", "base"),
    [("H1", "H1"), ("H4", "H4"), ("H1", "H4"), ("H4", "D1"), ("W1", "D1"), ("M15", "M15"),
     ("M15", "H4"), ("M30", "M15"), ("H4", "M5"), ("bogus", "H1"), (None, "H1")],
)  # fmt: skip
def test_equal_lower_unknown_or_unanalysable_relations_are_rejected(htf, base) -> None:
    with pytest.raises(TimeframeRelationError):
        check_relation(htf, base, UTC_CLOCK)


def test_d1_base_has_no_supported_higher_timeframe() -> None:
    for htf in ("W1", "MN1"):
        with pytest.raises(TimeframeRelationError):
            check_relation(htf, "D1", UTC_CLOCK)


def test_non_utc_server_clock_is_not_proven_to_nest_and_fails_closed() -> None:
    ny_close = ServerClock("America/New_York", 7)
    assert not nests("H4", "H1", ny_close)
    with pytest.raises(TimeframeRelationError):
        check_relation("H4", "H1", ny_close)
    assert not nests("H4", "H1", None)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeframe": "H1", "base": "H1"},
        {"timeframe": "H1", "base": "H4"},
        {"timeframe": "W1"},
        {"role": "priority"},
        {"needs": ()},
        {"needs": ("conditions.location",)},
        {"lag": -1},
        {"lag": True},
        {"partial": "yes"},
    ],
)
def test_invalid_requirements_are_refused(kwargs) -> None:
    with pytest.raises((TimeframeRelationError, ValueError)):
        req(**kwargs)


def test_requirement_lag_has_no_default() -> None:
    with pytest.raises(TypeError):
        TimeframeRequirement("H1", "H4", "gate", ("candles",))  # type: ignore[call-arg]


def test_duplicate_requirements_are_refused() -> None:
    with pytest.raises(ValueError):
        tf.validate_requirements((req(), req(role="context")))
    with pytest.raises(ValueError):
        tf.validate_requirements([req()])  # a tuple is required


# ====================================================================== B. closed bars only
def test_a_closed_accepted_htf_candle_closing_at_decision_time_is_used(wed12) -> None:
    mctx, _ = wed12
    v = mctx.views["H4"]
    assert v.available and v.reasons == ()
    assert v.alignment["selected_close_t"] == iso(WED_12)  # A9: closes together with H1
    assert v.alignment["lag_candles"] == 0 and v.session["selected_fraction"] == 1.0
    assert v.context.as_of == WED_12
    assert all(c.observed for c in v.context.candles)  # every HTF candle tick-observed (A10)
    assert htf_state(mctx, SID, "H4", "conditions.trend_regime") == v.context.regime


def test_the_htf_candle_containing_the_decision_time_is_never_used() -> None:
    v = view("H4", WED_13)  # H4 12:00-16:00 contains 13:00
    assert v.available
    assert v.alignment["selected_close_t"] == iso(WED_12)
    assert v.context.candles[-1].t == iso(WED_12 - timedelta(hours=4))
    assert all(c.open_t + timedelta(hours=4) <= WED_13 for c in v.context.candles)


def test_a_future_inclusive_window_is_refused_never_filtered() -> None:
    source = bars("H4", WED_12, WINDOW + 5, extra_after=6)
    later = WED_12 + timedelta(hours=24)
    snap, at = snapshot_at("H4", source, later)  # truncated at a LATER time, not at D
    v = build_timeframe_view(
        snap, base_timeframe="H1", decision_time=WED_12, analysed_at=at,
        required_count=WINDOW, server_clock=UTC_CLOCK,
    )  # fmt: skip
    assert not v.available and HTF_ALIGNMENT_INVALID in v.reasons and v.context is None


def test_historical_truncation_happens_before_analysis() -> None:
    source = bars("H4", WED_12, WINDOW + 5, extra_after=12)
    snap, _ = snapshot_at("H4", source, WED_12)
    items = snap["bars"]["items"]
    assert items[-1]["t"] == iso(WED_12 - timedelta(hours=4))
    assert all(tf._parse(i["t"]) + timedelta(hours=4) <= WED_12 for i in items)
    assert len(items) == WINDOW + 5  # the 12 later candles never entered the snapshot


def _with_closure(source_snapshot, index, label):
    snap = copy.deepcopy(source_snapshot)
    snap["bars"]["items"][index]["closure"] = label
    return snap


def _build(snap, decision=WED_12, analysed_at=None):
    return build_timeframe_view(
        snap, base_timeframe="H1", decision_time=decision,
        analysed_at=analysed_at or snap["_at"], required_count=WINDOW, server_clock=UTC_CLOCK,
    )  # fmt: skip


@pytest.fixture(scope="module")
def h4_snapshot():
    snap, at = snapshot_at("H4", bars("H4", WED_12, WINDOW + 5), WED_12)
    snap["_at"] = at
    return snap


def test_a_clock_only_candle_makes_the_htf_window_unavailable(h4_snapshot) -> None:
    v = _build(_with_closure(h4_snapshot, -3, "clock_only"))
    assert not v.available and "clock_only_closure" in v.reasons


def test_a_forming_candle_inside_the_window_makes_it_unavailable(h4_snapshot) -> None:
    v = _build(_with_closure(h4_snapshot, -3, "forming"))
    assert not v.available and "forming_candle_inside_window" in v.reasons


def test_a_still_forming_expected_candle_is_never_replaced_by_the_older_one(h4_snapshot) -> None:
    """A9: the H4 closing at D is still labelled forming although the tick is past its close.
    T4 excludes it and E1 recency refuses the window (closure contradicts the tick; expected
    closed slot uncovered): the whole view is unavailable -- the older H4 is not used."""
    v = _build(_with_closure(h4_snapshot, -1, "forming"))
    assert not v.available and v.context is None
    assert "forming_candle_behind_tick" in v.reasons or "closed_history_gap" in v.reasons


def test_a_lagging_selected_candle_is_stale_for_the_requirement(wed12) -> None:
    """A8 (accessor rule): a view whose selected candle lags the expected one is unavailable
    to a requirement whose max_lag_candles is smaller -- explicitly, never the older value."""
    mctx, _ = wed12
    good = mctx.views["H4"]
    lagging = dataclasses.replace(good, alignment=FrozenMap({**good.alignment, "lag_candles": 1}))
    stale = dataclasses.replace(mctx, views=FrozenMap({"H4": lagging}))
    assert_unknown(got := htf_state(stale, SID, "H4", "conditions.trend_regime"))
    assert got.reasons == (HTF_STALE,)
    tolerant = dataclasses.replace(stale, requirements=FrozenMap({SID: (req(lag=1),)}))
    assert htf_state(tolerant, SID, "H4", "conditions.trend_regime") == good.context.regime
    unknown_lag = dataclasses.replace(
        good, alignment=FrozenMap({**good.alignment, "lag_candles": None})
    )
    none = dataclasses.replace(mctx, views=FrozenMap({"H4": unknown_lag}))
    assert htf_state(none, SID, "H4", "conditions.trend_regime").reasons == (HTF_STALE,)


def test_a_missing_expected_candle_is_never_substituted() -> None:
    source = bars("H4", WED_12, WINDOW + 5, drop=[WED_12 - timedelta(hours=4)])
    v = view("H4", WED_12, source)
    assert not v.available and v.context is None
    assert v.reasons  # E1 recency: the expected closed slot is missing


def test_session_calendar_partial_sunday_d1_is_refused_unless_allowed() -> None:
    v = view("D1", MON_05)
    assert v.available
    assert v.alignment["selected_open_t"] == iso(utc(2026, 6, 14))  # Sunday
    assert 0 < v.session["selected_fraction"] < 1
    need = ("conditions.trend_regime",)
    mctx, _ = mctx_for(MON_05, [v], {SID: (req("D1", needs=need),)})
    got = htf_state(mctx, SID, "D1", "conditions.trend_regime")
    assert_unknown(got) and got.reasons == (HTF_PARTIAL_SESSION,)
    allowed = dataclasses.replace(
        mctx, requirements=FrozenMap({SID: (req("D1", needs=need, partial=True),)})
    )
    assert htf_state(allowed, SID, "D1", "conditions.trend_regime") == v.context.regime


def test_the_weekend_is_skipped_by_the_calendar_not_by_falling_back() -> None:
    """Monday 02:00: the expected H4 is Sunday 20:00 (scheduled open, partial); Friday's H4
    is older and is never used instead."""
    v = view("H4", MON_02)
    assert v.alignment["expected_open_t"] == iso(utc(2026, 6, 14, 20))
    assert v.alignment["selected_open_t"] == iso(utc(2026, 6, 14, 20))
    assert v.alignment["lag_candles"] == 0 and v.session["selected_fraction"] < 1


def test_partial_session_candles_are_annotated(wed12) -> None:
    v = wed12[0].views["H4"]
    partial = v.session["partial_candles"]
    assert partial and all(v.session["fractions"][t] < 1 for t in partial)
    assert any(tf._parse(t).weekday() in (4, 6) for t in partial)  # Friday / Sunday


# ====================================================================== C. missing data
def test_no_snapshot_is_an_explicit_unknown() -> None:
    v = build_timeframe_view(
        None, base_timeframe="H1", decision_time=WED_12, analysed_at=WED_12,
        required_count=WINDOW, server_clock=UTC_CLOCK,
    )  # fmt: skip
    assert not v.available and v.reasons == (tf.HTF_NO_SNAPSHOT,)


def test_no_history_is_an_explicit_unknown() -> None:
    v = view("H4", WED_12, source=[])
    assert not v.available and v.context is None and v.reasons


def test_insufficient_history_is_an_explicit_unknown() -> None:
    v = view("H4", WED_12, source=bars("H4", WED_12, 200))
    assert not v.available and "insufficient_history" in v.reasons


def test_unconverged_indicators_give_unknown_states_not_neutral() -> None:
    """A short (caller-chosen) window passes T4 but its indicators are not converged: the
    regime is undetermined -> Unavailable, never 'neutral' or a guessed value."""
    v = view("H4", WED_12, count=60)
    mctx, _ = mctx_for(WED_12, [v], {SID: (req(),)})
    if v.available:
        assert_unknown(got := htf_state(mctx, SID, "H4", "conditions.trend_regime"))
        assert tf.HTF_STATE_UNDETERMINED in got.reasons
    else:
        assert_unknown(htf_state(mctx, SID, "H4", "conditions.trend_regime"))


def test_a_missing_interval_makes_the_window_unavailable() -> None:
    gap = WED_12 - timedelta(days=20)
    gap = gap.replace(hour=8)
    v = view("H4", WED_12, bars("H4", WED_12, WINDOW + 5, drop=[gap]))
    assert not v.available and "gap_unknown" in v.reasons


def test_off_grid_htf_timestamps_are_invalid() -> None:
    source = bars("D1", WED_12, WINDOW + 5)
    shifted = [{**b, "t": iso(tf._parse(b["t"]) - timedelta(hours=2))} for b in source]
    v = view("D1", WED_12, shifted)  # a New-York-close server's D1 (22:00 UTC opens)
    # T4 already refuses them (invalid_timestamps); the HTF grid check is a second line
    assert not v.available and v.context is None
    assert {"invalid_timestamps", HTF_ALIGNMENT_INVALID} & set(v.reasons)


def test_conflicting_duplicate_timestamps_are_invalid(h4_snapshot) -> None:
    snap = copy.deepcopy(h4_snapshot)
    dup = dict(snap["bars"]["items"][-5])
    dup["c"] = dup["c"] + 0.001
    snap["bars"]["items"].insert(-4, dup)
    v = _build(snap)
    assert not v.available and v.reasons


def test_decision_time_must_be_aware_and_on_the_base_grid() -> None:
    with pytest.raises(tf.TimeframeContractError):
        view("H4", WED_12.replace(tzinfo=None))
    v = view("H4", WED_12 + timedelta(minutes=30))
    assert not v.available and HTF_ALIGNMENT_INVALID in v.reasons


def test_required_count_has_no_default_and_must_be_positive(h4_snapshot) -> None:
    for bad in (None, 0, True, 1.5):
        with pytest.raises(tf.TimeframeContractError):
            build_timeframe_view(
                h4_snapshot, base_timeframe="H1", decision_time=WED_12,
                analysed_at=h4_snapshot["_at"], required_count=bad, server_clock=UTC_CLOCK,
            )  # fmt: skip


def test_an_invalid_relation_in_the_builder_is_a_contract_error(h4_snapshot) -> None:
    with pytest.raises(TimeframeRelationError):
        build_timeframe_view(
            h4_snapshot, base_timeframe="D1", decision_time=WED_12,
            analysed_at=h4_snapshot["_at"], required_count=WINDOW, server_clock=UTC_CLOCK,
        )  # fmt: skip


def test_a_required_view_that_was_never_built_is_unknown(wed12) -> None:
    mctx, _ = wed12
    missing = dataclasses.replace(mctx, views=FrozenMap({}))
    assert_unknown(got := htf_state(missing, SID, "H4", "conditions.trend_regime"))
    assert got.reasons == (HTF_VIEW_MISSING,)


def test_undeclared_reads_are_refused(wed12) -> None:
    mctx, _ = wed12
    assert htf_state(mctx, SID, "H4", "conditions.momentum").reasons == (HTF_NOT_DECLARED,)
    assert htf_state(mctx, "range_reversal", "H4", "conditions.trend_regime").reasons == (
        HTF_NOT_DECLARED,
    )
    with pytest.raises(tf.TimeframeContractError):
        htf_state(mctx, SID, "H4", "conditions.location")


@pytest.mark.parametrize("source", ["none", "insufficient", "gap"])
def test_unavailable_htf_never_yields_a_direction_or_default(source) -> None:
    data = {
        "insufficient": bars("H4", WED_12, 150),
        "gap": bars("H4", WED_12, WINDOW + 5, drop=[utc(2026, 5, 27, 8)]),
    }.get(source, [])
    needs = tuple(tf.STATE_NEEDS)
    mctx, _ = mctx_for(WED_12, [view("H4", WED_12, data)], {SID: (req(needs=needs),)})
    for need in needs:
        assert_unknown(htf_state(mctx, SID, "H4", need))
    assert_unknown(htf_levels_at(mctx, SID, "H4", "support", WED_12))


# ====================================================================== D. historical integrity
def test_prefix_invariance_future_bars_never_change_the_htf_view_at_d() -> None:
    base = view("H4", WED_12)
    for extra in (1, 6, 42):
        later = bars("H4", WED_12, WINDOW + 5, extra_after=extra)
        assert len(later) == WINDOW + 5 + extra
        again = view("H4", WED_12, later)  # same D, more future data in the source
        assert tf._view_digest(again) == tf._view_digest(base)
        assert again.context.candles == base.context.candles
        assert again.context.levels == base.context.levels


def test_prefix_invariance_of_the_combined_context_id() -> None:
    a, _ = mctx_for(WED_12, [view("H4", WED_12)], {SID: (req(),)})
    longer = bars("H4", WED_12, WINDOW + 5, extra_after=20)
    b, _ = mctx_for(WED_12, [view("H4", WED_12, longer)], {SID: (req(),)})
    assert multi_timeframe_context_id(a) == multi_timeframe_context_id(b)


def test_more_history_before_the_window_changes_nothing_inside_it() -> None:
    """The window is the newest WINDOW closed candles: extra older history is not read."""
    a = view("H4", WED_12, bars("H4", WED_12, WINDOW + 5))
    b = view("H4", WED_12, bars("H4", WED_12, WINDOW + 60))
    assert tf._view_digest(a) == tf._view_digest(b)


def test_event_time_levels_expose_no_later_pivot() -> None:
    mctx, _ = mctx_for(WED_12, [view("H4", WED_12)], {SID: (req(needs=("levels",)),)})
    ctx = mctx.views["H4"].context
    earlier = WED_12 - timedelta(days=10)
    for side in ("support", "resistance"):
        then = htf_levels_at(mctx, SID, "H4", side, earlier)
        assert not is_unavailable(then)
        for lvl in then:
            assert all(tf._parse(p["confirmed_at_utc"]) <= earlier for p in lvl["pivots"])
        assert htf_levels_at(mctx, SID, "H4", side, WED_12) == levels_at(ctx, side, WED_12)


def test_reads_after_the_decision_time_are_contract_errors() -> None:
    needs = ("levels", "swings", "candles")
    mctx, _ = mctx_for(WED_12, [view("H4", WED_12)], {SID: (req(needs=needs),)})
    after = WED_12 + timedelta(hours=1)
    for read in (
        lambda: htf_levels_at(mctx, SID, "H4", "support", after),
        lambda: htf_last_swing_at(mctx, SID, "H4", "low", after),
        lambda: htf_closed_by(mctx, SID, "H4", after),
    ):
        with pytest.raises(tf.TimeframeContractError):
            read()
    known = htf_closed_by(mctx, SID, "H4", WED_12 - timedelta(days=2))
    assert known and all(c.open_t + timedelta(hours=4) <= WED_12 - timedelta(days=2) for c in known)


def test_there_is_no_accessor_for_raw_htf_clusters() -> None:
    """L-P4/L-P3: levels are only available as they stood at a moment."""
    public = [n for n in dir(tf) if n.startswith("htf_")]
    assert sorted(public) == [
        "htf_closed_by", "htf_last_swing_at", "htf_levels_at", "htf_state",
    ]  # fmt: skip


def test_window_start_is_recorded_for_reproducibility(wed12) -> None:
    v = wed12[0].views["H4"]
    assert v.validation["window_first_t"] and v.validation["window_count"] == WINDOW


# ====================================================================== frozen contracts
def test_views_and_context_are_immutable(wed12) -> None:
    mctx, _ = wed12
    v = mctx.views["H4"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        v.status = "unavailable"  # type: ignore[misc]
    with pytest.raises(TypeError):
        v.alignment["lag_candles"] = 5  # type: ignore[index]
    with pytest.raises(TypeError):
        mctx.views["D1"] = v  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        mctx.decision_time = WED_13  # type: ignore[misc]


def test_one_decision_time_and_one_clock_per_context() -> None:
    v13 = view("H4", WED_13)
    ctx, at = base_context(WED_12)
    with pytest.raises(tf.TimeframeContractError):
        build_multi_timeframe_context(ctx, [v13], {}, analysed_at=at)  # other D
    v12 = view("H4", WED_12, analysed_at=at + timedelta(seconds=5))
    with pytest.raises(tf.TimeframeContractError):
        build_multi_timeframe_context(ctx, [v12], {}, analysed_at=at)  # other clock
    from johanna.intelligence.analysis.strategy_context import unavailable  # noqa: PLC0415

    refused = unavailable("the T6 data gate refused this window (R1)", "R1", {})
    with pytest.raises(tf.TimeframeContractError):
        build_multi_timeframe_context(refused, [], {}, analysed_at=at)  # M5: base unusable


# ====================================================================== E. strategies
def test_no_strategy_declares_an_htf_requirement() -> None:
    assert all(s.timeframe_requirements == () for s in si.REGISTRY.values())
    assert all(d["timeframe_requirements"] == [] for d in si.describe_registry())


def _br_context():
    return context(breakout_spec(), resistance=[RESISTANCE])


def test_without_requirements_an_mtf_context_changes_nothing(wed12) -> None:
    ctx = _br_context()
    plain = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}))
    with_mtf = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}, mtf=wed12[0]))
    assert with_mtf == plain


def _declare(monkeypatch, *requirements):
    declared = dataclasses.replace(si.spec(SID), timeframe_requirements=tuple(requirements))
    original = si.spec
    monkeypatch.setattr(si, "spec", lambda sid: declared if sid == SID else original(sid))
    return declared


def _manual_mctx(ctx, htf_view, requirements):
    return tf.MultiTimeframeContext(
        base=ctx, decision_time=ctx.as_of, analysed_at=ctx.as_of,
        views=FrozenMap({htf_view.timeframe: htf_view} if htf_view else {}),
        requirements=FrozenMap({SID: tuple(requirements)}),
    )  # fmt: skip


def _available_view(regime="trending"):
    good = view("H4", WED_12)
    return dataclasses.replace(good, context=dataclasses.replace(good.context, regime=regime))


def test_an_unavailable_gate_makes_the_strategy_not_evaluable(monkeypatch) -> None:
    _declare(monkeypatch, req())
    ctx = _br_context()
    mctx = _manual_mctx(ctx, None, [req()])
    out = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}, mtf=mctx))
    assert out["setup_status"] == NOT_EVALUABLE != NOT_APPLICABLE_STATUS
    assert out["reason_codes"] == ["br_htf_unavailable"]
    assert out["direction"] is None and out["candidate"] is None
    assert "contract_violations" not in out and si.validate_result(out) == []
    assert HTF_VIEW_MISSING in out["summary"]


def test_a_missing_mtf_context_with_a_gate_is_not_evaluable(monkeypatch) -> None:
    _declare(monkeypatch, req())
    out = si.evaluate_strategy(SID, _br_context(), si.EvaluationInputs(t6_result={}))
    assert out["setup_status"] == NOT_EVALUABLE
    assert out["reason_codes"] == ["br_htf_unavailable"]


def test_an_available_gate_lets_the_strategy_decide_unchanged(monkeypatch) -> None:
    ctx = _br_context()
    plain = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}))
    _declare(monkeypatch, req())
    mctx = _manual_mctx(ctx, _available_view(), [req()])
    out = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}, mtf=mctx))
    assert out["setup_status"] == plain["setup_status"]
    assert out["reason_codes"] == plain["reason_codes"] and out["cautions"] == plain["cautions"]
    # a declared requirement is part of the parameter identity
    assert out["parameter_fingerprint"] != plain["parameter_fingerprint"]


def test_an_unavailable_context_requirement_only_adds_a_caution(monkeypatch) -> None:
    ctx = _br_context()
    plain = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}))
    ctx_req = req(role="context")
    _declare(monkeypatch, ctx_req)
    mctx = _manual_mctx(ctx, None, [ctx_req])
    out = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}, mtf=mctx))
    assert out["setup_status"] == plain["setup_status"]
    assert out["direction"] == plain["direction"]
    assert out["cautions"][: len(plain["cautions"])] == plain["cautions"]
    assert out["cautions"][-1].startswith("htf_context_unavailable: H4")


def test_requirements_for_another_base_timeframe_are_not_applied(monkeypatch) -> None:
    ctx = _br_context()  # an H1 context
    plain = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}))
    _declare(monkeypatch, req("D1", base="H4"))
    out = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}))
    assert out["setup_status"] == plain["setup_status"]


def test_an_unavailable_base_context_keeps_the_strategy_own_handling(monkeypatch) -> None:
    from johanna.intelligence.analysis.strategy_context import unavailable  # noqa: PLC0415

    ctx = unavailable("the T6 data gate refused this window (R1)", "R1", {})
    plain = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}))
    _declare(monkeypatch, req())
    out = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}))
    assert out["reason_codes"] == plain["reason_codes"]  # M5: no HTF code
    assert "br_htf_unavailable" not in out["reason_codes"]


def test_a_foreign_mtf_context_is_not_trusted(monkeypatch, wed12) -> None:
    _declare(monkeypatch, req())
    out = si.evaluate_strategy(SID, _br_context(), si.EvaluationInputs(t6_result={}, mtf=wed12[0]))
    assert out["setup_status"] == NOT_EVALUABLE and HTF_ALIGNMENT_INVALID in out["summary"]


def test_a_trend_continuation_gate_is_refused_until_t6_r5_mapping_exists() -> None:
    class FakeTC:
        STRATEGY_ID = "trend_continuation"
        TIMEFRAME_REQUIREMENTS = (req(),)

    with pytest.raises(si.ContractError):
        si._requirements(FakeTC)
    FakeTC.TIMEFRAME_REQUIREMENTS = (req(role="context"),)
    assert si._requirements(FakeTC) == (req(role="context"),)


def test_the_coordinator_never_treats_an_htf_unknown_as_a_candidate(monkeypatch) -> None:
    _declare(monkeypatch, req())
    ctx = _br_context()
    out = si.evaluate_strategy(SID, ctx, si.EvaluationInputs(t6_result={}))
    suite = {
        "context_available": True,
        "context_reason": None,
        "symbol": "EURUSD",
        "timeframe": "H1",
        "as_of_utc": ctx.as_of_utc,
        "results": {SID: out},
    }
    assessment = coordinate(suite)
    # Coordinator v2 (K1, decided 2026-12-04): this partial suite holds only the Breakout result;
    # the three missing results are evaluation defects, so the state is EVALUATION_INCOMPLETE
    # (v1: NO_CANDIDATE). The HTF unknown itself is recognised input unavailability, not a defect.
    assert assessment["final"]["state"] == "EVALUATION_INCOMPLETE"
    assert assessment["candidates"] == [] and assessment["preferred"] is None
    row = assessment["strategies"][0]
    assert row["setup_status"] == NOT_EVALUABLE and row["direction"] is None
    integrity = assessment["evaluation_integrity"]
    own = next(r for r in integrity["results"] if r["strategy_id"] == SID)
    assert (own["class"], own["reason"]) == ("input_unavailable", f"{SID[:2]}_htf_unavailable")
    assert sorted(d["strategy_id"] for d in integrity["defects"]) == [
        "liquidity_sweep_reversal",
        "range_reversal",
        "trend_continuation",
    ]
    assert all("missing from the suite" in d["reason"] for d in integrity["defects"])
