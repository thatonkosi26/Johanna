"""Non-gating trend-continuation diagnostics (TC-I1 and register measurements).

The diagnostics are evidence only: computed after T6 decides, attached next to the unchanged
T6 result, never read by T6 or Phase 4. These tests check the measurements against Phase 4's
own conventions, the stable reasons for every unavailable case, robustness against malformed
evidence, and that attaching them changes no decision.
"""

from __future__ import annotations

import copy
import json
import math

import pytest
from risk_fixtures import (
    NO_TARGET,
    REAL_BUY,
    REAL_SELL,
    envelope,
    make_fake,
    propose,
    synthetic_terms,
)
from t6_fixtures import trend_bars
from test_market_analysis import RETRIEVED, FakeLive, FixedClock, service
from test_window_validation import snapshot

from johanna.intelligence import strategy_diagnostics as sd
from johanna.intelligence.analysis.decision import evaluate_market_snapshot_with_validation
from johanna.risk.risk_engine import RISK_POLICY

BUFFER = RISK_POLICY.stop_buffer_atr
MINIMUM = RISK_POLICY.min_reward_risk


def diagnose(result):
    return sd.trend_continuation_diagnostics(
        result, swing_buffer_atr=BUFFER, policy_minimum_ratio=MINIMUM
    )


def feasibility(result):
    return sd.structural_feasibility(result, swing_buffer_atr=BUFFER, policy_minimum_ratio=MINIMUM)


def pivot(result, role):
    return next(p["price"] for p in result["features"]["swings"]["pivots"] if p["role"] == role)


def tc6(result):
    return next(c for c in result["opportunity"]["checklist"] if c["id"] == "TC6_clearance")


# ------------------------------------------------------------------ TC-I1 feasibility
@pytest.mark.parametrize("env", [REAL_BUY, REAL_SELL], ids=["bullish", "bearish"])
def test_feasibility_uses_phase4_conventions_on_real_candidates(env) -> None:
    r = env["result"]
    bull = r["opportunity"]["direction"] == "bullish"
    price = r["features"]["price"]["value"]
    atr = r["features"]["latest"]["ATR14"]["value"]
    swing = pivot(r, "L_last" if bull else "H_last")
    level = tc6(r)["selected_level"]
    edge = level["low"] if bull else level["high"]  # the near edge, never the midpoint
    swing_d = (price - swing) / atr if bull else (swing - price) / atr
    level_d = (edge - price) / atr if bull else (price - edge) / atr
    f = feasibility(r)
    assert f["available"] is True and f["reason"] is None
    assert f["direction"] == r["opportunity"]["direction"]
    assert f["swing_reference"]["role"] == ("L_last" if bull else "H_last")
    assert f["opposing_level"]["near_edge"] == ("low" if bull else "high")
    assert f["opposing_level"]["near_edge_price"] == edge
    assert f["swing_distance_atr"] == pytest.approx(swing_d, abs=1e-6)
    assert f["level_distance_atr"] == pytest.approx(level_d, abs=1e-6)
    assert f["swing_distance_with_buffer_atr"] == pytest.approx(swing_d + BUFFER, abs=1e-6)
    assert f["estimated_gross_ratio"] == pytest.approx(level_d / (swing_d + BUFFER), abs=1e-4)
    assert f["estimate_meets_policy_minimum"] is (level_d / (swing_d + BUFFER) >= MINIMUM)
    assert "spread" in f["excludes"] and "costs" in f["excludes"]


def test_estimate_matches_phase4_gross_ratio_when_the_executable_price_is_the_close() -> None:
    # Phase 4's own gross ratio, with bid = ask = the T6 close: only tick rounding differs.
    env = envelope(level=(1.24600, 1.24700))
    r = env["result"]
    close = r["features"]["price"]["value"]
    fake = make_fake({"EURUSDc": {"bid": close, "ask": close, "digits": 5, "point": 0.00001}})
    result = propose(fake, env, costs=synthetic_terms())
    f = feasibility(r)
    assert result["gross_reward_risk"] is not None
    assert f["estimated_gross_ratio"] == pytest.approx(result["gross_reward_risk"], abs=0.01)


def test_jpy_scale_and_bearish_mirror() -> None:
    # 3-digit price scale: close 159.119, H_last 159.900, support 157.400-157.500, ATR 0.32
    r = envelope("bearish", level=(157.400, 157.500), pivot=159.900, atr=0.32, symbol="USDJPY")[
        "result"
    ]
    r["features"]["price"]["value"] = 159.119
    f = feasibility(r)
    assert f["available"] is True
    assert f["opposing_level"]["near_edge"] == "high"
    assert f["opposing_level"]["near_edge_price"] == 157.5  # the upper edge, not the 157.45 mid
    swing_d, level_d = (159.9 - 159.119) / 0.32, (159.119 - 157.5) / 0.32
    assert f["swing_distance_atr"] == pytest.approx(swing_d, abs=1e-6)
    assert f["level_distance_atr"] == pytest.approx(level_d, abs=1e-6)
    assert f["estimated_gross_ratio"] == pytest.approx(level_d / (swing_d + BUFFER), abs=1e-4)


def test_ratio_exactly_at_the_policy_minimum_meets_it() -> None:
    r = copy.deepcopy(REAL_BUY["result"])
    price = r["features"]["price"]["value"]
    atr = r["features"]["latest"]["ATR14"]["value"]
    for p in r["features"]["swings"]["pivots"]:
        if p["role"] == "L_last":
            p["price"] = price - 0.75 * atr  # 0.75 + 0.25 buffer = 1.0 ATR
    tc6(r)["selected_level"] = {"low": price + 2.0 * atr, "high": price + 2.1 * atr, "strength": 3}
    f = feasibility(r)
    assert f["estimated_gross_ratio"] == pytest.approx(2.0, abs=1e-4)
    assert f["level_distance_needed_for_policy_minimum_atr"] == pytest.approx(2.0, abs=1e-6)
    assert f["estimate_meets_policy_minimum"] is True


# ------------------------------------------------------------------ unavailable reasons
def _mutated(mutate, base=REAL_BUY):
    r = copy.deepcopy(base["result"])
    mutate(r)
    return r


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (lambda r: r["opportunity"].update(direction=None), sd.NO_DIRECTION),
        (lambda r: r["features"]["price"].update(value=float("nan")), sd.PRICE_UNAVAILABLE),
        (lambda r: r["features"]["price"].update(value="1.2"), sd.PRICE_UNAVAILABLE),
        (lambda r: r["features"]["latest"]["ATR14"].update(usable=False), sd.ATR_UNAVAILABLE),
        (lambda r: r["features"]["latest"]["ATR14"].update(value=0.0), sd.ATR_UNAVAILABLE),
        (lambda r: r["features"]["swings"].update(usable=False), sd.SWINGS_UNAVAILABLE),
        (lambda r: r["features"]["swings"].update(pivots=[]), sd.SWINGS_UNAVAILABLE),
        (lambda r: tc6(r).update(selected_level=None), sd.NO_LEVEL),
        (lambda r: tc6(r).update(selected_level={"low": 2.0, "high": 1.0}), sd.INVALID_EVIDENCE),
        (lambda r: tc6(r).update(selected_level={"low": True, "high": 1.3}), sd.INVALID_EVIDENCE),
        (lambda r: tc6(r).update(selected_level={"low": "x", "high": 1.3}), sd.INVALID_EVIDENCE),
        (
            lambda r: tc6(r).update(selected_level={"low": math.inf, "high": math.inf}),
            sd.INVALID_EVIDENCE,
        ),
        (lambda r: tc6(r).update(selected_level={"low": 0.5, "high": 0.6}), sd.LEVEL_NOT_BEYOND),
        (
            lambda r: [
                p.update(price=r["features"]["price"]["value"] + 0.01)
                for p in r["features"]["swings"]["pivots"]
                if p["role"] == "L_last"
            ],
            sd.SWING_NOT_BEYOND,
        ),
    ],
)
def test_every_unavailable_case_has_a_stable_reason(mutate, reason) -> None:
    f = feasibility(_mutated(mutate))
    assert f["available"] is False and f["reason"] == reason


def test_no_target_envelope_reports_no_selected_level() -> None:
    f = feasibility(envelope(selected_level=NO_TARGET)["result"])
    assert (f["available"], f["reason"]) == (False, sd.NO_LEVEL)


@pytest.mark.parametrize(
    "junk",
    [None, {}, [], "x", 3, {"decision": None}, {"decision": {}}, {"decision": {}, "features": 1}],
)
def test_malformed_results_never_raise(junk) -> None:
    out = diagnose(junk)
    assert isinstance(out, dict) and out["non_gating"] is True
    json.dumps(out, allow_nan=False)


def test_deeply_malformed_sections_never_raise() -> None:
    r = {
        "decision": {"rule": "R7"},
        "opportunity": {"direction": "bullish", "checklist": [None, 1, {"id": "TC6_clearance"}]},
        "features": {
            "price": {"value": 1.0},
            "latest": {"ATR14": {"usable": True, "value": 0.01}},
            "swings": {"usable": True, "pivots": [None, {"role": "L_last", "price": "1"}]},
            "pullback": {"usable": True, "candles": [{"t": 1}, None]},
            "volatility": {"usable": True, "percentile": "high"},
        },
        "market_condition": {"dimensions": {"directional_bias": {"votes": [None]}}},
    }
    out = diagnose(r)
    assert out["available"] is True
    assert out["structural_feasibility"]["reason"] == sd.SWINGS_UNAVAILABLE
    assert out["pullback_quality"]["reason"] == sd.PULLBACK_UNAVAILABLE
    assert out["volatility"]["atr_percentile"] is None
    json.dumps(out, allow_nan=False)


# ------------------------------------------------------------------ other sections
@pytest.mark.parametrize("env", [REAL_BUY, REAL_SELL], ids=["bullish", "bearish"])
def test_all_sections_on_real_candidates(env) -> None:
    r = env["result"]
    out = diagnose(r)
    assert out["available"] is True and out["decision_rule"] == "R7"
    # TC1's slope condition and TC2's slope vote are one measurement: they always agree
    assert out["tc1_tc2_overlap"]["measurements_agree"] is True
    assert out["tc1_tc2_overlap"]["votes_neither"] == 0
    pq = out["pullback_quality"]
    assert pq["available"] is True and pq["window_candles"] == 5
    assert pq["candles_within_touch_band"] >= 1  # TC4 passed for these candidates
    assert pq["latest_touch_age_candles"] is not None
    assert out["trend_maturity"]["adx"] == r["features"]["latest"]["ADX14"]["value"]
    assert out["trend_maturity"]["adx_change"]["reason"] == sd.NOT_IN_EVIDENCE
    assert out["confirmation"]["candle_body"]["reason"] == sd.NOT_IN_EVIDENCE
    assert out["confirmation"]["swing_reference_in_pullback_window"] in (True, False)
    assert out["volatility"]["available"] is True
    assert out["volatility"]["spread_to_atr"]["reason"] == sd.NOT_IN_EVIDENCE
    assert out["higher_timeframe"] == {
        "available": False,
        "reason": sd.SINGLE_TIMEFRAME,
        "detail": out["higher_timeframe"]["detail"],
    }
    assert out["level_context"]["available"] is True
    assert out["level_context"]["breach_history"]["reason"] == sd.NOT_IN_EVIDENCE
    json.dumps(out, allow_nan=False)


def test_pullback_depth_sign_and_band_membership() -> None:
    r = copy.deepcopy(REAL_BUY["result"])
    rows = r["features"]["pullback"]["candles"]
    for row in rows:
        row.update(ema20=1.0, atr=0.01, close=1.02, high=1.03)
    lows = [1.03, 1.02, 1.0, 0.995, 1.004]  # last three within 0.25 ATR of EMA20 (abs)
    for row, low in zip(rows, lows, strict=True):
        row["low"] = low
    pq = sd.pullback_quality(r)
    assert [c["depth_beyond_ema20_atr"] for c in pq["candles"]] == pytest.approx(
        [-3.0, -2.0, 0.0, 0.5, -0.4]
    )
    assert pq["deepest_beyond_ema20_atr"] == pytest.approx(0.5)
    # abs distances 3, 2, 0, 0.5, 0.4 -> only index 2 is within 0.25: age 2 candles
    assert pq["candles_within_touch_band"] == 1 and pq["latest_touch_age_candles"] == 2


def test_role_reversal_candidates_between_price_and_the_level() -> None:
    r = copy.deepcopy(REAL_BUY["result"])
    price = r["features"]["price"]["value"]
    atr = r["features"]["latest"]["ATR14"]["value"]
    tc6(r)["selected_level"] = {"low": price + 3 * atr, "high": price + 3.2 * atr, "strength": 2}
    r["market_condition"]["dimensions"]["location"]["zones"] = [
        {"side": "support", "low": price + atr, "high": price + 1.1 * atr, "strength": 2},
        {"side": "support", "low": price - 2 * atr, "high": price - atr, "strength": 3},
        {"side": "resistance", "low": price + atr, "high": price + 1.1 * atr, "strength": 2},
    ]
    lc = sd.level_context(r)
    assert [z["distance_atr"] for z in lc["opposite_type_levels_between"]] == pytest.approx([1.0])


# ------------------------------------------------------------------ non-gating
def test_the_input_result_is_not_modified() -> None:
    r = copy.deepcopy(REAL_SELL["result"])
    before = copy.deepcopy(r)
    diagnose(r)
    assert r == before


def test_attaching_diagnostics_changes_no_decision_and_no_t6_result() -> None:
    clock = FixedClock(RETRIEVED + __import__("datetime").timedelta(seconds=0.8))
    for sign, target in ((1, True), (-1, True), (1, False)):
        bars = snapshot(trend_bars(sign=sign, target=target))
        envelope_out = service(FakeLive(lambda s, t, c, n, b=bars: b), clock).analyse(
            "EURUSD", "H1"
        )
        direct = evaluate_market_snapshot_with_validation(bars, analysed_at=clock())["result"]
        assert envelope_out["result"] == direct  # T6 result unchanged by the diagnostics
        diag = envelope_out["strategy_diagnostics"]
        assert diag["non_gating"] is True
        assert diag["decision_rule"] == direct["decision"]["rule"]


def test_a_diagnostics_failure_never_affects_the_analysis(monkeypatch) -> None:
    def boom(result):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(sd, "structural_feasibility", lambda *a, **k: boom(a))
    clock = FixedClock(RETRIEVED + __import__("datetime").timedelta(seconds=0.8))
    bars = snapshot(trend_bars(sign=1))
    out = service(FakeLive(lambda s, t, c, n: bars), clock).analyse("EURUSD", "H1")
    assert out["result"]["decision"]["rule"] == "R7"
    assert out["strategy_diagnostics"]["available"] is False
    assert out["strategy_diagnostics"]["reason"] == f"{sd.INTERNAL_ERROR}: RuntimeError"


def test_module_is_pure_and_reads_only_the_phase4_policy_constants() -> None:
    import ast
    from pathlib import Path

    source = Path(sd.__file__).read_text(encoding="utf-8")
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module)
    assert imported == {
        "__future__",
        "logging",
        "math",
        "collections.abc",
        "datetime",
        "typing",
        "johanna.risk.risk_engine",  # RISK_POLICY only (stop buffer, 1:2 minimum), read-only
    }
    for forbidden in ("order_send", "snapshot(", "record_", "capture_", "journal", "write("):
        assert forbidden not in source
    defaults = sd.trend_continuation_diagnostics.__kwdefaults__
    assert defaults == {
        "swing_buffer_atr": RISK_POLICY.stop_buffer_atr,
        "policy_minimum_ratio": RISK_POLICY.min_reward_risk,
    }


def test_diagnostics_are_signal_free_and_never_read_as_a_recommendation() -> None:
    from test_t6_decision import BANNED

    for env in (REAL_BUY, REAL_SELL):
        text = json.dumps(diagnose(env["result"]), allow_nan=False).lower()
        for word in BANNED:
            assert word not in text, word
        out = diagnose(env["result"])
        assert out["non_gating"] is True and "not a recommendation" in out["note"]
        # an estimate of the gross ratio only: never presented as net
        assert "estimated_gross_ratio" in out["structural_feasibility"]
        assert not any(key.startswith("net") for key in out["structural_feasibility"])


def test_phase4_output_is_identical_with_or_without_the_diagnostics() -> None:
    from risk_fixtures import BUY_LEVEL, PINNED_AT, pinned_fake

    env = envelope(level=BUY_LEVEL, evaluated_at=PINNED_AT)
    with_diag = copy.deepcopy(env)
    with_diag["strategy_diagnostics"] = diagnose(env["result"])
    a = propose(pinned_fake(), env, at=PINNED_AT)
    b = propose(pinned_fake(), with_diag, at=PINNED_AT)
    assert a == b  # Phase 4 reads the T6 result only; sizing and approval are unaffected
