"""Non-gating trend-continuation diagnostics (improvement register TC-I1 and related items).

Evidence only. Computed from an already finished T6 result, after the decision was made:
nothing here can change a TC1-TC6 check, an R1-R7 rule, candidate frequency, Phase 4 or any
risk limit, and nothing here is read by T6 or Phase 4. The analysis service attaches the
output next to the unchanged T6 result (like the overlay), so the T6 result stays byte-for-byte
the same and keeps its signal-free vocabulary.

Every section reports ``available`` and, when false, a stable ``reason``. A measurement whose
inputs are not in the T6 evidence is reported unavailable; it is never estimated or invented.
No new thresholds: values are measurements, and the only comparisons made are against
existing parameters (``DecisionParameters`` in the result, the Phase 4 risk policy).

Structural feasibility (TC-I1) mirrors Phase 4's conventions (``risk_engine._construct``):
- swing reference: the last confirmed swing high for a bearish setup (``H_last``) or low for
  a bullish one (``L_last``), plus the policy's ``stop_buffer_atr`` x ATR14;
- opposing level: the TC6-selected level's near edge -- ``high`` for bearish (support below
  price), ``low`` for bullish (resistance above) -- never its midpoint;
- reference price: the last closed candle's close (the T6 price reference).
It is an ESTIMATE before executable bid/ask, spread, costs and tick rounding, which only
Phase 4 applies; it is not a Phase 4 assessment and approves nothing.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from johanna.risk.risk_engine import RISK_POLICY  # read-only: Phase 4's stop buffer and 1:2 minimum

DIAGNOSTICS_VERSION = 1
TREND_CONTINUATION = "trend_continuation"
NOTE = (
    "Diagnostic measurements only: non-gating, not a recommendation, not a Phase 4 risk "
    "assessment. Structural estimates exclude executable prices, spread, costs and tick rounding."
)

# Stable reason codes.
NO_RESULT = "no_t6_result"
NO_DIRECTION = "no_setup_direction"
PRICE_UNAVAILABLE = "price_unavailable"
ATR_UNAVAILABLE = "atr_unavailable"
SWINGS_UNAVAILABLE = "swing_reference_unavailable"
SWING_NOT_BEYOND = "swing_reference_not_beyond_price"
NO_LEVEL = "no_selected_opposing_level"
LEVEL_NOT_BEYOND = "opposing_level_not_beyond_price"
INVALID_EVIDENCE = "invalid_evidence"
PULLBACK_UNAVAILABLE = "pullback_window_unavailable"
VOLATILITY_UNAVAILABLE = "volatility_unavailable"
NOT_IN_EVIDENCE = "not_in_t6_evidence"
SINGLE_TIMEFRAME = "single_timeframe_evaluation"
INTERNAL_ERROR = "diagnostics_error"

PHASE4_RATIO_EPSILON = 1e-12  # Phase 4's float tolerance in its gross 1:2 comparison

LOGGER = logging.getLogger(__name__)


def _m(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _num(value: Any) -> float | None:
    """A finite real number (bool and strings rejected), else None -- no coercion."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _usable(record: Any) -> float | None:
    record = _m(record)
    return _num(record.get("value")) if record.get("usable") is True else None


def _utc(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else None


def _unavailable(reason: str, **extra: Any) -> dict[str, Any]:
    return {"available": False, "reason": reason, **extra}


def _check(result: Mapping[str, Any], check_id: str) -> Mapping[str, Any]:
    for item in _m(result.get("opportunity")).get("checklist") or []:
        if isinstance(item, Mapping) and item.get("id") == check_id:
            return item
    return {}


def _r(value: float | None, digits: int = 6) -> float | None:
    return None if value is None else round(value, digits)


# ------------------------------------------------------------------------------- sections
def structural_feasibility(
    result: Mapping[str, Any],
    *,
    swing_buffer_atr: float,
    policy_minimum_ratio: float,
) -> dict[str, Any]:
    """TC-I1: the gross structural ratio Phase 4's conventions would imply at the close."""
    opportunity = _m(result.get("opportunity"))
    direction = opportunity.get("direction")
    if direction not in ("bullish", "bearish"):
        return _unavailable(NO_DIRECTION)
    bull = direction == "bullish"
    features = _m(result.get("features"))
    price = _num(_m(features.get("price")).get("value"))
    if price is None or price <= 0:
        return _unavailable(PRICE_UNAVAILABLE, direction=direction)
    atr = _usable(_m(features.get("latest")).get("ATR14"))
    if atr is None or atr <= 0:
        return _unavailable(ATR_UNAVAILABLE, direction=direction)
    swings = _m(features.get("swings"))
    role = "L_last" if bull else "H_last"
    pivot = next(
        (p for p in swings.get("pivots") or [] if isinstance(p, Mapping) and p.get("role") == role),
        None,
    )
    swing = _num(_m(pivot).get("price"))
    if swings.get("usable") is not True or swing is None:
        return _unavailable(SWINGS_UNAVAILABLE, direction=direction, swing_role=role)
    reference = {
        "role": role,
        "price": swing,
        "pivot_t": _m(pivot).get("pivot_t"),
        "confirmed_at_utc": _m(pivot).get("confirmed_at_utc"),
    }
    swing_distance = (price - swing) / atr if bull else (swing - price) / atr
    base = {
        "direction": direction,
        "reference_price": {"source": "last_closed_candle_close", "value": price},
        "atr14": atr,
        "swing_reference": reference,
        "swing_buffer_atr": swing_buffer_atr,
    }
    if swing_distance <= 0:
        return _unavailable(SWING_NOT_BEYOND, **base, swing_distance_atr=_r(swing_distance))
    level = _check(result, "TC6_clearance").get("selected_level")
    if level is None:
        return _unavailable(NO_LEVEL, **base, swing_distance_atr=_r(swing_distance))
    level = _m(level)
    low, high = _num(level.get("low")), _num(level.get("high"))
    if low is None or high is None or low > high:
        return _unavailable(INVALID_EVIDENCE, **base, swing_distance_atr=_r(swing_distance))
    edge_name, edge = ("low", low) if bull else ("high", high)
    level_distance = (edge - price) / atr if bull else (price - edge) / atr
    level_view = {
        "low": low,
        "high": high,
        "strength": level.get("strength"),
        "near_edge": edge_name,
        "near_edge_price": edge,
    }
    if level_distance <= 0:
        return _unavailable(
            LEVEL_NOT_BEYOND,
            **base,
            opposing_level=level_view,
            swing_distance_atr=_r(swing_distance),
            level_distance_atr=_r(level_distance),
        )
    buffered = swing_distance + swing_buffer_atr
    ratio = level_distance / buffered
    return {
        "available": True,
        "reason": None,
        **base,
        "opposing_level": level_view,
        "swing_distance_atr": _r(swing_distance),
        "swing_distance_with_buffer_atr": _r(buffered),
        "level_distance_atr": _r(level_distance),
        "estimated_gross_ratio": _r(ratio, 4),
        "policy_minimum_ratio": policy_minimum_ratio,
        "level_distance_needed_for_policy_minimum_atr": _r(policy_minimum_ratio * buffered),
        # the same comparison Phase 4 makes for its gross ratio (risk_engine: rr < min - 1e-12)
        "estimate_meets_policy_minimum": ratio >= policy_minimum_ratio - PHASE4_RATIO_EPSILON,
        "excludes": ["executable bid/ask", "spread", "costs", "tick rounding"],
    }


def trend_maturity(result: Mapping[str, Any]) -> dict[str, Any]:
    """TC-I10 context: ADX level and band, RSI, displacement from EMA50, EMA50 slope."""
    features = _m(result.get("features"))
    latest = _m(features.get("latest"))
    params = _m(_m(result.get("parameters")).get("decision"))
    dims = _m(_m(result.get("market_condition")).get("dimensions"))
    price = _num(_m(features.get("price")).get("value"))
    adx = _usable(latest.get("ADX14"))
    rsi = _usable(latest.get("RSI14"))
    ema50 = _usable(latest.get("EMA50"))
    atr = _usable(latest.get("ATR14"))
    slope = _usable(features.get("slope50"))
    if adx is None and rsi is None and slope is None:
        return _unavailable(NOT_IN_EVIDENCE)
    trend_min = _num(params.get("adx_trend_min"))
    extended = _num(params.get("adx_extended"))
    displacement = None
    if price is not None and ema50 is not None and atr is not None and atr > 0:
        displacement = (price - ema50) / atr
    direction = _m(result.get("opportunity")).get("direction")
    sign = 1 if direction == "bullish" else -1 if direction == "bearish" else None
    return {
        "available": True,
        "reason": None,
        "adx": adx,
        "adx_minus_trend_min": _r(adx - trend_min) if adx is not None and trend_min else None,
        "adx_minus_extended": _r(adx - extended) if adx is not None and extended else None,
        "trend_strength_state": _m(dims.get("trend_strength")).get("state"),
        "rsi": rsi,
        "momentum_state": _m(dims.get("momentum")).get("state"),
        "slope50_atr": slope,
        "close_minus_ema50_atr": _r(displacement),
        "displacement_in_setup_direction_atr": _r(displacement * sign)
        if displacement is not None and sign is not None
        else None,
        "adx_change": _unavailable(NOT_IN_EVIDENCE, detail="ADX history is not in T6 evidence"),
    }


def _signed_rows(result: Mapping[str, Any], bull: bool) -> list[dict[str, Any]] | None:
    pullback = _m(_m(result.get("features")).get("pullback"))
    if pullback.get("usable") is not True:
        return None
    rows = []
    for row in pullback.get("candles") or []:
        row = _m(row)
        ema20, atr = _num(row.get("ema20")), _num(row.get("atr"))
        extreme = _num(row.get("low" if bull else "high"))
        close, ema50 = _num(row.get("close")), _num(row.get("ema50"))
        if None in (ema20, atr, extreme, close) or atr <= 0:
            return None
        rows.append(
            {
                "t": row.get("t"),
                "extreme": extreme,
                "close": close,
                "high": _num(row.get("high")),
                "low": _num(row.get("low")),
                "ema20": ema20,
                "ema50": ema50,
                "atr": atr,
                # positive = the extreme went beyond EMA20 against the setup direction
                "depth_atr": (ema20 - extreme) / atr if bull else (extreme - ema20) / atr,
                "distance_atr": abs(extreme - ema20) / atr,
            }
        )
    return rows or None


def pullback_quality(result: Mapping[str, Any]) -> dict[str, Any]:
    """TC-I5: depth, band membership, touch age and EMA20 respect over the TC4 window."""
    direction = _m(result.get("opportunity")).get("direction")
    if direction not in ("bullish", "bearish"):
        return _unavailable(NO_DIRECTION)
    bull = direction == "bullish"
    rows = _signed_rows(result, bull)
    if rows is None:
        return _unavailable(PULLBACK_UNAVAILABLE, direction=direction)
    tolerance = _num(_m(_m(result.get("parameters")).get("decision")).get("touch_tolerance_atr"))
    in_band = [
        i for i, r in enumerate(rows) if tolerance is not None and r["distance_atr"] <= tolerance
    ]
    against_ema20 = [
        r for r in rows if (r["close"] < r["ema20"] if bull else r["close"] > r["ema20"])
    ]
    return {
        "available": True,
        "reason": None,
        "direction": direction,
        "window_candles": len(rows),
        "touch_tolerance_atr": tolerance,
        "candles": [
            {
                "t": r["t"],
                "depth_beyond_ema20_atr": _r(r["depth_atr"]),
                "distance_to_ema20_atr": _r(r["distance_atr"]),
            }
            for r in rows
        ],
        "deepest_beyond_ema20_atr": _r(max(r["depth_atr"] for r in rows)),
        "candles_within_touch_band": len(in_band),
        "latest_touch_age_candles": (len(rows) - 1 - in_band[-1]) if in_band else None,
        "closes_beyond_ema20_against_direction": len(against_ema20),
    }


def confirmation(result: Mapping[str, Any]) -> dict[str, Any]:
    """TC-I7 / TC-I4: the latest close against the previous candle, and swing timing."""
    direction = _m(result.get("opportunity")).get("direction")
    if direction not in ("bullish", "bearish"):
        return _unavailable(NO_DIRECTION)
    bull = direction == "bullish"
    rows = _signed_rows(result, bull)
    if rows is None or len(rows) < 2:
        return _unavailable(PULLBACK_UNAVAILABLE, direction=direction)
    last, previous = rows[-1], rows[-2]
    prev_extreme = previous["high"] if bull else previous["low"]
    beyond = None
    if prev_extreme is not None:
        beyond = last["close"] > prev_extreme if bull else last["close"] < prev_extreme
    features = _m(result.get("features"))
    role = "L_last" if bull else "H_last"
    pivot = next(
        (
            p
            for p in _m(features.get("swings")).get("pivots") or []
            if isinstance(p, Mapping) and p.get("role") == role
        ),
        None,
    )
    window_ts = {r["t"] for r in rows}
    pivot_t = _m(pivot).get("pivot_t")
    last_t = _utc(rows[-1]["t"])
    pivot_time = _utc(pivot_t)
    return {
        "available": True,
        "reason": None,
        "direction": direction,
        "close_beyond_previous_candle_extreme": beyond,
        "close_minus_ema20_atr": _r((last["close"] - last["ema20"]) / last["atr"]),
        "candle_body": _unavailable(NOT_IN_EVIDENCE, detail="candle open is not in T6 evidence"),
        "swing_reference_role": role,
        "swing_reference_in_pullback_window": (pivot_t in window_ts) if pivot else None,
        "swing_reference_age_hours": _r((last_t - pivot_time).total_seconds() / 3600, 3)
        if last_t is not None and pivot_time is not None
        else None,
    }


def volatility_context(result: Mapping[str, Any]) -> dict[str, Any]:
    """TC-I9 context: T5 regime and percentile, ATR change over the pullback window."""
    vol = _m(_m(result.get("features")).get("volatility"))
    if vol.get("usable") is not True:
        return _unavailable(VOLATILITY_UNAVAILABLE)
    rows = _m(_m(result.get("features")).get("pullback")).get("candles") or []
    atrs = [_num(_m(r).get("atr")) for r in rows]
    ratio = None
    if len(atrs) >= 2 and None not in atrs and atrs[0] > 0:
        ratio = atrs[-1] / atrs[0]
    return {
        "available": True,
        "reason": None,
        "regime": vol.get("regime"),
        "atr_percentile": _num(vol.get("percentile")),
        "atr_ratio_latest_to_window_start": _r(ratio),
        "window_candles": len(atrs),
        "spread_to_atr": _unavailable(
            NOT_IN_EVIDENCE, detail="no executable quote in analysis evidence"
        ),
    }


def level_context(result: Mapping[str, Any]) -> dict[str, Any]:
    """TC-I6: the selected level's strength, width and age, and opposite-type levels between
    the price and the selected level (role-reversal candidates T5 does not treat as obstacles)."""
    direction = _m(result.get("opportunity")).get("direction")
    if direction not in ("bullish", "bearish"):
        return _unavailable(NO_DIRECTION)
    bull = direction == "bullish"
    features = _m(result.get("features"))
    price = _num(_m(features.get("price")).get("value"))
    atr = _usable(_m(features.get("latest")).get("ATR14"))
    level = _check(result, "TC6_clearance").get("selected_level")
    if level is None:
        return _unavailable(NO_LEVEL, direction=direction)
    level = _m(level)
    low, high = _num(level.get("low")), _num(level.get("high"))
    if price is None or atr is None or atr <= 0 or low is None or high is None or low > high:
        return _unavailable(INVALID_EVIDENCE, direction=direction)
    as_of = _utc(result.get("as_of_utc"))
    confirmed = _utc(level.get("latest_confirmed_at_utc"))
    edge = low if bull else high
    opposite = "support" if bull else "resistance"
    zones = _m(_m(_m(result.get("market_condition")).get("dimensions")).get("location")).get(
        "zones"
    )
    between = []
    for zone in zones or []:
        zone = _m(zone)
        z_low, z_high = _num(zone.get("low")), _num(zone.get("high"))
        if zone.get("side") != opposite or z_low is None or z_high is None:
            continue
        inside = (price < z_low and z_high < edge) if bull else (edge < z_low and z_high < price)
        if inside:
            distance = (z_low - price) / atr if bull else (price - z_high) / atr
            between.append(
                {
                    "low": z_low,
                    "high": z_high,
                    "strength": zone.get("strength"),
                    "distance_atr": _r(distance),
                }
            )
    return {
        "available": True,
        "reason": None,
        "direction": direction,
        "strength": level.get("strength"),
        "zone_width_atr": _r((high - low) / atr),
        "latest_confirmation_age_hours": _r((as_of - confirmed).total_seconds() / 3600, 3)
        if as_of is not None and confirmed is not None
        else None,
        "opposite_type_levels_between": sorted(between, key=lambda z: z["distance_atr"]),
        "breach_history": _unavailable(
            NOT_IN_EVIDENCE, detail="candle history beyond the pullback window is not in evidence"
        ),
    }


def tc1_tc2_overlap(result: Mapping[str, Any]) -> dict[str, Any]:
    """TC-I8: TC1's slope condition and TC2's slope vote are the same measurement."""
    dims = _m(_m(result.get("market_condition")).get("dimensions"))
    bias = _m(dims.get("directional_bias"))
    votes = [v for v in bias.get("votes") or [] if isinstance(v, Mapping)]
    slope = _usable(_m(result.get("features")).get("slope50"))
    flat = _num(_m(_m(result.get("parameters")).get("decision")).get("flat_slope_atr"))
    adx = _usable(_m(_m(result.get("features")).get("latest")).get("ADX14"))
    trend_min = _num(_m(_m(result.get("parameters")).get("decision")).get("adx_trend_min"))
    if not votes or slope is None or flat is None:
        return _unavailable(NOT_IN_EVIDENCE)
    by_id = {v.get("id"): v.get("vote") for v in votes}
    slope_vote = by_id.get("ema50_slope")
    tc1_slope = abs(slope) > flat
    return {
        "available": True,
        "reason": None,
        "shared_measurement": "slope50 vs flat_slope_atr",
        "tc1_slope_not_flat": tc1_slope,
        "tc2_slope_vote": slope_vote,
        "measurements_agree": tc1_slope == (slope_vote in ("bullish", "bearish")),
        "tc1_adx_at_or_above_trend_min": (adx >= trend_min)
        if adx is not None and trend_min is not None
        else None,
        "votes": by_id,
        "votes_bullish": sum(v == "bullish" for v in by_id.values()),
        "votes_bearish": sum(v == "bearish" for v in by_id.values()),
        "votes_neither": sum(v == "neither" for v in by_id.values()),
        "trend_regime_state": _m(dims.get("trend_regime")).get("state"),
        "directional_bias_state": bias.get("state"),
    }


def higher_timeframe() -> dict[str, Any]:
    """TC-I11: not measurable from one envelope (a single-timeframe T6 evaluation)."""
    return _unavailable(
        SINGLE_TIMEFRAME,
        detail="one T6 evaluation covers one timeframe; no higher-timeframe analysis is attached",
    )


# --------------------------------------------------------------------------------- entry
def trend_continuation_diagnostics(
    result: Any,
    *,
    swing_buffer_atr: float = RISK_POLICY.stop_buffer_atr,
    policy_minimum_ratio: float = RISK_POLICY.min_reward_risk,
) -> dict[str, Any]:
    """All diagnostic sections for one T6 result. Never raises; the input is not modified.

    The defaults are the confirmed Phase 4 policy values (read, never changed)."""
    header = {
        "version": DIAGNOSTICS_VERSION,
        "setup": TREND_CONTINUATION,
        "non_gating": True,
        "note": NOTE,
    }
    if not isinstance(result, Mapping) or not isinstance(result.get("decision"), Mapping):
        return {**header, "available": False, "reason": NO_RESULT}
    try:
        decision = _m(result.get("decision"))
        return {
            **header,
            "available": True,
            "reason": None,
            "decision_rule": decision.get("rule"),
            "decision_outcome": decision.get("outcome"),
            "structural_feasibility": structural_feasibility(
                result,
                swing_buffer_atr=swing_buffer_atr,
                policy_minimum_ratio=policy_minimum_ratio,
            ),
            "trend_maturity": trend_maturity(result),
            "pullback_quality": pullback_quality(result),
            "confirmation": confirmation(result),
            "volatility": volatility_context(result),
            "level_context": level_context(result),
            "tc1_tc2_overlap": tc1_tc2_overlap(result),
            "higher_timeframe": higher_timeframe(),
        }
    except Exception as exc:  # diagnostics must never affect the analysis response
        LOGGER.warning("strategy diagnostics failed: %s", type(exc).__name__)
        return {**header, "available": False, "reason": f"{INTERNAL_ERROR}: {type(exc).__name__}"}
