"""Phase 4: risk management and trade construction (deterministic, pure, read-only).

Turns a qualified T6 trend-continuation candidate into *proposed* trade parameters and checks
them against the account's risk policy and the broker's real constraints. Nothing here places,
modifies or closes an order; there is no clock, no I/O and no MT5 access. The service
(``johanna.risk_service``) gathers the inputs and calls the two stages:

1. ``plan_trade(inputs)``: data validation, daily exposure, trade construction and sizing.
   Returns the draft result and the MT5 calculator requests that verify it.
2. ``finalise(plan, calculations)``: reconciles the MT5 calculator answers (profit at
   stop-loss / take-profit, margin) and produces the final decision.

Decision statuses: ``APPROVED_FOR_MANUAL_REVIEW`` (every implemented check passed -- not an
instruction to trade, no guarantee of execution or profit), ``REJECTED`` (a verified input
fails a rule) and ``UNVERIFIED`` (a mandatory input could not be verified). A proposal is never
approved while any mandatory validation is unverified.

Methodology (documented here, reported in every result):

- **Reference capital**: position sizing uses current equity (0.5% per trade); the daily
  limit uses min(balance, equity) x 2%, so floating profit never raises it. Both must be
  verified in the same fresh snapshot, otherwise daily risk is unverified.
- **Trading day**: the broker server's calendar day (server clock verified against live ticks;
  UTC on the connected Exness server). Daily used risk = today's realised losses (see
  ``_realised``: losing buy/sell deals incl. their swap, commission and fee; negative
  standalone charge/commission/tax deals; negative correction/interest deals; balance, credit
  and bonus excluded; gains never add allowance) + money at risk to stop-loss on open
  positions and pending orders (MT5 calculator; a stop-limit order at the larger of its
  trigger and limit prices). Without a stop-loss the risk is unbounded: no approval.
- **Entry**: market proposal. BUY enters at the ask, SELL at the bid (the executable sides).
  The proposal is valid only at that price or better and until the next candle close.
- **Stop-loss**: beyond the last confirmed swing (``L_last`` for BUY, ``H_last`` for SELL) by
  ``stop_buffer_atr`` x ATR14, rounded away from the entry to the tick size.
- **Take-profit**: the near edge of the level T6's TC6 check selected (nearest qualifying
  opposing level), rounded towards the entry. Phase 4 does not trust the checklist: it
  revalidates that level independently with the shared structural-target contract
  (``johanna.analysis.targets.validate_structural_target``, P6.2b.8) against the executable
  entry -- a mapping with finite ``low`` <= ``high``, strength >= T6's ``min_level_strength``
  and entirely beyond the entry. Missing, weak or malformed evidence is rejected
  (``construction/target_structure``); a level not beyond the entry is rejected
  (``construction/target_direction``). The contract reason code is reported in
  ``target_validation``. TC6's ATR clearance is not a reward:risk measure; the gross and net
  1:2 checks below are Phase 4's alone, and Phase 4 is the final authority.
- **Spread**: a BUY's stop and target trigger on the bid and it entered at the ask, so the loss
  ``ask - SL`` and reward ``TP - ask`` already include the spread (SELL mirrored); it is not
  added again. ``gross_reward_risk`` is measured on these executable distances.
- **Net reward:risk (costs gate)**: commission (current VERIFIED evidence only, converted to
  USC per lot round trip through recorded steps), swap (live MT5 rates for the direction; an
  APPROVED holding assumption for the timeframe; broker rollover events counted from the
  evaluation time, triple day from MT5; credits never counted in favour) and slippage (current
  VERIFIED evidence only; none exists today, and unmodelled slippage is never zero) are added
  to the loss and deducted from the reward. If any cost cannot be established the net ratio is
  ``unverified`` and the proposal cannot be approved, whatever the gross ratio; an estimated
  net ratio below 1:2 is rejected. See ``johanna.cost_evidence`` (P6.2b.1).
- **Money per lot** at the stop-loss is computed two ways and must agree within
  ``calc_tolerance``: from MT5 tick values (``tick_value_loss`` per ``tick_size``) and from
  the contract size with the verified conversion (profit currency -> USC). For a pair whose
  profit currency is not USD (USDJPYc) the contract figure is also computed at the stop-loss
  price; sizing uses the largest figure (conservative). The MT5 profit calculator must also
  agree for the final volume.
- **Volume** = risk budget / (price loss + applicable costs) per lot, rounded *down* to the
  broker's step; never raised to the minimum. Below the minimum: rejected. Above the maximum:
  capped (lower risk). Without established costs there is no actionable volume (only a
  labelled price-risk-only illustration) and the 0.5% limit is not claimed.
- **Margin** from MT5's margin calculator, reconciled with contract x volume x margin-currency
  rate / leverage. Disagreement or no calculator: unverified.
- **Final budget (P6.2a M1)**: once the MT5 profit calculator agrees with the estimate (within
  the numerical tolerance), the final loss is the *larger* of the two plus the verified costs,
  and it is checked again against the original budget and the daily limit. Agreement within a
  tolerance is never permission to exceed a limit.
- **Classification (P6.2a M3)**: ``REJECTED`` = a verified input violates a rule;
  ``UNVERIFIED`` = a required input or calculation cannot be established (stale quote, unusable
  ATR, money-per-lot methods or the MT5 profit calculator disagreeing).
- **Versions (P6.2a M4)**: every result carries the engine version, a fingerprint of the policy
  values and the cost-terms version (``unavailable`` when no terms are configured). Each cost
  component and holding assumption carries its own approval time and is void after
  ``COST_TERMS_MAX_AGE`` (30 days).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Any

from johanna.intelligence.analysis.features import DEFAULT_DECISION_PARAMETERS
from johanna.intelligence.analysis.targets import TARGET_WRONG_SIDE, validate_structural_target
from johanna.risk.cost_evidence import (
    MAX_EVIDENCE_AGE,
    WEEKDAYS,
    CostComponent,
    CostTerms,
    HoldingAssumption,
    assess_component,
    assess_holding,
    broker_terms_fingerprint,
    holding_window,
    rollover_charges,
)
from johanna.risk.manual_order import (
    MANUAL_ORDER_ENGINE_VERSION,
    MANUAL_ORDER_POLICY,
    ManualOrderPolicy,
    ManualOrderRequest,
)

APPROVED = "APPROVED_FOR_MANUAL_REVIEW"
REJECTED = "REJECTED"
UNVERIFIED = "UNVERIFIED"
# 2: P6.2a -- final budget check (M1), data-quality classifications (M3), version evidence (M4)
# 3: P6.2b.1 -- structured cost evidence, timeframe holding assumptions, broker rollover events
# 4: P6.2b.8 -- independent structural-target revalidation through the shared contract
# 5: four-strategy suite (2026-11-21) -- any qualified strategy's candidate (structure reference
#    + selected level) is constructed by the same Phase 4 path; opposing qualified candidates
#    (coordination CONFLICT_NO_PREFERENCE, spec §E RQ-X-2) block every proposal
# 6: D-1 (2026-11-22) -- only the coordinator-authorised candidate (final state
#    CANDIDATE_FOR_PHASE4_REVIEW and ``preferred`` == the requested strategy) may be constructed;
#    deferred, tied, below-minimum, no-candidate and not-evaluable states are refused
# 7: H-1 (2026-11-22) -- the coordination is recomputed inside the engine; an analysis without
#    a valid suite (the former legacy trend-continuation path) is refused
# 8: Phase 7 (2026-12-05) -- cost and risk intelligence: mandatory ``exposure`` area (open
#    position count, directional currency risk, statistically correlated risk) enforced through
#    the sizing budget; independent checks evaluated at volume bounds when costs are missing
#    (no masking); partial-cost net reward:risk bound; structured categories and cost reason
#    codes; portfolio allocation across simultaneous proposals (``apply_allocation``)
# 9: G9R-I1 (2026-12-08/09) -- the analysis must be for the requested market: an envelope or
#    T6 result whose symbol/timeframe contradicts the request is REJECTED (``analysis_identity``
#    failed), a missing/malformed one is UNVERIFIED, and no result of an inconsistent analysis
#    carries ``setup`` evidence (an earlier refusal -- stale analysis, timeframe without a
#    candle length -- takes precedence over the identity check but also withholds it).
#    A behaviour change for that class of input (a previously approvable analysis is now
#    refused), so the version changes (precedent: 6, 7).
#    Shadow ``dedup_key`` gains ``|r9``; scheduling resumes from the last recorded window close
#    per symbol and timeframe whatever its version, so no r8 window is re-created or
#    re-evaluated. A window still PENDING at the restart is evaluated once by v9 but keeps
#    its r8 key/column (immutable); its assessment records version 9 (``versions``).
# 10: manual-order mode (2026-12-10, manual real-account trading Milestone A). Additive only:
#    with ``RiskInputs.manual_order`` unset (every existing caller) the engine is the v9 engine
#    byte for byte and its results keep reporting version 9 (RISK_ENGINE_VERSION below), so
#    shadow dedup keys, replay fingerprints and journal rows are unchanged. With
#    ``manual_order`` set, the user's side, volume, stop-loss and take-profit replace the
#    strategy setup; every v9 mandatory area runs unchanged, plus the mandatory ``manual`` area
#    (owner decisions M-1..M-6, volume grid). The requested volume is never enlarged: above the
#    engine's own permitted maximum it is REJECTED with that maximum reported. Such results
#    report ``MANUAL_ORDER_ENGINE_VERSION`` (10) and ``mode: "manual_order"``.
RISK_ENGINE_VERSION = 9
AUTHORISING_STATE = "CANDIDATE_FOR_PHASE4_REVIEW"
TREND_CONTINUATION = "trend_continuation"
STRATEGY_IDS = (
    "trend_continuation",
    "breakout_retest",
    "range_reversal",
    "liquidity_sweep_reversal",
)
# Agreed freshness policy for approved cost evidence: older (or undated) evidence fails closed.
COST_TERMS_MAX_AGE = MAX_EVIDENCE_AGE
COST_TERMS_UNAVAILABLE = "unavailable"
MANUAL_NOTE = (
    "Risk Engine validation of your own order. Approval only allows you to review and confirm "
    "this exact order; it never places it, and guarantees neither execution nor profit."
)
NOTE = (
    "Proposed trade parameters for manual review only. Johanna has not placed and will not "
    "place this trade; approval is not an instruction to trade and guarantees neither "
    "execution nor profit."
)
# Entry validity (and the swap window that follows from it) is one candle of the analysed
# timeframe -- the existing convention, applied unchanged to M15 (2026-12-03).
_TIMEFRAME_SECONDS = {"M15": 900, "H1": 3600, "H4": 14400, "D1": 86400}
# Every area must pass for an approval; "costs" is the F1 net reward:risk gate; "exposure"
# (Phase 7) is the open-position, currency and correlated-risk limit area.
MANDATORY_AREAS = (
    "data",
    "construction",
    "per_trade_risk",
    "daily_risk",
    "broker",
    "margin",
    "costs",
    "exposure",
)
# Phase 7: every rejection and unverified item carries a category, so a consumer can tell a
# verified rule breach from missing evidence without reading free text.
CATEGORIES = (
    "INPUT_UNAVAILABLE",  # market, account, analysis or exposure data missing or stale
    "AUTHORISATION",  # coordinator authorisation, strategy candidate, market ambiguity
    "CONSTRUCTION",  # entry, stop-loss, take-profit, gross reward:risk
    "BROKER_SPECIFICATION",  # instrument specification, trade/execution mode, stops level
    "CALCULATION_INCOMPLETE",  # conversion or calculator methods disagree or are unavailable
    "COST_EVIDENCE",  # a required cost is not established (missing, expired, unconvertible)
    "COST_LIMIT",  # established costs push the net reward:risk below the minimum
    "BLOCKED_BY_COSTS",  # a check that needs established costs (dependent, not independent)
    "RISK_LIMIT",  # per-trade or daily risk limit
    "MARGIN",  # free margin or margin level
    "EXPOSURE",  # open positions or directional currency risk limit
    "CORRELATION",  # correlated-risk limit or missing correlation evidence
    "ALLOCATION",  # simultaneous-proposal allocation within one decision cycle
    "OWNER_DECISION",  # v10 manual mode: a required owner decision is still open
)
_AREA_CATEGORY = {
    "data": "INPUT_UNAVAILABLE",
    "construction": "CONSTRUCTION",
    "per_trade_risk": "RISK_LIMIT",
    "daily_risk": "RISK_LIMIT",
    "broker": "BROKER_SPECIFICATION",
    "margin": "MARGIN",
    "costs": "COST_EVIDENCE",
    "exposure": "EXPOSURE",
    "manual": "OWNER_DECISION",  # v10 manual mode only (never present in strategy results)
}
# v10: the manual area's checks that must each be present and passed for an approval (a check
# that never ran is not a pass).
MANUAL_REQUIRED_CHECKS = (
    "request",
    "volume_grid",
    "spread",
    "deviation",
    "confirmation_expiry",
    "account_type",
    "drawdown",
    "daily_drawdown",  # M-1 daily part (2026-12-10 Risk Engine programme)
    "account_identity",  # M-6 expected account profile (2026-12-10 Risk Engine programme)
    # 2026-12-10 (EdgeFlo gaps 1-2): the owner's daily guardrails and the economic-calendar
    # event window apply to manual orders exactly as they hold back opportunities.
    "guardrails",
    "event_risk",
)
_CHECK_CATEGORY = {
    ("data", "strategy_authorisation"): "AUTHORISATION",
    ("data", "evaluation_integrity"): "AUTHORISATION",
    ("data", "strategy_conflict"): "AUTHORISATION",
    ("data", "market_ambiguity"): "AUTHORISATION",
    ("data", "strategy_candidate"): "AUTHORISATION",
    ("data", "t6_candidate"): "AUTHORISATION",
    ("data", "instrument_fields"): "BROKER_SPECIFICATION",
    ("data", "instrument_verified"): "BROKER_SPECIFICATION",
    ("data", "symbol_resolution"): "BROKER_SPECIFICATION",
    ("per_trade_risk", "conversion"): "CALCULATION_INCOMPLETE",
    ("per_trade_risk", "methods_agree"): "CALCULATION_INCOMPLETE",
    ("per_trade_risk", "mt5_profit_calculator"): "CALCULATION_INCOMPLETE",
    ("margin", "mt5_margin_calculator"): "CALCULATION_INCOMPLETE",
    ("margin", "margin_reconciliation"): "CALCULATION_INCOMPLETE",
    ("daily_risk", "exposure"): "INPUT_UNAVAILABLE",
    ("daily_risk", "exposure_provenance"): "INPUT_UNAVAILABLE",
    ("daily_risk", "trading_day"): "INPUT_UNAVAILABLE",
    ("daily_risk", "deals"): "INPUT_UNAVAILABLE",
    ("daily_risk", "reference_capital"): "INPUT_UNAVAILABLE",
    ("daily_risk", "open_risk"): "INPUT_UNAVAILABLE",
    ("costs", "net_reward_risk_bound"): "COST_LIMIT",
    ("exposure", "exposure_inputs"): "INPUT_UNAVAILABLE",
    ("exposure", "correlated_exposure"): "CORRELATION",
    ("manual", "request"): "CONSTRUCTION",
    ("manual", "volume_grid"): "BROKER_SPECIFICATION",
    ("manual", "permitted_volume"): "RISK_LIMIT",
    ("manual", "drawdown_reference"): "INPUT_UNAVAILABLE",
    ("manual", "daily_drawdown_reference"): "INPUT_UNAVAILABLE",
    ("manual", "spread_reading"): "INPUT_UNAVAILABLE",
    ("manual", "guardrails"): "INPUT_UNAVAILABLE",  # a reached limit is reported as RISK_LIMIT
    ("manual", "event_risk"): "INPUT_UNAVAILABLE",  # an event window is reported as RISK_LIMIT
}
# ISO 4217 codes a symbol's legs are parsed against (structural exposure). A symbol whose legs
# are not two of these is unclassifiable and fails closed (never zero). Shared with
# ``opportunities`` (single source of truth).
ISO_CURRENCIES = frozenset(
    {
        "AUD", "CAD", "CHF", "CNH", "CNY", "CZK", "DKK", "EUR", "GBP", "HKD", "HUF", "ILS",
        "JPY", "MXN", "NOK", "NZD", "PLN", "RUB", "SEK", "SGD", "THB", "TRY", "USD", "ZAR",
    }
)  # fmt: skip


def pair_legs(symbol: Any) -> tuple[str, str] | None:
    """The two currency legs of a pair or broker symbol (``EURUSD``, ``EURUSDc``); ``None`` when
    they cannot be established (fail closed: never guessed)."""
    if not isinstance(symbol, str) or len(symbol) < 6:
        return None
    head = symbol[:6]
    if not head.isalpha() or not head.isupper():
        return None
    base, quote = head[:3], head[3:]
    if base not in ISO_CURRENCIES or quote not in ISO_CURRENCIES or base == quote:
        return None
    return base, quote


REWARD_RISK_BASIS = (
    "gross_reward_risk includes the spread once (entry at the executable side, exits at the "
    "trigger side) and excludes commission, swap and slippage"
)
# F2: MT5 deal types (ENUM_DEAL_TYPE) for today's realised losses.
_TRADE_DEAL_TYPES = {0: "buy", 1: "sell"}
_COST_DEAL_TYPES = {
    4: "charge",
    7: "commission",
    8: "daily commission",
    9: "monthly commission",
    10: "daily agent commission",
    11: "monthly agent commission",
    17: "tax",
}
# Meaning cannot be classified reliably (a correction or interest can be a debit or a credit):
# a negative amount is counted as a realised cost (conservative), a positive one is ignored.
_AMBIGUOUS_DEAL_TYPES = {5: "correction", 12: "interest"}
_EXCLUDED_DEAL_TYPES = {2: "balance", 3: "credit", 6: "bonus"}  # deposits, withdrawals, credit


@dataclass(frozen=True)
class RiskPolicy:
    """The risk policy. Centralised and validated. The built-in values below apply until the
    owner saves risk preferences (Configuration > Risk Management): since 2026-12-10 (owner
    decision, full override) the saved values replace them in live evaluation through
    ``current_policy()``, within the bounds checked here. Research and replay keep the built-in
    ``RISK_POLICY`` so historical results stay comparable."""

    max_risk_per_trade: float = 0.005  # 0.5% of equity
    max_daily_risk: float = 0.02  # 2.0% of equity
    min_reward_risk: float = 2.0  # 1:2
    stop_buffer_atr: float = 0.25
    max_quote_age_seconds: float = 10.0
    max_account_age_seconds: float = 10.0
    max_analysis_age_seconds: float = 60.0
    calc_tolerance: float = 0.01  # relative agreement required between methods
    # Phase 7 exposure limits (fixed policy, derived from the per-trade limit; not settable from
    # any API or dashboard control -- saved preferences are compared, never applied):
    # - open positions + pending orders + this proposal <= max_daily_risk / max_risk_per_trade;
    # - risk to stop-loss long (or short) any one currency <= 3 x the per-trade limit;
    # - risk in one statistically correlated group <= 3 x the per-trade limit.
    max_open_positions: int = 4
    max_currency_risk: float = 0.015  # 1.5% of min(balance, equity) per currency direction
    max_correlated_risk: float = 0.015  # 1.5% of min(balance, equity) per correlated group
    correlation_threshold: float = 0.70  # |effective rho| (conservative 95% bound) >= this
    execution: str = "manual_only"
    mt5_access: str = "read_only"
    # What the per-trade percentage applies to (owner preference): "equity" (built-in) or
    # "balance". The daily and exposure limits keep min(balance, equity).
    risk_capital: str = "equity"

    def __post_init__(self) -> None:
        def number(name: str, low: float, high: float) -> None:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValueError(f"{name} must be a number")
            if not math.isfinite(value) or not low < value <= high:
                raise ValueError(f"{name} must be in ({low}, {high}]")

        number("max_risk_per_trade", 0.0, 0.05)
        number("max_daily_risk", 0.0, 0.10)
        number("min_reward_risk", 0.0, 10.0)
        number("max_quote_age_seconds", 0.0, 120.0)
        number("max_account_age_seconds", 0.0, 120.0)
        number("max_analysis_age_seconds", 0.0, 600.0)
        number("calc_tolerance", 0.0, 0.05)
        if not 0 <= self.stop_buffer_atr <= 3:
            raise ValueError("stop_buffer_atr must be in [0, 3]")
        if self.max_risk_per_trade > self.max_daily_risk:
            raise ValueError("per-trade risk cannot exceed the daily risk limit")
        if self.min_reward_risk < 1:
            raise ValueError("minimum reward:risk must be at least 1")
        number("max_currency_risk", 0.0, 0.10)
        number("max_correlated_risk", 0.0, 0.10)
        number("correlation_threshold", 0.0, 0.99)
        if (
            isinstance(self.max_open_positions, bool)
            or not isinstance(self.max_open_positions, int)
            or not 1 <= self.max_open_positions <= 50
        ):
            raise ValueError("max_open_positions must be a whole number from 1 to 50")
        if min(self.max_currency_risk, self.max_correlated_risk) < self.max_risk_per_trade:
            raise ValueError("exposure limits cannot be below the per-trade risk limit")
        if self.execution != "manual_only" or self.mt5_access != "read_only":
            raise ValueError("Johanna is manual-only and read-only")
        if self.risk_capital not in ("equity", "balance"):
            raise ValueError("risk_capital must be equity or balance")


RISK_POLICY = RiskPolicy()

# Live policy source (2026-12-10, owner decision: saved preferences override the built-in
# values). The running application installs a provider that builds the policy from the latest
# saved trading configuration; without one (tests, research, replay) the built-in policy applies.
# A provider that fails raises: live evaluation then fails closed (no proposal), it never falls
# back to a different policy silently.
_POLICY_PROVIDER: Any = None


def set_policy_provider(provider: Any) -> Any:
    """Install (or with ``None`` remove) the live policy provider; returns the previous one."""
    global _POLICY_PROVIDER
    previous, _POLICY_PROVIDER = _POLICY_PROVIDER, provider
    return previous


def current_policy() -> RiskPolicy:
    """The policy live evaluation uses now: the owner's saved values, else the built-in one."""
    provider = _POLICY_PROVIDER
    if provider is None:
        return RISK_POLICY
    policy = provider()
    if not isinstance(policy, RiskPolicy):
        raise TypeError("the policy provider did not return a RiskPolicy")
    return policy


def policy_record(policy: RiskPolicy) -> dict[str, Any]:
    """The policy as recorded in evaluations and fingerprints. ``risk_capital`` appears only
    when it differs from the built-in "equity", so built-in records are unchanged (v9)."""
    record = asdict(policy)
    if record.get("risk_capital") == "equity":
        record.pop("risk_capital")
    return record


# CostTerms, CostComponent and HoldingAssumption: johanna.cost_evidence (P6.2b.1).
__all__ = ["CostComponent", "CostTerms", "HoldingAssumption"]

COST_TERMS = CostTerms()


def _fingerprint(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def policy_fingerprint(policy: RiskPolicy) -> str:
    """Deterministic fingerprint of the risk-policy values (no account data, no secrets)."""
    return _fingerprint({"risk_policy": policy_record(policy)})


def cost_terms_version(terms: CostTerms) -> str:
    """``unavailable`` when no cost terms are configured, otherwise a fingerprint of every
    component and holding assumption with all their fields (any change gives a new version)."""
    if not terms.configured:
        return COST_TERMS_UNAVAILABLE
    return _fingerprint({"cost_terms": asdict(terms)})


def version_evidence(policy: RiskPolicy, terms: CostTerms) -> dict[str, Any]:
    return {
        "risk_engine_version": RISK_ENGINE_VERSION,
        "policy_fingerprint": policy_fingerprint(policy),
        "cost_terms_version": cost_terms_version(terms),
    }


@dataclass(frozen=True)
class RiskInputs:
    """Everything the engine uses; nothing else is read."""

    symbol: str  # the internal pair, e.g. EURUSD
    timeframe: str
    analysis: Mapping[str, Any] | None  # MarketAnalysisService envelope (None: unavailable)
    analysis_error: str | None
    account: Mapping[str, Any]  # AccountIntelligenceService.summary()
    instrument: Mapping[str, Any] | None  # AccountIntelligenceService.instrument() payload
    exposure: Mapping[str, Any]  # {"status": "available", "identity", "value"} | unavailable
    evaluated_at: datetime
    day_start_utc: datetime
    policy: RiskPolicy = field(default=RISK_POLICY)
    requested_symbol: str | None = None  # as requested (pair or broker symbol, e.g. EURUSDc)
    costs: CostTerms = field(default=COST_TERMS)
    strategy_id: str = TREND_CONTINUATION  # which strategy's candidate to construct
    # Phase 7: correlation estimates (``johanna.correlation.estimate``) keyed by the exposure
    # item's symbol as read (e.g. ``GBPUSDc``). Missing -> correlation not established.
    correlations: Mapping[str, Mapping[str, Any]] | None = None
    # D16: where ``costs`` came from (``johanna.cost_gate`` view: source, status, evidence
    # class, approved components). Reported verbatim; never used to decide anything.
    cost_source: Mapping[str, Any] | None = None
    # v10 manual-order mode. ``None`` (every existing caller): the v9 strategy path, unchanged.
    manual_order: ManualOrderRequest | None = None
    manual_policy: ManualOrderPolicy = field(default=MANUAL_ORDER_POLICY)
    # M-1 drawdown reference equity (the owner-chosen reference point, read by the caller).
    # ``None``: not available, so the drawdown check is unverified (never assumed).
    drawdown_reference_equity: float | None = None
    # 2026-12-10: the guardrail state (``risk.guardrails.evaluate``) and the calendar assessment
    # for this order (``intelligence.event_risk.assess_opportunity``), read by the caller.
    # ``None``: not evaluated, so the check is unverified (never a pass).
    # M-1 daily reference: the trading day's starting balance (balance now minus broker-verified
    # realised P&L since 00:00 SAST). ``None``: unavailable, so the daily check is unverified.
    daily_drawdown_reference_balance: float | None = None
    manual_guardrails: Mapping[str, Any] | None = None
    manual_event_risk: Mapping[str, Any] | None = None


# ====================================================================== helpers
def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value else None


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _target_check(setup: dict[str, Any], direction: str, entry: float) -> dict[str, Any]:
    """Revalidate the TC6 level (or, for strategies 2-4, the strategy's ``selected_level``) with
    the shared contract; never trusts the strategy's own check result.

    The minimum strength is T6's default ``min_level_strength``, or the envelope's own declared
    value when that is a stricter (higher) finite number -- never lower than the default."""
    strategy = setup.get("strategy")
    if isinstance(strategy, Mapping):
        level = strategy.get("selected_level")
    else:
        opportunity = setup.get("opportunity")
        checklist = opportunity.get("checklist") if isinstance(opportunity, Mapping) else None
        items = (
            checklist if isinstance(checklist, Sequence) and not isinstance(checklist, str) else []
        )
        tc6 = next(
            (c for c in items if isinstance(c, Mapping) and c.get("id") == "TC6_clearance"), None
        )
        level = tc6.get("selected_level") if tc6 is not None else None
    minimum = DEFAULT_DECISION_PARAMETERS.min_level_strength
    params = (setup.get("result") or {}).get("parameters")
    declared = params.get("decision") if isinstance(params, Mapping) else None
    declared = declared.get("min_level_strength") if isinstance(declared, Mapping) else None
    if _finite(declared) and declared > minimum:
        minimum = declared
    return validate_structural_target(
        level, direction=direction, reference_price=entry, min_strength=minimum
    )


def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _verified(report: Any) -> Any:
    """The value of a Phase 3 field report if it is verified, else ``None``."""
    if isinstance(report, Mapping) and report.get("status") == "verified":
        return report.get("value")
    return None


def _round_to_tick(price: float, tick: float, mode: str) -> float:
    step = Decimal(str(tick))
    units = (Decimal(str(price)) / step).to_integral_value(
        rounding=ROUND_FLOOR if mode == "down" else ROUND_CEILING
    )
    return float(units * step)


def floor_volume(theoretical: float, minimum: float, step: float) -> float:
    """Largest ``minimum + k * step`` that does not exceed ``theoretical`` (0 if none)."""
    t, lo, st = Decimal(repr(theoretical)), Decimal(str(minimum)), Decimal(str(step))
    if t < lo:
        return 0.0
    k = ((t - lo) / st).to_integral_value(rounding=ROUND_FLOOR)
    return float(lo + k * st)


def _close(a: float, b: float, tolerance: float, absolute: float = 1e-9) -> bool:
    return abs(a - b) <= max(absolute, tolerance * max(abs(a), abs(b)))


def _calculator_slack(account: Mapping[str, Any]) -> float:
    """MT5's calculators return amounts rounded to the account currency's digits (observed
    live: margin 0.55 for a formula value of 0.549845 USC). Half a unit of the last digit is
    allowed in addition to the relative tolerance; no slack when the digits are unverified."""
    digits = account.get("currency_digits")
    return 0.5 * 10.0**-digits if isinstance(digits, int) and 0 <= digits <= 8 else 1e-9


def trading_day_start(now_utc: datetime, server_clock: Any) -> datetime:
    """Start of the broker server's calendar day containing ``now_utc``, as UTC."""
    wall = server_clock.from_utc(now_utc)
    return server_clock.to_utc(wall - (wall % 86400))


class _Result:
    """Accumulates the structured result; the final status is derived, never set directly."""

    def __init__(self, inputs: RiskInputs) -> None:
        policy = inputs.policy
        self.rejections: list[dict[str, str]] = []
        self.unverified: list[dict[str, str]] = []
        self.warnings: list[str] = []
        self.data: dict[str, Any] = {
            "risk_engine_version": RISK_ENGINE_VERSION,
            "versions": version_evidence(policy, inputs.costs),
            "status": None,
            "symbol": inputs.symbol,
            "requested_symbol": inputs.requested_symbol or inputs.symbol,
            "broker_symbol": None,
            "timeframe": inputs.timeframe,
            "direction": None,
            "evaluated_at_utc": _iso(inputs.evaluated_at),
            "setup": None,
            "provenance": None,
            "policy": policy_record(policy),
            "proposal": None,
            "gross_reward_risk": None,
            "reward_risk_basis": REWARD_RISK_BASIS,
            "net_reward_risk": None,
            "sizing": None,
            "costs": None,
            "margin": None,
            "validations": {
                name: {"status": "not_evaluated", "checks": []} for name in MANDATORY_AREAS
            },
            "daily_risk": None,
            "exposure": None,
            "cost_impact": None,
            "allocation": None,
            "blocked_checks": [],
            "categories": None,
            "rejection_reasons": self.rejections,
            "unverified": self.unverified,
            "warnings": self.warnings,
            "note": NOTE,
        }
        self.manual = inputs.manual_order is not None
        if self.manual:
            # v10: additive keys only for manual results; strategy results are unchanged.
            self.data["risk_engine_version"] = MANUAL_ORDER_ENGINE_VERSION
            self.data["versions"] = {
                **self.data["versions"],
                "risk_engine_version": MANUAL_ORDER_ENGINE_VERSION,
                "manual_policy_fingerprint": _fingerprint(
                    {"manual_policy": inputs.manual_policy.view()}
                ),
            }
            self.data["mode"] = "manual_order"
            self.data["manual_order"] = inputs.manual_order.view()
            self.data["manual_policy"] = inputs.manual_policy.view()
            self.data["note"] = MANUAL_NOTE
            self.data["validations"]["manual"] = {"status": "not_evaluated", "checks": []}

    def check(
        self,
        area: str,
        check_id: str,
        outcome: str,
        detail: str,
        *,
        category: str | None = None,
        blocked_by: str | None = None,
    ) -> None:
        """Record a check: ``passed``, ``failed`` (rejection) or ``unverified``.

        Phase 7: every entry carries a ``category`` (``CATEGORIES``); a check that could not be
        evaluated only because transaction costs are not established carries
        ``blocked_by="costs"`` (category ``BLOCKED_BY_COSTS``) and is listed in
        ``blocked_checks`` -- a dependent result, distinct from an independent failure."""
        if blocked_by is not None:
            category = "BLOCKED_BY_COSTS"
        category = category or _CHECK_CATEGORY.get((area, check_id)) or _AREA_CATEGORY[area]
        if category not in CATEGORIES:
            raise ValueError(f"unknown category {category!r}")
        entry: dict[str, Any] = {
            "id": check_id,
            "outcome": outcome,
            "detail": detail,
            "category": category,
        }
        if blocked_by is not None:
            entry["blocked_by"] = blocked_by
        validation = self.data["validations"][area]
        validation["checks"].append(entry)
        states = {c["outcome"] for c in validation["checks"]}
        validation["status"] = (
            "failed" if "failed" in states else "unverified" if "unverified" in states else "passed"
        )
        reason: dict[str, Any] = {
            "area": area,
            "id": check_id,
            "reason": detail,
            "category": category,
        }
        if blocked_by is not None:
            reason["blocked_by"] = blocked_by
            self.data["blocked_checks"].append({"area": area, "id": check_id, "reason": detail})
        if outcome == "failed":
            self.rejections.append(reason)
        elif outcome == "unverified":
            self.unverified.append(reason)

    def status(self) -> str:
        if self.rejections:
            return REJECTED
        if self.unverified:
            return UNVERIFIED
        if any(self.data["validations"][name]["status"] != "passed" for name in MANDATORY_AREAS):
            return UNVERIFIED
        if getattr(self, "manual", False):
            manual = self.data["validations"]["manual"]
            passed = {c["id"] for c in manual["checks"] if c["outcome"] == "passed"}
            if manual["status"] != "passed" or not set(MANUAL_REQUIRED_CHECKS) <= passed:
                return UNVERIFIED
        return APPROVED

    def done(self) -> dict[str, Any]:
        self.data["status"] = self.status()
        self.data["categories"] = categories_of(self.data)
        return self.data


def categories_of(data: Mapping[str, Any]) -> dict[str, list[str]]:
    """Distinct categories of a result's rejections and unverified items (sorted, stable)."""
    out: dict[str, list[str]] = {}
    for key in ("rejection_reasons", "unverified"):
        items = data.get(key) or []
        out[key] = sorted(
            {i.get("category") for i in items if isinstance(i, Mapping) and i.get("category")}
        )
    return out


# ====================================================================== stage 1
def plan_trade(inputs: RiskInputs) -> dict[str, Any]:
    """Validate, construct and size. Returns ``{"result", "calc_requests", "context"}``.

    Phase 7 (no masking): when transaction costs are not established, the checks that do not
    depend on costs are still evaluated -- the broker checks always, and the MT5 profit
    calculator, free margin and margin level at the volume *bounds* (the broker minimum and
    the price-risk-only maximum; costs can only lower the volume). A failure that holds at
    every possible volume is a rejection; anything that needs the cost-inclusive volume is
    reported as blocked by costs (``blocked_checks``)."""
    r = _Result(inputs)
    policy = inputs.policy
    account = _account(inputs, r)
    instrument = _instrument(inputs, r)
    # v10: a manual order replaces the strategy setup; nothing else in this function changes.
    setup = _manual_request(inputs, r) if r.manual else _setup(inputs, r)
    daily = _daily(inputs, r, account)
    _position_count(inputs, r, daily)
    plan: dict[str, Any] = {"result": r, "calc_requests": [], "context": {}, "mode": None}
    if setup is None or instrument is None or account is None:
        return plan  # later stages stay "not_evaluated"; the status is never approved
    if r.manual:
        # v10 (manual only, additive): the account figures the order ticket shows the user
        r.data["account_view"] = {
            "currency": account.get("currency"),
            "balance": account.get("balance"),
            "equity": account.get("equity"),
            "free_margin": account.get("margin_free"),
        }
        _manual_checks(inputs, r, instrument)
        trade = _manual_construct(inputs, r, instrument)
    else:
        trade = _construct(inputs, r, setup, instrument)
    if trade is None:
        return plan
    _broker(r, account, instrument, trade)
    exposure = _exposure(inputs, r, daily, trade, instrument)
    money = _price_money(inputs, r, account, instrument, trade)
    if money is None:
        return plan
    costs = _cost_components(inputs, account, instrument, trade)
    r.data["costs"] = costs["view"]
    _net_gate(inputs, r, account, trade, money, costs)
    sizing = _size(inputs, r, account, instrument, daily, money, costs, exposure)
    if sizing is None:
        return plan
    _exposure_limits(r, account, exposure, sizing)
    side, broker = trade["side"], instrument["broker_symbol"]
    plan["context"] = {
        "account": account,
        "instrument": instrument,
        "trade": trade,
        "sizing": sizing,
        "daily": daily,
        "policy": policy,
    }
    if r.manual:
        plan["context"]["manual"] = {
            "policy": inputs.manual_policy,
            "reference_equity": inputs.drawdown_reference_equity,
            "daily_reference": inputs.daily_drawdown_reference_balance,
        }
    if not sizing["verified"]:
        # Bounds mode: minimum volume for the calculator reconciliation and the margin floor;
        # the price-risk-only volume (an upper bound) for the margin ceiling.
        low = instrument["volume_min"]
        high = sizing["illustrative_volume_price_risk_only"]["value"] or low
        if r.manual:  # v10: the calculators answer for the order's own volume
            low = high = inputs.manual_order.volume
        plan["mode"] = "bounds"
        plan["context"]["bounds"] = {"low": low, "high": high}
        plan["calc_requests"] = [
            ("profit", side, broker, low, trade["entry"], trade["stop_loss"]),
            ("profit", side, broker, low, trade["entry"], trade["take_profit"]),
            ("margin", side, broker, low, trade["entry"]),
            ("margin", side, broker, high, trade["entry"]),
        ]
        return plan
    volume = sizing["volume"]
    plan["mode"] = "verified"
    plan["calc_requests"] = [
        ("profit", side, broker, volume, trade["entry"], trade["stop_loss"]),
        ("profit", side, broker, volume, trade["entry"], trade["take_profit"]),
        ("margin", side, broker, volume, trade["entry"]),
    ]
    return plan


def _account(inputs: RiskInputs, r: _Result) -> dict[str, Any] | None:
    payload = inputs.account or {}
    policy = inputs.policy
    if payload.get("status") != "LIVE":
        r.check(
            "data",
            "account_live",
            "unverified",
            f"account information is {payload.get('status') or 'unavailable'}, not live"
            + (f" ({payload.get('reason')})" if payload.get("reason") else ""),
        )
        return None
    provenance = payload.get("provenance") or {}
    if provenance.get("status") != "established":
        r.check("data", "account_provenance", "unverified", "broker provenance not established")
        return None
    retrieved = _parse(payload.get("retrieved_at_utc"))
    age = (inputs.evaluated_at - retrieved).total_seconds() if retrieved else None
    if age is None or age > policy.max_account_age_seconds or age < -5:
        r.check(
            "data",
            "account_fresh",
            "unverified",
            f"account information age {age} s exceeds {policy.max_account_age_seconds} s",
        )
        return None
    fields = payload.get("account") or {}
    values = {
        k: _verified(fields.get(k))
        for k in ("currency", "equity", "margin_free", "margin", "leverage")
    }
    missing = [k for k, v in values.items() if v is None]
    if missing:
        r.check("data", "account_fields", "unverified", f"not verified: {', '.join(missing)}")
        return None
    currency = fields["currency"]
    unit = currency.get("unit") or {}
    if unit.get("confirmation") != "consistent":
        r.check(
            "data",
            "account_currency_unit",
            "unverified",
            f"account currency unit of {values['currency']} not confirmed by tick values",
        )
        return None
    if values["equity"] <= 0:
        r.check("data", "account_equity", "failed", "account equity is not positive")
        return None
    r.check(
        "data",
        "account",
        "passed",
        f"equity, free margin, margin and leverage verified (age {age:.1f} s)",
    )
    so_mode = _verified(fields.get("margin_so_mode"))
    so_call = _verified(fields.get("margin_so_call"))
    trade_allowed = _verified(fields.get("trade_allowed"))
    r.data["provenance"] = {
        "account": {
            "company": provenance.get("company"),
            "server": provenance.get("server"),
            "account_type": provenance.get("account_type"),
            "retrieved_at_utc": payload.get("retrieved_at_utc"),
            "age_seconds": round(age, 1),
        }
    }
    return {
        **values,
        "unit": unit,
        "server": provenance.get("server"),
        "margin_so_mode": so_mode,
        "margin_so_call": so_call,
        "trade_allowed": trade_allowed,
        "currency_digits": _verified(fields.get("currency_digits")),
        # F4: the daily limit uses min(balance, equity); None (unverified) blocks daily risk.
        "balance": _verified(fields.get("balance")),
    }


def _instrument(inputs: RiskInputs, r: _Result) -> dict[str, Any] | None:
    payload = inputs.instrument or {}
    item = payload.get("instrument") if payload else None
    policy = inputs.policy
    if payload.get("status") != "LIVE" or not item:
        r.check("data", "instrument_live", "unverified", "instrument specification not live")
        return None
    r.data["broker_symbol"] = item.get("broker_symbol")
    requested = (inputs.requested_symbol or inputs.symbol).strip()
    if requested.upper() != inputs.symbol.upper() and (
        str(item.get("broker_symbol") or "").upper() != requested.upper()
    ):
        # F3: a broker-form request must name this broker's actual symbol for the pair.
        r.check(
            "data",
            "symbol_resolution",
            "failed",
            f"requested {requested!r} is not this broker's symbol for {inputs.symbol} "
            f"({item.get('broker_symbol')})",
        )
        return None
    if item.get("validation") != "verified":
        r.check(
            "data",
            "instrument_verified",
            "unverified",
            f"instrument specification validation is {item.get('validation')}",
        )
        return None
    fields = item["fields"]
    names = (
        "contract_size",
        "digits",
        "point",
        "tick_size",
        "tick_value_profit",
        "tick_value_loss",
        "volume_min",
        "volume_max",
        "volume_step",
        "currency_base",
        "currency_profit",
        "currency_margin",
        "trade_mode",
        "execution_mode",
        "stops_level",
        "freeze_level",
    )
    values = {k: _verified(fields.get(k)) for k in names}
    missing = [k for k, v in values.items() if v is None]
    if missing:
        r.check("data", "instrument_fields", "unverified", f"not verified: {', '.join(missing)}")
        return None
    quote = item.get("quote") or {}
    bid, ask = _verified(quote.get("bid")), _verified(quote.get("ask"))
    quote_time = _parse(quote.get("quote_time_utc"))
    if bid is None or ask is None or quote_time is None:
        r.check("data", "quote", "unverified", "no verified bid/ask")
        return None
    age = (inputs.evaluated_at - quote_time).total_seconds()
    if age > policy.max_quote_age_seconds:
        # M3: a stale quote means the current price cannot be established (not a rule breach)
        r.check(
            "data",
            "quote_fresh",
            "unverified",
            f"quote is {age:.1f} s old (limit {policy.max_quote_age_seconds:g} s)",
        )
        return None
    r.check("data", "instrument", "passed", f"specification verified; quote age {age:.1f} s")
    swap = {
        k: _verified(fields.get(k))
        for k in ("swap_mode", "swap_long", "swap_short", "swap_rollover3days")
    }
    r.data["provenance"] = {
        **(r.data["provenance"] or {}),
        "instrument": {
            "broker_symbol": item.get("broker_symbol"),
            "retrieved_at_utc": item.get("retrieved_at_utc"),
            "quote_time_utc": quote.get("quote_time_utc"),
            "quote_age_seconds": round(age, 1),
            "server": (item.get("provenance") or {}).get("server"),
        },
    }
    return {
        **values,
        "broker_symbol": item["broker_symbol"],
        "bid": bid,
        "ask": ask,
        "quote_age": age,
        "spread_points": _verified(quote.get("spread_points")),
        "swap": swap,
        "filling_modes": _verified(fields.get("filling_modes")),
        "server": (item.get("provenance") or {}).get("server"),
    }


def _setup(inputs: RiskInputs, r: _Result) -> dict[str, Any] | None:
    envelope = inputs.analysis
    policy = inputs.policy
    if envelope is None:
        r.check(
            "data",
            "analysis",
            "unverified",
            f"T6 analysis unavailable ({inputs.analysis_error or 'unknown reason'})",
        )
        return None
    result = envelope.get("result") or {}
    decision = result.get("decision") or {}
    opportunity = result.get("opportunity") or {}
    snapshot = envelope.get("snapshot") or {}
    r.data["setup"] = {
        "setup": opportunity.get("setup"),
        "t6_outcome": decision.get("outcome"),
        "t6_rule": decision.get("rule"),
        "t6_reasons": decision.get("reasons"),
        "direction": opportunity.get("direction"),
        "snapshot_id": (result.get("inputs") or {}).get("snapshot_id"),
        "evaluated_at_utc": result.get("evaluated_at_utc"),
        "as_of_utc": result.get("as_of_utc"),
        "setup_id": None,
    }
    if snapshot.get("snapshot_id"):
        r.data["setup"]["snapshot_id"] = snapshot.get("snapshot_id")
    if any(_identity_findings(inputs, envelope, result, r)):
        # G9R-I1 (F1, and final-review G9R-1): setup evidence is attached only for an analysis
        # whose identity is consistent with the request, on EVERY refusal path -- a foreign
        # analysis that is also stale or of an unsupported timeframe is refused below by the
        # earlier check, and carries none of the foreign direction/snapshot/T6 outcome.
        r.data.pop("setup", None)
    evaluated = _parse(result.get("evaluated_at_utc"))
    if evaluated is None or (inputs.evaluated_at - evaluated).total_seconds() > (
        policy.max_analysis_age_seconds
    ):
        r.check("data", "analysis_fresh", "unverified", "T6 evaluation missing or too old")
        return None
    if inputs.timeframe not in _TIMEFRAME_SECONDS:
        # M15 (2026-12-03): entry validity is one candle of the analysed timeframe; without a
        # candle length no expiry (or swap window) exists, so nothing is approved (fail closed).
        r.check(
            "data",
            "analysis_timeframe",
            "failed",
            f"no candle length for timeframe {inputs.timeframe!r}: entry validity not established",
        )
        return None
    if _analysis_identity_blocks(inputs, envelope, result, r):
        return None  # setup evidence was already withheld above
    if inputs.strategy_id != TREND_CONTINUATION:
        return _strategy_setup(inputs, r, envelope, result)
    if decision.get("outcome") != "TRADE_CANDIDATE":
        r.check(
            "data",
            "t6_candidate",
            "failed",
            f"no qualified T6 opportunity: {decision.get('outcome')} (rule {decision.get('rule')})",
        )
        return None
    direction = opportunity.get("direction")
    trusted = (result.get("market_condition") or {}).get("trusted")
    if (
        opportunity.get("status") != "qualified"
        or direction not in ("bullish", "bearish")
        or not trusted
    ):
        r.check("data", "t6_candidate", "failed", "T6 candidate is not a trusted qualified setup")
        return None
    setup_id = f"{opportunity.get('setup')}:{direction}:{r.data['setup']['snapshot_id']}"
    r.data["setup"]["setup_id"] = setup_id
    r.check("data", "t6_candidate", "passed", f"T6 R7 trade candidate ({direction})")
    if _coordination_blocks(envelope, result, r, TREND_CONTINUATION, inputs.policy):
        return None
    if _market_ambiguity_blocks(result, r):
        return None
    features = result.get("features") or {}
    return {
        "direction": direction,
        "features": features,
        "opportunity": opportunity,
        "result": result,
    }


def _identity_findings(
    inputs: RiskInputs, envelope: Mapping[str, Any], result: Mapping[str, Any], r: _Result
) -> tuple[list[str], list[str]]:
    """Pure: (missing, mismatched) identity findings of the analysis against the request; see
    ``_analysis_identity_blocks``. Records nothing."""
    sources = (("envelope", envelope), ("T6 result", result))
    expected = {"symbol": inputs.symbol, "timeframe": inputs.timeframe}
    missing: list[str] = []
    mismatched: list[str] = []
    for label, source in sources:
        for name, want in expected.items():
            got = source.get(name)
            if not isinstance(got, str) or not got:
                missing.append(f"{label} {name}")
            elif got != want:
                mismatched.append(f"{label} {name} {got!r} (requested {want!r})")
    # F3 (2026-12-09): the identities that travel with the analysis must agree with each other
    # where both are present -- the envelope's snapshot is the analysed snapshot (otherwise the
    # displayed setup snapshot could differ from the analysed one), and the T6 result's broker
    # symbol is the instrument's broker symbol. Absent values are not compared (the
    # symbol/timeframe identity above is the mandatory part).
    envelope_snapshot = (envelope.get("snapshot") or {}).get("snapshot_id")
    analysed_snapshot = (result.get("inputs") or {}).get("snapshot_id")
    if envelope_snapshot and analysed_snapshot and envelope_snapshot != analysed_snapshot:
        mismatched.append(
            f"envelope snapshot {envelope_snapshot!r} is not the analysed snapshot "
            f"{analysed_snapshot!r}"
        )
    result_broker = result.get("broker_symbol")
    instrument_broker = r.data.get("broker_symbol")
    if result_broker and instrument_broker and result_broker != instrument_broker:
        mismatched.append(
            f"T6 result broker symbol {result_broker!r} (instrument {instrument_broker!r})"
        )
    return missing, mismatched


def _analysis_identity_blocks(
    inputs: RiskInputs, envelope: Mapping[str, Any], result: Mapping[str, Any], r: _Result
) -> bool:
    """G9R-I1 (later hardening of Gate9): the analysis must be the one requested.

    Gate9 binds every strategy result to the T6 result it is filed in; this binds that T6
    result -- and the envelope that carries it -- to the request. The envelope's and the T6
    result's ``symbol`` and ``timeframe`` must equal the requested internal pair and timeframe
    exactly (``RiskService`` passes the resolved pair; the T6 result's symbol is the snapshot's
    pair). A caller-supplied analysis (``RiskService.assess``: shadow and decision cycles) for
    another market therefore can never be constructed under the requested one.

    - a contradiction is ``failed`` (the analysis belongs to another market);
    - a missing or non-string identity cannot be verified and is ``unverified`` (fail closed).
    Returns True when construction is blocked; on success records a ``passed`` check."""
    missing, mismatched = _identity_findings(inputs, envelope, result, r)
    if mismatched:
        r.check(
            "data",
            "analysis_identity",
            "failed",
            "the analysis is not for the requested market: " + "; ".join(mismatched),
        )
        return True
    if missing:
        r.check(
            "data",
            "analysis_identity",
            "unverified",
            "the analysis identity cannot be verified (missing: " + ", ".join(missing) + ")",
        )
        return True
    r.check(
        "data",
        "analysis_identity",
        "passed",
        f"analysis is for the requested {inputs.symbol} {inputs.timeframe}",
    )
    return False


_STATE_REASONS = {
    "EVALUATION_INCOMPLETE": "evaluation incomplete: at least one strategy was not reliably "
    "evaluated, so no candidate can be authorised",
    "NO_CANDIDATE": "the coordinator found no qualified candidate on this candle",
    "NOT_EVALUABLE": "the coordinator could not evaluate the strategies on this candle",
    "CANDIDATES_TIED": "candidates are tied on every ranking criterion: none is authorised "
    "(no tie-breaking by strategy identity)",
    "BELOW_ESTIMATED_MINIMUM": "the best estimated structural ratio is below the Phase 4 "
    "minimum: no candidate is authorised",
}


def _authorisation(
    r: _Result,
    strategy_id: str,
    *,
    authorised: bool,
    state: str | None,
    preferred: str | None,
    reason: str,
    check_id: str = "strategy_authorisation",
) -> bool:
    """Record the coordinator decision both as a Phase 4 check and as a structured,
    amount-free ``strategy_authorisation`` block (API response and journal evidence).
    Returns True when construction is blocked."""
    r.check("data", check_id, "passed" if authorised else "failed", reason)
    r.data["strategy_authorisation"] = {
        "strategy_id": strategy_id,
        "authorised": authorised,
        "coordinator_state": state,
        "preferred": preferred,
        "check": check_id,
        "reason": reason,
    }
    return not authorised


def _recompute_coordination(
    suite: Mapping[str, Any], policy: RiskPolicy = RISK_POLICY
) -> Mapping[str, Any] | None:
    """The coordinator's decision recomputed **inside the engine** from the suite (H-1), so no
    caller -- service, shadow or direct Python -- can supply a coordination that is trusted.
    ``None`` when the suite is malformed. Imported at call time: ``strategy_coordination`` is a
    pure module that itself imports this one (policy and cost terms)."""
    from johanna.intelligence.strategy_coordination import coordinate  # noqa: PLC0415 (import cycle)

    results = suite.get("results")
    if not isinstance(results, Mapping) or not results:
        return None
    if not all(isinstance(rec, Mapping) for rec in results.values()):
        return None
    try:
        fresh = coordinate(suite, policy=policy)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return fresh if isinstance(fresh.get("final"), Mapping) else None


def _coordination_blocks(
    envelope: Mapping[str, Any],
    result: Mapping[str, Any],
    r: _Result,
    strategy_id: str,
    policy: RiskPolicy = RISK_POLICY,
) -> bool:
    """D-1 / H-1: only the coordinator-authorised candidate may be constructed (fail closed).

    Every proposal -- trend continuation included -- needs the analysis's strategy suite:
    - no suite, an unavailable or malformed suite, or a suite not from this analysis (snapshot
      and candle, both present): refused;
    - the coordination is **recomputed here** from the suite; a missing supplied coordination,
      or one whose final state or preferred candidate differs from the recomputation (stale or
      altered), is refused;
    - ``CONFLICT_NO_PREFERENCE``: every proposal refused (spec §E, RQ-X-2);
    - otherwise the recomputed final state must be ``CANDIDATE_FOR_PHASE4_REVIEW`` with
      ``preferred`` equal to the requested strategy; anything else (deferred, tied, below
      minimum, no candidate, not evaluable) is refused with the coordinator's own reason.
    There is no uncoordinated path.
    """

    def refuse(reason: str, state: str | None = None, preferred: str | None = None) -> bool:
        return _authorisation(
            r, strategy_id, authorised=False, state=state, preferred=preferred, reason=reason
        )

    if "strategies" not in envelope:
        return refuse(
            "the analysis carries no strategy suite: every proposal, trend continuation "
            "included, requires coordinator authorisation"
        )
    block = envelope.get("strategies")
    if not isinstance(block, Mapping) or block.get("status") != "available":
        detail = block.get("reason") if isinstance(block, Mapping) else None
        return refuse(
            "four-strategy coordination unavailable for this analysis"
            + (f" ({detail})" if detail else "")
            + ": no candidate can be authorised"
        )
    suite = block.get("suite")
    if not isinstance(suite, Mapping):
        return refuse("the strategy suite is malformed: no candidate can be authorised")
    snapshot_id = (result.get("inputs") or {}).get("snapshot_id")
    as_of = result.get("as_of_utc")
    if (
        not snapshot_id
        or not as_of
        or suite.get("snapshot_id") != snapshot_id
        or suite.get("as_of_utc") != as_of
    ):
        return refuse(
            "the strategy coordination is not from this analysis (snapshot or candle differs "
            "or is missing): no candidate can be authorised"
        )
    fresh = _recompute_coordination(suite, policy)
    if fresh is None:
        return refuse("the strategy suite is malformed: the coordination cannot be recomputed")
    # K1 (D-ORCH-1): Phase 4's own scan of every strategy result, independent of any supplied
    # or recomputed coordination state. A defect (contract violation, evaluation error,
    # unrecognised or missing explanation, malformed or missing result) refuses every strategy.
    # Gate8 (K1 as clarified by the user): the scan also applies the shared strategy-result
    # contract to every result as found in the supplied suite -- identity against the suite key,
    # registry versions, invalidation and applicability against the status, the candidate and its
    # consistency -- without trusting that the strategy interface ran.
    # Gate9 (K1 as clarified by the user): every result must also belong to this analysis --
    # its symbol, timeframe and as_of_utc equal the T6 result's (the suite's as_of_utc and
    # snapshot were bound to it just above) and its market_context_ref.context_id equals the
    # suite's context_id. A consistently rebuilt result from another analysis is a defect.
    from johanna.intelligence.analysis.strategy_interface import (  # noqa: PLC0415 (pure analysis contract)
        analysis_binding_errors,
        result_integrity_errors,
    )
    from johanna.intelligence.strategy_coordination import evaluation_integrity  # noqa: PLC0415 (cycle)

    binding = {
        "symbol": result.get("symbol"),
        "timeframe": result.get("timeframe"),
        "as_of_utc": as_of,
        "context_id": suite.get("context_id"),
    }

    def contract_and_binding(sid: Any, record: Any) -> list[str]:
        return analysis_binding_errors(record, binding) + result_integrity_errors(sid, record)

    integrity = evaluation_integrity(suite.get("results"), contract_and_binding)
    if not integrity["complete"]:
        defects = "; ".join(f"{d['strategy_id']}: {d['reason']}" for d in integrity["defects"])
        recomputed = fresh["final"].get("state")
        return _authorisation(
            r,
            strategy_id,
            authorised=False,
            state=recomputed
            if recomputed in ("EVALUATION_INCOMPLETE", "NOT_EVALUABLE")
            else "EVALUATION_INCOMPLETE",
            preferred=None,
            check_id="evaluation_integrity",
            reason=f"{_STATE_REASONS['EVALUATION_INCOMPLETE']} ({defects})",
        )
    if strategy_id == TREND_CONTINUATION:
        # Trend continuation is constructed from the T6 opportunity, the coordination from the
        # suite's trend-continuation result (mapped from that same opportunity). A qualified
        # suite result must agree with it (a non-qualified one is refused by the coordinator).
        tc = (suite.get("results") or {}).get(TREND_CONTINUATION) or {}
        recorded = tc.get("direction")
        constructed = (result.get("opportunity") or {}).get("direction")
        if tc.get("setup_status") == "qualified" and recorded != constructed:
            return _authorisation(
                r,
                strategy_id,
                authorised=False,
                state="EVALUATION_INCOMPLETE",
                preferred=None,
                check_id="evaluation_integrity",
                reason=f"{_STATE_REASONS['EVALUATION_INCOMPLETE']} (trend_continuation: the "
                f"suite's result ({recorded}) contradicts the T6 opportunity Phase 4 would "
                f"construct ({constructed}))",
            )
    supplied = block.get("coordination")
    final = fresh["final"].get("state")
    preferred = fresh.get("preferred")
    if not isinstance(supplied, Mapping):
        return refuse(
            "the analysis carries no coordination to confirm: no candidate can be authorised",
            final,
            preferred,
        )
    if (supplied.get("final") or {}).get("state") != final or supplied.get(
        "preferred"
    ) != preferred:
        return refuse(
            "the supplied coordination does not match its recomputation from the suite "
            "(stale or altered): no candidate can be authorised",
            final,
            preferred,
        )
    coordination = fresh
    if final == "EVALUATION_INCOMPLETE":  # also covered by the scan above (defence in depth)
        return _authorisation(
            r,
            strategy_id,
            authorised=False,
            state=final,
            preferred=None,
            check_id="evaluation_integrity",
            reason=_STATE_REASONS["EVALUATION_INCOMPLETE"],
        )
    if final == "CONFLICT_NO_PREFERENCE":
        return _authorisation(
            r,
            strategy_id,
            authorised=False,
            state=final,
            preferred=None,
            check_id="strategy_conflict",
            reason="opposing qualified strategy results on this candle (spec §E, RQ-X-2): no "
            "automatic construction for either direction",
        )
    if final == AUTHORISING_STATE and preferred == strategy_id:
        return _authorisation(
            r,
            strategy_id,
            authorised=True,
            state=final,
            preferred=preferred,
            reason=f"{strategy_id} is the coordinator-authorised candidate for this candle",
        )
    deferred = next(
        (
            d.get("reason")
            for d in coordination.get("deferred") or []
            if isinstance(d, Mapping) and d.get("strategy_id") == strategy_id
        ),
        None,
    )
    if final == AUTHORISING_STATE:
        why = f"deferred: {deferred}" if deferred else f"the authorised candidate is {preferred}"
    else:
        why = _STATE_REASONS.get(final, f"coordination state {final!r} authorises nothing")
        if deferred and final in ("CANDIDATES_TIED", "BELOW_ESTIMATED_MINIMUM"):
            why = f"{why} ({deferred})"
    return _authorisation(
        r,
        strategy_id,
        authorised=False,
        state=final,
        preferred=preferred,
        reason=f"{strategy_id} is not authorised by the coordinator: {why}",
    )


_AMBIGUOUS_BIAS = ("undetermined", "conflicting")
_KNOWN_BIAS = ("bullish", "bearish", "neutral", *_AMBIGUOUS_BIAS)


def _market_ambiguity_blocks(result: Mapping[str, Any], r: _Result) -> bool:
    """K11 (NT-C): no construction for any strategy while the trusted T6 market condition
    reports an ambiguous directional bias (``undetermined`` -- T6 R3 -- or ``conflicting`` --
    T6 R4). The trusted state is read, not the T6 rule id, so TC-only refusals (R5, the R4
    V2 veto) do not block strategies 2-4. Missing, untrusted or malformed data fails closed.
    Strategy results themselves are left untouched (diagnostics are preserved)."""
    market = result.get("market_condition")
    dims = market.get("dimensions") if isinstance(market, Mapping) else None
    bias = dims.get("directional_bias") if isinstance(dims, Mapping) else None
    state = bias.get("state") if isinstance(bias, Mapping) else None
    trusted = market.get("trusted") is True if isinstance(market, Mapping) else False
    r.data["market_ambiguity"] = {"directional_bias": state, "trusted": trusted}
    if not trusted or not isinstance(state, str) or state not in _KNOWN_BIAS:
        r.check(
            "data",
            "market_ambiguity",
            "failed",
            "the trusted market condition's directional bias is missing or malformed "
            f"({state!r}): no candidate can be constructed (fail closed)",
        )
        return True
    if state in _AMBIGUOUS_BIAS:
        r.check(
            "data",
            "market_ambiguity",
            "failed",
            f"the market is ambiguous: directional bias is {state} (T6 "
            f"{'R3' if state == 'undetermined' else 'R4'}): no candidate is constructed for "
            "any strategy",
        )
        return True
    r.check("data", "market_ambiguity", "passed", f"directional bias is {state} (not ambiguous)")
    return False


def _strategy_setup(
    inputs: RiskInputs, r: _Result, envelope: Mapping[str, Any], result: Mapping[str, Any]
) -> dict[str, Any] | None:
    """A strategy 2-4 candidate from the envelope's four-strategy suite (same snapshot)."""
    sid = inputs.strategy_id
    block = envelope.get("strategies")
    suite = block.get("suite") if isinstance(block, Mapping) else None
    strategy = ((suite or {}).get("results") or {}).get(sid) if isinstance(suite, Mapping) else None
    setup = r.data["setup"]
    setup["setup"] = sid
    if sid not in STRATEGY_IDS:
        r.check("data", "strategy_candidate", "failed", f"unknown strategy {sid!r}")
        return None
    if not isinstance(strategy, Mapping):
        r.check(
            "data",
            "strategy_candidate",
            "unverified",
            f"no {sid} result in the analysis (four-strategy suite unavailable)",
        )
        return None
    direction = strategy.get("direction")
    setup["direction"] = direction
    setup["strategy_version"] = strategy.get("strategy_version")
    setup["parameter_set"] = strategy.get("parameter_set")
    same_market = suite.get("snapshot_id") == (result.get("inputs") or {}).get(
        "snapshot_id"
    ) and strategy.get("as_of_utc") == result.get("as_of_utc")
    trusted = (result.get("market_condition") or {}).get("trusted")
    if (
        strategy.get("setup_status") != "qualified"
        or direction not in ("bullish", "bearish")
        or not trusted
        or not same_market
    ):
        why = (
            "the strategy result is not from this analysis"
            if not same_market
            else f"{sid} is {strategy.get('setup_status')} "
            f"({', '.join(strategy.get('reason_codes') or []) or 'no reason recorded'})"
        )
        r.check("data", "strategy_candidate", "failed", f"no qualified {sid} candidate: {why}")
        return None
    setup["setup_id"] = f"{sid}:{direction}:{setup['snapshot_id']}"
    r.check("data", "strategy_candidate", "passed", f"{sid} qualified candidate ({direction})")
    if _coordination_blocks(envelope, result, r, sid, inputs.policy):
        return None
    if _market_ambiguity_blocks(result, r):
        return None
    return {
        "direction": direction,
        "features": result.get("features") or {},
        "opportunity": None,
        "result": result,
        "strategy": strategy,
        "strategy_id": sid,
    }


def _daily(inputs: RiskInputs, r: _Result, account: dict[str, Any] | None) -> dict[str, Any]:
    """Daily used risk from today's deals and the open/pending exposure (read-only)."""
    exposure = inputs.exposure or {}
    policy = inputs.policy
    daily: dict[str, Any] = {
        "trading_day": {
            "start_utc": _iso(inputs.day_start_utc),
            "end_utc": _iso(inputs.day_start_utc + timedelta(days=1)),
            "policy": "broker server calendar day (server clock verified against live ticks)",
        },
        "reference_capital": None,
        "limit": None,
        "realised_losses": None,
        "realised_breakdown": None,
        "open_position_risk": None,
        "pending_order_risk": None,
        "used": None,
        "remaining": None,
        "proposed": None,
        "positions": None,
        "pending_orders": None,
        "deals_today": None,
        "status": "unverified",
    }
    r.data["daily_risk"] = daily
    if exposure.get("status") != "available":
        r.check(
            "daily_risk",
            "exposure",
            "unverified",
            "open positions/orders/deals could not be read "
            f"({exposure.get('reason') or 'unknown'})",
        )
        return daily
    value = exposure.get("value") or {}
    server = (exposure.get("identity") or {}).get("server")
    if account is None or server != account.get("server"):
        r.check(
            "daily_risk",
            "exposure_provenance",
            "unverified",
            "exposure read not tied to the verified account",
        )
        return daily
    if value.get("day_start_utc") != inputs.day_start_utc:
        r.check(
            "daily_risk", "trading_day", "unverified", "exposure read covers another trading day"
        )
        return daily
    deals = value.get("deals") or []
    breakdown = _realised(deals)
    if breakdown.get("problem"):
        r.check("daily_risk", "deals", "unverified", breakdown["problem"])
        return daily
    realised = breakdown["total"]
    open_risk, pending_risk = 0.0, 0.0
    exposure_items: list[dict[str, Any]] = []
    for kind, items in (
        ("position", value.get("positions") or []),
        ("pending order", value.get("orders") or []),
    ):
        for item in items:
            risk = item.get("risk_to_stop") or {}
            if risk.get("status") == "unbounded":
                r.check(
                    "daily_risk",
                    "open_risk",
                    "failed",
                    f"open {kind} on {item.get('symbol')} has no stop-loss: risk is unbounded",
                )
                return daily
            if risk.get("status") != "verified" or not _finite(risk.get("amount")):
                r.check(
                    "daily_risk",
                    "open_risk",
                    "unverified",
                    f"risk of an open {kind} could not be verified",
                )
                return daily
            if kind == "position":
                open_risk += risk["amount"]
            else:
                pending_risk += risk["amount"]
            exposure_items.append(
                {
                    "kind": kind,
                    "symbol": item.get("symbol"),
                    "side": item.get("side"),
                    "risk": float(risk["amount"]),
                }
            )
    daily.update(
        positions=len(value.get("positions") or []),
        pending_orders=len(value.get("orders") or []),
        deals_today=len(deals),
        realised_losses=round(realised, 2),
        realised_breakdown={k: v for k, v in breakdown.items() if k not in ("total", "problem")},
        open_position_risk=round(open_risk, 2),
        pending_order_risk=round(pending_risk, 2),
    )
    # F4: floating profit must not raise the daily limit -> min(balance, equity), both verified
    # in the same fresh account snapshot (the data area checks freshness and provenance).
    balance, equity = account.get("balance"), account.get("equity")
    if not _finite(balance) or not _finite(equity):
        r.check(
            "daily_risk",
            "reference_capital",
            "unverified",
            "balance and equity must both be verified for the daily limit (min of the two)",
        )
        return daily
    reference = min(balance, equity)
    daily["reference_capital"] = {
        "basis": "min(balance, equity)",
        "value": round(reference, 2),
        "from": "balance" if balance <= equity else "equity",
    }
    limit = reference * policy.max_daily_risk
    used = realised + open_risk + pending_risk
    daily.update(limit=round(limit, 2), used=round(used, 2), remaining=round(limit - used, 2))
    daily["status"] = "verified"
    daily["_limit"], daily["_used"] = limit, used
    daily["_items"], daily["_reference"] = exposure_items, reference
    return daily


def _position_count(inputs: RiskInputs, r: _Result, daily: dict[str, Any]) -> None:
    """Phase 7: open positions + pending orders + this proposal <= ``max_open_positions``.
    Independent of costs, volume and the trade construction."""
    limit = inputs.policy.max_open_positions
    if daily.get("status") != "verified":
        r.check(
            "exposure",
            "exposure_inputs",
            "unverified",
            "open positions and pending orders not verified: exposure limits not evaluated",
        )
        return
    count = daily["positions"] + daily["pending_orders"]
    if count + 1 > limit:
        r.check(
            "exposure",
            "open_positions",
            "failed",
            f"{daily['positions']} open position(s) + {daily['pending_orders']} pending order(s) "
            f"+ this proposal = {count + 1} exceeds the limit of {limit}",
        )
        return
    r.check(
        "exposure",
        "open_positions",
        "passed",
        f"{count} open/pending + this proposal = {count + 1} <= limit {limit}",
    )


def _legs_view(symbol: Any, side: Any) -> dict[str, str] | None:
    """``{currency: "long"|"short"}`` for a buy/sell on ``symbol``; ``None`` if unclassifiable."""
    legs = pair_legs(symbol)
    if legs is None or side not in ("buy", "sell"):
        return None
    base, quote = legs
    return {base: "long", quote: "short"} if side == "buy" else {base: "short", quote: "long"}


def _effective_correlation(estimate: Mapping[str, Any], same_side: bool) -> dict[str, Any]:
    """Direction-adjusted view of a ``johanna.correlation.estimate`` (same rule as
    ``correlation.effective``; kept here so the engine stays free of I/O imports): for opposite
    sides the sign flips; ``upper`` is the conservative (most correlated) end of the interval.
    A malformed estimate gives ``upper = None``: correlation unknown (never uncorrelated, and
    never a verified breach from missing evidence)."""
    sign = 1.0 if same_side else -1.0
    lo, hi, rho = estimate.get("ci_low"), estimate.get("ci_high"), estimate.get("rho")
    if not (_finite(lo) and _finite(hi) and _finite(rho)):
        return {"rho": None, "upper": None, "lower": None}
    lo, hi = lo * sign, hi * sign
    return {"rho": round(rho * sign, 6), "upper": max(lo, hi), "lower": min(lo, hi)}


def _exposure(
    inputs: RiskInputs,
    r: _Result,
    daily: dict[str, Any],
    trade: dict[str, Any],
    ins: dict[str, Any],
) -> dict[str, Any] | None:
    """Phase 7 structural currency exposure and statistical correlated exposure.

    Returns the risk headroom (account currency) the proposal may use under each limit; the
    sizing budget is capped by it, so the volume is chosen inside every limit. ``None`` when
    the open exposure is not verified (already reported by ``_position_count``).

    - Currency: each open position / pending order adds its verified risk to stop-loss to the
      currency it is long and the currency it is short. Opposite directions are **not netted**
      (conservative). An item whose legs cannot be classified counts against both of the
      proposal's legs.
    - Correlation: an item is in the proposal's correlated group when it is the same instrument
      on the same side, or its direction-adjusted correlation's conservative (upper) 95% bound
      is >= ``correlation_threshold``. Opposite sides of positively correlated instruments
      offset and are excluded. An item with no usable estimate is *possibly* correlated: if
      the known group already leaves no headroom the rejection stands; otherwise the result is
      unverified (``CORRELATION``) -- never treated as uncorrelated.
    """
    policy = inputs.policy
    if daily.get("status") != "verified":
        return None
    side = trade["side"]
    proposal_legs = _legs_view(inputs.symbol, side) or {}
    reference = daily["_reference"]
    currency_limit = reference * policy.max_currency_risk
    group_limit = reference * policy.max_correlated_risk
    proposal_pair = pair_legs(inputs.symbol)
    sums: dict[str, float] = dict.fromkeys(proposal_legs, 0.0)
    known, unknown = 0.0, 0.0
    members: list[dict[str, Any]] = []
    correlations = inputs.correlations or {}
    for item in daily["_items"]:
        legs = _legs_view(item["symbol"], item["side"])
        for currency, direction in proposal_legs.items():
            if legs is None or legs.get(currency) == direction:
                sums[currency] += item["risk"]
        same_instrument = proposal_pair is not None and pair_legs(item["symbol"]) == proposal_pair
        same_side = item["side"] == side
        entry = {
            "kind": item["kind"],
            "symbol": item["symbol"],
            "side": item["side"],
            "risk": round(item["risk"], 4),
            "rho": None,
            "upper": None,
            "evidence": None,
            "membership": None,
        }
        if item["side"] not in ("buy", "sell"):
            entry["evidence"] = "side of the open item unknown"
            correlated = None
        elif same_instrument:
            entry.update(rho=1.0 if same_side else -1.0, upper=1.0 if same_side else -1.0)
            entry["evidence"] = "identity (same instrument)"
            correlated: bool | None = same_side
        else:
            estimate = correlations.get(item["symbol"]) if item["symbol"] else None
            if isinstance(estimate, Mapping) and estimate.get("status") == "estimated":
                eff = _effective_correlation(estimate, same_side)
                entry.update(rho=eff["rho"], upper=eff["upper"])
                entry["evidence"] = (
                    f"estimated rho {estimate.get('rho')} (n={estimate.get('n')}, 95% "
                    f"[{estimate.get('ci_low')}, {estimate.get('ci_high')}])"
                )
                correlated = (
                    None if eff["upper"] is None else eff["upper"] >= policy.correlation_threshold
                )
            else:
                why = estimate.get("reason") if isinstance(estimate, Mapping) else None
                entry["evidence"] = f"no usable estimate ({why or 'not provided'})"
                correlated = None
        if correlated is True:
            known += item["risk"]
            entry["membership"] = "correlated"
        elif correlated is None:
            unknown += item["risk"]
            entry["membership"] = "unknown"
        else:
            entry["membership"] = "not_correlated"
        members.append(entry)
    currency_rows = [
        {
            "currency": currency,
            "direction": direction,
            "existing_risk": round(sums[currency], 4),
            "limit": round(currency_limit, 4),
            "headroom": round(currency_limit - sums[currency], 4),
        }
        for currency, direction in proposal_legs.items()
    ]
    currency_headroom = min((currency_limit - v for v in sums.values()), default=currency_limit)
    group_headroom = group_limit - known
    view = {
        "reference_capital": round(reference, 2),
        "limits": {
            "max_open_positions": policy.max_open_positions,
            "max_currency_risk_pct": policy.max_currency_risk * 100,
            "max_correlated_risk_pct": policy.max_correlated_risk * 100,
            "correlation_threshold": policy.correlation_threshold,
        },
        "currency": currency_rows,
        "currency_headroom": round(currency_headroom, 4),
        "correlated_group": {
            "known_risk": round(known, 4),
            "unknown_risk": round(unknown, 4),
            "limit": round(group_limit, 4),
            "headroom": round(group_headroom, 4),
            "members": members,
            "method": "conservative (upper) 95% bound of the direction-adjusted correlation "
            f">= {policy.correlation_threshold:g}; same instrument and side = identity",
        },
        "proposed_risk": None,
        "open_count_with_proposal": daily["positions"] + daily["pending_orders"] + 1,
        "status": "evaluated",
    }
    r.data["exposure"] = view
    if not proposal_legs:
        r.check(
            "exposure",
            "currency_exposure",
            "unverified",
            f"the proposal's currency legs ({inputs.symbol}) cannot be classified",
        )
        return None
    if currency_headroom <= 0:
        worst = min(currency_rows, key=lambda row: row["headroom"])
        r.check(
            "exposure",
            "currency_exposure",
            "failed",
            f"{worst['direction']} {worst['currency']} risk {worst['existing_risk']:.2f} already "
            f"uses the {policy.max_currency_risk * 100:g}% currency limit {currency_limit:.2f}",
        )
    if group_headroom <= 0:
        r.check(
            "exposure",
            "correlated_exposure",
            "failed",
            f"correlated risk {known:.2f} already uses the "
            f"{policy.max_correlated_risk * 100:g}% correlated-group limit {group_limit:.2f}",
        )
    elif unknown > 0:
        r.check(
            "exposure",
            "correlation_evidence",
            "unverified",
            f"correlation with {sum(1 for m in members if m['membership'] == 'unknown')} open "
            f"item(s) ({unknown:.2f} risk) is not established: the correlated-risk limit "
            "cannot be verified (missing evidence is never treated as uncorrelated)",
            category="CORRELATION",
        )
    return {
        "currency_headroom": currency_headroom,
        "group_headroom": group_headroom,
        "unknown": unknown,
        "view": view,
        "failed": currency_headroom <= 0 or group_headroom <= 0,
    }


def _exposure_limits(
    r: _Result,
    account: dict[str, Any],
    exposure: dict[str, Any] | None,
    sizing: dict[str, Any],
) -> None:
    """Record the currency and correlated limits for the sized proposal (after sizing; the
    budget already capped the volume by both headrooms)."""
    if exposure is None or exposure["failed"]:
        return
    currency = account["currency"]
    if not sizing["verified"]:
        detail = (
            "the proposal's cost-inclusive risk is not established; the volume bound is capped "
            "by the remaining headroom"
        )
        r.check("exposure", "currency_exposure", "unverified", detail, blocked_by="costs")
        if not exposure["unknown"]:
            r.check("exposure", "correlated_exposure", "unverified", detail, blocked_by="costs")
        return
    loss = sizing["estimated_loss_raw"]
    exposure["view"]["proposed_risk"] = round(loss, 4)
    for check_id, headroom, label in (
        ("currency_exposure", exposure["currency_headroom"], "currency"),
        ("correlated_exposure", exposure["group_headroom"], "correlated-group"),
    ):
        if check_id == "correlated_exposure" and exposure["unknown"]:
            continue  # already unverified (correlation evidence)
        if loss > headroom * (1 + 1e-9):
            r.check(
                "exposure",
                check_id,
                "failed",
                f"proposed risk {loss:.2f} exceeds the {label} headroom {headroom:.2f} {currency}",
            )
        else:
            r.check(
                "exposure",
                check_id,
                "passed",
                f"proposed risk {loss:.2f} <= {label} headroom {headroom:.2f} {currency}",
            )


def _realised(deals: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """F2: today's realised losses by deal type; each deal is counted exactly once.

    - buy/sell deals: profit + swap + commission + fee of the deal, counted when negative (the
      commission, swap and fee booked on a trade deal belong to that deal only);
    - standalone cost deals (charge, commissions, tax): their amount, counted when negative;
    - correction and interest: a negative amount is counted (conservative), a positive one is
      ignored -- their meaning cannot be classified reliably;
    - balance, credit and bonus operations: excluded (not trading results);
    - any other type with a non-zero amount, or unreadable values: unverified.
    Positive amounts never replenish the allowance.
    """
    out = {
        "total": 0.0,
        "trade_losses": 0.0,
        "cost_deals": 0.0,
        "ambiguous_debits": 0.0,
        "excluded_operations": 0,
        "ignored_credits": 0,
        "problem": None,
    }
    for deal in deals:
        kind = deal.get("type")
        if isinstance(kind, bool) or not isinstance(kind, int):
            out["problem"] = "a deal of today has no readable type"
            return out
        if kind in _EXCLUDED_DEAL_TYPES:
            out["excluded_operations"] += 1
            continue
        parts = [deal.get(k) for k in ("profit", "swap", "commission", "fee")]
        if not all(_finite(p) for p in parts):
            out["problem"] = "a deal of today has non-numeric results"
            return out
        amount = sum(parts)
        if kind in _TRADE_DEAL_TYPES:
            bucket = "trade_losses"
        elif kind in _COST_DEAL_TYPES:
            bucket = "cost_deals"
        elif kind in _AMBIGUOUS_DEAL_TYPES:
            bucket = "ambiguous_debits"
        elif amount == 0:
            continue  # an unclassified record without money effect
        else:
            out["problem"] = f"a deal of today has unclassified type {kind} with a non-zero amount"
            return out
        if amount < 0:
            out[bucket] -= amount
            out["total"] -= amount
        elif amount > 0 and bucket != "trade_losses":
            out["ignored_credits"] += 1
    for key in ("total", "trade_losses", "cost_deals", "ambiguous_debits"):
        out[key] = round(out[key], 10)
    return out


def _construct(
    inputs: RiskInputs, r: _Result, setup: dict[str, Any], ins: dict[str, Any]
) -> dict[str, Any] | None:
    direction = setup["direction"]
    buy = direction == "bullish"
    side = "buy" if buy else "sell"
    r.data["direction"] = "BUY" if buy else "SELL"
    features = setup["features"]
    tick = ins["tick_size"]
    bid, ask = ins["bid"], ins["ask"]
    atr = (features.get("latest") or {}).get("ATR14") or {}
    if not atr.get("usable") or not _finite(atr.get("value")) or atr["value"] <= 0:
        # M3: missing indicator data, not a rule breach
        r.check("construction", "atr", "unverified", "ATR14 unavailable: no stop-loss buffer")
        return None
    strategy = setup.get("strategy")
    if isinstance(strategy, Mapping):  # strategies 2-4: their own structural reference
        reference = strategy.get("structure_reference") or {}
        role = reference.get("kind")  # e.g. retest_extreme, reaction_extreme, sweep_extreme
        pivot = {
            "role": reference.get("kind"),
            "type": "low" if buy else "high",
            "price": reference.get("price"),
            "pivot_t": reference.get("t"),
        }
        if not _finite(pivot["price"]) or not reference.get("kind"):
            r.check(
                "construction",
                "stop_structure",
                "failed",
                "no structure reference for a stop-loss in the strategy result",
            )
            return None
    else:
        swings = features.get("swings") or {}
        role = "L_last" if buy else "H_last"
        pivot = next((p for p in swings.get("pivots") or [] if p.get("role") == role), None)
        if not swings.get("usable") or pivot is None or not _finite(pivot.get("price")):
            r.check(
                "construction",
                "stop_structure",
                "failed",
                f"no confirmed {role} swing for a stop-loss",
            )
            return None
    entry = ask if buy else bid
    target_check = _target_check(setup, direction, entry)
    r.data["target_validation"] = {
        "contract": "johanna.intelligence.analysis.targets.validate_structural_target",
        "reference": "ask" if buy else "bid",
        "valid": target_check["valid"],
        "reason": target_check["reason"],
        "detail": target_check["detail"],
    }
    if not target_check["valid"]:
        wrong_side = target_check["reason"] == TARGET_WRONG_SIDE
        r.check(
            "construction",
            "target_direction" if wrong_side else "target_structure",
            "failed",
            f"structural take-profit level rejected ({target_check['reason']}): "
            f"{target_check['detail']} ({_labels(setup)['target_short']} revalidated by Phase 4)",
        )
        return None
    level = target_check["target"]
    buffer = inputs.policy.stop_buffer_atr * atr["value"]
    if buy:
        stop = _round_to_tick(pivot["price"] - buffer, tick, "down")
        target = _round_to_tick(level["low"], tick, "down")
    else:
        stop = _round_to_tick(pivot["price"] + buffer, tick, "up")
        target = _round_to_tick(level["high"], tick, "up")
    digits = ins["digits"]
    entry, stop, target = (round(x, digits) for x in (entry, stop, target))
    risk_distance = entry - stop if buy else stop - entry
    reward_distance = target - entry if buy else entry - target
    trade = {
        "side": side,
        "entry": entry,
        "stop_loss": stop,
        "take_profit": target,
        "risk_distance": risk_distance,
        "reward_distance": reward_distance,
        "pivot": pivot,
        "level": level,
        "atr": atr["value"],
        "labels": _labels(setup),
    }
    trigger = bid if buy else ask  # stops and targets trigger on the closing side
    ok_stop = stop < trigger and risk_distance > 0 if buy else stop > trigger and risk_distance > 0
    ok_target = (
        target > entry and reward_distance > 0 if buy else target < entry and reward_distance > 0
    )
    r.data["proposal"] = _proposal_view(inputs, trade, ins)
    if not ok_stop:
        r.check(
            "construction",
            "stop_direction",
            "failed",
            f"stop-loss {stop} is not {'below the bid' if buy else 'above the ask'} "
            f"({trigger}); the {trade['labels']['stop_noun']} no longer protects this entry",
        )
        return None
    if not ok_target:
        r.check(
            "construction",
            "target_direction",
            "failed",
            f"take-profit {target} is not {'above' if buy else 'below'} the entry {entry}",
        )
        return None
    rr = reward_distance / risk_distance
    trade["gross_reward_risk"] = rr
    r.data["proposal"]["gross_reward_risk"] = round(rr, 3)
    r.data["gross_reward_risk"] = round(rr, 3)
    if rr < inputs.policy.min_reward_risk - 1e-12:
        # Costs can only lower the ratio, so a gross shortfall is already a rejection.
        r.check(
            "construction",
            "reward_risk",
            "failed",
            f"gross reward:risk {rr:.2f} is below the minimum {inputs.policy.min_reward_risk:g} "
            "(spread included; costs would only lower it)",
        )
        return None
    r.check(
        "construction",
        "levels",
        "passed",
        f"{r.data['direction']}: entry {entry}, SL {stop} ({role} {pivot['price']} - "
        f"{inputs.policy.stop_buffer_atr:g} ATR), TP {target} ({trade['labels']['target_short']}), "
        f"gross reward:risk {rr:.2f}",
    )
    return trade


# ====================================================================== v10 manual-order mode
def _manual_request(inputs: RiskInputs, r: _Result) -> dict[str, Any] | None:
    """The user's order in place of a strategy setup. The request was validated on
    construction (``ManualOrderRequest``); here it is recorded, never altered."""
    order = inputs.manual_order
    assert order is not None  # noqa: S101 - only called in manual mode
    tp = "none" if order.take_profit is None else order.take_profit
    r.check(
        "manual",
        "request",
        "passed",
        f"your order: {order.side.upper()} {order.volume} lots at market, stop-loss "
        f"{order.stop_loss}, take-profit {tp} (no strategy authorisation applies to a manual "
        "order; every risk check still does)",
    )
    return {"direction": "bullish" if order.side == "buy" else "bearish", "manual": True}


def _manual_checks(inputs: RiskInputs, r: _Result, ins: dict[str, Any]) -> None:
    """The ``manual`` area: the volume grid and the owner decisions M-2, M-3, M-5, M-6.
    An open decision is ``unverified`` (OWNER_DECISION), never a pass and never a default."""
    order, policy = inputs.manual_order, inputs.manual_policy
    assert order is not None  # noqa: S101 - only called in manual mode
    low, high, step = ins["volume_min"], ins["volume_max"], ins["volume_step"]
    on_grid = abs(order.volume / step - round(order.volume / step)) < 1e-6
    if low - 1e-12 <= order.volume <= high + 1e-12 and on_grid:
        r.check(
            "manual",
            "volume_grid",
            "passed",
            f"{order.volume} lots is within the broker's {low}-{high} lots in steps of {step}",
        )
    else:
        r.check(
            "manual",
            "volume_grid",
            "failed",
            f"{order.volume} lots is not a permitted volume for {ins['broker_symbol']} "
            f"(minimum {low}, maximum {high}, step {step}); choose a volume on that grid",
        )
    # M-2 maximum spread
    symbol = str(ins["broker_symbol"]).upper()
    spread = ins.get("spread_points")
    if not _finite(spread):
        spread = (ins["ask"] - ins["bid"]) / ins["point"] if ins["point"] else None
    if policy.max_spread_points is None:
        r.check(
            "manual",
            "spread",
            "unverified",
            "the maximum permitted spread has not been decided by the owner (decision M-2)",
        )
    elif symbol not in policy.spreads:
        r.check(
            "manual",
            "spread",
            "unverified",
            f"no maximum spread has been decided for {symbol} (decision M-2)",
        )
    elif not _finite(spread) or spread < 0:
        r.check("manual", "spread_reading", "unverified", "the current spread could not be read")
    elif spread > policy.spreads[symbol] + 1e-9:
        r.check(
            "manual",
            "spread",
            "failed",
            f"the current spread {spread:.1f} points exceeds the permitted "
            f"{policy.spreads[symbol]:g} points; wait for the spread to narrow",
            category="BROKER_SPECIFICATION",
        )
    else:
        r.check(
            "manual",
            "spread",
            "passed",
            f"spread {spread:.1f} points within the permitted {policy.spreads[symbol]:g} points",
        )
    # M-3 deviation (sent with the order; bounds the accepted slippage)
    if policy.max_deviation_points is None:
        r.check(
            "manual",
            "deviation",
            "unverified",
            "the maximum accepted slippage (deviation) has not been decided (decision M-3)",
        )
    else:
        r.check(
            "manual",
            "deviation",
            "passed",
            f"the order would accept at most {policy.max_deviation_points} points of slippage",
        )
    # M-5 confirmation expiry
    if policy.confirmation_ttl_seconds is None:
        r.check(
            "manual",
            "confirmation_expiry",
            "unverified",
            "how long a confirmation stays valid has not been decided (decision M-5)",
        )
    else:
        r.check(
            "manual",
            "confirmation_expiry",
            "passed",
            f"a confirmation is valid for {policy.confirmation_ttl_seconds:g} s and only for "
            "this exact order",
        )
    # M-6 account type (D14)
    if policy.account_type_confirmed is None:
        r.check(
            "manual",
            "account_type",
            "unverified",
            "the account type (Standard Cent) has not been confirmed by the owner (D14, M-6)",
        )
    elif policy.account_type_confirmed is False:
        r.check(
            "manual",
            "account_type",
            "failed",
            "the owner has stated that this account is not the Standard Cent account the "
            "specifications were verified for",
            category="BROKER_SPECIFICATION",
        )
    else:
        r.check("manual", "account_type", "passed", "account type confirmed by the owner (D14)")
    _manual_account_identity(inputs, r)
    _manual_guardrails(inputs, r)
    _manual_event_risk(inputs, r)


def _manual_account_identity(inputs: RiskInputs, r: _Result) -> None:
    """M-6: the live account (broker company, server, MT5 account type, account currency) must
    match the owner's expected profile exactly. A configuration label is never evidence."""
    expected = inputs.manual_policy.expected_account
    if expected is None:
        r.check(
            "manual",
            "account_identity",
            "unverified",
            "the expected account profile (broker, server, account type, currency) has not been "
            "recorded by the owner (decision M-6)",
        )
        return
    live = dict((r.data.get("provenance") or {}).get("account") or {})
    live["currency"] = _verified(((inputs.account or {}).get("account") or {}).get("currency"))
    missing = [k for k in expected if not live.get(k)]
    if missing:
        r.check(
            "manual",
            "account_identity",
            "unverified",
            f"the live account's {', '.join(missing)} could not be read",
            category="INPUT_UNAVAILABLE",
        )
        return
    mismatched = [k for k in expected if str(live[k]) != expected[k]]
    if mismatched:
        r.check(
            "manual",
            "account_identity",
            "failed",
            "the connected account does not match the expected profile ("
            + "; ".join(f"{k}: expected {expected[k]!r}, connected {live[k]!r}" for k in mismatched)
            + "); no order may be placed on it",
            category="BROKER_SPECIFICATION",
        )
        return
    r.check(
        "manual",
        "account_identity",
        "passed",
        f"connected account matches the expected profile ({expected['company']}, "
        f"{expected['server']}, {expected['account_type']}, {expected['currency']})",
    )


def _manual_guardrails(inputs: RiskInputs, r: _Result) -> None:
    """The owner's daily guardrails (daily/weekly loss, daily profit, trades per day, trading
    window, consecutive losses). A limit the owner left empty is not applied; a limit that is set
    but cannot be checked is unverified; a reached limit fails."""
    state = inputs.manual_guardrails
    if not isinstance(state, Mapping) or state.get("status") not in (
        "not_configured", "clear", "blocked", "unverified"
    ):  # fmt: skip
        r.check("manual", "guardrails", "unverified", "the daily guardrails were not evaluated")
        return
    blocking = [c for c in state.get("blocking") or [] if isinstance(c, Mapping)]
    blocked = [c for c in blocking if c.get("status") == "blocked"]
    unverified = [c for c in blocking if c.get("status") == "unverified"]
    if blocked:
        r.check(
            "manual",
            "guardrails",
            "failed",
            "; ".join(f"{c.get('label')}: {c.get('detail')}" for c in blocked),
            category="RISK_LIMIT",
        )
    elif unverified or state.get("status") in ("blocked", "unverified"):
        r.check(
            "manual",
            "guardrails",
            "unverified",
            "; ".join(f"{c.get('label')}: {c.get('detail')}" for c in unverified)
            or str(state.get("note") or "the daily guardrails could not be checked"),
        )
    elif state.get("status") == "not_configured":
        r.check("manual", "guardrails", "passed", "no daily guardrail is set (none applied)")
    else:
        applied = [c.get("label") for c in state.get("checks") or [] if c.get("status") == "clear"]
        r.check("manual", "guardrails", "passed", "within " + ", ".join(map(str, applied)))


def _manual_event_risk(inputs: RiskInputs, r: _Result) -> None:
    """The economic-calendar window for the order's currencies (same windows as opportunities:
    high impact 30 min either side, medium 15 min). Missing, stale or incomplete calendar data is
    unverified -- never read as "no events"."""
    view = inputs.manual_event_risk
    if not isinstance(view, Mapping) or not isinstance(view.get("restrictions"), list):
        r.check("manual", "event_risk", "unverified", "the economic calendar was not assessed")
        return
    restrictions = [x for x in view["restrictions"] if isinstance(x, Mapping)]
    if not restrictions:
        r.check(
            "manual",
            "event_risk",
            "passed",
            f"no medium/high-impact event for these currencies in the window "
            f"({view.get('considered_events', 0)} considered)",
        )
        return
    in_window = [x for x in restrictions if x.get("code") == "CALENDAR_EVENT_WINDOW"]
    text = "; ".join(str(x.get("reason")) for x in (in_window or restrictions))
    if in_window:
        r.check("manual", "event_risk", "failed", text, category="RISK_LIMIT")
    else:
        r.check("manual", "event_risk", "unverified", text)


def _manual_construct(inputs: RiskInputs, r: _Result, ins: dict[str, Any]) -> dict[str, Any] | None:
    """Construction for the user's levels, with the v9 construction rules: the stop-loss must
    protect the entry, the take-profit must be beyond it, and the gross reward:risk (spread
    included) must meet the unchanged policy minimum. Levels are used exactly as given."""
    order = inputs.manual_order
    assert order is not None  # noqa: S101 - only called in manual mode
    buy = order.side == "buy"
    r.data["direction"] = "BUY" if buy else "SELL"
    bid, ask = ins["bid"], ins["ask"]
    entry = ask if buy else bid
    stop = order.stop_loss
    if order.take_profit is None:
        r.check(
            "construction",
            "take_profit",
            "failed",
            "a take-profit is required: the policy's minimum reward:risk "
            f"(1:{inputs.policy.min_reward_risk:g}) and the cost check need one (decision M-4)",
        )
        return None
    target = order.take_profit
    risk_distance = entry - stop if buy else stop - entry
    reward_distance = target - entry if buy else entry - target
    trade = {
        "side": order.side,
        "entry": entry,
        "stop_loss": stop,
        "take_profit": target,
        "risk_distance": risk_distance,
        "reward_distance": reward_distance,
        "manual": True,
    }
    r.data["proposal"] = _manual_proposal_view(trade, ins)
    trigger = bid if buy else ask
    ok_stop = (stop < trigger if buy else stop > trigger) and risk_distance > 0
    ok_target = (target > entry if buy else target < entry) and reward_distance > 0
    if not ok_stop:
        r.check(
            "construction",
            "stop_direction",
            "failed",
            f"the stop-loss {stop} must be {'below the bid' if buy else 'above the ask'} "
            f"({trigger}) to protect a {r.data['direction']}; move it to the other side",
        )
        return None
    if not ok_target:
        r.check(
            "construction",
            "target_direction",
            "failed",
            f"the take-profit {target} must be {'above' if buy else 'below'} the entry {entry}",
        )
        return None
    rr = reward_distance / risk_distance
    trade["gross_reward_risk"] = rr
    r.data["proposal"]["gross_reward_risk"] = round(rr, 3)
    r.data["gross_reward_risk"] = round(rr, 3)
    if rr < inputs.policy.min_reward_risk - 1e-12:
        r.check(
            "construction",
            "reward_risk",
            "failed",
            f"reward:risk {rr:.2f} is below the minimum {inputs.policy.min_reward_risk:g} "
            "(spread included; costs would only lower it); move the take-profit further or the "
            "stop-loss closer",
        )
        return None
    r.check(
        "construction",
        "levels",
        "passed",
        f"{r.data['direction']}: entry {entry} ({'ask' if buy else 'bid'}), SL {stop}, "
        f"TP {target} (your levels), gross reward:risk {rr:.2f}",
    )
    return trade


def _manual_proposal_view(trade: dict[str, Any], ins: dict[str, Any]) -> dict[str, Any]:
    buy = trade["side"] == "buy"
    point = ins["point"]
    return {
        "label": "Your order as validated (not yet sent)",
        "order_type": "market",
        "point": point,
        "entry_price": trade["entry"],
        "entry_side": "ask" if buy else "bid",
        "entry_condition": f"{'BUY' if buy else 'SELL'} at market; the fill price can differ "
        "from the quote by up to the accepted deviation",
        "valid_until_utc": None,
        "current_bid": ins["bid"],
        "current_ask": ins["ask"],
        "stop_loss": trade["stop_loss"],
        "stop_loss_basis": "your level",
        "take_profit": trade["take_profit"],
        "take_profit_basis": "your level",
        "stop_loss_distance": round(trade["risk_distance"], 10),
        "stop_loss_distance_points": round(trade["risk_distance"] / point, 1),
        "take_profit_distance": round(trade["reward_distance"], 10),
        "take_profit_distance_points": round(trade["reward_distance"] / point, 1),
        "gross_reward_risk": None,
        "triggers": "stop-loss and take-profit trigger on the "
        f"{'bid' if buy else 'ask'} ({'BUY' if buy else 'SELL'} positions close on that side)",
    }


def _manual_drawdown(r: _Result, account: dict[str, Any], ctx: Mapping[str, Any]) -> None:
    """M-1: equity in the worst case must stay within the owner's drawdown limits.

    Worst case = equity now - this order's verified final loss - the risk at stop of every open
    position - the risk of every pending order (from the v9 daily-risk area; not established:
    unverified). Two limits, both mandatory for a manual order:

    - ``drawdown`` (overall): the fall from the owner-chosen overall reference equity;
    - ``daily_drawdown``: the fall from the trading day's starting balance (00:00 SAST).

    An open decision, a missing reference or an unestablished loss is unverified (never a pass).
    """
    manual = ctx.get("manual") or {}
    policy: ManualOrderPolicy = manual.get("policy") or MANUAL_ORDER_POLICY
    final = (ctx.get("sizing") or {}).get("volume") and r.data["sizing"].get("final_loss")
    daily = r.data.get("daily_risk") or {}
    open_risk, pending_risk = daily.get("open_position_risk"), daily.get("pending_order_risk")
    worst = None
    why = None
    if not _finite(final):
        why = "the order's final loss is not verified"
    elif not (_finite(open_risk) and _finite(pending_risk)):
        why = "the risk of the open positions and pending orders is not established"
    else:
        worst = account["equity"] - final - open_risk - pending_risk
    blocked_by = "costs" if not (ctx.get("sizing") or {}).get("verified") else None
    for check_id, limit, reference, label in (
        ("drawdown", policy.drawdown, manual.get("reference_equity"), "overall"),
        ("daily_drawdown", policy.daily_drawdown, manual.get("daily_reference"), "daily"),
    ):
        if limit is None:
            r.check(
                "manual",
                check_id,
                "unverified",
                f"the maximum {label} drawdown has not been decided by the owner (decision M-1)",
            )
            continue
        if not _finite(reference) or reference <= 0:
            r.check(
                "manual",
                "drawdown_reference" if check_id == "drawdown" else "daily_drawdown_reference",
                "unverified",
                f"the {label} drawdown reference ({limit.reference}) is not available",
                category="INPUT_UNAVAILABLE",
            )
            continue
        if worst is None:
            r.check(
                "manual",
                check_id,
                "unverified",
                f"the {label} drawdown after this order is not established ({why})",
                blocked_by=blocked_by,
            )
            continue
        drawdown = (reference - worst) / reference
        text = (
            f"worst case (this order, {open_risk:.2f} open and {pending_risk:.2f} pending risk) "
            f"{drawdown * 100:.2f}% below the {limit.reference} ({reference:.2f}); "
            f"the {label} limit is {limit.max_fraction * 100:g}%"
        )
        if drawdown > limit.max_fraction + 1e-12:
            r.check("manual", check_id, "failed", "if every stop-loss is hit, " + text,
                    category="RISK_LIMIT")  # fmt: skip
        else:
            r.check("manual", check_id, "passed", text)
    r.data.setdefault("manual_drawdown", {}).update(
        {
            "worst_case_equity": round(worst, 2) if worst is not None else None,
            "overall_reference": manual.get("reference_equity"),
            "daily_reference": manual.get("daily_reference"),
            "overall_limit": policy.drawdown.max_fraction if policy.drawdown else None,
            "daily_limit": policy.daily_drawdown.max_fraction if policy.daily_drawdown else None,
            "reference_method": {
                "overall": policy.drawdown.reference if policy.drawdown else None,
                "daily": policy.daily_drawdown.reference if policy.daily_drawdown else None,
            },
        }
    )


_STRATEGY_LABELS = {  # K12: strategy-specific Phase 4 wording (presentation only)
    "breakout_retest": ("retest extreme", "opposing level"),
    "range_reversal": ("reaction extreme", "opposite range boundary"),
    "liquidity_sweep_reversal": ("sweep extreme", "opposing level"),
}


def _labels(setup: Mapping[str, Any]) -> dict[str, str]:
    """Wording for the stop and target bases. Trend continuation keeps its original text
    ("<L_last|H_last> swing", "TC6 level"); strategies 2-4 name their own references."""
    strategy = setup.get("strategy")
    if isinstance(strategy, Mapping):
        stop, target = _STRATEGY_LABELS.get(
            str(setup.get("strategy_id") or strategy.get("strategy_id")),
            ("structure reference", "strategy level"),
        )
        return {"stop_basis": stop, "stop_noun": stop, "target_short": target}
    role = "L_last" if setup.get("direction") == "bullish" else "H_last"
    return {"stop_basis": f"{role} swing", "stop_noun": "swing", "target_short": "TC6 level"}


def _proposal_view(
    inputs: RiskInputs, trade: dict[str, Any], ins: dict[str, Any]
) -> dict[str, Any]:
    buy = trade["side"] == "buy"
    labels = trade["labels"]
    point = ins["point"]
    seconds = _TIMEFRAME_SECONDS.get(inputs.timeframe)
    as_of = _parse(((inputs.analysis or {}).get("result") or {}).get("as_of_utc"))
    expires = as_of + timedelta(seconds=seconds) if as_of and seconds else None
    return {
        "label": "Proposed trade parameters (not an order)",
        "order_type": "market",
        "entry_price": trade["entry"],
        "entry_side": "ask" if buy else "bid",
        "entry_condition": (
            f"{'BUY' if buy else 'SELL'} at market only while the {'ask' if buy else 'bid'} is "
            f"at or {'below' if buy else 'above'} {trade['entry']} and before "
            f"{_iso(expires) if expires else 'the next candle close'}; otherwise re-evaluate"
        ),
        "valid_until_utc": _iso(expires),
        "current_bid": ins["bid"],
        "current_ask": ins["ask"],
        "stop_loss": trade["stop_loss"],
        "stop_loss_basis": f"{labels['stop_basis']} {trade['pivot']['price']} "
        f"{'-' if buy else '+'} {inputs.policy.stop_buffer_atr:g} x ATR14 ({trade['atr']:.6g})",
        "take_profit": trade["take_profit"],
        "take_profit_basis": f"{labels['target_short']} "
        f"{trade['level']['low']}-{trade['level']['high']} "
        f"(strength {trade['level'].get('strength')}), near edge",
        "stop_loss_distance": round(trade["risk_distance"], 10),
        "stop_loss_distance_points": round(trade["risk_distance"] / point, 1),
        "take_profit_distance": round(trade["reward_distance"], 10),
        "take_profit_distance_points": round(trade["reward_distance"] / point, 1),
        "gross_reward_risk": None,
        "triggers": "stop-loss and take-profit trigger on the "
        f"{'bid' if buy else 'ask'} ({'BUY' if buy else 'SELL'} positions close on that side)",
    }


def _money_per_lot(
    account: dict[str, Any], ins: dict[str, Any], trade: dict[str, Any]
) -> dict[str, Any]:
    """USC per 1.0 lot at stop-loss and take-profit, by tick value and by contract size."""
    tick = ins["tick_size"]
    loss_tick = trade["risk_distance"] / tick * ins["tick_value_loss"]
    reward_tick = trade["reward_distance"] / tick * ins["tick_value_profit"]
    unit = account["unit"]
    factor = 100.0 if unit.get("kind") == "cent" else 1.0
    major = unit.get("major")
    contract = ins["contract_size"]
    out = {"loss_tick": loss_tick, "reward_tick": reward_tick, "conversion": None}
    if ins["currency_profit"] == major:
        rate_loss = rate_profit = rate_exit = factor
        out["conversion"] = (
            f"profit currency {major}: x {factor:g} ({account['currency']} per {major})"
        )
    elif ins["currency_base"] == major:
        rate_loss, rate_profit = factor / ins["bid"], factor / ins["ask"]
        rate_exit = factor / trade["stop_loss"]
        out["conversion"] = (
            f"profit currency {ins['currency_profit']} -> {major} through the symbol's own price "
            f"(loss at bid {ins['bid']}, profit at ask {ins['ask']}; also at the stop-loss price)"
        )
    else:
        return out
    out["loss_contract"] = trade["risk_distance"] * contract * rate_loss
    out["loss_contract_at_exit"] = trade["risk_distance"] * contract * rate_exit
    out["reward_contract"] = trade["reward_distance"] * contract * rate_profit
    return out


def _price_money(
    inputs: RiskInputs,
    r: _Result,
    account: dict[str, Any],
    ins: dict[str, Any],
    trade: dict[str, Any],
) -> dict[str, Any] | None:
    """Price loss / reward per 1.0 lot (spread-inclusive), two methods reconciled."""
    policy = inputs.policy
    money = _money_per_lot(account, ins, trade)
    if "loss_contract" not in money:
        r.check(
            "per_trade_risk",
            "conversion",
            "unverified",
            f"no verified conversion from {ins['currency_profit']} to {account['currency']}",
        )
        return None
    if not _close(money["loss_tick"], money["loss_contract"], policy.calc_tolerance) or not _close(
        money["reward_tick"], money["reward_contract"], policy.calc_tolerance
    ):
        # M3: the money at risk cannot be established when the two methods disagree
        r.check(
            "per_trade_risk",
            "methods_agree",
            "unverified",
            "tick-value and contract-size calculations disagree: loss/lot "
            f"{money['loss_tick']:.4f} vs {money['loss_contract']:.4f}, reward/lot "
            f"{money['reward_tick']:.4f} vs {money['reward_contract']:.4f} {account['currency']}",
        )
        return None
    money["price_loss"] = max(
        money["loss_tick"], money["loss_contract"], money["loss_contract_at_exit"]
    )
    money["price_reward"] = min(money["reward_tick"], money["reward_contract"])
    return money


def _size(
    inputs: RiskInputs,
    r: _Result,
    account: dict[str, Any],
    ins: dict[str, Any],
    daily: dict[str, Any],
    money: dict[str, Any],
    costs: dict[str, Any],
    exposure: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Cost-inclusive sizing: the largest volume whose price loss *plus* applicable costs
    (commission, negative swap, slippage bound) fits min(0.5% of equity, remaining daily
    allowance, currency headroom, correlated-group headroom), rounded down. Without
    established costs there is no actionable volume: only a labelled, price-risk-only
    illustrative figure, and the 0.5% limit is not claimed."""
    policy, currency = inputs.policy, account["currency"]
    price_loss, price_reward = money["price_loss"], money["price_reward"]
    cost = costs["cost_per_lot"] if costs["established"] else None
    total_per_lot = price_loss + cost if cost is not None else None
    equity = account["equity"]
    # The owner may size on balance instead of equity; an unverified balance sizes nothing.
    if policy.risk_capital == "balance":
        balance = account.get("balance")
        capital = balance if isinstance(balance, int | float) and balance > 0 else 0.0
    else:
        capital = equity
    per_trade_limit = capital * policy.max_risk_per_trade
    budget = per_trade_limit
    budget_basis = "per-trade limit"
    if daily.get("status") == "verified" and daily["limit"] is not None:
        remaining = daily["_limit"] - daily["_used"]
        if remaining < budget:
            budget, budget_basis = max(0.0, remaining), "remaining daily allowance"
    basis_category = "RISK_LIMIT"
    if exposure is not None and not exposure["failed"]:
        for headroom, label, category in (
            (exposure["currency_headroom"], "remaining currency-exposure headroom", "EXPOSURE"),
            (exposure["group_headroom"], "remaining correlated-group headroom", "CORRELATION"),
        ):
            if headroom < budget:
                budget, budget_basis, basis_category = max(0.0, headroom), label, category
    basis = total_per_lot if total_per_lot is not None else price_loss
    theoretical = budget / basis
    volume = floor_volume(theoretical, ins["volume_min"], ins["volume_step"])
    capped = False
    if volume > ins["volume_max"]:
        volume = floor_volume(ins["volume_max"], ins["volume_min"], ins["volume_step"])
        capped = True
    # v10 manual mode: the engine's volume is the permitted MAXIMUM; the order keeps the
    # requested volume when it fits and is never enlarged. Above the maximum it is refused below
    # (after the v9 budget and minimum checks) with the maximum reported.
    manual = inputs.manual_order
    permitted_max = volume
    manual_exceeds = manual is not None and manual.volume > permitted_max + 1e-9
    if manual is not None and not manual_exceeds:
        volume, capped = manual.volume, False
    verified = cost is not None
    components = costs["components"]
    sizing = {
        "status": "verified" if verified else "unverified",
        "includes_costs": verified,
        "reference_capital": policy.risk_capital,
        "equity": equity,
        **({"balance": capital} if policy.risk_capital == "balance" else {}),
        "currency": currency,
        "max_risk_per_trade": round(per_trade_limit, 4),
        "risk_budget": round(budget, 4),
        "risk_budget_basis": budget_basis,
        "loss_per_lot": {
            "tick_value_method": round(money["loss_tick"], 6),
            "contract_size_method": round(money["loss_contract"], 6),
            "contract_size_at_stop_price": round(money["loss_contract_at_exit"], 6),
            "price_component": round(price_loss, 6),
            "commission": components["commission"],
            "swap": components["swap"],
            "slippage": components["slippage"],
            "costs_total": round(cost, 6) if cost is not None else None,
            "total": round(total_per_lot, 6) if total_per_lot is not None else None,
        },
        "reward_per_lot": {
            "tick_value_method": round(money["reward_tick"], 6),
            "contract_size_method": round(money["reward_contract"], 6),
            "price_component": round(price_reward, 6),
            "net": round(price_reward - cost, 6) if cost is not None else None,
        },
        "conversion": money["conversion"],
        "theoretical_volume": round(theoretical, 6) if verified else None,
        "volume": volume if verified and volume else None,
        "illustrative_volume_price_risk_only": None
        if verified
        else {
            "value": volume or None,
            "label": "UNVERIFIED illustration from price risk only (costs not established); "
            "not actionable",
        },
        "volume_rounding": "down to the broker step; never raised to the minimum",
        "volume_capped_at_maximum": capped,
        "broker_volume": {
            "min": ins["volume_min"],
            "max": ins["volume_max"],
            "step": ins["volume_step"],
            "contract_size": ins["contract_size"],
        },
        "estimated_price_loss": None,
        "estimated_costs": None,
        "estimated_loss": None,
        "estimated_reward_gross": None,
        "estimated_reward_net": None,
        "estimated_loss_percent_of_equity": None,
        # M1: set only after the MT5 calculator reconciled (never estimated otherwise)
        "final_loss": None,
        "final_loss_percent_of_equity": None,
        "final_loss_basis": None,
    }
    if manual is not None:
        sizing["manual_volume"] = {
            "requested": manual.volume,
            "permitted_maximum": permitted_max or None,
            "permitted_maximum_basis": (
                "includes verified costs"
                if verified
                else "price risk only (costs not established; the true maximum can only be lower)"
            ),
            "within_maximum": not manual_exceeds,
            "rule": "the requested volume is used as given; it is never increased",
        }
        if manual_exceeds:
            sizing["volume"] = None
            sizing["illustrative_volume_price_risk_only"] = None
    if verified and volume and not manual_exceeds:
        total = volume * total_per_lot
        sizing.update(
            estimated_price_loss=round(volume * price_loss, 2),
            estimated_costs=round(volume * cost, 2),
            estimated_loss=round(total, 2),
            estimated_reward_gross=round(volume * price_reward, 2),
            estimated_reward_net=round(volume * (price_reward - cost), 2),
            estimated_loss_percent_of_equity=round(total / equity * 100, 4),
        )
    r.data["sizing"] = sizing
    if exposure is not None and exposure["failed"]:
        return None  # an exposure limit is already exhausted (rejected in the exposure area)
    if budget <= 0:
        r.check("daily_risk", "allowance", "failed", "daily risk allowance is exhausted")
        return None
    if volume < ins["volume_min"] or volume == 0:
        # Costs only lower the volume, so a price-only shortfall is already a rejection.
        r.check(
            "per_trade_risk",
            "volume_minimum",
            "failed",
            f"the risk budget {budget:.2f} {currency} ({budget_basis}) allows "
            f"{theoretical:.4f} lots"
            + (" including costs" if verified else " (price risk alone)")
            + f", below the broker minimum {ins['volume_min']} (not rounded up)",
            category=basis_category,
        )
        return None
    if manual_exceeds:
        r.check(
            "manual",
            "permitted_volume",
            "failed",
            f"your volume {manual.volume} lots exceeds the permitted maximum {permitted_max} lots "
            f"({budget_basis}"
            + (", including costs" if verified else ", price risk alone")
            + f"); reduce the volume to {permitted_max} lots or less and validate again",
            category=basis_category,
        )
        return None
    if capped:
        r.warnings.append(f"volume capped at the broker maximum {ins['volume_max']} lots")
    if not verified:
        reason = (
            "0.5% per-trade limit not verified: transaction costs not established "
            f"({'; '.join(costs['problems'])}); no actionable volume"
        )
        r.check("per_trade_risk", "limit", "unverified", reason, blocked_by="costs")
        r.check(
            "daily_risk",
            "limit",
            "unverified",
            "the proposal's daily-risk impact is not verified (transaction costs not established)",
            blocked_by="costs",
        )
        return {**sizing, "verified": False, "budget_raw": budget}
    estimated_loss = volume * total_per_lot
    if estimated_loss > budget * (1 + 1e-9) or estimated_loss > per_trade_limit * (1 + 1e-9):
        r.check(
            "per_trade_risk",
            "limit",
            "failed",
            f"estimated loss incl. costs {estimated_loss:.2f} exceeds the budget {budget:.2f}",
        )
        return None
    r.check(
        "per_trade_risk",
        "limit",
        "passed",
        f"{volume} lots risks {estimated_loss:.2f} {currency} incl. costs "
        f"({volume * price_loss:.2f} price + {volume * cost:.2f} costs; "
        f"{estimated_loss / equity * 100:.3f}% of equity; "
        f"limit {policy.max_risk_per_trade * 100:g}%)",
    )
    if daily.get("status") == "verified":
        total = daily["_used"] + estimated_loss
        daily["proposed"] = round(estimated_loss, 2)
        daily["remaining_after"] = round(daily["_limit"] - total, 2)
        if total > daily["_limit"] * (1 + 1e-9):
            r.check(
                "daily_risk",
                "limit",
                "failed",
                f"daily risk {total:.2f} would exceed the limit {daily['_limit']:.2f}",
            )
            return None
        r.check(
            "daily_risk",
            "limit",
            "passed",
            f"used {daily['_used']:.2f} + proposed {estimated_loss:.2f} (incl. costs) "
            f"<= limit {daily['_limit']:.2f} "
            f"{currency} ({policy.max_daily_risk * 100:g}% of min(balance, equity))",
        )
    return {
        **sizing,
        "volume": volume,
        "verified": True,
        "estimated_loss_raw": estimated_loss,
        # unrounded working values for the final budget check (M1); never published
        "budget_raw": budget,
        "price_loss_per_lot_raw": price_loss,
        "cost_per_lot_raw": cost,
    }


def _cost_components(
    inputs: RiskInputs, account: dict[str, Any], ins: dict[str, Any], trade: dict[str, Any]
) -> dict[str, Any]:
    """Applicable transaction costs per 1.0 lot (F1), shared by the net gate and sizing.

    Spread is already inside the price distances and is never added again. Commission needs
    current VERIFIED evidence (converted to USC per lot round trip); swap for the trade's
    direction uses the live MT5 rate and, when it is a cost, an APPROVED holding assumption for
    the timeframe and the broker rollover events (credits never help); slippage needs current
    VERIFIED evidence (points per side), applied adversely to the entry and the exit. Each
    component is assessed independently (``johanna.cost_evidence``). Anything missing -> not
    established (never zero).
    """
    terms, currency = inputs.costs, account["currency"]
    buy = trade["side"] == "buy"
    broker = ins["broker_symbol"]
    point_value = ins["point"] / ins["tick_size"] * ins["tick_value_loss"]  # per point per lot
    spread_points = ins.get("spread_points")
    spread_per_lot = spread_points * point_value if _finite(spread_points) else None
    problems: list[str] = []
    at = inputs.evaluated_at
    live_terms = broker_terms_fingerprint(
        broker, account.get("currency"), (account.get("unit") or {}).get("kind"), ins
    )
    evidence = assess_component(
        terms.component("commission", broker),
        "commission",
        at,
        broker,
        live_terms=live_terms,
        contract_size=ins.get("contract_size"),
    )
    if evidence["usable"]:
        rate = evidence["conversion"]["usc_per_lot_round_trip"]
        commission = {
            "status": "verified",
            "per_lot_round_trip": rate,
            "currency": currency,
            "source": evidence["record"]["source_reference"],
            "evidence": evidence,
            "reason_code": None,
            "cause": None,
            "treatment": "verified evidence converted to USC per lot round trip: added to the "
            "loss, deducted from the reward and included in position sizing",
        }
    else:
        rate = None
        commission = {
            "status": "unverified",
            "per_lot_round_trip": None,
            "currency": currency,
            "source": None,
            "evidence": evidence,
            "reason_code": f"COST_COMMISSION_{evidence['status']}",
            "cause": "cost_evidence",
            "treatment": "no current verified commission evidence: the MT5 symbol "
            "specification has no rate, and historical zero-commission deals are evidence "
            "about past trades, not a rate",
        }
        problems.append(f"commission not verified ({evidence['reason']})")
    swap = _swap_cost(inputs, ins, buy)
    if swap["status"] != "established":
        problems.append(swap["reason"])
    slip = assess_component(
        terms.component("slippage", broker),
        "slippage",
        at,
        broker,
        ins.get("digits"),
        live_terms=live_terms,
    )
    bound = slip["conversion"]["points_per_side"] if slip["usable"] else None
    if bound is None:
        slippage = {
            "status": "unmodelled",
            "bound_points_per_side": None,
            "per_lot": None,
            "source": None,
            "evidence": slip,
            "reason_code": f"COST_SLIPPAGE_{slip['status']}",
            "cause": "cost_evidence",
            "treatment": "unmodelled: no current verified estimate or bound is available, "
            "and it is not treated as zero -- the net 1:2 requirement and the 0.5% limit "
            "cannot be established",
        }
        problems.append(f"slippage unmodelled ({slip['reason']})")
    else:
        slippage = {
            "status": "bounded",
            "bound_points_per_side": bound,
            "per_lot": round(2 * bound * point_value, 6),
            "source": slip["record"]["source_reference"],
            "evidence": slip,
            "reason_code": None,
            "cause": None,
            "treatment": "verified bound applied adversely to the entry and the exit",
        }
    established = not problems
    components = {
        "commission": rate if rate is not None else None,
        "swap": swap["cost_per_lot"] if swap["status"] == "established" else None,
        "slippage": slippage["per_lot"],
    }
    cost = sum(components.values()) if established else None
    # Phase 7: every cost is >= 0, so the sum of the *established* components is a lower bound
    # of the total (a missing component is never zero -- it only cannot raise the bound).
    lower_bound = math.fsum(v for v in components.values() if v is not None)
    codes = [
        code
        for code in (commission["reason_code"], swap.get("reason_code"), slippage["reason_code"])
        if code
    ]
    view = {
        "status": "established" if established else "unverified",
        "terms": {
            "version": cost_terms_version(terms),
            "configured": terms.configured,
            "max_age_days": COST_TERMS_MAX_AGE.days,
            "holding": swap.get("holding"),
            "live_broker_terms_fingerprint": live_terms,
            "source": dict(inputs.cost_source) if inputs.cost_source else None,
        },
        "per_lot_total": round(cost, 6) if cost is not None else None,
        "per_lot_lower_bound": round(lower_bound, 6),
        "reason_codes": codes,
        "spread": {
            "points": spread_points,
            "per_lot": round(spread_per_lot, 4) if spread_per_lot is not None else None,
            "treatment": "included once: entry at the executable side, exits at the trigger side",
        },
        "commission": commission,
        "swap": swap,
        "slippage": slippage,
        "assumptions": [
            "spread included once in the price distances (not added again)",
            f"commission: {commission['status']}"
            + (
                f" ({rate:g} {currency}/lot round trip, {commission['source']})"
                if rate is not None
                else ""
            ),
            f"swap: {swap['summary']}",
            f"slippage: {slippage['status']}"
            + (f" ({bound:g} points per side, {slippage['source']})" if bound is not None else ""),
        ],
    }
    return {
        "established": established,
        "problems": problems,
        "cost_per_lot": cost,
        "lower_bound_per_lot": lower_bound,
        "components": components,
        "codes": codes,
        "view": view,
    }


def _net_gate(
    inputs: RiskInputs,
    r: _Result,
    account: dict[str, Any],
    trade: dict[str, Any],
    money: dict[str, Any],
    costs: dict[str, Any],
) -> None:
    """The mandatory ``costs`` gate: net reward:risk >= 1:2 with every applicable cost
    established (commission, swap and slippage). Anything not established -> unverified."""
    policy = inputs.policy
    net: dict[str, Any] = {
        "status": "unverified",
        "value": None,
        "assumptions": costs["view"]["assumptions"],
    }
    r.data["net_reward_risk"] = net
    price_reward, price_loss = money["price_reward"], money["price_loss"]
    lower = costs["lower_bound_per_lot"]
    bound_risk = price_loss + lower
    bound = (price_reward - lower) / bound_risk if bound_risk > 0 else None
    cost_for_impact = costs["cost_per_lot"] if costs["established"] else lower
    r.data["cost_impact"] = {
        "basis": "per 1.0 lot, account currency",
        "established": costs["established"],
        "gross_reward_risk": round(trade["gross_reward_risk"], 3),
        "price_reward_per_lot": round(price_reward, 6),
        "price_risk_per_lot": round(price_loss, 6),
        "cost_per_lot": round(costs["cost_per_lot"], 6) if costs["established"] else None,
        "cost_per_lot_lower_bound": round(lower, 6),
        "net_reward_risk": None,
        "net_reward_risk_upper_bound": round(bound, 3) if bound is not None else None,
        "cost_share_of_risk_pct": round(cost_for_impact / price_loss * 100, 3)
        if price_loss > 0
        else None,
        "reward_reduction_pct": round(cost_for_impact / price_reward * 100, 3)
        if price_reward > 0
        else None,
        "share_is_lower_bound": not costs["established"],
        "components": {
            "spread": {
                "status": "included_in_prices",
                "per_lot": costs["view"]["spread"]["per_lot"],
            },
            "commission": {
                "status": costs["view"]["commission"]["status"],
                "per_lot": costs["components"]["commission"],
                "reason_code": costs["view"]["commission"]["reason_code"],
                "cause": costs["view"]["commission"]["cause"],
            },
            "swap": {
                "status": costs["view"]["swap"]["status"],
                "per_lot": costs["components"]["swap"],
                "reason_code": costs["view"]["swap"].get("reason_code"),
                "cause": costs["view"]["swap"].get("cause"),
            },
            "slippage": {
                "status": costs["view"]["slippage"]["status"],
                "per_lot": costs["components"]["slippage"],
                "reason_code": costs["view"]["slippage"]["reason_code"],
                "cause": costs["view"]["slippage"]["cause"],
            },
        },
        "reason_codes": costs["codes"],
    }
    if not costs["established"]:
        upper = round(bound, 3) if bound is not None else None
        if bound is None or bound < policy.min_reward_risk - 1e-12:
            # Costs are >= 0: the missing ones can only lower the ratio further, so a breach on
            # the established costs alone is certain (not dependent on the missing evidence).
            r.check(
                "costs",
                "net_reward_risk_bound",
                "failed",
                f"net reward:risk is at most {upper} on the established costs "
                f"alone ({lower:.4f} per lot), below the minimum {policy.min_reward_risk:g}; "
                "the missing costs can only lower it",
            )
            return
        r.check(
            "costs",
            "net_reward_risk",
            "unverified",
            "net reward:risk unverified (" + "; ".join(costs["problems"]) + "); the gross ratio "
            f"{trade['gross_reward_risk']:.2f} does not establish the 1:2 net requirement",
        )
        return
    cost = costs["cost_per_lot"]
    net_reward, net_risk = money["price_reward"] - cost, money["price_loss"] + cost
    value = net_reward / net_risk if net_risk > 0 else None
    net.update(
        status="estimated",
        value=round(value, 3) if value is not None else None,
        cost_per_lot=round(cost, 6),
        net_reward_per_lot=round(net_reward, 6),
        net_risk_per_lot=round(net_risk, 6),
    )
    r.data["cost_impact"]["net_reward_risk"] = net["value"]
    if value is None or value < policy.min_reward_risk - 1e-12:
        r.check(
            "costs",
            "net_reward_risk",
            "failed",
            f"estimated net reward:risk {net['value']} is below the minimum "
            f"{policy.min_reward_risk:g} after commission, swap and slippage bound",
            category="COST_LIMIT",
        )
        return
    r.check(
        "costs",
        "net_reward_risk",
        "passed",
        f"estimated net reward:risk {value:.2f} >= {policy.min_reward_risk:g} after commission, "
        "swap and the slippage bound (spread in the price distances)",
    )


def _swap_cost(inputs: RiskInputs, ins: dict[str, Any], buy: bool) -> dict[str, Any]:
    """Swap cost per lot for the trade's direction: live MT5 rate x the broker rollover charges
    inside the APPROVED holding window for the timeframe (``johanna.cost_evidence``)."""
    swap = ins["swap"]
    mode, rate = swap.get("swap_mode"), swap.get("swap_long" if buy else "swap_short")
    triple = swap.get("swap_rollover3days")
    holding = assess_holding(
        inputs.costs.holding.get(inputs.timeframe), inputs.timeframe, inputs.evaluated_at
    )
    base = {
        "mode": mode,
        "direction_rate": rate,
        "long_rate": swap.get("swap_long"),
        "short_rate": swap.get("swap_short"),
        "triple_swap_day": triple,
        "rate_source": "live MT5 symbol specification",
        "holding": holding,
        "cost_per_lot": None,
    }

    def unverified(reason: str, code: str, cause: str) -> dict[str, Any]:
        # ``cause`` separates missing broker data (U2: rate, mode, triple day) from a missing
        # approved holding assumption (U3: cost evidence) and a calculation that cannot be done
        return {
            **base,
            "status": "unverified",
            "reason": reason,
            "reason_code": code,
            "cause": cause,
            "summary": f"unverified ({reason})",
        }

    if mode == "disabled":
        return {
            **base,
            "status": "established",
            "cost_per_lot": 0.0,
            "reason": None,
            "summary": "disabled for this symbol (0)",
        }
    if not _finite(rate):
        return unverified(
            "swap rate for this direction not verified", "COST_SWAP_RATE_UNVERIFIED", "broker_data"
        )
    if mode == "points":
        per_rollover = rate * ins["point"] / ins["tick_size"] * ins["tick_value_loss"]
    elif mode == "deposit_currency":
        per_rollover = rate
    else:
        return unverified(
            f"swap mode {mode!r} cannot be converted to the account currency",
            "COST_SWAP_MODE_UNCONVERTIBLE",
            "broker_data",
        )
    base["per_rollover_per_lot"] = round(per_rollover, 6)
    if per_rollover >= 0:
        # A swap credit is never counted in the trade's favour (conservative).
        return {
            **base,
            "status": "established",
            "cost_per_lot": 0.0,
            "reason": None,
            "summary": f"{'credit' if per_rollover > 0 else 'zero'} for this direction "
            "(not counted in favour)",
        }
    if not holding["usable"]:
        return unverified(
            f"holding period not approved: {holding['reason']}",
            "COST_SWAP_HOLDING_NOT_APPROVED",
            "cost_evidence",
        )
    if triple not in WEEKDAYS[:5]:
        return unverified(
            "triple-swap day not verified", "COST_SWAP_TRIPLE_DAY_UNVERIFIED", "broker_data"
        )
    # H-2: the proposal may be entered until it expires (next candle close) and then held up
    # to max_hours, so every rollover from now to expiry + max_hours is counted.
    as_of = _parse(((inputs.analysis or {}).get("result") or {}).get("as_of_utc"))
    seconds = _TIMEFRAME_SECONDS.get(inputs.timeframe)
    if as_of is None or seconds is None:
        return unverified(
            "entry validity (candle as-of time) not established",
            "COST_SWAP_ENTRY_VALIDITY_UNKNOWN",
            "calculation",
        )
    entry_valid_until = as_of + timedelta(seconds=seconds)
    try:
        start, end = holding_window(inputs.evaluated_at, entry_valid_until, holding["max_hours"])
        schedule = rollover_charges(start, end, WEEKDAYS.index(triple))
    except ValueError as exc:
        return unverified(
            f"rollover schedule not established ({exc})",
            "COST_SWAP_SCHEDULE_UNKNOWN",
            "calculation",
        )
    base["entry_valid_until_utc"] = _iso(entry_valid_until)
    units = schedule["units"]
    cost = -per_rollover * units
    return {
        **base,
        "status": "established",
        "cost_per_lot": round(cost, 6),
        "charge_units": units,
        "rollovers": schedule,
        "reason": None,
        "summary": f"{len(schedule['events'])} rollover(s) from now to entry expiry + "
        f"{holding['max_hours']:g} h ({holding['policy_version']}) = {units} charge(s) incl. "
        f"triple on {triple}: "
        f"{cost:.4f} per lot; holiday adjustments not modelled",
    }


def _broker(
    r: _Result, account: dict[str, Any], ins: dict[str, Any], trade: dict[str, Any]
) -> None:
    buy = trade["side"] == "buy"
    mode = ins["trade_mode"]
    allowed = mode == "full" or (mode == "long_only" and buy) or (mode == "short_only" and not buy)
    r.check(
        "broker",
        "symbol_trade_mode",
        "passed" if allowed else "failed",
        f"symbol trade permission is {mode}",
    )
    if account.get("trade_allowed") is not True:
        r.check(
            "broker", "account_trading", "failed", "account trading is not allowed by the broker"
        )
    else:
        r.check("broker", "account_trading", "passed", "account trading allowed (manual trade)")
    r.check(
        "broker",
        "execution_mode",
        "passed" if ins["execution_mode"] in ("market", "instant") else "failed",
        f"execution mode {ins['execution_mode']} for a market proposal",
    )
    point = ins["point"]
    trigger = ins["bid"] if buy else ins["ask"]
    stop_gap = (trigger - trade["stop_loss"]) if buy else (trade["stop_loss"] - trigger)
    target_gap = (trade["take_profit"] - trigger) if buy else (trigger - trade["take_profit"])
    minimum = max(ins["stops_level"], ins["freeze_level"]) * point
    if min(stop_gap, target_gap) < minimum - 1e-12:
        r.check(
            "broker",
            "stops_level",
            "failed",
            f"stop-loss/take-profit closer than the broker's stops/freeze level ({minimum} price)",
        )
    else:
        r.check(
            "broker",
            "stops_level",
            "passed",
            f"SL {stop_gap / point:.0f} and TP {target_gap / point:.0f} points "
            "from the trigger price "
            f"(stops level {ins['stops_level']}, freeze level {ins['freeze_level']} points)",
        )
    if ins["stops_level"] == 0:
        r.warnings.append(
            "stops level 0 does not guarantee every price is accepted; the broker can still "
            "reject or adjust levels at execution"
        )
    tick = ins["tick_size"]
    aligned = all(
        abs(price / tick - round(price / tick)) < 1e-6
        for price in (trade["entry"], trade["stop_loss"], trade["take_profit"])
    )
    r.check(
        "broker",
        "price_precision",
        "passed" if aligned else "failed",
        f"prices on the {tick} tick grid and {ins['digits']} digits",
    )
    if ins.get("filling_modes") is not None:
        r.warnings.append(
            f"filling modes allowed by the broker: {', '.join(ins['filling_modes']) or 'none'}"
        )


# ====================================================================== stage 2
def finalise(
    plan: dict[str, Any],
    calculations: Sequence[Mapping[str, Any]] | None,
    calc_error: str | None = None,
) -> dict[str, Any]:
    """Reconcile MT5's calculator answers and return the final JSON-safe result."""
    r: _Result = plan["result"]
    if not plan["calc_requests"]:
        return _clean(r.done())
    ctx = plan["context"]
    policy: RiskPolicy = ctx["policy"]
    account, ins, trade, sizing = ctx["account"], ctx["instrument"], ctx["trade"], ctx["sizing"]
    currency = account["currency"]
    if calculations is None or len(calculations) != len(plan["calc_requests"]):
        reason = f"MT5 calculators unavailable ({calc_error or 'no answer'})"
        r.check("per_trade_risk", "mt5_profit_calculator", "unverified", reason)
        r.check("margin", "mt5_margin_calculator", "unverified", reason)
        return _clean(r.done())
    if plan.get("mode") == "bounds":
        _finalise_bounds(r, account, ins, trade, sizing, ctx["bounds"], calculations, policy)
        if getattr(r, "manual", False):
            _manual_drawdown(r, account, ctx)
        return _clean(r.done())
    profit_sl, profit_tp, margin = calculations
    volume = sizing["volume"]
    expected_loss = volume * sizing["loss_per_lot"]["tick_value_method"]
    expected_reward = volume * sizing["reward_per_lot"]["tick_value_method"]
    if "value" not in profit_sl or "value" not in profit_tp:
        r.check(
            "per_trade_risk", "mt5_profit_calculator", "unverified", "MT5 profit calculator failed"
        )
    else:
        calc_loss, calc_reward = -profit_sl["value"], profit_tp["value"]
        r.data["sizing"]["mt5_calculator"] = {
            "loss_at_stop": round(calc_loss, 4),
            "reward_at_target": round(calc_reward, 4),
        }
        slack = _calculator_slack(account)
        agree = _close(calc_loss, expected_loss, policy.calc_tolerance, slack) and _close(
            calc_reward, expected_reward, policy.calc_tolerance, slack
        )
        # M3: a disagreement means the money at risk cannot be established (unverified)
        r.check(
            "per_trade_risk",
            "mt5_profit_calculator",
            "passed" if agree else "unverified",
            f"MT5 calculator loss {calc_loss:.2f} / reward {calc_reward:.2f} vs tick-value "
            f"{expected_loss:.2f} / {expected_reward:.2f} {currency}",
        )
        if agree:
            _final_budget(r, account, ctx, calc_loss)
    _margin(r, account, ins, trade, volume, margin, policy)
    if getattr(r, "manual", False):
        _manual_drawdown(r, account, ctx)
    return _clean(r.done())


def _scratch() -> _Result:
    """A detached result holding only the margin area (bounds-mode margin evaluations)."""
    scratch = _Result.__new__(_Result)
    scratch.rejections, scratch.unverified, scratch.warnings = [], [], []
    scratch.data = {
        "validations": {"margin": {"status": "not_evaluated", "checks": []}},
        "blocked_checks": [],
        "margin": None,
    }
    return scratch


def _finalise_bounds(
    r: _Result,
    account: dict[str, Any],
    ins: dict[str, Any],
    trade: dict[str, Any],
    sizing: dict[str, Any],
    bounds: Mapping[str, float],
    calculations: Sequence[Mapping[str, Any]],
    policy: RiskPolicy,
) -> None:
    """Phase 7 bounds mode (costs not established): the cost-independent checks.

    - MT5 profit calculator at the broker minimum volume vs the tick-value method (a
      disagreement is an independent UNVERIFIED: the money at risk is not established);
    - margin at the minimum volume: a free-margin or margin-level failure there holds at every
      volume (rejection); margin at the price-risk-only maximum volume (an upper bound of any
      cost-inclusive volume): a pass there holds at every volume (passed); otherwise the margin
      result depends on the cost-inclusive volume (blocked by costs).
    The final-budget and final daily checks need the cost-inclusive loss: blocked by costs."""
    currency = account["currency"]
    low, high = bounds["low"], bounds["high"]
    profit_sl, profit_tp, margin_low, margin_high = calculations
    expected_loss = low * sizing["loss_per_lot"]["tick_value_method"]
    expected_reward = low * sizing["reward_per_lot"]["tick_value_method"]
    if "value" not in profit_sl or "value" not in profit_tp:
        r.check(
            "per_trade_risk", "mt5_profit_calculator", "unverified", "MT5 profit calculator failed"
        )
    else:
        calc_loss, calc_reward = -profit_sl["value"], profit_tp["value"]
        slack = _calculator_slack(account)
        agree = _close(calc_loss, expected_loss, policy.calc_tolerance, slack) and _close(
            calc_reward, expected_reward, policy.calc_tolerance, slack
        )
        r.data["sizing"]["mt5_calculator"] = {
            "volume": low,
            "basis": "broker minimum volume (costs not established: bounds check)",
            "loss_at_stop": round(calc_loss, 4),
            "reward_at_target": round(calc_reward, 4),
        }
        r.check(
            "per_trade_risk",
            "mt5_profit_calculator",
            "passed" if agree else "unverified",
            f"at the minimum volume {low}: MT5 calculator loss {calc_loss:.2f} / reward "
            f"{calc_reward:.2f} vs tick-value {expected_loss:.2f} / {expected_reward:.2f} "
            f"{currency}",
        )
    r.check(
        "per_trade_risk",
        "final_budget",
        "unverified",
        "final cost-inclusive loss not computable (transaction costs not established)",
        blocked_by="costs",
    )
    floor = _scratch()  # the minimum-volume margin evaluation
    _margin(floor, account, ins, trade, low, margin_low, policy)
    low_view = floor.data["margin"]
    failed = [c for c in floor.data["validations"]["margin"]["checks"] if c["outcome"] == "failed"]
    unverified = [
        c for c in floor.data["validations"]["margin"]["checks"] if c["outcome"] == "unverified"
    ]
    view = {
        "mode": "bounds",
        "basis": "costs not established: margin evaluated at the broker minimum volume and at "
        "the price-risk-only maximum volume (costs can only lower the volume)",
        "at_minimum_volume": {"volume": low, **(low_view or {})},
        "at_maximum_volume": None,
    }
    if failed or unverified:
        for c in floor.data["validations"]["margin"]["checks"]:
            if c["outcome"] == "passed":
                continue
            r.check(
                "margin",
                c["id"],
                c["outcome"],
                f"at the minimum volume {low}: {c['detail']}"
                + (" -- fails at every possible volume" if c["outcome"] == "failed" else ""),
            )
        r.data["margin"] = view
        return
    ceiling = _scratch()
    _margin(ceiling, account, ins, trade, high, margin_high, policy)
    view["at_maximum_volume"] = {"volume": high, **(ceiling.data["margin"] or {})}
    r.data["margin"] = view
    if ceiling.data["validations"]["margin"]["status"] == "passed":
        r.check(
            "margin",
            "margin_reconciliation",
            "passed",
            "MT5 margin calculator agrees with the formula at both volume bounds",
        )
        r.check(
            "margin",
            "free_margin",
            "passed",
            f"free margin and margin level pass at the maximum possible volume {high} "
            f"(free margin after {view['at_maximum_volume'].get('free_margin_after')} "
            f"{currency}): they pass at any cost-inclusive volume",
        )
        return
    ceiling_checks = ceiling.data["validations"]["margin"]["checks"]
    calc_problems = [
        c
        for c in ceiling_checks
        if c["outcome"] != "passed"
        and c["id"] in ("mt5_margin_calculator", "margin_reconciliation")
    ]
    if calc_problems:
        # review L3: a calculator failure at the maximum volume is an independent calculation
        # problem, never presented as a check that merely depends on costs
        for c in calc_problems:
            r.check(
                "margin",
                c["id"],
                "unverified",
                f"at the price-risk-only maximum volume {high}: {c['detail']}",
            )
        return
    r.check(
        "margin",
        "free_margin",
        "unverified",
        f"margin passes at the minimum volume {low} but not at the price-risk-only maximum "
        f"{high}: the result depends on the cost-inclusive volume",
        blocked_by="costs",
    )


def _final_budget(
    r: _Result, account: dict[str, Any], ctx: Mapping[str, Any], calc_loss: float
) -> None:
    """M1: the reconciliation tolerance compares two calculations; it never permits a loss
    above the budget. The final loss is the larger of MT5's loss at the stop-loss and
    Johanna's price-loss estimate for the final volume, plus the verified costs, checked again
    against the original per-trade budget and the daily limit."""
    sizing, daily = ctx["sizing"], ctx["daily"]
    volume, currency = sizing["volume"], account["currency"]
    estimate = volume * sizing["price_loss_per_lot_raw"]
    price_loss = max(calc_loss, estimate)
    final = price_loss + volume * sizing["cost_per_lot_raw"]
    budget = sizing["budget_raw"]
    r.data["sizing"].update(
        final_loss=round(final, 4),
        final_loss_percent_of_equity=round(final / account["equity"] * 100, 4),
        final_loss_basis="larger of the MT5 calculator loss and Johanna's estimate, plus "
        "verified costs",
    )
    if final > budget * (1 + 1e-12):
        r.check(
            "per_trade_risk",
            "final_budget",
            "failed",
            f"final loss {final:.4f} {currency} (MT5 {calc_loss:.4f}, estimate {estimate:.4f}, "
            f"plus costs) exceeds the risk budget {budget:.4f}",
        )
        return
    r.check(
        "per_trade_risk",
        "final_budget",
        "passed",
        f"final loss {final:.4f} {currency} <= risk budget {budget:.4f} (larger of MT5 "
        f"{calc_loss:.4f} and estimate {estimate:.4f}, plus costs)",
    )
    if daily.get("status") == "verified":
        total = daily["_used"] + final
        if total > daily["_limit"] * (1 + 1e-12):
            r.check(
                "daily_risk",
                "final_limit",
                "failed",
                f"daily risk {total:.4f} with the final loss would exceed the limit "
                f"{daily['_limit']:.4f} {currency}",
            )
            return
        r.check(
            "daily_risk",
            "final_limit",
            "passed",
            f"used {daily['_used']:.4f} + final {final:.4f} <= limit {daily['_limit']:.4f} "
            f"{currency}",
        )


def _margin(
    r: _Result,
    account: dict[str, Any],
    ins: dict[str, Any],
    trade: dict[str, Any],
    volume: float,
    margin: Mapping[str, Any],
    policy: RiskPolicy,
) -> None:
    unit = account["unit"]
    factor = 100.0 if unit.get("kind") == "cent" else 1.0
    major = unit.get("major")
    buy = trade["side"] == "buy"
    price = ins["ask"] if buy else ins["bid"]
    if ins["currency_margin"] == major:
        rate = factor
    elif ins["currency_margin"] == ins["currency_base"] and ins["currency_profit"] == major:
        rate = price * factor
    else:
        rate = None
    formula = (
        ins["contract_size"] * volume * rate / account["leverage"] if rate is not None else None
    )
    view = {
        "mt5_calculator": None,
        "formula": round(formula, 4) if formula is not None else None,
        "formula_basis": "contract size x volume x margin-currency rate / account leverage",
        "estimated": None,
        "free_margin_before": account["margin_free"],
        "free_margin_after": None,
        "margin_level_after_percent": None,
        # Phase 7: the account baseline (for simultaneous allocation across proposals)
        "margin_used_before": account["margin"],
        "equity": account["equity"],
        "margin_call_percent": account.get("margin_so_call")
        if account.get("margin_so_mode") == "percent"
        else None,
    }
    r.data["margin"] = view
    if "value" not in margin:
        r.check(
            "margin",
            "mt5_margin_calculator",
            "unverified",
            f"MT5 margin calculator failed: {margin.get('error')}",
        )
        return
    view["mt5_calculator"] = round(margin["value"], 4)
    slack = _calculator_slack(account)
    if formula is None or not _close(margin["value"], formula, policy.calc_tolerance, slack):
        r.check(
            "margin",
            "margin_reconciliation",
            "unverified",
            f"MT5 margin {margin['value']:.4f} could not be reconciled with the formula "
            f"({formula if formula is None else round(formula, 4)})",
        )
        return
    estimated = max(margin["value"], formula)
    free_after = account["margin_free"] - estimated
    used_after = account["margin"] + estimated
    level_after = account["equity"] / used_after * 100 if used_after > 0 else None
    view.update(
        estimated=round(estimated, 4),
        free_margin_after=round(free_after, 2),
        margin_level_after_percent=round(level_after, 1) if level_after is not None else None,
    )
    r.check(
        "margin", "margin_reconciliation", "passed", "MT5 margin calculator agrees with the formula"
    )
    if free_after <= 0:
        r.check("margin", "free_margin", "failed", "insufficient free margin for this volume")
        return
    call = account.get("margin_so_call")
    if (
        account.get("margin_so_mode") == "percent"
        and _finite(call)
        and level_after is not None
        and level_after <= call
    ):
        r.check(
            "margin",
            "margin_level",
            "failed",
            f"margin level after the trade {level_after:.0f}% would be at or below "
            f"the margin call {call:g}%",
        )
        return
    r.check(
        "margin",
        "free_margin",
        "passed",
        f"free margin after {free_after:.2f} {account['currency']}"
        + (f"; margin level {level_after:.0f}%" if level_after is not None else ""),
    )


# ====================================================================== stage 3
ALLOCATION_OUTCOMES = ("allocated", "rejected", "unverified")


def apply_allocation(result: Mapping[str, Any], verdict: Mapping[str, Any]) -> dict[str, Any]:
    """Phase 7 stage 3: apply a simultaneous-allocation verdict (``johanna.risk_allocation``)
    to a finished result. **Lower-only**: an allocation can turn an approval into REJECTED or
    UNVERIFIED, never raise any status. Returns a new result (the input is not modified)."""
    outcome = verdict.get("outcome")
    if outcome not in ALLOCATION_OUTCOMES:
        raise ValueError(f"unknown allocation outcome {outcome!r}")
    out: dict[str, Any] = json.loads(json.dumps(result))
    detail = str(verdict.get("reason") or outcome)
    check_id = str(verdict.get("check") or "simultaneous_allocation")
    category = verdict.get("category") or "ALLOCATION"
    if category not in CATEGORIES:
        raise ValueError(f"unknown category {category!r}")
    entry_outcome = {"allocated": "passed", "rejected": "failed", "unverified": "unverified"}[
        outcome
    ]
    out["validations"]["allocation"] = {
        "status": entry_outcome,
        "checks": [
            {"id": check_id, "outcome": entry_outcome, "detail": detail, "category": category}
        ],
    }
    reason = {"area": "allocation", "id": check_id, "reason": detail, "category": category}
    if outcome == "rejected":
        out["rejection_reasons"].append(reason)
    elif outcome == "unverified":
        out["unverified"].append(reason)
    out["allocation"] = {k: v for k, v in verdict.items() if k != "reason"} | {"reason": detail}
    before = out.get("status")
    if out["rejection_reasons"]:
        out["status"] = REJECTED
    elif out["unverified"] and before == APPROVED:
        out["status"] = UNVERIFIED
    out["categories"] = categories_of(out)
    return out


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    """Drop private working values (``_``-prefixed keys) so the result is JSON-safe."""
    daily = data.get("daily_risk")
    if isinstance(daily, dict):
        for key in [k for k in daily if k.startswith("_")]:
            del daily[key]
    return data
