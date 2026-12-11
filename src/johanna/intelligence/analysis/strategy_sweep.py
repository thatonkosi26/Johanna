"""Strategy 4 -- liquidity sweep and reversal (spec §B.4). Pure; provisional LS-P1..P6.

Bullish case (bearish mirrors it above highs):

1. **Reference extremes** (LS-P1/P2): support clusters of >= ``ls_reference_strength`` pivots
   (equal lows within the T5 tolerance) and the last confirmed swing low, each confirmed before
   the search window opened (no look-ahead), with price closed above it just before.
2. **Sweep**: the shared breach classifier (RQ-LS-3) must report a *rejected breach*: price
   traded below the reference and the same or one of the next ``ls_reclaim_window`` candles
   closed back above it before ``ls_acceptance_closes`` consecutive closes below. An *accepted
   break* is the breakout strategy's domain, never a sweep.
3. **Penetration** (LS-P3): the sweep extreme lies ``ls_min_penetration_atr`` ..
   ``ls_max_penetration_atr`` x ATR beyond the reference.
4. **Confirmation** (LS-P5): after the reclaim, a close beyond the sweep candle's opposite
   extreme, with the last close still back inside (not re-accepted beyond).
5. **Selected level**: the next qualifying opposing level, shared contract, ``ls_clearance_atr``.

Structure reference (RQ-LS-6, provisional resolution): the **sweep extreme**. Phase 4's
existing methodology (reference +/- its ATR buffer) is applied unchanged.
"""

from __future__ import annotations

from typing import Any

from johanna.intelligence.analysis.strategy_breakout import breach_settings
from johanna.intelligence.analysis.strategy_context import (
    StrategyContext,
    classify_breach,
    last_swing_at,
    levels_at,
)
from johanna.intelligence.analysis.strategy_contract import (
    FAIL,
    NOT_EVALUABLE,
    NOT_QUALIFIED,
    PASS,
    QUALIFIED,
    UNAVAILABLE,
    annotation,
    check,
    not_evaluable,
    opposing_level,
    result,
)
from johanna.intelligence.analysis.strategy_params import (
    DEFAULT_STRATEGY_PARAMETERS,
    StrategyParameters,
)
from johanna.intelligence.analysis.strategy_params import PARAMETER_SET as PROVISIONAL_PARAMETER_SET
from johanna.intelligence.analysis.strategy_params import (
    PARAMETER_STATUS as PROVISIONAL_PARAMETER_STATUS,
)

STRATEGY_ID = "liquidity_sweep_reversal"
STRATEGY_VERSION = 1
PARAMETER_SET = PROVISIONAL_PARAMETER_SET
PARAMETER_STATUS = PROVISIONAL_PARAMETER_STATUS
REASON_PREFIXES = ("ls_",)
REASON_CODES_REQUIRED = True
# Reason codes meaning a formed sweep was invalidated (not merely "conditions not met").
INVALIDATION_CODES = frozenset({"ls_reclaim_lost", "ls_accepted_beyond_level"})
INVALIDATION_CONDITIONS = (
    "ls_reclaim_lost: a close back beyond the swept reference after the reclaim",
    "ls_accepted_beyond_level: ls_acceptance_closes consecutive closes beyond the reference "
    "(an accepted break, breakout domain)",
)
# Higher-timeframe requirements (Phase 2 Day 3, analysis.timeframes): none declared. The
# pairing and role are unresolved (design §13 #1), so this strategy reads no HTF data.
TIMEFRAME_REQUIREMENTS: tuple = ()

DEPENDENCIES = (
    "T4 accepted window",
    "T5 confirmed swings and equal-extreme clusters (reconstructed as they stood, D-2)",
    "per-candle ATR valid under T6's rule (H-3)",
    "tick-observed closed candles",
    "shared breach classifier (RQ-LS-3)",
    "shared structural-level contract (opposing level)",
)


def _references(ctx: StrategyContext, bull: bool, start: int, p: StrategyParameters) -> list | None:
    """Reference extremes as they stood when the sweep window opened (D-2): equal-extreme
    clusters reconstructed with ``levels_at`` and the last confirmed swing known then.
    ``None`` (fail closed) when the levels cannot be reconstructed."""
    moment = ctx.candles[start].open_t
    side, edge_key = ("support", "low") if bull else ("resistance", "high")
    levels = levels_at(ctx, side, moment)
    if levels is None:
        return None
    refs = []
    for known in levels:
        if known["strength"] >= p.ls_reference_strength:
            refs.append(
                {
                    "kind": "equal_extremes",
                    "edge": known[edge_key],
                    "low": known["low"],
                    "high": known["high"],
                    "strength": known["strength"],
                    "from_t": known["first_pivot_t"],
                    "pivots": [q["pivot_t"] for q in known["pivots"]],
                }
            )
    pivot = last_swing_at(ctx, "low" if bull else "high", moment)
    if pivot is not None:  # confirmed at or before the window open
        refs.append(
            {
                "kind": "last_swing",
                "edge": pivot["price"],
                "low": pivot["price"],
                "high": pivot["price"],
                "strength": 1,
                "from_t": pivot["pivot_t"],
                "pivots": [pivot["pivot_t"]],
            }
        )
    return refs


def _direction(ctx: StrategyContext, bull: bool, p: StrategyParameters) -> dict[str, Any]:
    candles = ctx.candles
    n = len(candles)
    start = max(1, n - 1 - p.ls_sweep_lookback)
    out: dict[str, Any] = {
        "direction": "bullish" if bull else "bearish",
        "evidence": [],
        "events": [],
        "codes": [],
        "annotations": [],
    }
    refs = _references(ctx, bull, start, p)
    if refs is None:
        out["codes"].append("ls_input_unavailable")
        out["evidence"].append(
            check(
                "LS1_reference",
                UNAVAILABLE,
                detail="reference extremes cannot be reconstructed at the window open",
            )
        )
        out["unusable"] = True
        return out
    if not refs:
        out["codes"].append("ls_no_reference_extreme")
        out["evidence"].append(check("LS1_reference", FAIL, 0, threshold=p.ls_reference_strength))
        return out
    out["evidence"].append(
        check("LS1_reference", PASS, len(refs), threshold=p.ls_reference_strength)
    )
    sweeps, accepted, shallow = [], [], []
    for ref in refs:
        before = candles[start - 1]
        if (before.c < ref["edge"]) if bull else (before.c > ref["edge"]):
            continue  # already beyond when the window opened
        breach = classify_breach(
            candles, start, ref["edge"], "below" if bull else "above", **breach_settings(p)
        )
        if breach.kind == "accepted_break":
            accepted.append((ref, breach))
        elif breach.kind == "rejected_breach":
            atr = candles[breach.extreme_index].atr
            depth = abs(ref["edge"] - breach.extreme) / atr
            if p.ls_min_penetration_atr <= depth <= p.ls_max_penetration_atr:
                sweeps.append((ref, breach, depth))
            else:
                shallow.append((ref, breach, depth))
        elif breach.kind == "unusable":
            out["unusable"] = True
    if not sweeps:
        if accepted:
            code = "ls_accepted_beyond_level"
        elif shallow:
            code = (
                "ls_penetration_insufficient"
                if min(d for _, _, d in shallow) < (p.ls_min_penetration_atr)
                else "ls_penetration_excessive"
            )
        else:
            code = "ls_no_sweep"
        out["codes"].append(code)
        out["evidence"].append(
            check(
                "LS2_sweep",
                FAIL,
                None,
                detail="accepted beyond the reference (breakout domain)" if accepted else code,
            )
        )
        return out
    sweeps.sort(key=lambda item: (-item[1].first_index, -item[0]["strength"], item[0]["edge"]))
    ref, breach, depth = sweeps[0]
    # D-3: the initial breach, the furthest penetration (which may come after the reclaim,
    # still inside the classifier's reclaim window) and the reclaim are distinct events; they
    # are recorded in chronological order. The structure reference stays the furthest extreme.
    breach_c = candles[breach.first_index]
    sweep_c = candles[breach.extreme_index]  # furthest penetration (structure reference)
    reclaim_c = candles[breach.reclaim_index]
    initial = breach_c.low if bull else breach_c.h
    out["reference"] = ref
    events = [
        (
            breach_c.index,
            0,
            {
                "kind": "sweep",
                "t": breach_c.t,
                "breach": initial,
                "breach_depth_atr": abs(ref["edge"] - initial) / breach_c.atr,
                "extreme": breach.extreme,
                "extreme_t": sweep_c.t,
                "depth_atr": depth,
                "reference": ref["kind"],
                "edge": ref["edge"],
            },
        ),
        (
            sweep_c.index,
            1,
            {
                "kind": "furthest_penetration",
                "t": sweep_c.t,
                "extreme": breach.extreme,
                "depth_atr": depth,
                "after_reclaim": sweep_c.index > reclaim_c.index,
            },
        ),
        (reclaim_c.index, 2, {"kind": "reclaim", "t": reclaim_c.t, "close": reclaim_c.c}),
    ]
    if sweep_c.index == breach_c.index:  # one candle: the breach is the furthest penetration
        events = [e for e in events if e[2]["kind"] != "furthest_penetration"]
    out["events"] += [event for _, _, event in sorted(events, key=lambda e: (e[0], e[1]))]
    out["evidence"] += [
        check(
            "LS2_sweep",
            PASS,
            depth,
            threshold=[p.ls_min_penetration_atr, p.ls_max_penetration_atr],
            t=breach_c.t,
            extreme_t=sweep_c.t,
            detail="depth of the furthest penetration within the reclaim window; the "
            "initial breach is at t",
        ),
        check("LS3_reclaim", PASS, reclaim_c.c, threshold=ref["edge"], t=reclaim_c.t),
    ]
    out["annotations"] += [
        annotation(
            STRATEGY_ID,
            "zone" if ref["kind"] == "equal_extremes" else "line",
            "swept equal lows"
            if bull and ref["kind"] == "equal_extremes"
            else "swept equal highs"
            if ref["kind"] == "equal_extremes"
            else "swept swing",
            low=ref["low"],
            high=ref["high"],
            price=ref["edge"],
            from_t=ref["from_t"],
            role="swept_reference",
        ),
        annotation(
            STRATEGY_ID, "marker", "initial breach", t=breach_c.t, price=initial, role="breach"
        ),
        annotation(
            STRATEGY_ID, "marker", "sweep extreme", t=sweep_c.t, price=breach.extreme, role="sweep"
        ),
        annotation(
            STRATEGY_ID, "marker", "reclaim", t=reclaim_c.t, price=reclaim_c.c, role="reclaim"
        ),
    ]
    later = candles[breach.reclaim_index + 1 :]
    if any(not c.observed for c in later):
        out["codes"].append("ls_input_unavailable")
        out["unusable"] = True
        return out
    lost = next((c for c in later if ((c.c < ref["edge"]) if bull else (c.c > ref["edge"]))), None)
    if lost is not None:
        out["codes"].append("ls_reclaim_lost")
        out["evidence"].append(
            check(
                "LS4_confirmation",
                FAIL,
                lost.c,
                threshold=ref["edge"],
                t=lost.t,
                detail="closed back beyond the reference",
            )
        )
        return out
    trigger = sweep_c.h if bull else sweep_c.low
    confirm = next(
        (
            c
            for c in candles[breach.reclaim_index :]
            if c.index > breach.extreme_index and ((c.c > trigger) if bull else (c.c < trigger))
        ),
        None,
    )
    if confirm is None:
        out["codes"].append("ls_confirmation_missing")
        out["evidence"].append(
            check(
                "LS4_confirmation",
                FAIL,
                candles[-1].c,
                threshold=trigger,
                detail="no close beyond the sweep candle's extreme yet",
            )
        )
        return out
    out["events"].append({"kind": "confirmation", "t": confirm.t, "close": confirm.c})
    out["evidence"].append(
        check("LS4_confirmation", PASS, confirm.c, threshold=trigger, t=confirm.t)
    )
    out["annotations"].append(
        annotation(
            STRATEGY_ID, "marker", "confirmation", t=confirm.t, price=confirm.c, role="confirmation"
        )
    )
    out["structure_reference"] = {
        "kind": "sweep_extreme",
        "price": breach.extreme,
        "t": sweep_c.t,
        "detail": "RQ-LS-6 provisional resolution: the sweep extreme; Phase 4 applies its "
        "existing ATR buffer unchanged",
    }
    out["annotations"].append(
        annotation(
            STRATEGY_ID,
            "line",
            "structure reference (sweep extreme)",
            price=breach.extreme,
            from_t=sweep_c.t,
            role="structure_reference",
        )
    )
    level, view = opposing_level(
        ctx, out["direction"], min_strength=p.min_level_strength, clearance_atr=p.ls_clearance_atr
    )
    out["level_check"] = view
    if level is None:
        out["codes"].append("ls_no_selected_level")
        out["evidence"].append(
            check("LS5_opposing_level", FAIL, view["code"], threshold=p.ls_clearance_atr)
        )
        return out
    out["selected_level"] = level
    out["evidence"].append(
        check(
            "LS5_opposing_level",
            PASS,
            view["distance_atr"],
            threshold=p.ls_clearance_atr,
            comparison=">=",
        )
    )
    out["annotations"].append(
        annotation(
            STRATEGY_ID,
            "zone",
            "selected opposing level",
            low=level["low"],
            high=level["high"],
            from_t=sweep_c.t,
            role="selected_level",
        )
    )
    out["qualified"] = True
    return out


def evaluate(ctx: StrategyContext, p: StrategyParameters = DEFAULT_STRATEGY_PARAMETERS) -> dict:
    v = STRATEGY_VERSION
    if not ctx.available:
        return not_evaluable(STRATEGY_ID, v, ctx, ctx.reason, "ls_input_unavailable")
    if not ctx.levels_usable or ctx.atr is None or ctx.regime in (None, "undetermined"):
        return not_evaluable(
            STRATEGY_ID, v, ctx, "levels, ATR or regime unavailable", "ls_input_unavailable"
        )
    sides = [_direction(ctx, True, p), _direction(ctx, False, p)]
    qualified = [s for s in sides if s.get("qualified")]
    common = {
        "applicability": {"applicable": True, "reason": f"any regime (RQ-LS-4); now {ctx.regime}"},
        "parameters": p.describe(),
        "limitations": [
            "'liquidity' is a narrative label, not a measured quantity",
            "single timeframe: no higher-timeframe confirmation",
            "provisional, unvalidated parameters (LS-P1..P6)",
        ],
    }
    if len(qualified) == 1:
        s = qualified[0]
        cautions = []
        against = {"bullish": "lower_highs_lower_lows", "bearish": "higher_highs_higher_lows"}
        if ctx.swing_state == against[s["direction"]]:
            cautions.append(f"swing structure {ctx.swing_state} opposes the reversal (context)")
        return result(
            STRATEGY_ID,
            v,
            ctx,
            status=QUALIFIED,
            direction=s["direction"],
            evidence=s["evidence"],
            events=s["events"],
            structure_reference=s["structure_reference"],
            selected_level=s["selected_level"],
            level_check=s["level_check"],
            annotations=s["annotations"],
            cautions=cautions,
            summary=f"{s['direction']} sweep of a {s['reference']['kind'].replace('_', ' ')} "
            "reference, reclaimed and confirmed; opposing level validated",
            **common,
        )
    if any(s.get("unusable") for s in sides):
        return result(
            STRATEGY_ID,
            v,
            ctx,
            status=NOT_EVALUABLE,
            evidence=[e for s in sides for e in s["evidence"]],
            reason_codes=["ls_input_unavailable"],
            summary="a needed candle is not tick_observed",
            **common,
        )
    codes = (
        ["ls_conflicting_events"]
        if len(qualified) > 1
        else sorted({c for s in sides for c in s["codes"]})
    )
    progress = max(sides, key=lambda s: len([e for e in s["evidence"] if e["result"] == PASS]))
    progressed = any(
        e["result"] == PASS for e in progress["evidence"] if e["id"] != "LS1_reference"
    )
    return result(
        STRATEGY_ID,
        v,
        ctx,
        status=NOT_QUALIFIED,
        direction=progress["direction"] if progressed else None,
        evidence=[{**e, "direction": s["direction"]} for s in sides for e in s["evidence"]],
        events=[ev for s in sides for ev in s["events"]],
        structure_reference=progress.get("structure_reference"),
        level_check=progress.get("level_check"),
        reason_codes=codes,
        annotations=progress["annotations"] if progressed else [],
        summary="no confirmed sweep and reversal: " + ", ".join(codes),
        **common,
    )
