"""Prefix-invariance and no-lookahead harness: scenarios, extractors and the feature registry.

Test-only support for ``tests/test_feature_prefix_invariance.py`` and for the feature-freeze gate
(``scripts/feature_freeze_gate.py``). Synthetic, calendar-aware candles only (``htf_fixtures``):
software behaviour, not market coverage.

``FEATURES`` is the coverage inventory: the 24 rows of the accepted Phase 2 Day 1 audit table
(§3: T1a-b, T2, T3, T4, T4-E1, T5a-g, T6a-k; the audit's text says "23 rows", but its table
has 24 distinct entries -- all 24 are covered, none combined or omitted). Each entry names the
production entry point, its dependencies and the harness tests that cover it. The gate refuses
the feature freeze unless every listed test ran and passed.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from functools import cache
from typing import Any

from htf_fixtures import WINDOW, bars, snapshot_at, utc

from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.snapshot import evaluate_snapshot

M15, H1, H4, D1 = timedelta(minutes=15), timedelta(hours=1), timedelta(hours=4), timedelta(days=1)
STEP = {"M15": M15, "H1": H1, "H4": H4, "D1": D1}

# name -> (timeframe, decision time T, closed candles at or before T, future candles appended)
SCENARIOS: dict[str, tuple[str, datetime, int, int]] = {
    "h1_midweek": ("H1", utc(2026, 6, 17, 12), WINDOW + 40, 48),
    "h1_minimum_history": ("H1", utc(2026, 6, 17, 12), WINDOW, 48),
    "h1_long_history": ("H1", utc(2026, 6, 17, 12), 1200, 48),
    "h1_after_weekend": ("H1", utc(2026, 6, 15, 3), WINDOW + 40, 48),
    "h1_before_weekend": (
        "H1",
        utc(2026, 6, 12, 20),
        WINDOW + 40,
        48,
    ),  # last full candle: 20:00-21:00 is in the future
    "h4_midweek": ("H4", utc(2026, 6, 17, 12), WINDOW + 40, 12),
    "d1_midnight": ("D1", utc(2026, 6, 17), WINDOW + 40, 5),
    # Phase 2 Day 8 (2026-12-03): M15 is a T6 timeframe (accepted at source level), so the
    # frozen contract v1 covers it: a midweek M15 close and the first closes after a weekend.
    "m15_midweek": ("M15", utc(2026, 6, 17, 12, 15), WINDOW + 40, 96),
    "m15_after_weekend": ("M15", utc(2026, 6, 15, 0, 45), WINDOW + 40, 96),
}
FUTURES = ("continuation", "shock", "flat", "one_bar")


def _parse(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _transform(candle: dict, kind: str, anchor: float) -> dict:
    """A future candle reshaped so that any leak would change values (still a valid candle)."""
    if kind == "shock":  # far outside the historical range: extremes, ranges, normalisation
        o, c = round(candle["o"] * 1.5, 5), round(candle["c"] * 1.5, 5)
        return {**candle, "o": o, "c": c, "h": round(max(o, c) + 0.05, 5),
                "l": round(min(o, c) - 0.05, 5), "v": 10_000}  # fmt: skip
    if kind == "flat":  # zero range: division and smoothing edge cases
        return {**candle, "o": anchor, "h": anchor, "l": anchor, "c": anchor, "v": 1}
    return candle


def source(scenario: str, future: str | None = None) -> list[dict]:
    """The scenario's history ending at T, plus (optionally) one future-bar sequence after T."""
    timeframe, decision, count, n_future = SCENARIOS[scenario]
    if future is None:
        return bars(timeframe, decision, count)
    extra = 1 if future == "one_bar" else n_future
    full = bars(timeframe, decision, count, extra_after=extra)
    history, later = full[:count], full[count:]
    assert later and all(_parse(c["t"]) >= decision for c in later)  # really after T
    anchor = history[-1]["c"]
    return history + [_transform(c, future, anchor) for c in later]


def evaluate(snapshot: dict, analysed_at: datetime, required_count: int | None = None) -> dict:
    """One run of the real pipeline (T2 -> T4/E1/T3 -> T5 -> T6), every stage output kept."""
    with capture_analysis() as cap:
        ev = evaluate_market_snapshot_with_validation(
            snapshot, analysed_at=analysed_at, required_count=required_count
        )
    return {
        "snapshot": snapshot,
        "analysed_at": analysed_at,
        "t2": evaluate_snapshot(snapshot, analysed_at=analysed_at),
        "validation": ev["validation"] or {},
        "analysis": cap.get("analysis") or {},
        "t6": cap.get("t6") or {},
        "result": ev["result"] or {},
    }


@cache
def _run_json(scenario: str, future: str | None) -> str:
    timeframe, decision, _, _ = SCENARIOS[scenario]
    snap, at = snapshot_at(timeframe, source(scenario, future), decision)  # system truncation
    return canonical(evaluate(snap, at))


def run(scenario: str, future: str | None = None) -> dict:
    """Cached pipeline run at the scenario's T (a fresh, independent copy every call)."""
    return json.loads(_run_json(scenario, future))


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, allow_nan=True)


# ---------------------------------------------------------------- per-feature extractors
_DIMS = {
    "T6c": "trend_regime",
    "T6d": "directional_bias",
    "T6e": "trend_strength",
    "T6f": "volatility",
    "T6g": "momentum",
    "T6h": "location",
    "T6i": "swing_structure",
}


def extract(fid: str, r: dict) -> Any:
    """The feature's complete output at T, as the pipeline produced it."""
    items = ((r["snapshot"].get("bars") or {}).get("items")) or []
    v, a, res = r["validation"], r["analysis"], r["result"]
    ind = (a.get("indicators") or {}) if a else {}
    struct = (a.get("structure") or {}) if a else {}
    if fid == "T1a":
        return [(i["t"], i.get("valid"), list(i.get("issues") or [])) for i in items]
    if fid == "T1b":
        return [(i["t"], i.get("closure"), i.get("complete")) for i in items]
    if fid == "T2":
        return r["t2"]
    if fid == "T3":
        return (v.get("dimensions") or {}).get("continuity")
    if fid == "T4":
        out = {k: val for k, val in v.items() if k != "recency"}
        out["dimensions"] = {
            k: val for k, val in (v.get("dimensions") or {}).items() if k != "recency"
        }
        return out
    if fid == "T4-E1":
        return {
            "recency": v.get("recency"),
            "dimension": (v.get("dimensions") or {}).get("recency"),
        }
    if fid == "T5a":
        return ind.get("ema")
    if fid == "T5b":
        return ind.get("rsi")
    if fid == "T5c":
        return ind.get("atr")
    if fid == "T5d":
        return ind.get("adx")
    if fid == "T5e":
        return struct.get("swings")
    if fid == "T5f":
        return struct.get("support_resistance")
    if fid == "T5g":
        return a.get("volatility") if a else None
    if fid == "T6a":
        return res.get("features")
    if fid == "T6b":
        return (res.get("inputs") or {}).get("consistency_check")
    if fid in _DIMS:
        return ((res.get("market_condition") or {}).get("dimensions") or {}).get(_DIMS[fid])
    if fid == "T6j":
        return res.get("opportunity")
    if fid == "T6k":
        return {"decision": res.get("decision"), "gate": res.get("gate")}
    raise KeyError(fid)


# ---------------------------------------------------------------- the coverage registry
PREFIX = "test_prefix_invariance_through_historical_truncation"
FORMING = "test_a_forming_candle_containing_decision_time_changes_no_feature"
STATE = "test_no_hidden_state_between_evaluations"
FUTURE = "test_closed_future_candles_are_refused_never_used"
SERIES = "test_indicator_series_are_prefix_invariant_with_a_fixed_start"
EVENT = "test_event_time_reconstruction_from_a_longer_run_equals_the_prefix"


def _f(name, entry, deps, prefix, lookahead, limitation=""):
    return {
        "name": name,
        "entry_point": entry,
        "dependencies": deps,
        "prefix_tests": [PREFIX, *prefix],
        "lookahead_tests": lookahead,
        "limitation": limitation,
    }


FEATURES: dict[str, dict[str, Any]] = {
    "T1a": _f(
        "bar checks",
        "live_market.ohlc_issues / check_bars",
        "MT5 rows",
        ["test_t1_bar_checks_are_prefix_invariant"],
        ["test_t1_bar_checks_are_prefix_invariant", FORMING],
    ),
    "T1b": _f(
        "closure label",
        "analysis.closure.classify_closure",
        "tick time, retrieval time, step",
        ["test_t1_closure_labels_use_no_later_evidence"],
        [
            "test_t1_closure_labels_use_no_later_evidence",
            FORMING,
            "test_lp1_clock_only_under_60_to_120_s_skew_is_contained",
        ],
        "L-P1 unresolved (mitigated): the 60 s grace vs 120 s tolerance is unchanged",
    ),
    "T2": _f(
        "snapshot freshness",
        "analysis.snapshot.build_snapshot / evaluate_snapshot",
        "T1 payload",
        [],
        ["test_t2_refuses_data_retrieved_after_the_analysis_time", FORMING],
    ),
    "T3": _f(
        "session continuity",
        "analysis.continuity.analyse_continuity",
        "window open times, T0",
        ["test_t3_continuity_is_prefix_invariant"],
        [FORMING, FUTURE, STATE],
    ),
    "T4": _f(
        "window validation",
        "analysis.window.validate_window",
        "T1, T2, T3, E1",
        [],
        [FORMING, FUTURE, STATE],
    ),
    "T4-E1": _f(
        "recency",
        "analysis.recency.assess_recency",
        "snapshot, T4 selection, T3",
        [],
        [FORMING, FUTURE, STATE],
    ),
    "T5a": _f(
        "EMA 20/50/200",
        "analysis.indicators.ema_series (via engine.analyse_window)",
        "T4 window",
        [SERIES, "test_lp2_values_depend_on_window_start_but_never_on_the_future"],
        [FORMING, FUTURE, STATE],
        "L-P2 remains: values depend on the window start (pinned to the newest 661 candles)",
    ),
    "T5b": _f(
        "RSI14",
        "analysis.indicators.rsi_series",
        "T4 window",
        [SERIES],
        [FORMING, FUTURE, STATE],
        "L-P2 (seed dependence)",
    ),
    "T5c": _f(
        "ATR14",
        "analysis.indicators.atr_series",
        "T4 window",
        [SERIES, EVENT, "test_lp2_values_depend_on_window_start_but_never_on_the_future"],
        [FORMING, FUTURE, STATE],
        "L-P2",
    ),
    "T5d": _f(
        "ADX14, +DI, -DI",
        "analysis.indicators.adx_series",
        "T4 window",
        [SERIES],
        [FORMING, FUTURE, STATE],
        "L-P2",
    ),
    "T5e": _f(
        "swing pivots",
        "analysis.structure.find_swings",
        "T4 window",
        ["test_t5e_swing_confirmation_is_prefix_invariant", EVENT],
        ["test_t5e_swing_confirmation_is_prefix_invariant", FORMING, FUTURE, STATE],
    ),
    "T5f": _f(
        "support/resistance",
        "analysis.structure.support_resistance / cluster_levels",
        "T5c, T5e",
        ["test_t5f_decision_time_levels_are_prefix_invariant", EVENT],
        [FORMING, FUTURE, STATE, "test_lp4_event_time_levels_never_use_later_atr_or_pivots"],
        "L-P4 latent: T5 clusters are decision-time only; event-time use goes through levels_at",
    ),
    "T5g": _f(
        "volatility regime",
        "analysis.volatility.volatility_regime",
        "T5c series",
        [SERIES],
        [FORMING, FUTURE, STATE],
    ),
    "T6a": _f(
        "features",
        "analysis.features.compute_features",
        "T4 window, T5",
        [],
        [FORMING, FUTURE, STATE],
    ),
    "T6b": _f(
        "consistency check",
        "analysis.features.consistency_check",
        "window, T5",
        [],
        [FORMING, FUTURE, STATE],
    ),
    **{
        fid: _f(
            name,
            f"analysis.conditions.{fn}",
            "T6a features",
            [],
            [FORMING, FUTURE, STATE],
            "L-P4 inherited (decision-time levels)" if fid == "T6h" else "",
        )
        for fid, name, fn in (
            ("T6c", "trend regime", "trend_regime"),
            ("T6d", "directional bias", "directional_bias"),
            ("T6e", "trend strength", "trend_strength"),
            ("T6f", "volatility state", "volatility"),
            ("T6g", "momentum", "momentum"),
            ("T6h", "location", "location (features.location_zones)"),
        )
    },
    "T6i": _f(
        "swing structure",
        "analysis.features.swing_sequence / conditions.swing_structure",
        "T5e (confirmed <= as_of)",
        [EVENT],
        [FORMING, FUTURE, STATE],
    ),
    "T6j": _f(
        "TC setup",
        "analysis.setups.evaluate_trend_continuation",
        "conditions, features",
        [],
        [FORMING, FUTURE, STATE],
    ),
    "T6k": _f(
        "decision rules",
        "analysis.decision._evaluate (evaluate_market_snapshot)",
        "all above",
        [],
        [
            FORMING,
            FUTURE,
            STATE,
            "test_lp3_detector_agrees_with_the_risk_register",
        ],
        "L-P3 resolved (Range Reversal event-time boundaries, v2/v3; independently reviewed)",
    ),
}
AUDIT_FEATURE_IDS = (
    "T1a", "T1b", "T2", "T3", "T4", "T4-E1",
    "T5a", "T5b", "T5c", "T5d", "T5e", "T5f", "T5g",
    "T6a", "T6b", "T6c", "T6d", "T6e", "T6f", "T6g", "T6h", "T6i", "T6j", "T6k",
)  # fmt: skip
HARNESS_MODULE = "tests/test_feature_prefix_invariance.py"
# Every module the freeze gate runs: the harness and the L-P3 correction tests.
# Day 8 (2026-12-03): the L-P1 closure-contract evidence runs under the gate too (any failure
# blocks), so the documented contract cannot drift from the code unnoticed.
GATE_MODULES = (
    HARNESS_MODULE,
    "tests/test_range_reversal_event_time.py",
    "tests/test_lp1_closure_contract.py",
)

# ---------------------------------------------------------------- audit reconciliation
# The accepted Day 1 audit (§3) table, row by row, with its own labels. Its text says "23
# rows", but the same sentence enumerates "T1a-b, T2, T3, T4, T4-E1, T5a-g and T6a-k", which is
# 2 + 1 + 1 + 1 + 1 + 7 + 11 = 24, and the table has 24 rows: the "23" is a miscount. Each row
# maps to exactly one harness identifier (the audit's own); "grouped" rows bundle several
# outputs or entry points, each listed under ``parts`` and covered through the row's tests.
AUDIT_ROWS: dict[str, dict[str, Any]] = {
    "T1a": {"label": "bar checks", "kind": "grouped", "parts": ["ohlc_issues", "check_bars"]},
    "T1b": {"label": "closure label", "kind": "standalone", "parts": ["classify_closure"]},
    "T2": {"label": "snapshot freshness", "kind": "grouped",
           "parts": ["build_snapshot", "evaluate_snapshot"]},
    "T3": {"label": "session continuity", "kind": "standalone", "parts": ["analyse_continuity"]},
    "T4": {"label": "window validation", "kind": "standalone", "parts": ["validate_window"]},
    "T4-E1": {"label": "recency", "kind": "standalone", "parts": ["assess_recency"]},
    "T5a": {"label": "EMA 20/50/200", "kind": "grouped", "parts": ["EMA20", "EMA50", "EMA200"]},
    "T5b": {"label": "RSI14", "kind": "standalone", "parts": ["RSI14"]},
    "T5c": {"label": "ATR14", "kind": "standalone", "parts": ["ATR14"]},
    "T5d": {"label": "ADX14, ±DI", "kind": "grouped", "parts": ["ADX14", "+DI", "-DI", "DX"]},
    "T5e": {"label": "swing pivots", "kind": "standalone", "parts": ["find_swings"]},
    "T5f": {"label": "support/resistance", "kind": "grouped",
            "parts": ["support_resistance", "cluster_levels"]},
    "T5g": {"label": "volatility regime", "kind": "standalone", "parts": ["volatility_regime"]},
    "T6a": {"label": "features", "kind": "grouped",
            "parts": ["latest values", "slope50", "pullback window", "structure break",
                      "swing sequence", "levels", "volatility", "as_of / price reference"]},
    "T6b": {"label": "consistency check", "kind": "standalone", "parts": ["consistency_check"]},
    "T6c": {"label": "trend regime", "kind": "standalone", "parts": ["trend_regime"]},
    "T6d": {"label": "directional bias", "kind": "standalone", "parts": ["directional_bias"]},
    "T6e": {"label": "trend strength", "kind": "standalone", "parts": ["trend_strength"]},
    "T6f": {"label": "volatility state", "kind": "standalone", "parts": ["volatility"]},
    "T6g": {"label": "momentum", "kind": "standalone", "parts": ["momentum"]},
    "T6h": {"label": "location", "kind": "grouped", "parts": ["location", "location_zones"]},
    "T6i": {"label": "swing structure", "kind": "grouped",
            "parts": ["swing_sequence", "swing_structure"]},
    "T6j": {"label": "TC setup", "kind": "grouped",
            "parts": ["evaluate_trend_continuation", "select_clearance_level (TC6)"]},
    "T6k": {"label": "decision rules", "kind": "standalone", "parts": ["decision._evaluate"]},
}  # fmt: skip

# ---------------------------------------------------------------- known lookahead risks
# Read by the freeze gate. ``status``: "unresolved" (detected, not fixed),
# "corrected_pending_review" (fixed and verified by ``verification_tests``, evidence not yet
# independently reviewed: still blocks), "mitigated"
# (present but contained, with a passing containment test), "by_design" (not lookahead), or
# "resolved" (requires ``evidence`` of a separately reviewed fix). A risk of kind
# "production_lookahead" blocks the freeze unless it is "resolved" with evidence: it can never
# be relabelled "mitigated" or "by_design". ``test`` must run and pass: it detects the risk (or
# its containment) and fails if the code and this record disagree.
KNOWN_RISKS: dict[str, dict[str, Any]] = {
    "L-P1": {
        "kind": "contained_closure_skew",
        "status": "mitigated",
        "features": ["T1b", "T2"],
        "test": "test_lp1_clock_only_under_60_to_120_s_skew_is_contained",
        "note": "60 s grace vs 120 s tolerance unchanged; a skew-labelled clock_only candle "
        "makes the window provisional (R2): never a candidate. Day 8 (2026-12-03): for any "
        "skew, an accepted window holds only server-closed (tick_observed) candles; the grace "
        "affects availability, not integrity (tests/test_lp1_closure_contract.py). Resolution "
        "by documented contract is proposed, pending the user's decision; status unchanged.",
        "evidence": "",
    },
    "L-P2": {
        "kind": "reproducibility",
        "status": "by_design",
        "features": ["T5a", "T5b", "T5c", "T5d"],
        "test": "test_lp2_values_depend_on_window_start_but_never_on_the_future",
        "note": "values depend on the window start (pinned to the newest 661 candles); "
        "no future data",
        "evidence": "",
    },
    "L-P3": {
        "kind": "production_lookahead",
        # Detected 2026-12-01 (the detector's v1 finding); corrected 2026-12-01 in Range Reversal
        # v2 (boundaries via levels_at at the reaction candle's close) and verified by the
        # tests below; refined in v3 (2026-12-02: RR5 touch tolerance at event time; review
        # conditions A-C, 2026-12-03). Resolved 2026-12-03: the independent review of the v3
        # correction accepted all outstanding conditions (A-C), as recorded by the user. This is
        # the technical review outcome only -- not feature-freeze clearance, not deployment.
        "status": "resolved",
        "features": ["T5f", "T6k", "range_reversal"],
        "test": "test_lp3_detector_agrees_with_the_risk_register",
        "verification_tests": [
            "test_lp3_detector_still_detects_the_original_latest_level_behaviour",
            "test_a_the_original_lp3_scenario_no_longer_qualifies",
            "test_b_a_pivot_confirmed_at_the_reaction_close_is_available_one_later_is_not",
            "test_b_levels_used_are_exactly_the_reaction_time_reconstruction",
            "test_b_clustering_uses_the_atr_known_at_the_reaction_not_at_the_decision",
            "test_c_the_decision_at_t_is_identical_whatever_follows",
            "test_d_a_valid_bullish_setup_still_qualifies",
            "test_d_a_valid_bearish_setup_still_qualifies",
            "test_e_missing_or_unverifiable_event_time_information_fails_closed",
            "test_e_an_unobserved_reaction_candle_fails_closed",
            "test_f_reintroducing_the_latest_level_lookup_is_caught",
            "test_f_range_reads_no_decision_time_level_set",
        ],
        "correction": "src/johanna/analysis/strategy_range.py STRATEGY_VERSION 2: boundaries "
        "reconstructed with levels_at at the reaction candle's close; not_evaluable when they "
        "cannot be reconstructed. Kept in v3 (registered), which also takes the RR5 touch "
        "tolerance from the ATR known at the reaction candle's close (fail closed, no fallback)",
        "note": "v1 judged the reaction candle with decision-time levels; a boundary valid only "
        "through a pivot confirmed after that candle qualified the setup",
        "evidence": "docs/phase2-multi-timeframe-interface-design.md §18.12-§18.15; "
        "tests/test_range_reversal_event_time.py; tests/test_range_reversal_versions.py; "
        "tests/test_feature_prefix_invariance.py (L-P3 detector)",
        "review": {
            "reviewed": True,
            "reviewer": "independent reviewer (identity not recorded in the repository; "
            "outcome reported by the user)",
            "date": "2026-12-03",
            "record": "v3 review conditions A (distinct linked v2/v3 journal rows), B (ATR "
            "validation fails closed) and C (strict integer versions 2/3) accepted; design doc "
            "§18.15",
        },
    },
    "L-P4": {
        "kind": "latent_clustering",
        "status": "mitigated",
        "features": ["T5f", "T6h"],
        "test": "test_lp4_event_time_levels_never_use_later_atr_or_pivots",
        "note": "T5 clusters are decision-time only; event-time use goes through levels_at",
        "evidence": "",
    },
}
