"""L-P3 correction: Range Reversal judges its reaction candle with event-time boundaries.

Range Reversal v2 reconstructs its support/resistance boundaries **as they stood at the reaction
candle's close** (``strategy_context.levels_at``): only pivots confirmed by then, clustered with
the ATR known then. v1 read the decision-time ``ctx.levels``, so a pivot confirmed after the
reaction candle could create or strengthen the boundary that judged it (L-P3).

A. the original L-P3 scenario (and the v1 behaviour, reproduced by reinstating it in memory);
B. event-time correctness (confirmation timing, ATR at the event);
C. prefix invariance at T under continuation, shock, extra pivots, a forming candle, ATR change;
D. valid setups whose levels existed at the reaction still qualify (bullish and bearish);
E. missing, incomplete or unverifiable event-time information fails closed;
F. a regression guard that fails if the latest-level behaviour is reintroduced;
G. the timestamp of every ATR the strategy reads (review condition B, 2026-12-02): boundary
   clustering uses the ATR known at the reaction candle's close (event time); width and break
   thresholds use the decision candle's ATR, ``ctx.atr`` (decision time); the RR5 touch
   tolerance used ``ctx.atr`` in v2 and uses the reaction-time ATR in v3;
H. range_reversal@v3 (2026-12-02, design doc §18.14): RR5's event-time tolerance, fail-closed
   reaction-time ATR (never the decision-time ATR as a fallback), and v2 reproduced exactly
   (``evaluate(..., version=2)`` against the hash-pinned reviewed v2 source).
Synthetic fixtures only (``strategy_fixtures``).
"""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import timedelta

import pytest
from strategy_fixtures import (
    ATR,
    RANGE_RESISTANCE,
    RANGE_SUPPORT,
    context,
    flat,
    level,
    range_spec,
    swing_record,
    swings_from,
    t,
    t6_market,
)

from johanna.intelligence.analysis import strategy_range as rr
from johanna.intelligence.analysis.strategy_context import Candle, atr_at, context_at, levels_at

STEP = timedelta(hours=1)
RANGING = {"regime": "ranging", "bias": "neutral"}


def _ctx(spec=None, support=(RANGE_SUPPORT,), resistance=(RANGE_RESISTANCE,), **kw):
    return context(spec or range_spec(), support=list(support), resistance=list(resistance),
                   **{**RANGING, **kw})  # fmt: skip


def _reaction_close(ctx):
    return ctx.candles[-2].open_t + STEP


def _with_decision_time_levels(monkeypatch):
    """Reinstate v1's lookup in memory: every boundary is the decision-time ``ctx.levels``."""
    monkeypatch.setattr(rr, "levels_at", lambda ctx, side, moment: list(ctx.levels[side]))


def _norm(result):
    return json.dumps(result, sort_keys=True, default=str)


# ================================================================ A. the original L-P3 scenario
LATE_SUPPORT = level(1.0998, 1.1000, [4, 29])  # pivot 29 confirmed at t(32): the decision close


def test_a_the_original_lp3_scenario_no_longer_qualifies(monkeypatch) -> None:
    ctx = _ctx(support=(LATE_SUPPORT,))
    late = LATE_SUPPORT["pivots"][1]
    assert late["confirmed_at_utc"] == ctx.as_of_utc  # after the reaction candle's close
    fixed = rr.evaluate(ctx)
    assert fixed["setup_status"] == "not_qualified"
    assert fixed["reason_codes"] == ["rr_boundary_not_validated"]
    assert fixed["strategy_version"] == rr.STRATEGY_VERSION == 3  # v2's boundaries, kept in v3
    assert rr.evaluate(ctx, version=2)["reason_codes"] == ["rr_boundary_not_validated"]
    _with_decision_time_levels(monkeypatch)  # the v1 path, for comparison only
    assert rr.evaluate(ctx)["setup_status"] == "qualified"  # v1 used the later pivot


# ================================================================ B. event-time correctness
def test_b_a_pivot_confirmed_at_the_reaction_close_is_available_one_later_is_not() -> None:
    at_close = level(1.0998, 1.1000, [4, 28])  # pivot 28 confirmed at t(31): reaction close
    ctx = _ctx(support=(at_close,))
    assert at_close["pivots"][1]["confirmed_at_utc"] == ctx.candles[-1].t  # t(31)
    assert rr.evaluate(ctx)["setup_status"] == "qualified"
    later = rr.evaluate(_ctx(support=(LATE_SUPPORT,)))
    assert later["setup_status"] == "not_qualified"


def test_b_levels_used_are_exactly_the_reaction_time_reconstruction() -> None:
    ctx = _ctx(support=(LATE_SUPPORT,))
    known = levels_at(ctx, "support", _reaction_close(ctx))
    assert [lvl["strength"] for lvl in known] == [1]  # the second pivot was not yet confirmed
    assert all(lvl["known_at_utc"] == ctx.candles[-1].t for lvl in known)
    out = rr.evaluate(_ctx())
    rr2 = next(e for e in out["evidence"] if e["id"] == "RR2_boundaries")
    assert ctx.candles[-1].t in rr2["detail"]  # the evidence records the event time used


def _set_atr(ctx, index, value):
    candles = list(ctx.candles)
    candles[index] = dataclasses.replace(candles[index], atr=value)
    return dataclasses.replace(ctx, candles=tuple(candles))


SPLIT_SUPPORT = level(1.0994, 1.1000, [4, 12])  # 0.0006 apart: one cluster only if tol >= 6e-4


def test_b_clustering_uses_the_atr_known_at_the_reaction_not_at_the_decision() -> None:
    base = _ctx(support=(SPLIT_SUPPORT,))
    # a large ATR on the decision candle only (v1's T5 tolerance would merge the two pivots)
    decision_atr = _set_atr(base, -1, 0.01)
    assert rr.evaluate(decision_atr)["reason_codes"] == ["rr_boundary_not_validated"]
    assert rr.evaluate(decision_atr) == rr.evaluate(base)
    # the same large ATR known at the reaction candle's close merges them (tolerance 0.25 x ATR)
    reaction_atr = _set_atr(base, -2, 0.003)
    assert atr_at(reaction_atr, _reaction_close(reaction_atr)) == 0.003
    assert rr.evaluate(reaction_atr)["setup_status"] == "qualified"


# ================================================================ C. prefix invariance at T
def _swings():
    return swings_from(support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE])


def _future_candles(kind, start):
    n = 6
    if kind == "continuation":
        rows = flat(n, o=1.1015, h=1.1022, low=1.1012, c=1.1020)
    elif kind == "shock":
        rows = [(1.1015, 1.1300, 1.0700, 1.0750)] * n
    else:
        rows = flat(n)
    atr = 0.02 if kind == "atr_change" else ATR
    observed = kind != "forming"
    out = []
    for i, (o, h, low, c) in enumerate(rows):
        opened = t(start + i)
        stamp = opened.isoformat().replace("+00:00", "Z")
        out.append(Candle(start + i, stamp, opened, o, h, low, c, observed, atr))
    return out


FUTURE_PIVOTS = [  # confirmed after T: would regroup and strengthen both boundaries
    swing_record("low", 1.0999, 30),
    swing_record("low", 1.1001, 31),
    swing_record("high", 1.1041, 30),
]


@pytest.mark.parametrize("kind", ["continuation", "shock", "extra_pivots", "forming", "atr_change"])
def test_c_the_decision_at_t_is_identical_whatever_follows(kind) -> None:
    prefix = context(range_spec(), swings=_swings(), **RANGING)
    T = prefix.as_of
    expected = rr.evaluate(prefix)
    assert expected["setup_status"] == "qualified"  # a real decision, not a vacuous one
    later_candles = _future_candles(kind, len(prefix.candles))
    swings = _swings() + (tuple(FUTURE_PIVOTS) if kind == "extra_pivots" else ())
    longer = dataclasses.replace(
        context(range_spec(), swings=swings, **RANGING),
        candles=prefix.candles + tuple(later_candles),
    )
    at_t = context_at(longer, T, t6_market(T, **RANGING))
    assert at_t.available, at_t.reason
    assert _norm(rr.evaluate(at_t)) == _norm(expected)
    reaction_close = _reaction_close(prefix)
    for side in ("support", "resistance"):  # the levels the decision used are identical
        assert levels_at(longer, side, reaction_close) == levels_at(prefix, side, reaction_close)
    assert atr_at(longer, reaction_close) == atr_at(prefix, reaction_close)


# ================================================================ D. valid setups still qualify
def test_d_a_valid_bullish_setup_still_qualifies() -> None:
    out = rr.evaluate(_ctx())
    assert (out["setup_status"], out["direction"]) == ("qualified", "bullish")
    assert out["selected_level"]["low"] == RANGE_RESISTANCE["low"]


def test_d_a_valid_bearish_setup_still_qualifies() -> None:
    spec = range_spec(reaction=(1.1036, 1.1041, 1.1030, 1.1032), last_close=1.1025)
    spec[-1] = (1.1031, 1.1031, 1.1022, 1.1025)  # confirmation below the reaction low
    out = rr.evaluate(_ctx(spec))
    assert (out["setup_status"], out["direction"]) == ("qualified", "bearish"), out["reason_codes"]
    assert out["selected_level"]["high"] == RANGE_SUPPORT["high"]


def _bearish_spec():
    spec = range_spec(reaction=(1.1036, 1.1041, 1.1030, 1.1032), last_close=1.1025)
    spec[-1] = (1.1031, 1.1031, 1.1022, 1.1025)
    return spec


@pytest.mark.parametrize(
    "make",
    [
        lambda: _ctx(),
        lambda: _ctx(_bearish_spec()),
        lambda: _ctx(range_spec(last_close=1.1011)),
        lambda: _ctx(range_spec(reaction=(1.1020, 1.1025, 1.1015, 1.1018))),
        lambda: _ctx(resistance=(level(1.1020, 1.1022, [6, 16]),)),
    ],
    ids=["bullish", "bearish", "confirmation_missing", "no_reversal", "too_narrow"],
)
def test_d_event_time_boundaries_change_nothing_when_the_levels_existed_at_the_reaction(
    make, monkeypatch
) -> None:
    """Field-wise: where every boundary pivot was confirmed before the reaction candle closed,
    the event-time reconstruction yields exactly the result of the decision-time lookup (v1's),
    in every field -- status, direction, reasons, selected level, structure reference, level
    check, evidence (ids, outcomes, observed values, thresholds, details), annotations."""
    ctx = make()
    event_time = rr.evaluate(ctx)
    _with_decision_time_levels(monkeypatch)
    assert _norm(rr.evaluate(ctx)) == _norm(event_time)


# ================================================================ E. fails closed
def _drop_confirmation(ctx):
    swings = list(ctx.swings)
    swings[0] = {k: v for k, v in swings[0].items() if k != "confirmed_at_utc"}
    return dataclasses.replace(ctx, swings=tuple(swings))


@pytest.mark.parametrize(
    "broken",
    [
        lambda c: dataclasses.replace(c, step_seconds=None),  # no candle length: no event time
        lambda c: _set_atr(c, -2, None),  # ATR unknown at the reaction close
        _drop_confirmation,  # a pivot whose confirmation time is unverifiable
        lambda c: dataclasses.replace(c, levels_usable=False),  # T5 levels not usable
        lambda c: dataclasses.replace(c, candles=c.candles[-1:]),  # no reaction candle
    ],
    ids=["no_step", "no_reaction_atr", "unverifiable_pivot", "levels_unusable", "one_candle"],
)  # fmt: skip
@pytest.mark.parametrize("version", [2, 3])
def test_e_missing_or_unverifiable_event_time_information_fails_closed_in_both_versions(
    broken, version
) -> None:
    out = rr.evaluate(broken(_ctx()), version=version)
    assert out["setup_status"] == "not_evaluable"
    assert out["reason_codes"] == ["rr_input_unavailable"]
    assert out["direction"] is None and out.get("candidate") is None


@pytest.mark.parametrize(
    "broken",
    [
        lambda c: dataclasses.replace(c, step_seconds=None),
        lambda c: _set_atr(c, -2, None),
        _drop_confirmation,
        lambda c: dataclasses.replace(c, levels_usable=False),
        lambda c: dataclasses.replace(c, candles=c.candles[-1:]),
        lambda c: _set_atr(c, -2, float("nan")),  # v3: reaction-time ATR invalid
        lambda c: _set_atr(c, -2, float("inf")),
        lambda c: _set_atr(c, -2, 0.0),
        lambda c: _set_atr(c, -2, -0.001),
        lambda c: _set_atr(c, -2, True),
    ],
    ids=[
        "no_step",
        "no_reaction_atr",
        "unverifiable_pivot",
        "levels_unusable",
        "one_candle",
        "reaction_atr_nan",
        "reaction_atr_inf",
        "reaction_atr_zero",
        "reaction_atr_negative",
        "reaction_atr_bool",
    ],  # fmt: skip
)
def test_e_missing_or_unverifiable_event_time_information_fails_closed(broken) -> None:
    out = rr.evaluate(broken(_ctx()))
    assert out["setup_status"] == "not_evaluable"
    assert out["reason_codes"] == ["rr_input_unavailable"]
    assert out["direction"] is None and out.get("candidate") is None


def test_e_an_unobserved_reaction_candle_fails_closed() -> None:
    spec = range_spec()
    ctx = _ctx(spec, observed=lambda i: i != len(spec) - 2)
    out = rr.evaluate(ctx)
    assert (out["setup_status"], out["reason_codes"]) == ("not_evaluable", ["rr_input_unavailable"])


# ================================================================ F. regression guard
def test_f_reintroducing_the_latest_level_lookup_is_caught(monkeypatch) -> None:
    """Fails if Range again judges the reaction with decision-time levels: with v1's lookup the
    original L-P3 context qualifies, with v2 it must not."""
    ctx = _ctx(support=(LATE_SUPPORT,))
    assert rr.evaluate(ctx)["setup_status"] == "not_qualified"
    _with_decision_time_levels(monkeypatch)
    assert rr.evaluate(ctx)["setup_status"] == "qualified"


def test_f_range_reads_no_decision_time_level_set() -> None:
    source = open(rr.__file__, encoding="utf-8").read()
    body = source.split('"""', 2)[2]  # outside the module docstring
    assert not re.search(r"ctx\.levels(?!_usable)", body)  # the usability flag is still read
    assert "levels_at(ctx, side, reaction_close)" in source


# ================================================================ G. ATR timestamps
# In a real context ``ctx.atr`` is the ATR of the decision candle, candles[-1] (T5's latest ATR14;
# ``context_at`` uses known[-1].atr). "Decision-time ATR" below changes both together, as the
# pipeline would; the reaction candle's own ATR (event time, candles[-2]) is left unchanged.
def _decision_atr(ctx, value):
    return dataclasses.replace(_set_atr(ctx, -1, value), atr=value)


def _evidence(out, check_id):
    return next(e for e in out["evidence"] if e["id"] == check_id)


def test_g_boundary_clustering_uses_the_atr_known_at_the_reaction_close() -> None:
    ctx = _ctx()
    reaction_close = _reaction_close(ctx)
    assert atr_at(ctx, reaction_close) == ctx.candles[-2].atr  # the reaction candle's own ATR
    changed = _decision_atr(ctx, 0.004)  # a very different decision-time ATR
    for side in ("support", "resistance"):
        assert levels_at(changed, side, reaction_close) == levels_at(ctx, side, reaction_close)
        assert {lvl["tolerance"] for lvl in levels_at(ctx, side, reaction_close)} == {
            ctx.sr_tolerance_atr * ctx.candles[-2].atr
        }


def test_g_width_is_judged_with_the_decision_time_atr() -> None:
    """RR3 (spec RR-P4, cost and R:R viability of a trade entered now) is a property of the
    setup at the decision time: the width of the event-time boundaries over ctx.atr."""
    base = rr.evaluate(_ctx())
    assert _evidence(base, "RR3_width")["observed"] == pytest.approx(0.0040 / ATR)
    wider_atr = rr.evaluate(_decision_atr(_ctx(), 0.0012))
    assert _evidence(wider_atr, "RR3_width")["observed"] == pytest.approx(0.0040 / 0.0012)
    too_narrow_now = rr.evaluate(_decision_atr(_ctx(), 0.0014))  # 2.86 < 3 ATR at T
    assert too_narrow_now["reason_codes"] == ["rr_range_too_narrow"]
    reaction_only = rr.evaluate(_set_atr(_ctx(), -2, 0.0014))  # the event-time ATR alone
    assert _evidence(reaction_only, "RR3_width") == _evidence(base, "RR3_width")


def test_g_break_thresholds_use_the_decision_time_atr() -> None:
    """RR4 (spec RR-P7) asks whether the range is broken as of the decision: every close in the
    lookback is compared with the event-time boundary edges moved by rr_break_close_atr x
    ctx.atr -- one decision-time margin, not each candle's own ATR."""
    p = rr.DEFAULT_STRATEGY_PARAMETERS
    out = rr.evaluate(_decision_atr(_ctx(), 0.0012))
    low = RANGE_SUPPORT["low"] - p.rr_break_close_atr * 0.0012
    high = RANGE_RESISTANCE["high"] + p.rr_break_close_atr * 0.0012
    assert _evidence(out, "RR4_not_broken")["threshold"] == pytest.approx([low, high])
    reaction_only = rr.evaluate(_set_atr(_ctx(), -2, 0.0014))
    assert _evidence(reaction_only, "RR4_not_broken") == _evidence(
        rr.evaluate(_ctx()), "RR4_not_broken"
    )
    # the decision itself (not only the reported threshold): candle 25 closes at 1.1045, beyond
    # 1.1042 + 0.25 x ctx.atr (1.10445) but within 1.1042 + 0.25 x its own ATR 0.003 (1.10495)
    spec = range_spec()
    spec[25] = (1.1020, 1.1046, 1.1010, 1.1045)
    broken = rr.evaluate(_set_atr(_ctx(spec), 25, 0.003))
    assert broken["reason_codes"] == ["rr_range_broken"]
    assert _evidence(broken, "RR4_not_broken")["observed"] == 1.1045


def test_g_v2_touch_tolerance_used_the_decision_time_atr() -> None:
    """v2's RR5 semantics, kept reproducible (``version=2``) for interpreting v2 records: RR5
    judged the reaction candle with tolerance rr_touch_tolerance_atr x ctx.atr, the decision
    candle's ATR, so the decision candle's true range could decide whether the reaction counted
    as a touch (the residual recorded in design doc §18.13, corrected in v3, §18.14)."""
    p = rr.DEFAULT_STRATEGY_PARAMETERS
    out = rr.evaluate(_decision_atr(_ctx(), 0.0012), version=2)
    assert _evidence(out, "RR5_reaction")["threshold"] == pytest.approx(
        RANGE_SUPPORT["high"] + p.rr_touch_tolerance_atr * 0.0012
    )
    # reaction low 1.10028: outside the tolerance at the reaction candle's own ATR (1.10025),
    # inside it at a larger decision-candle ATR (1.10030)
    spec = range_spec(reaction=(1.1005, 1.1012, 1.10028, 1.1010))
    at_reaction_atr = rr.evaluate(_ctx(spec), version=2)
    assert at_reaction_atr["reason_codes"] == ["rr_no_reversal_evidence"]
    at_decision_atr = rr.evaluate(_decision_atr(_ctx(spec), 0.0012), version=2)
    assert at_decision_atr["setup_status"] == "qualified"


# ================================================================ H. range_reversal@v3
NEAR_TOUCH = range_spec(reaction=(1.1005, 1.1012, 1.10028, 1.1010))  # low 3e-5 above 1.10025


def test_h_the_registry_evaluates_v3() -> None:
    from johanna.intelligence.analysis import strategy_interface as si  # noqa: PLC0415

    assert rr.STRATEGY_VERSION == 3 and rr.SUPPORTED_VERSIONS == (2, 3)
    assert si.spec(rr.STRATEGY_ID).version == 3
    assert si.spec(rr.STRATEGY_ID).dependencies == rr.DEPENDENCIES_BY_VERSION[3]
    assert rr.evaluate(_ctx())["strategy_version"] == 3


def test_h_v3_touch_tolerance_uses_the_atr_known_at_the_reaction_close() -> None:
    p = rr.DEFAULT_STRATEGY_PARAMETERS
    ctx = _decision_atr(_ctx(), 0.0012)  # decision ATR differs from the reaction candle's
    out = rr.evaluate(ctx)
    reaction_atr = atr_at(ctx, _reaction_close(ctx))
    assert reaction_atr == ctx.candles[-2].atr == ATR != ctx.atr
    assert _evidence(out, "RR5_reaction")["threshold"] == pytest.approx(
        RANGE_SUPPORT["high"] + p.rr_touch_tolerance_atr * reaction_atr
    )
    # the case v2 qualified only through the decision candle's ATR: not a touch in v3
    v3 = rr.evaluate(_decision_atr(_ctx(NEAR_TOUCH), 0.0012))
    v2 = rr.evaluate(_decision_atr(_ctx(NEAR_TOUCH), 0.0012), version=2)
    assert (v2["setup_status"], v3["reason_codes"]) == ("qualified", ["rr_no_reversal_evidence"])
    # and the converse: a larger ATR known at the reaction makes it a touch in v3 only
    v3 = rr.evaluate(_set_atr(_ctx(NEAR_TOUCH), -2, 0.0012))
    v2 = rr.evaluate(_set_atr(_ctx(NEAR_TOUCH), -2, 0.0012), version=2)
    assert (v3["setup_status"], v2["reason_codes"]) == ("qualified", ["rr_no_reversal_evidence"])


@pytest.mark.parametrize("bad", [None, float("nan"), float("inf"), 0.0, -0.001, True, "0.001"])
def test_h_v3_never_falls_back_to_the_decision_time_atr(bad) -> None:
    """A missing, invalid or unverifiable reaction-time ATR is not_evaluable, whatever the
    (valid) decision-time ATR is: no direction, no candidate."""
    ctx = _set_atr(_ctx(), -2, bad)
    assert ctx.atr == ATR  # a valid decision-time ATR is available, and must not be used
    out = rr.evaluate(ctx)
    assert (out["setup_status"], out["reason_codes"]) == ("not_evaluable", ["rr_input_unavailable"])
    assert out["direction"] is None and out.get("candidate") is None


def _reviewed_v2():
    """The reviewed range_reversal@v2 source (2026-12-01), frozen and hash-pinned, as an oracle."""
    import hashlib  # noqa: PLC0415
    import importlib  # noqa: PLC0415
    import importlib.machinery  # noqa: PLC0415
    import importlib.util  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    path = Path(__file__).parent / "fixtures" / "strategy_range_v2_reviewed_2026-12-01.py.txt"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == "25298957cdb3db0d4050fa5aac091451f5e942d302e3fd68e6dea1cfcc220815"
    loader = importlib.machinery.SourceFileLoader("strategy_range_v2_reviewed", str(path))
    spec = importlib.util.spec_from_loader("strategy_range_v2_reviewed", loader)
    module = importlib.util.module_from_spec(spec)
    # The frozen source predates the 2026-12-09 package restructure and imports the analysis
    # package by its old name (johanna.analysis -> johanna.intelligence.analysis). It is aliased
    # only while the oracle executes, so the pinned bytes stay unchanged.
    import sys  # noqa: PLC0415

    from johanna.intelligence import analysis as current  # noqa: PLC0415

    old = "johanna.analysis"
    aliases = {old: current}
    for name in (
        "features",
        "setups",
        "strategy_context",
        "strategy_contract",
        "strategy_params",
        "targets",
    ):
        aliases[f"{old}.{name}"] = importlib.import_module(f"{current.__name__}.{name}")
    saved = {name: sys.modules.get(name) for name in aliases}
    sys.modules.update(aliases)
    try:
        loader.exec_module(module)
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    assert module.STRATEGY_VERSION == 2
    return module


V2_ORACLE_CASES = {
    "bullish": lambda: _ctx(),
    "bearish": lambda: _ctx(_bearish_spec()),
    "confirmation_missing": lambda: _ctx(range_spec(last_close=1.1011)),
    "no_reversal": lambda: _ctx(range_spec(reaction=(1.1020, 1.1025, 1.1015, 1.1018))),
    "too_narrow": lambda: _ctx(resistance=(level(1.1020, 1.1022, [6, 16]),)),
    "lp3_late_support": lambda: _ctx(support=(LATE_SUPPORT,)),
    "near_touch_decision_atr": lambda: _decision_atr(_ctx(NEAR_TOUCH), 0.0012),
    "near_touch_reaction_atr": lambda: _set_atr(_ctx(NEAR_TOUCH), -2, 0.0012),
    "range_broken": lambda: _set_atr(_ctx(_broken_spec()), 25, 0.003),
    "not_ranging": lambda: _ctx(regime="trending"),
    "reaction_atr_nan": lambda: _set_atr(_ctx(), -2, float("nan")),
    "no_step": lambda: dataclasses.replace(_ctx(), step_seconds=None),
}


def _broken_spec():
    spec = range_spec()
    spec[25] = (1.1020, 1.1046, 1.1010, 1.1045)
    return spec


@pytest.mark.parametrize("case", list(V2_ORACLE_CASES))
def test_h_v2_is_reproduced_exactly(case) -> None:
    """``evaluate(..., version=2)`` equals the reviewed v2 source in every field, including the
    cases v3 decides differently (near touches) and v2's handling of an invalid ATR."""
    ctx = V2_ORACLE_CASES[case]()
    assert _norm(rr.evaluate(ctx, version=2)) == _norm(_reviewed_v2().evaluate(ctx))


SAME_ATR_CASES = [c for c in V2_ORACLE_CASES if not c.startswith(("near_touch", "reaction_atr"))]


@pytest.mark.parametrize("case", SAME_ATR_CASES)
def test_h_v2_and_v3_agree_wherever_the_two_atrs_coincide(case) -> None:
    """Where the reaction-time and decision-time ATRs are equal (or RR5 is not reached), v3
    differs from v2 only in its version number."""
    ctx = V2_ORACLE_CASES[case]()
    v2, v3 = rr.evaluate(ctx, version=2), rr.evaluate(ctx)
    assert (v2["strategy_version"], v3["strategy_version"]) == (2, 3)
    assert _norm({**v3, "strategy_version": 2}) == _norm(v2)


@pytest.mark.parametrize("version", [0, 1, 4, "3", None])
def test_h_unsupported_versions_are_refused(version) -> None:
    with pytest.raises(ValueError, match="unsupported range_reversal version"):
        rr.evaluate(_ctx(), version=version)


# ------------------------------------------------ review conditions B and C (2026-12-03)
HUGE_INT = 10**400  # math.isfinite(HUGE_INT) raises OverflowError: too large for a float


def test_h_an_atr_too_large_for_a_float_fails_closed_instead_of_raising() -> None:
    import math  # noqa: PLC0415

    with pytest.raises(OverflowError):  # the precondition the hardening guards against
        math.isfinite(HUGE_INT)
    ctx = _set_atr(_ctx(), -2, HUGE_INT)
    assert ctx.atr == ATR  # a valid decision-time ATR is present and must not be used
    out = rr.evaluate(ctx)
    assert (out["setup_status"], out["reason_codes"]) == ("not_evaluable", ["rr_input_unavailable"])
    assert out["direction"] is None and out.get("candidate") is None


UNUSABLE_ATRS = [HUGE_INT, -HUGE_INT, None, float("nan"), float("inf"), float("-inf"), 0, 0.0, -1,
                 -0.001, True, False, "0.001", b"1", [0.001]]  # fmt: skip


@pytest.mark.parametrize("bad", UNUSABLE_ATRS, ids=repr)
def test_h_unusable_reaction_atr_values_are_rejected_and_fail_closed(bad) -> None:
    assert rr._usable_atr(bad) is False
    out = rr.evaluate(_set_atr(_ctx(), -2, bad))
    assert (out["setup_status"], out["reason_codes"]) == ("not_evaluable", ["rr_input_unavailable"])
    assert out["direction"] is None and out.get("candidate") is None


@pytest.mark.parametrize("good", [0.001, 0.0011, 1e-9, 1e300, 1, 2, 150], ids=repr)
def test_h_valid_positive_finite_atr_values_are_accepted(good) -> None:
    assert rr._usable_atr(good) is True
    out = rr.evaluate(_set_atr(_ctx(), -2, good))
    assert out["reason_codes"] != ["rr_input_unavailable"]  # judged, never refused for the ATR


@pytest.mark.parametrize(
    "version",
    [3.0, 2.0, 2.5, True, False, "3", "2", None, 0, 1, 4, -3, 3 + 0j, [3]],
    ids=repr,
)
def test_h_only_the_integers_2_and_3_are_accepted_as_versions(version) -> None:
    with pytest.raises(ValueError, match="unsupported range_reversal version"):
        rr.evaluate(_ctx(), version=version)


@pytest.mark.parametrize("version", [2, 3])
def test_h_integer_versions_keep_their_exact_identity(version) -> None:
    out = rr.evaluate(_ctx(), version=version)
    assert out["strategy_version"] == version and type(out["strategy_version"]) is int
