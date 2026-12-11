"""Reproducible replay experiment configuration.

Everything that can change a replay result is in the configuration and therefore in its
fingerprint: symbol, timeframe, period, strategy version and parameters, instrument and cost
assumptions, the (read-only) Phase 4 policy values and the simulation rules.

Cost assumptions are **experiment assumptions, never production evidence**. Every component
defaults to ``None`` = unknown, and unknown is never treated as zero: a replay with any unknown
component is labelled gross-only / cost-incomplete and reports no net results.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Any

from johanna.intelligence.analysis.decision import DECISION_VERSION
from johanna.intelligence.analysis.features import DEFAULT_DECISION_PARAMETERS, DecisionParameters
from johanna.research.replay.dataset import REPLAY_TIMEFRAMES, parse_utc
from johanna.risk.risk_engine import RISK_ENGINE_VERSION, RISK_POLICY

# 2: strict period boundaries -- a run never reads candles closing after ``end_utc``; trades
#    still open there are ``unresolved`` (censored), never completed (2026-11-20 hardening).
REPLAY_VERSION = 2
SUPPORTED_SYMBOLS = ("EURUSD", "GBPUSD", "USDJPY")


@dataclass(frozen=True)
class EvaluationProtocol:
    """The pre-registered TC-I2 protocol (``docs/JOHANNA_BASELINE_EVALUATION_PROTOCOL.md``).

    Boundaries are decision times (candle closes), start inclusive, end exclusive. Reporting
    rules only: the 30-trade minimum is not a significance test, and nothing here is ever
    tuned to improve results.
    """

    data_from_utc: str = "2016-01-01T00:00:00Z"
    development: tuple[str, str] = ("2019-01-01T00:00:00Z", "2023-09-01T00:00:00Z")
    out_of_sample: tuple[str, str] = ("2023-09-01T00:00:00Z", "2026-11-01T00:00:00Z")
    min_completed_trades_for_statistics: int = 30
    unexplained_gap_flag_share: float = 0.05

    def period(self, role: str) -> tuple[str, str]:
        if role == "development":
            return self.development
        if role == "out_of_sample":
            return self.out_of_sample
        raise ValueError(f"no registered period for role {role!r}")

    def describe(self) -> dict[str, Any]:
        return asdict(self)


FROZEN_PROTOCOL = EvaluationProtocol()


@dataclass(frozen=True)
class InstrumentAssumptions:
    """Price scale used to round levels like Phase 4 (tick size) -- an explicit assumption,
    not broker evidence. ``broker_symbol`` is a label only."""

    broker_symbol: str
    digits: int
    tick_size: float

    @property
    def point(self) -> float:
        return 10.0**-self.digits


# Price scales of the analysed cent symbols (5-digit EUR/GBP, 3-digit JPY), as an assumption.
DEFAULT_INSTRUMENTS = {
    "EURUSD": InstrumentAssumptions("EURUSDc", 5, 0.00001),
    "GBPUSD": InstrumentAssumptions("GBPUSDc", 5, 0.00001),
    "USDJPY": InstrumentAssumptions("USDJPYc", 3, 0.001),
}


@dataclass(frozen=True)
class CostAssumptions:
    """Per-trade costs in **price units** (None = unknown; never zero by default).

    ``spread``: ask - bid added to the bid bars (entry for BUY, exits for SELL).
    ``commission_round_trip``: commission per trade expressed as a price distance.
    ``slippage_per_side``: adverse price slippage at entry and at exit.
    ``swap_per_rollover``: cost per rollover charge unit as a price distance (credits are never
    counted in the trade's favour); rollovers are counted with the production schedule.
    ``triple_swap_weekday``: 0=Monday ... 4=Friday (needed when ``swap_per_rollover`` is set).
    """

    spread: float | None = None
    commission_round_trip: float | None = None
    slippage_per_side: float | None = None
    swap_per_rollover: float | None = None
    triple_swap_weekday: int | None = None
    source: str = "unspecified experiment assumption (not production evidence)"

    def complete(self) -> bool:
        return None not in (
            self.spread,
            self.commission_round_trip,
            self.slippage_per_side,
            self.swap_per_rollover,
            self.triple_swap_weekday,
        )

    def unknown(self) -> list[str]:
        names = ("spread", "commission_round_trip", "slippage_per_side", "swap_per_rollover")
        missing = [n for n in names if getattr(self, n) is None]
        if self.swap_per_rollover is not None and self.triple_swap_weekday is None:
            missing.append("triple_swap_weekday")
        return missing


NEXT_CANDLE_OPEN = "next_candle_open"
# Pre-registered entry/stop variant (owner 2026-12-11): when the market entry gives less than
# the policy's minimum reward:risk, a limit order waits at the price where the setup's own stop
# and target give exactly that minimum (2:1); it is cancelled after ``entry_expiry_candles``.
LIMIT_AT_MIN_REWARD_RISK = "limit_at_min_reward_risk"
ENTRY_MODES = (NEXT_CANDLE_OPEN, LIMIT_AT_MIN_REWARD_RISK)


@dataclass(frozen=True)
class SimulationAssumptions:
    entry: str = NEXT_CANDLE_OPEN  # the first price available after the decision candle
    intrabar: str = "conservative_stop_first"  # stop and target in one candle -> stop, flagged
    max_holding_candles: int | None = None  # None: hold until stop/target or the data end
    allow_overlap: bool = False  # one simulated position per symbol/timeframe at a time
    entry_expiry_candles: int | None = None  # limit entry only: candles the order may wait
    min_stop_atr: float | None = None  # reject when |entry - stop| < this x ATR14 (None: off)

    def describe(self) -> dict[str, Any]:
        """The fingerprint input. The variant fields appear only when set, so configurations
        registered before they existed keep their exact description."""
        data = asdict(self)
        for name in ("entry_expiry_candles", "min_stop_atr"):
            if data[name] is None:
                del data[name]
        return data


@dataclass(frozen=True)
class ExperimentConfig:
    symbol: str
    timeframe: str
    start_utc: str | None = None  # decisions at candle closes >= start (inclusive)
    end_utc: str | None = None  # decisions at candle closes < end (exclusive)
    strategy_id: str = "trend_continuation"
    parameters: DecisionParameters = DEFAULT_DECISION_PARAMETERS
    instrument: InstrumentAssumptions | None = None
    costs: CostAssumptions = field(default_factory=CostAssumptions)
    simulation: SimulationAssumptions = field(default_factory=SimulationAssumptions)
    label: str = ""

    def __post_init__(self) -> None:
        if self.symbol not in SUPPORTED_SYMBOLS:
            raise ValueError(f"symbol must be one of {SUPPORTED_SYMBOLS}")
        if self.timeframe not in REPLAY_TIMEFRAMES:
            raise ValueError(f"timeframe must be one of {tuple(REPLAY_TIMEFRAMES)}")
        if self.strategy_id != "trend_continuation":
            raise ValueError("only the existing trend_continuation strategy is replayable")
        sim = self.simulation
        if sim.entry not in ENTRY_MODES:
            raise ValueError(f"entry must be one of {ENTRY_MODES}")
        expiry = sim.entry_expiry_candles
        if sim.entry == LIMIT_AT_MIN_REWARD_RISK:
            if isinstance(expiry, bool) or not isinstance(expiry, int) or expiry < 1:
                raise ValueError("a limit entry needs entry_expiry_candles >= 1")
        elif expiry is not None:
            raise ValueError("entry_expiry_candles applies to the limit entry only")
        floor = sim.min_stop_atr
        if floor is not None and (
            isinstance(floor, bool)
            or not isinstance(floor, int | float)
            or not math.isfinite(floor)
            or floor <= 0
        ):
            raise ValueError("min_stop_atr must be a positive number or None")
        if self.simulation.intrabar != "conservative_stop_first":
            raise ValueError("only the conservative intrabar rule is supported")
        bounds = []
        for name in ("start_utc", "end_utc"):
            value = getattr(self, name)
            if value is None:
                bounds.append(None)
                continue
            moment = parse_utc(value)
            if moment is None:
                raise ValueError(f"{name} must be an ISO-8601 UTC time ending in Z")
            if moment.timestamp() % REPLAY_TIMEFRAMES[self.timeframe]:
                raise ValueError(f"{name} must fall on a {self.timeframe} candle boundary")
            bounds.append(moment)
        if None not in bounds and bounds[0] >= bounds[1]:
            raise ValueError("start_utc must be before end_utc")
        hold = self.simulation.max_holding_candles
        if hold is not None and (isinstance(hold, bool) or not isinstance(hold, int) or hold < 1):
            raise ValueError("max_holding_candles must be a positive integer or None")

    def resolved_instrument(self) -> InstrumentAssumptions:
        return self.instrument or DEFAULT_INSTRUMENTS[self.symbol]

    def describe(self) -> dict[str, Any]:
        """Canonical, JSON-safe description (the fingerprint input)."""
        return {
            "replay_version": REPLAY_VERSION,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "start_utc": self.start_utc,
            "end_utc": self.end_utc,
            "strategy": {
                "id": self.strategy_id,
                "decision_version": DECISION_VERSION,
                "parameters": asdict(self.parameters),
                "parameters_status": "experimental defaults, not validated"
                if self.parameters == DEFAULT_DECISION_PARAMETERS
                else "NON-DEFAULT experimental variant",
            },
            "risk_policy": {
                "source": "johanna.risk_engine.RISK_POLICY (read-only)",
                "risk_engine_version": RISK_ENGINE_VERSION,
                "stop_buffer_atr": RISK_POLICY.stop_buffer_atr,
                "min_reward_risk": RISK_POLICY.min_reward_risk,
                "max_risk_per_trade": RISK_POLICY.max_risk_per_trade,
                "max_daily_risk": RISK_POLICY.max_daily_risk,
            },
            "instrument": asdict(self.resolved_instrument()),
            "costs": asdict(self.costs),
            "simulation": self.simulation.describe(),
            "label": self.label,
        }

    def fingerprint(self) -> str:
        text = json.dumps(self.describe(), sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(text.encode()).hexdigest()
