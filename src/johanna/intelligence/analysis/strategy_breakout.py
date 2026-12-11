"""Strategy 2 -- breakout and retest (spec §B.2). Pure; provisional parameters (BR-P1..P8).

Bullish case (bearish mirrors it with support broken downward):

1. **Established level**: a resistance cluster with >= ``br_min_level_strength`` pivots, all
   confirmed before the search window opened (no look-ahead), with price closed at or below
   its edge just before the window.
2. **Break**: the shared breach classifier (``classify_breach``, RQ-LS-3) must report an
   *accepted break*: a close beyond the edge by ``br_break_close_atr`` x ATR with no close back
   inside within the reclaim window. A *rejected breach* is a false breakout and belongs to the
   liquidity-sweep strategy -- never to this one.
3. **Retest**: within ``br_retest_window`` candles after the break, a candle comes within
   ``br_retest_tolerance_atr`` x ATR of the broken edge.
4. **Hold (acceptance)**: no close after the break falls back inside the edge by more than
   ``br_hold_tolerance_atr`` x ATR.
5. **Confirmation**: after the retest, a close beyond the retest candle's extreme, at most
   ``br_confirmation_window`` candles before the last closed candle, with the last close still
   beyond the edge.
6. **Selected level**: the next qualifying opposing level beyond the close, validated with the
   shared contract and ``br_clearance_atr``.

Structure reference: the retest extreme (lowest low from the retest to the last candle).
Regime (RQ-BR-5): recorded as context, not gating (provisional); undetermined -> not evaluable.
"""

from __future__ import annotations

from typing import Any

from johanna.intelligence.analysis.strategy_context import Breach, StrategyContext, classify_breach
from johanna.intelligence.analysis.strategy_contract import (
    FAIL,
    NOT_EVALUABLE,
    NOT_QUALIFIED,
    PASS,
    QUALIFIED,
    UNAVAILABLE,
    annotation,
    check,
    known_levels,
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

STRATEGY_ID = "breakout_retest"
STRATEGY_VERSION = 1
PARAMETER_SET = PROVISIONAL_PARAMETER_SET
PARAMETER_STATUS = PROVISIONAL_PARAMETER_STATUS
REASON_PREFIXES = ("br_",)
REASON_CODES_REQUIRED = True
# Reason codes meaning a formed break was invalidated (not merely "conditions not met").
INVALIDATION_CODES = frozenset({"br_false_breakout", "br_retest_failed"})
INVALIDATION_CONDITIONS = (
    "br_retest_failed: a close after the break back inside the broken edge by more than "
    "br_hold_tolerance_atr x ATR",
    "br_false_breakout: the breach is reclaimed within the reclaim window (a rejected breach, "
    "liquidity-sweep domain)",
)
# Higher-timeframe requirements (Phase 2 Day 3, analysis.timeframes): none declared. The
# pairing and role are unresolved (design §13 #1), so this strategy reads no HTF data.
TIMEFRAME_REQUIREMENTS: tuple = ()

DEPENDENCIES = (
    "T4 accepted window",
    "T5 confirmed swings and support/resistance levels (reconstructed as they stood, D-2)",
    "per-candle ATR valid under T6's rule (H-3)",
    "tick-observed closed candles",
    "shared breach classifier (RQ-LS-3)",
    "shared structural-level contract (opposing level)",
)


def breach_settings(p: StrategyParameters) -> dict[str, Any]:
    """The one set of classifier settings shared with the liquidity-sweep strategy."""
    return {
        "break_close_atr": p.br_break_close_atr,
        "reclaim_window": p.ls_reclaim_window,
        "acceptance_closes": p.ls_acceptance_closes,
    }


def _direction(ctx: StrategyContext, bull: bool, p: StrategyParameters) -> dict[str, Any]:
    """Evaluate one direction; returns a partial outcome dict."""
    candles = ctx.candles
    n = len(candles)
    side, edge_key = ("resistance", "high") if bull else ("support", "low")
    start = max(1, n - p.br_break_lookback)
    window_open = candles[start].open_t
    levels = known_levels(ctx, side, window_open, p.br_min_level_strength)
    out: dict[str, Any] = {
        "direction": "bullish" if bull else "bearish",
        "evidence": [],
        "events": [],
        "codes": [],
        "annotations": [],
    }
    if levels is None:
        out["codes"].append("br_input_unavailable")
        out["evidence"].append(
            check(
                "BR1_established_level",
                UNAVAILABLE,
                detail=f"{side} levels cannot be reconstructed at the window open (ATR or pivot "
                "records unavailable)",
            )
        )
        out["unusable"] = True
        return out
    if not levels:
        out["codes"].append("br_no_established_level")
        out["evidence"].append(
            check(
                "BR1_established_level",
                FAIL,
                0,
                threshold=p.br_min_level_strength,
                detail=f"no {side} cluster confirmed before the window",
            )
        )
        return out
    # breaks of every established level; the most recent accepted break wins, then the edge
    # nearest the close (deterministic)
    found: list[tuple[dict, Breach]] = []
    false_breaks: list[tuple[dict, Breach]] = []
    for lvl in levels:
        edge = lvl[edge_key]
        before = candles[start - 1]
        if (before.c > edge) if bull else (before.c < edge):
            continue  # already beyond when the window opened: not a fresh break
        breach = classify_breach(
            candles, start, edge, "above" if bull else "below", **breach_settings(p)
        )
        if breach.kind == "accepted_break":
            found.append((lvl, breach))
        elif breach.kind == "rejected_breach":
            false_breaks.append((lvl, breach))
        elif breach.kind == "unusable":
            # Phase 3 (Day 3 AC2): a breach on a candle that is not tick_observed cannot be
            # judged; it makes the result not evaluable (as the sweep strategy does), never a
            # rejection of the market
            out["unusable"] = True
    out["evidence"].append(
        check(
            "BR1_established_level",
            PASS,
            len(levels),
            threshold=p.br_min_level_strength,
            detail=f"{len(levels)} established {side} level(s)",
        )
    )
    if not found:
        code = "br_false_breakout" if false_breaks else "br_break_not_confirmed"
        out["codes"].append(code)
        out["evidence"].append(
            check(
                "BR2_break",
                FAIL,
                None,
                threshold=p.br_break_close_atr,
                detail="only rejected breaches (failed breaks: liquidity-sweep domain)"
                if false_breaks
                else "no accepted break of an established level in the window",
            )
        )
        for lvl, breach in false_breaks[:1]:
            out["events"].append(
                {
                    "kind": "rejected_breach",
                    "t": candles[breach.first_index].t,
                    "level_low": lvl["low"],
                    "level_high": lvl["high"],
                }
            )
        return out
    found.sort(key=lambda item: (-item[1].break_index, abs(ctx.price - item[0][edge_key])))
    lvl, breach = found[0]
    edge = lvl[edge_key]
    b = breach.break_index
    bc = candles[b]
    out["level"] = lvl
    out["events"].append(
        {
            "kind": "accepted_break",
            "t": bc.t,
            "close": bc.c,
            "edge": edge,
            "distance_atr": abs(bc.c - edge) / bc.atr,
        }
    )
    out["evidence"].append(
        check(
            "BR2_break",
            PASS,
            abs(bc.c - edge) / bc.atr,
            threshold=p.br_break_close_atr,
            comparison=">=",
            t=bc.t,
        )
    )
    out["annotations"] += [
        annotation(
            STRATEGY_ID,
            "zone",
            f"broken {side}",
            low=lvl["low"],
            high=lvl["high"],
            from_t=lvl["first_pivot_t"],
            to_t=ctx.candles[-1].t,
            role="broken_level",
        ),
        annotation(STRATEGY_ID, "marker", "break", t=bc.t, price=bc.c, role="break"),
    ]
    after = candles[b + 1 :]
    if any(not c.observed or c.atr is None for c in after):
        out["codes"].append("br_input_unavailable")
        out["evidence"].append(
            check("BR3_retest", UNAVAILABLE, detail="a candle after the break is not tick_observed")
        )
        out["unusable"] = True
        return out
    # hold: no close back inside the edge beyond the hold tolerance
    failed = next(
        (
            c
            for c in after
            if (
                (c.c < edge - p.br_hold_tolerance_atr * c.atr)
                if bull
                else (c.c > edge + p.br_hold_tolerance_atr * c.atr)
            )
        ),
        None,
    )
    hold_line = (
        edge - p.br_hold_tolerance_atr * bc.atr if bull else edge + p.br_hold_tolerance_atr * bc.atr
    )
    out["annotations"].append(
        annotation(
            STRATEGY_ID,
            "line",
            "hold invalidation",
            price=hold_line,
            from_t=bc.t,
            role="invalidation",
        )
    )
    if failed is not None:
        out["codes"].append("br_retest_failed")
        out["evidence"].append(
            check(
                "BR4_hold",
                FAIL,
                failed.c,
                threshold=hold_line,
                t=failed.t,
                detail="close back inside the broken level",
            )
        )
        return out
    out["evidence"].append(
        check(
            "BR4_hold",
            PASS,
            None,
            threshold=hold_line,
            detail="every close after the break held beyond the level",
        )
    )
    retest = next(
        (
            c
            for c in after[: p.br_retest_window]
            if (
                (c.low <= edge + p.br_retest_tolerance_atr * c.atr)
                if bull
                else (c.h >= edge - p.br_retest_tolerance_atr * c.atr)
            )
        ),
        None,
    )
    if retest is None:
        waiting = len(after) < p.br_retest_window
        out["codes"].append("br_retest_pending" if waiting else "br_no_retest_in_window")
        out["evidence"].append(
            check(
                "BR3_retest",
                FAIL,
                None,
                threshold=p.br_retest_tolerance_atr,
                detail="waiting for a retest" if waiting else "no retest within the window",
            )
        )
        return out
    out["events"].append(
        {"kind": "retest", "t": retest.t, "extreme": retest.low if bull else retest.h}
    )
    out["evidence"].append(
        check(
            "BR3_retest",
            PASS,
            retest.low if bull else retest.h,
            threshold=p.br_retest_tolerance_atr,
            t=retest.t,
        )
    )
    out["annotations"].append(
        annotation(
            STRATEGY_ID,
            "marker",
            "retest",
            t=retest.t,
            price=retest.low if bull else retest.h,
            role="retest",
        )
    )
    later = candles[retest.index + 1 :]
    trigger = retest.h if bull else retest.low
    confirm = next((c for c in later if ((c.c > trigger) if bull else (c.c < trigger))), None)
    last = candles[-1]
    recent = confirm is not None and (n - 1 - confirm.index) < p.br_confirmation_window
    still_beyond = (last.c > edge) if bull else (last.c < edge)
    if not (recent and still_beyond):
        out["codes"].append("br_confirmation_missing")
        out["evidence"].append(
            check(
                "BR5_confirmation",
                FAIL,
                last.c,
                threshold=trigger,
                detail="no recent close beyond the retest candle's extreme",
            )
        )
        return out
    out["events"].append({"kind": "confirmation", "t": confirm.t, "close": confirm.c})
    out["evidence"].append(
        check("BR5_confirmation", PASS, confirm.c, threshold=trigger, t=confirm.t)
    )
    out["annotations"].append(
        annotation(
            STRATEGY_ID, "marker", "confirmation", t=confirm.t, price=confirm.c, role="confirmation"
        )
    )
    extreme_c = (
        min(candles[retest.index :], key=lambda c: c.low)
        if bull
        else max(candles[retest.index :], key=lambda c: c.h)
    )
    out["structure_reference"] = {
        "kind": "retest_extreme",
        "price": extreme_c.low if bull else extreme_c.h,
        "t": extreme_c.t,
        "detail": "lowest low since the retest" if bull else "highest high since the retest",
    }
    out["annotations"].append(
        annotation(
            STRATEGY_ID,
            "line",
            "structure reference",
            price=out["structure_reference"]["price"],
            from_t=extreme_c.t,
            role="structure_reference",
        )
    )
    level, view = opposing_level(
        ctx, out["direction"], min_strength=p.min_level_strength, clearance_atr=p.br_clearance_atr
    )
    out["level_check"] = view
    if level is None:
        out["codes"].append("br_no_selected_level")
        out["evidence"].append(
            check("BR6_opposing_level", FAIL, view["code"], threshold=p.br_clearance_atr)
        )
        return out
    out["selected_level"] = level
    out["evidence"].append(
        check(
            "BR6_opposing_level",
            PASS,
            view["distance_atr"],
            threshold=p.br_clearance_atr,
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
            from_t=bc.t,
            role="selected_level",
        )
    )
    out["qualified"] = True
    return out


def evaluate(ctx: StrategyContext, p: StrategyParameters = DEFAULT_STRATEGY_PARAMETERS) -> dict:
    if not ctx.available:
        return not_evaluable(STRATEGY_ID, STRATEGY_VERSION, ctx, ctx.reason, "br_input_unavailable")
    if not ctx.levels_usable or ctx.atr is None or ctx.regime in (None, "undetermined"):
        why = (
            "levels untrusted or unavailable"
            if not ctx.levels_usable
            else ("ATR unavailable" if ctx.atr is None else "trend regime undetermined")
        )
        return not_evaluable(STRATEGY_ID, STRATEGY_VERSION, ctx, why, "br_input_unavailable")
    sides = [_direction(ctx, True, p), _direction(ctx, False, p)]
    qualified = [s for s in sides if s.get("qualified")]
    applicability = {"applicable": True, "reason": f"regime {ctx.regime} (context only, RQ-BR-5)"}
    cautions = []
    if ctx.swing_state in ("higher_highs_higher_lows", "lower_highs_lower_lows"):
        cautions.append(f"swing structure {ctx.swing_state}")
    common = {
        "applicability": applicability,
        "parameters": p.describe(),
        "cautions": cautions,
        "limitations": [
            "single timeframe: no higher-timeframe confirmation",
            "provisional, unvalidated parameters (BR-P1..P8)",
        ],
    }
    if len(qualified) == 1:
        s = qualified[0]
        return result(
            STRATEGY_ID,
            STRATEGY_VERSION,
            ctx,
            status=QUALIFIED,
            direction=s["direction"],
            evidence=s["evidence"],
            events=s["events"],
            structure_reference=s["structure_reference"],
            selected_level=s["selected_level"],
            level_check=s["level_check"],
            annotations=s["annotations"],
            summary=f"{s['direction']} break of an established level, retested, held and "
            "confirmed; opposing level validated",
            **common,
        )
    if any(s.get("unusable") for s in sides) and not qualified:
        return result(
            STRATEGY_ID,
            STRATEGY_VERSION,
            ctx,
            status=NOT_EVALUABLE,
            evidence=[e for s in sides for e in s["evidence"]],
            reason_codes=["br_input_unavailable"],
            summary="a needed candle is not tick_observed",
            **common,
        )
    codes = ["br_conflicting_events"] if len(qualified) > 1 else []
    # the furthest-progressed direction explains the result; both sides are kept in evidence
    progress = max(sides, key=lambda s: len([e for e in s["evidence"] if e["result"] == PASS]))
    evidence = [{**e, "direction": s["direction"]} for s in sides for e in s["evidence"]]
    return result(
        STRATEGY_ID,
        STRATEGY_VERSION,
        ctx,
        status=NOT_QUALIFIED,
        direction=progress["direction"]
        if any(
            e["result"] == PASS for e in progress["evidence"] if e["id"] != "BR1_established_level"
        )
        else None,
        evidence=evidence,
        events=[ev for s in sides for ev in s["events"]],
        structure_reference=progress.get("structure_reference"),
        level_check=progress.get("level_check"),
        reason_codes=codes or sorted({c for s in sides for c in s["codes"]}),
        annotations=progress["annotations"],
        summary="no confirmed breakout and retest: "
        + ", ".join(codes or sorted({c for s in sides for c in s["codes"]})),
        **common,
    )
