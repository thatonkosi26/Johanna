"""Replay performance metrics (R-multiples; gross and net kept strictly apart).

Only *completed* simulated trades enter the trade metrics. ``unresolved`` (censored) trades --
still open at the end of the evaluation period or of the data -- are never wins or losses; they
are counted separately, by censor reason, and their records are kept. R statistics are marked
reportable only with at least ``FROZEN_PROTOCOL.min_completed_trades_for_statistics`` completed
trades: a reporting rule, not a test of statistical significance.

Net metrics exist only when every cost component was known (experiment assumptions); otherwise
every net field is ``None`` and the result carries the label ``gross_only_cost_incomplete``.
Percentage returns assume the policy's 0.5 % risk per trade, non-compounded -- an arithmetic
illustration of R, not an account simulation.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from johanna.research.replay.config import FROZEN_PROTOCOL
from johanna.risk.risk_engine import RISK_POLICY


def _r_stats(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": None,
            "average_win_r": None,
            "average_loss_r": None,
            "expectancy_r": None,
            "profit_factor": None,
            "cumulative_r": 0.0,
            "max_drawdown_r": 0.0,
            "cumulative_return_pct_at_policy_risk": 0.0,
        }
    wins = [v for v in values if v > 0]
    losses = [v for v in values if v <= 0]
    peak = cumulative = drawdown = 0.0
    for v in values:  # chronological order
        cumulative += v
        peak = max(peak, cumulative)
        drawdown = max(drawdown, peak - cumulative)
    loss_sum = -sum(losses)
    return {
        "trades": len(values),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": len(wins) / len(values),
        "average_win_r": sum(wins) / len(wins) if wins else None,
        "average_loss_r": sum(losses) / len(losses) if losses else None,
        "expectancy_r": sum(values) / len(values),
        "profit_factor": (sum(wins) / loss_sum) if loss_sum > 0 else None,
        "cumulative_r": cumulative,
        "max_drawdown_r": drawdown,
        "cumulative_return_pct_at_policy_risk": cumulative * RISK_POLICY.max_risk_per_trade * 100,
    }


def summarise(
    *,
    evaluations: Sequence[Mapping[str, Any]],
    assessments: Sequence[Mapping[str, Any]],
    opportunities: Sequence[Mapping[str, Any]],
    trades: Sequence[Mapping[str, Any]],
    costs_complete: bool,
) -> dict[str, Any]:
    completed = [t for t in trades if t["outcome"] == "completed"]
    unresolved = [t for t in trades if t["outcome"] == "unresolved"]
    minimum = FROZEN_PROTOCOL.min_completed_trades_for_statistics
    gross = [t["gross_r"] for t in completed]
    net = [t["net_r"] for t in completed] if costs_complete else []
    rejections = Counter(
        f"{r['stage']}/{r['id']}"
        for a in assessments
        if a["status"] == "rejected"
        for r in a.get("reasons", [])
    )
    return {
        "labels": ["gross_and_net_under_assumptions"]
        if costs_complete
        else ["gross_only_cost_incomplete"],
        "evaluated_candles": len(evaluations),
        "rules": dict(sorted(Counter(e["rule"] for e in evaluations).items())),
        "strategy_candidates": sum(1 for e in evaluations if e["rule"] == "R7"),
        "assessments": dict(sorted(Counter(a["status"] for a in assessments).items())),
        "risk_feasible_opportunities": sum(
            1
            for a in assessments
            if a["status"] in ("gross_feasible_costs_unknown", "net_feasible_under_assumptions")
        ),
        "approved_under_assumptions": sum(
            1 for a in assessments if a["status"] == "net_feasible_under_assumptions"
        ),
        "rejected_opportunities": sum(rejections.values()),
        "rejection_reasons": dict(sorted(rejections.items())),
        "other_opportunity_outcomes": dict(
            sorted(Counter(o["outcome"] for o in opportunities).items())
        ),
        "completed_trades": len(completed),
        "unresolved_trades": len(unresolved),
        "unresolved_by_reason": dict(
            sorted(Counter(t["censor_reason"] for t in unresolved).items())
        ),
        "statistics_reportable": len(completed) >= minimum,
        "statistics_rule": f"R statistics are reportable only with >= {minimum} completed trades "
        "(a reporting rule, not statistical significance); unresolved trades never count",
        "ambiguous_intrabar_exits": sum(1 for t in completed if t.get("ambiguous_intrabar")),
        "exit_reasons": dict(sorted(Counter(t["exit_reason"] for t in completed).items())),
        "average_holding_candles": (sum(t["candles_held"] for t in completed) / len(completed))
        if completed
        else None,
        "average_holding_hours": (sum(t["holding_hours"] for t in completed) / len(completed))
        if completed
        else None,
        "gross": _r_stats(gross),
        "net": _r_stats(net) if costs_complete else None,
    }


def aggregate(results: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Comparable rows per (symbol, timeframe, strategy, config fingerprint)."""
    rows = []
    for res in results:
        cfg = res["config"]
        m = res["metrics"]
        rows.append(
            {
                "symbol": cfg["symbol"],
                "timeframe": cfg["timeframe"],
                "strategy": cfg["strategy"]["id"],
                "config_fingerprint": res["config_fingerprint"],
                "dataset_fingerprint": res["dataset"]["fingerprint"],
                "labels": m["labels"],
                "evaluated_candles": m["evaluated_candles"],
                "strategy_candidates": m["strategy_candidates"],
                "risk_feasible_opportunities": m["risk_feasible_opportunities"],
                "completed_trades": m["completed_trades"],
                "gross_expectancy_r": m["gross"]["expectancy_r"],
                "gross_profit_factor": m["gross"]["profit_factor"],
                "net_expectancy_r": m["net"]["expectancy_r"] if m["net"] else None,
            }
        )
    return {"rows": sorted(rows, key=lambda r: (r["symbol"], r["timeframe"], r["strategy"]))}
