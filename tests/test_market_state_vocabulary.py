"""Authoritative T6 market-condition vocabularies (``analysis.market_states``) and the
historical-state validation that uses them. Synthetic inputs only.

- every branch of every classifier is exercised and its output collected: the collected values
  equal the dimension's vocabulary exactly (nothing missing, nothing extra);
- the classifiers return the shared constants, not separate literals (AST check);
- the constants keep their established string values (no rename);
- historical-state validation accepts every known value and rejects anything else per
  dimension, failing closed (unavailable context -> ``not_evaluable``).
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from datetime import UTC, datetime, timedelta

import pytest
from strategy_fixtures import breakout_spec, context, t6_market

from johanna.intelligence.analysis import conditions, features, volatility
from johanna.intelligence.analysis import market_states as ms
from johanna.intelligence.analysis import strategy_breakout as br
from johanna.intelligence.analysis import strategy_range as rr
from johanna.intelligence.analysis import strategy_sweep as ls
from johanna.intelligence.analysis.features import DEFAULT_DECISION_PARAMETERS as P
from johanna.intelligence.analysis.strategy_context import MARKET_DIMENSIONS, context_at

T = "2026-03-02T10:00:00Z"
DIMENSIONS = list(ms.MARKET_STATE_VOCABULARIES)


# ================================================================ classifier inputs
def usable(value, **extra):
    return {"usable": True, "value": value, "t": T, "reason": None, **extra}


UNUSABLE = {"usable": False, "value": None, "t": None, "reason": "test: unusable"}


def feats(*, adx=30.0, slope=1.0, e20=1.2, e50=1.1, price=1.3, pdi=30.0, mdi=10.0, rsi=50.0,
          adx_ok=True, slope_ok=True, ema_ok=True, rsi_ok=True, vol=None):  # fmt: skip
    return {
        "last_t": T,
        "price": {"value": price},
        "slope50": usable(slope) if slope_ok else UNUSABLE,
        "latest": {
            "ADX14": usable(adx, plus_di=pdi, minus_di=mdi) if adx_ok else UNUSABLE,
            "EMA20": usable(e20) if ema_ok else UNUSABLE,
            "EMA50": usable(e50) if ema_ok else UNUSABLE,
            "RSI14": usable(rsi) if rsi_ok else UNUSABLE,
        },
        "volatility": vol
        or {"usable": True, "regime": ms.NORMAL, "percentile": 50.0, "current_t": T},
    }


def collect_trend_regime():
    cases = [
        feats(adx_ok=False),  # undetermined
        feats(adx=30.0, slope=1.0),  # trending
        feats(adx=15.0, slope=0.1),  # ranging
        feats(adx=22.0, slope=1.0),  # transitional (between thresholds)
        feats(adx=30.0, slope=0.1),  # transitional (strong ADX, flat slope)
    ]
    return {conditions.trend_regime(f, True, P)["state"] for f in cases}


def collect_directional_bias():
    cases = [
        feats(ema_ok=False),  # undetermined
        feats(price=1.3, e20=1.2, e50=1.1, pdi=30, mdi=10, slope=1.0),  # bullish
        feats(price=0.9, e20=1.0, e50=1.1, pdi=10, mdi=30, slope=-1.0),  # bearish
        feats(price=1.3, e20=1.0, e50=1.1, pdi=30, mdi=10, slope=1.0),  # conflicting
        feats(price=1.3, e20=1.2, e50=1.1, pdi=30, mdi=10, slope=0.0),  # neutral
    ]
    return {conditions.directional_bias(f, True, P)["state"] for f in cases}


def collect_trend_strength():
    cases = [feats(adx_ok=False)] + [feats(adx=a) for a in (10.0, 22.0, 30.0, 45.0)]
    return {conditions.trend_strength(f, True, P)["state"] for f in cases}


def collect_momentum():
    cases = [feats(rsi_ok=False)] + [feats(rsi=r) for r in (80.0, 20.0, 50.0)]
    return {conditions.momentum(f, True, P)["state"] for f in cases}


def collect_volatility():
    regimes = [volatility.classify(p) for p in (10.0, 50.0, 90.0)]
    cases = [
        feats(vol={"usable": False, "regime": None, "reason": "insufficient_history"}),
        *[feats(vol={"usable": True, "regime": r, "percentile": 1.0, "current_t": T})
          for r in regimes],
    ]  # fmt: skip
    # the T5 regime is classified only when its status is available (else regime None and the
    # T6 feature unusable -> undetermined)
    converged = [True] * 120
    vr = volatility.volatility_regime([0.001] * 120, converged)
    assert vr["status"] == "available" and vr["regime"] in ms.VOLATILITY_REGIMES
    not_conv = volatility.volatility_regime([0.001] * 120, [False] * 120)
    assert not_conv["regime"] is None
    short = volatility.volatility_regime([0.001] * 50, [True] * 50)
    assert short["regime"] is None
    return {conditions.volatility(f, True)["state"] for f in cases}


def swing(kind, price, i):
    when = datetime(2026, 3, 2, tzinfo=UTC) + timedelta(hours=i)
    iso = when.isoformat().replace("+00:00", "Z")
    return {"type": kind, "price": price, "pivot_t": iso, "confirmed_at_utc": iso}


def collect_swing_structure():
    as_of = datetime(2026, 3, 5, tzinfo=UTC)
    cases = [
        ({"confirmed": []}, False),  # unavailable: swings not usable
        ({"confirmed": [swing("high", 1.1, 1)]}, True),  # unavailable: too few pivots
        ({"confirmed": [swing("high", 1.1, 1), swing("high", 1.2, 5),
                        swing("low", 1.0, 3), swing("low", 1.05, 7)]}, True),  # HH/HL
        ({"confirmed": [swing("high", 1.2, 1), swing("high", 1.1, 5),
                        swing("low", 1.05, 3), swing("low", 1.0, 7)]}, True),  # LH/LL
        ({"confirmed": [swing("high", 1.1, 1), swing("high", 1.2, 5),
                        swing("low", 1.05, 3), swing("low", 1.0, 7)]}, True),  # mixed
    ]  # fmt: skip
    out = set()
    for swings, ok in cases:
        seq = features.swing_sequence(swings, ok, None if ok else "test", as_of)
        out.add(conditions.swing_structure({"swings": seq}, True)["state"])
    return out


COLLECTORS = {
    "trend_regime": collect_trend_regime,
    "directional_bias": collect_directional_bias,
    "swing_structure": collect_swing_structure,
    "volatility": collect_volatility,
    "momentum": collect_momentum,
    "trend_strength": collect_trend_strength,
}


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_every_classifier_branch_returns_exactly_its_vocabulary(dimension) -> None:
    produced = COLLECTORS[dimension]()
    assert produced == ms.MARKET_STATE_VOCABULARIES[dimension], dimension


def test_the_six_dimensions_match_the_strategy_context_mapping() -> None:
    assert set(ms.MARKET_STATE_VOCABULARIES) == set(MARKET_DIMENSIONS)


def test_vocabulary_values_keep_their_established_strings() -> None:
    assert ms.MARKET_STATE_VOCABULARIES == {
        "trend_regime": {"undetermined", "trending", "ranging", "transitional"},
        "directional_bias": {"undetermined", "bullish", "bearish", "conflicting", "neutral"},
        "swing_structure": {
            "unavailable",
            "higher_highs_higher_lows",
            "lower_highs_lower_lows",
            "mixed",
        },
        "volatility": {"undetermined", "low", "normal", "high"},
        "momentum": {"undetermined", "overbought", "oversold", "neutral"},
        "trend_strength": {"undetermined", "weak", "moderate", "strong", "extended"},
    }


def _state_literals(func) -> list[str]:
    """String constants a classifier would emit as a state: the first argument of
    ``_dimension``, values assigned to ``state``, ``"state"`` dict values and returns.
    Nested helper functions are not the classifier's output (``directional_bias.vote`` returns
    per-indicator vote labels -- "bullish"/"bearish"/"neither" -- which are not states)."""
    outer = ast.parse(textwrap.dedent(inspect.getsource(func))).body[0]
    found = []

    def own_nodes(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.Lambda):
                continue
            yield child
            yield from own_nodes(child)

    def constants(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append(node.value)
        elif isinstance(node, ast.IfExp):
            constants(node.body)
            constants(node.orelse)

    for node in own_nodes(outer):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_dimension":
            constants(node.args[0])
        elif isinstance(node, ast.Assign) and any(
            getattr(tg, "id", None) == "state" for tg in node.targets
        ):
            constants(node.value)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "state":
                    constants(value)
        elif isinstance(node, ast.Return) and node.value is not None:
            constants(node.value)
    return found


@pytest.mark.parametrize(
    "func",
    [
        conditions.trend_regime,
        conditions.directional_bias,
        conditions.trend_strength,
        conditions.volatility,
        conditions.momentum,
        conditions.swing_structure,
        features.swing_sequence,
        volatility.classify,
    ],
    ids=lambda f: f"{f.__module__.rsplit('.', 1)[-1]}.{f.__name__}",
)
def test_classifiers_return_the_shared_constants_not_literals(func) -> None:
    assert _state_literals(func) == []


def test_real_pipeline_states_are_in_their_vocabularies() -> None:
    from t6_fixtures import FRESH, reflect_bars, trend_bars  # noqa: PLC0415
    from test_window_validation import snapshot  # noqa: PLC0415

    from johanna.intelligence.analysis.decision import evaluate_market_snapshot_with_validation  # noqa: PLC0415

    for bars in (trend_bars(), reflect_bars(trend_bars()), trend_bars(drift=0.0, amp=0.0004)):
        result = evaluate_market_snapshot_with_validation(snapshot(bars), analysed_at=FRESH)[
            "result"
        ]
        dims = result["market_condition"]["dimensions"]
        for dimension, allowed in ms.MARKET_STATE_VOCABULARIES.items():
            assert dims[dimension]["state"] in allowed, (dimension, dims[dimension]["state"])


# ================================================================ historical-state validation
def ctx_and_moment():
    ctx = context(breakout_spec())
    return ctx, ctx.candles[-6].open_t  # an earlier candle close inside the window


def with_state(moment, dimension, value):
    market = t6_market(moment)
    market["dimensions"] = {**market["dimensions"], dimension: {"state": value}}
    return market


@pytest.mark.parametrize(
    ("dimension", "value"),
    [(d, v) for d in DIMENSIONS for v in sorted(ms.MARKET_STATE_VOCABULARIES[d])],
    ids=lambda x: str(x),
)
def test_every_known_value_is_accepted(dimension, value) -> None:
    ctx, moment = ctx_and_moment()
    view = context_at(ctx, moment, with_state(moment, dimension, value))
    assert view.available, view.reason
    assert getattr(view, MARKET_DIMENSIONS[dimension]) == value


UNKNOWN = {
    "trend_regime": ["sideways", "Trending", "trending ", "ranged"],
    "directional_bias": ["long", "Bullish", "neither", "up"],
    "swing_structure": ["higher_highs", "Mixed", "unknown", "undetermined"],
    "volatility": ["extreme", "Normal", "elevated", "unavailable"],
    "momentum": ["overextended", "Neutral", "bullish", "unavailable"],
    "trend_strength": ["normal", "Strong", "very_strong", "unavailable"],
}


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_an_unknown_value_in_each_dimension_fails_closed(dimension) -> None:
    ctx, moment = ctx_and_moment()
    for value in UNKNOWN[dimension]:
        assert value not in ms.MARKET_STATE_VOCABULARIES[dimension]
        view = context_at(ctx, moment, with_state(moment, dimension, value))
        assert view.available is False, (dimension, value)
        assert "outside their dimension's vocabulary" in view.reason
        assert f"{dimension}={value!r}" in view.reason
        for evaluate in (br.evaluate, rr.evaluate, ls.evaluate):
            r = evaluate(view)
            assert r["setup_status"] == "not_evaluable", (dimension, value, r["setup_status"])


def test_a_value_valid_for_another_dimension_is_still_rejected() -> None:
    ctx, moment = ctx_and_moment()
    cross = {"trend_regime": "bullish", "volatility": "neutral", "momentum": "low",
             "trend_strength": "mixed", "swing_structure": "weak",
             "directional_bias": "ranging"}  # fmt: skip
    for dimension, value in cross.items():
        assert context_at(ctx, moment, with_state(moment, dimension, value)).available is False


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (None, "incomplete"),
        ("", "incomplete"),
        (3, "incomplete"),
        (["trending"], "incomplete"),
    ],
)
@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_missing_empty_or_non_string_values_fail_closed(dimension, value, reason) -> None:
    ctx, moment = ctx_and_moment()
    view = context_at(ctx, moment, with_state(moment, dimension, value))
    assert view.available is False and reason in view.reason and dimension in view.reason


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_a_missing_or_malformed_dimension_fails_closed(dimension) -> None:
    ctx, moment = ctx_and_moment()
    market = t6_market(moment)
    market["dimensions"] = {k: v for k, v in market["dimensions"].items() if k != dimension}
    assert context_at(ctx, moment, market).available is False
    market = t6_market(moment)
    market["dimensions"] = {**market["dimensions"], dimension: dimension}
    assert context_at(ctx, moment, market).available is False


def test_wrong_or_missing_candle_stamps_still_fail_closed() -> None:
    ctx, moment = ctx_and_moment()
    for stamp in (None, "garbage", "2026-03-02T01:00:00Z"):
        market = {**t6_market(moment), "as_of_utc": stamp}
        assert context_at(ctx, moment, market).available is False


def test_unknown_values_are_never_turned_into_a_legitimate_status() -> None:
    """An unknown regime once made range reversal 'not applicable'; now it is not evaluable."""
    ctx, moment = ctx_and_moment()
    view = context_at(ctx, moment, with_state(moment, "trend_regime", "sideways"))
    assert rr.evaluate(view)["setup_status"] == "not_evaluable"
    known = context_at(ctx, moment, with_state(moment, "trend_regime", ms.TRENDING))
    assert rr.evaluate(known)["setup_status"] == "not_applicable"  # distinction preserved
