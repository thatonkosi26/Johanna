"""Provisional parameters for strategies 2-4 (breakout and retest, range reversal, liquidity
sweep and reversal), plus the shared candidate-comparison rules.

**Every value here is PROVISIONAL and UNVALIDATED.** The four-strategy specification (§F.2-F.4)
leaves BR-P1..P8, RR-P1..P7 and LS-P1..P6 "NOT YET DEFINED"; the values below are a
documented research baseline so that the strategies can be implemented, recorded and tested.
They are not evidence-backed, not approved and not tuned (no data was used to choose them).
Every strategy result carries ``PARAMETER_SET`` and ``PARAMETER_STATUS`` so a provisional result
can never be mistaken for a validated one. ``PARAMETER_REGISTER`` records, per parameter id,
the value, the rationale and the alternatives considered.

Pure: no I/O, no clock.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

PARAMETER_SET = "strategies-provisional-2026-11-21"
PARAMETER_STATUS = "PROVISIONAL_UNVALIDATED"


def _positive_int(name: str, value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


def _non_negative(name: str, value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if value < 0:
        raise ValueError(f"{name} must not be negative")


@dataclass(frozen=True)
class StrategyParameters:
    # ---- breakout and retest (BR)
    br_min_level_strength: int = 2  # BR-P1
    br_break_close_atr: float = 0.25  # BR-P2: close beyond the level edge by >= this x ATR
    br_break_lookback: int = 20  # candles searched for the qualifying break
    br_retest_tolerance_atr: float = 0.25  # BR-P3
    br_retest_window: int = 10  # BR-P4: candles after the break to retest
    br_hold_tolerance_atr: float = 0.25  # BR-P5: closes after the break stay beyond edge - tol
    br_confirmation_window: int = 3  # BR-P6: confirmation at most this many candles old
    br_clearance_atr: float = 1.0  # BR-P8
    # ---- range reversal (RR)
    rr_boundary_strength: int = 2  # RR-P2 (reactions per boundary: RR-P3 = level strength)
    rr_min_width_atr: float = 3.0  # RR-P4
    rr_touch_tolerance_atr: float = 0.25  # boundary proximity for the reaction candle
    rr_break_lookback: int = 10  # RR-P7: closes beyond a boundary in this many candles break it
    rr_break_close_atr: float = 0.25  # RR-P7: by at least this x ATR beyond the boundary edge
    # ---- liquidity sweep and reversal (LS)
    ls_reference_strength: int = 2  # LS-P1/LS-P2: equal extremes = T5 cluster of >= 2 pivots
    ls_min_penetration_atr: float = 0.1  # LS-P3 minimum excursion beyond the reference
    ls_max_penetration_atr: float = 1.5  # LS-P3 maximum (deeper is a breakdown, not a sweep)
    ls_reclaim_window: int = 2  # LS-P4: candles after the sweep candle to close back inside
    ls_sweep_lookback: int = 5  # sweep candle at most this many candles before the last
    ls_acceptance_closes: int = 2  # LS-P6: this many consecutive closes beyond = accepted
    ls_clearance_atr: float = 1.0  # opposing level clearance (as BR-P8)
    # ---- shared candidate comparison
    min_level_strength: int = 2  # shared structural-level contract minimum (as TC-P6)

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if name.endswith(("_strength", "_lookback", "_window", "_closes")):
                _positive_int(name, value)
            else:
                _non_negative(name, value)
        if self.ls_min_penetration_atr >= self.ls_max_penetration_atr:
            raise ValueError("ls_min_penetration_atr must be below ls_max_penetration_atr")
        if self.br_retest_window > self.br_break_lookback:
            raise ValueError("br_retest_window cannot exceed br_break_lookback")
        if self.ls_reclaim_window >= self.ls_sweep_lookback + 1:
            raise ValueError("ls_reclaim_window must be shorter than the sweep lookback")
        for name in ("br_min_level_strength", "rr_boundary_strength", "ls_reference_strength"):
            if getattr(self, name) < self.min_level_strength:
                raise ValueError(f"{name} must not be below the shared min_level_strength")

    def describe(self) -> dict[str, Any]:
        return {
            "parameter_set": PARAMETER_SET,
            "status": PARAMETER_STATUS,
            "values": asdict(self),
        }


DEFAULT_STRATEGY_PARAMETERS = StrategyParameters()

# id -> (field, rationale, alternatives considered). Status of every entry: PARAMETER_STATUS.
PARAMETER_REGISTER: dict[str, tuple[str, str, str]] = {
    "BR-P1": (
        "br_min_level_strength",
        "a level must be a cluster of >= 2 confirmed pivots (same minimum as TC6 and the shared "
        "structural-level contract) and fully confirmed before the breaking candle opened",
        "3 pivots (fewer, stronger levels); recency-weighted strength",
    ),
    "BR-P2": (
        "br_break_close_atr",
        "one closed tick_observed candle closing >= 0.25 ATR beyond the level edge (the T5 "
        "clustering tolerance), so a marginal poke is not a break",
        "0.5 ATR; two consecutive closes beyond",
    ),
    "BR-P3": (
        "br_retest_tolerance_atr",
        "a retest comes within 0.25 ATR of the broken edge (same scale as level clustering)",
        "0.5 ATR; touching the raw level interval only",
    ),
    "BR-P4": (
        "br_retest_window",
        "retest within 10 candles of the break; older breaks are stale",
        "5 or 20 candles",
    ),
    "BR-P5": (
        "br_hold_tolerance_atr",
        "acceptance = no close after the break back inside the broken edge by more than "
        "0.25 ATR; a close back inside within the reclaim window is a failed break (liquidity "
        "sweep domain, RQ-LS-3)",
        "no close back inside the raw level at all; a time-above measure",
    ),
    "BR-P6": (
        "br_confirmation_window",
        "confirmation = a close beyond the retest candle's extreme after the retest, at most 3 "
        "candles before the last closed candle",
        "the last candle only; two confirming closes",
    ),
    "BR-P7": ("(T5 swing_k = 2)", "existing confirmed pivots are reused unchanged", "none"),
    "BR-P8": (
        "br_clearance_atr",
        "the next opposing qualifying level must be >= 1.0 ATR beyond the close (same as "
        "TC6's clearance); Phase 4's gross and net 1:2 remain the final word",
        "0.5 ATR; no clearance (Phase 4 only)",
    ),
    "RR-P1": (
        "(regime + boundaries)",
        "a range = the existing 'ranging' regime AND a qualifying support below and resistance "
        "above the close (boundary-based); transitional/trending markets are not ranges",
        "boundaries only (any regime); a range age/containment ratio",
    ),
    "RR-P2": ("rr_boundary_strength", "each boundary a cluster of >= 2 pivots", "3 pivots"),
    "RR-P3": (
        "rr_boundary_strength",
        "reactions per boundary = the boundary level's pivot count (>= 2)",
        "separate touch counting including non-pivot touches",
    ),
    "RR-P4": (
        "rr_min_width_atr",
        "inner width (resistance low - support high) >= 3.0 ATR, leaving room for a 2:1 "
        "structural ratio after the 0.25 ATR structural buffer; costs remain Phase 4's check",
        "2.0 or 4.0 ATR; a cost-scaled width once cost evidence exists",
    ),
    "RR-P5": (
        "rr_touch_tolerance_atr",
        "reaction = a candle reaching within 0.25 ATR of the boundary zone and closing back "
        "inside it in the reversal direction (close vs open)",
        "wick/body ratio rule; multi-candle reaction",
    ),
    "RR-P6": (
        "(confirmation rule)",
        "confirmation = the last closed candle closes beyond the reaction candle's opposite "
        "extreme (reaction at the previous candle)",
        "reaction and confirmation within 3 candles; momentum turn",
    ),
    "RR-P7": (
        "rr_break_lookback / rr_break_close_atr",
        "any close >= 0.25 ATR beyond a boundary edge within the last 10 candles breaks the "
        "range (breakout territory, never a reversal)",
        "a single close beyond the raw edge; 20 candles",
    ),
    "LS-P1": (
        "ls_reference_strength",
        "meaningful extremes = T5 clusters of >= 2 confirmed pivots (equal highs/lows) or the "
        "last confirmed swing (H_last/L_last), confirmed before the sweep candle opened",
        "prominence over N candles; strength >= 3 only",
    ),
    "LS-P2": (
        "(T5 sr_tolerance_atr = 0.25)",
        "equal-extreme tolerance = the existing T5 clustering tolerance",
        "0.1 ATR or a points-based tolerance",
    ),
    "LS-P3": (
        "ls_min_penetration_atr / ls_max_penetration_atr",
        "the sweep extreme lies 0.1-1.5 ATR beyond the reference (less is noise, more is a "
        "breakdown)",
        "0.05-1.0 ATR; no maximum",
    ),
    "LS-P4": (
        "ls_reclaim_window",
        "a close back inside the reference on the sweep candle or within 2 later candles",
        "same candle only; 3 candles",
    ),
    "LS-P5": (
        "(confirmation rule)",
        "confirmation = after the reclaim, a close beyond the sweep candle's opposite extreme",
        "the reclaim close alone; two confirming closes",
    ),
    "LS-P6": (
        "ls_acceptance_closes",
        "2 consecutive closes beyond the reference after the sweep = accepted (breakout "
        "domain), never a sweep",
        "1 or 3 closes; a distance rule",
    ),
    "RQ-LS-6": (
        "(structure reference)",
        "PROVISIONAL RESOLUTION: the structure reference is the sweep extreme (the furthest "
        "excursion of the sweep event); Phase 4's existing methodology (reference +/- "
        "stop_buffer_atr x ATR) is applied unchanged -- no new stop method is introduced",
        "the swept reference level (too tight: inside the excursion); the last confirmed "
        "swing (may lie far from the event and ignore it)",
    ),
    "RQ-LS-3": (
        "(shared breach classifier)",
        "PROVISIONAL RESOLUTION: one shared classifier decides every breach of a level -- a "
        "close back inside within the reclaim window = rejected breach (sweep domain); a "
        "qualifying close beyond with no such close back = accepted break (breakout domain). "
        "The same event can never qualify for both strategies",
        "priority to one strategy (rejected: arbitrary)",
    ),
    "RQ-X-2": (
        "(coordination)",
        "INTERIM RULE (spec §E): opposing qualified candidates are both surfaced and no "
        "candidate is preferred",
        "block only the weaker side (needs evidence)",
    ),
    "RQ-X-3": (
        "(coordination)",
        "duplicate key = symbol | timeframe | direction | candle as_of | selected level edges",
        "overlapping structure-reference/level regions",
    ),
}
