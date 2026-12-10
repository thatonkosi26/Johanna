"""Phase 7: statistical price correlation between instruments (evidence for exposure limits).

Structural exposure (two instruments sharing a currency leg, ``opportunities.pair_legs``) and
statistical correlation are different things and are kept apart: structural exposure is a fact
of the symbols, correlation is an *estimate* from price history with its own evidence and
uncertainty. This module only estimates; the risk engine decides what an estimate means.

Method (Phase 7 proposal, recorded in ``docs/PHASE_7_COST_AND_RISK_INTELLIGENCE.md``; no
approved method existed before Phase 7):

- **Observations:** H1 bars from the existing read-only market-data path. Only bars that are
  *complete* (their interval has ended), *valid* (passed the bar checks) and that closed at or
  before the evaluation instant are used -- no forming bar and no look-ahead.
- **Alignment:** the two series are aligned on identical bar open times. A return is taken
  between two consecutive *common* timestamps, so both instruments' returns cover exactly the
  same interval (a gap in either series never pairs returns over different intervals).
- **Statistic:** Pearson correlation of log close-to-close returns over the most recent
  ``lookback_bars`` common bars.
- **Sufficiency:** at least ``min_observations`` paired returns, a newest common bar that closed
  within ``max_staleness`` of the evaluation, finite positive closes and non-zero variance in
  both series. Anything else is *insufficient evidence* -- reported with its reason and never
  treated as zero correlation.
- **Uncertainty:** a two-sided 95% confidence interval from the Fisher z-transform
  (``tanh(atanh(r) +/- 1.96 / sqrt(n - 3))``). The risk engine uses the conservative bound.

Pure functions plus a small read-only service that fetches bars; no order path, no writes.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

CORRELATION_METHOD_VERSION = 1
METHOD = (
    "Pearson correlation of H1 log close-to-close returns on identical bar open times; complete, "
    "valid bars closed at or before the evaluation only (no look-ahead); 95% Fisher-z interval"
)
Z_95 = 1.959963984540054


@dataclass(frozen=True)
class CorrelationParameters:
    """The estimation parameters (Phase 7 proposal; see the module docstring)."""

    timeframe: str = "H1"
    lookback_bars: int = 500  # ~3 weeks of a 24-hour, 5-day market
    min_observations: int = 250  # paired returns required for an estimate
    max_staleness_seconds: float = 3 * 3600.0  # newest common bar must have closed within 3 h

    def __post_init__(self) -> None:
        if self.timeframe != "H1":
            raise ValueError("correlation uses H1 observations")
        if not 30 <= self.min_observations < self.lookback_bars <= 5000:
            raise ValueError("need 30 <= min_observations < lookback_bars <= 5000")
        if not 0 < self.max_staleness_seconds <= 86400:
            raise ValueError("max_staleness_seconds must be in (0, 86400]")


CORRELATION_PARAMETERS = CorrelationParameters()


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value else None


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _finite_positive(value: Any) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def usable_closes(bars: Any, at: datetime) -> tuple[dict[datetime, float], str | None]:
    """``{open time: close}`` of the complete, valid bars that closed at or before ``at``.

    Returns ``({}, reason)`` when the series is unusable. A malformed bar is excluded, never
    repaired; a bar without a close time cannot prove it closed before ``at`` and is excluded."""
    if not isinstance(bars, Sequence) or isinstance(bars, str | bytes):
        return {}, "no bar series"
    out: dict[datetime, float] = {}
    for bar in bars:
        if not isinstance(bar, Mapping):
            continue
        if bar.get("complete") is not True or bar.get("valid") is not True:
            continue
        opened, closed = _parse(bar.get("t")), _parse(bar.get("close_t"))
        if opened is None or closed is None or closed > at or closed <= opened:
            continue
        close = bar.get("c")
        if not _finite_positive(close):
            continue
        out[opened] = float(close)
    if not out:
        return {}, "no complete, valid bar closed before the evaluation"
    return out, None


def estimate(
    bars_a: Any,
    bars_b: Any,
    at: datetime,
    params: CorrelationParameters = CORRELATION_PARAMETERS,
) -> dict[str, Any]:
    """The correlation estimate between two bar series at ``at`` (pure, deterministic).

    ``status``: ``estimated`` (with ``rho``, ``n``, ``ci_low``, ``ci_high``) or
    ``insufficient`` (with ``reason``). Never raises on malformed input."""
    base: dict[str, Any] = {
        "status": "insufficient",
        "reason": None,
        "rho": None,
        "ci_low": None,
        "ci_high": None,
        "n": 0,
        "window_start_utc": None,
        "window_end_utc": None,
        "evaluated_at_utc": _iso(at),
        "method": METHOD,
        "method_version": CORRELATION_METHOD_VERSION,
        "parameters": asdict(params),
    }
    if not isinstance(at, datetime) or at.tzinfo is None:
        base["reason"] = "evaluation time is not timezone-aware"
        return base
    a, why_a = usable_closes(bars_a, at)
    b, why_b = usable_closes(bars_b, at)
    if why_a or why_b:
        base["reason"] = f"series A: {why_a}" if why_a else f"series B: {why_b}"
        return base
    common = sorted(set(a) & set(b))[-(params.lookback_bars) :]
    if len(common) < 2:
        base["reason"] = "the two series share fewer than two bars"
        return base
    newest_close = common[-1] + timedelta(hours=1)
    staleness = (at - newest_close).total_seconds()
    base["window_start_utc"], base["window_end_utc"] = _iso(common[0]), _iso(newest_close)
    if staleness > params.max_staleness_seconds:
        base["reason"] = (
            f"the newest common bar closed {staleness / 3600:.1f} h before the evaluation "
            f"(limit {params.max_staleness_seconds / 3600:g} h)"
        )
        return base
    ra = [math.log(a[t1] / a[t0]) for t0, t1 in zip(common, common[1:], strict=False)]
    rb = [math.log(b[t1] / b[t0]) for t0, t1 in zip(common, common[1:], strict=False)]
    n = len(ra)
    base["n"] = n
    if n < params.min_observations:
        base["reason"] = f"{n} paired returns (at least {params.min_observations} required)"
        return base
    mean_a, mean_b = math.fsum(ra) / n, math.fsum(rb) / n
    sxx = math.fsum((x - mean_a) ** 2 for x in ra)
    syy = math.fsum((y - mean_b) ** 2 for y in rb)
    sxy = math.fsum((x - mean_a) * (y - mean_b) for x, y in zip(ra, rb, strict=True))
    if sxx <= 0 or syy <= 0 or not math.isfinite(sxx * syy):
        base["reason"] = "a series has no return variance (degenerate): correlation undefined"
        return base
    rho = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))
    clipped = max(-0.999999, min(0.999999, rho))
    half = Z_95 / math.sqrt(n - 3)
    z = math.atanh(clipped)
    base.update(
        status="estimated",
        reason=None,
        rho=round(rho, 6),
        # |rho| = 1 is clipped for the transform; the interval always contains the estimate
        ci_low=round(min(math.tanh(z - half), rho), 6),
        ci_high=round(max(math.tanh(z + half), rho), 6),
    )
    return base


def effective(estimate_: Mapping[str, Any], same_side: bool) -> dict[str, Any]:
    """Direction-adjusted view of an estimate for two exposures: for opposite sides the sign is
    flipped (a long and a short in positively correlated instruments offset each other). The
    conservative bound is the *upper* end of the adjusted interval (the most correlated
    plausible value). ``None`` values when the estimate is insufficient."""
    if estimate_.get("status") != "estimated":
        return {"rho": None, "upper": None, "lower": None}
    sign = 1.0 if same_side else -1.0
    lo, hi = estimate_["ci_low"] * sign, estimate_["ci_high"] * sign
    return {"rho": round(estimate_["rho"] * sign, 6), "upper": max(lo, hi), "lower": min(lo, hi)}


class CorrelationService:
    """Fetches H1 bars through the existing read-only ``live_market.bars`` and estimates pairwise
    correlations. Results are cached per (pair, pair, newest bar) only within ``ttl``; a failed
    read is reported as ``unavailable`` with its reason (never zero)."""

    def __init__(
        self,
        live_market: Any,
        *,
        clock: Callable[[], datetime] | None = None,
        params: CorrelationParameters = CORRELATION_PARAMETERS,
        ttl: timedelta = timedelta(seconds=60),
    ) -> None:
        self.live_market = live_market
        self._clock = clock or (lambda: datetime.now(UTC))
        self.params = params
        self._ttl = ttl
        self._cache: dict[tuple[str, str], tuple[datetime, dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self.reads = 0  # diagnostics and tests

    def _bars(self, pair: str) -> tuple[list[dict[str, Any]] | None, str | None]:
        try:
            self.reads += 1
            payload = self.live_market.bars(pair, self.params.timeframe, self.params.lookback_bars)
        except Exception as exc:  # noqa: BLE001 - unavailable evidence, never zero
            return None, f"{pair} H1 bars unavailable ({type(exc).__name__})"
        if not isinstance(payload, Mapping) or payload.get("status") not in ("LIVE", "STALE"):
            status = payload.get("status") if isinstance(payload, Mapping) else None
            return None, f"{pair} H1 bars are {status or 'unavailable'} (live data required)"
        bars = payload.get("bars")
        if not isinstance(bars, list):
            return None, f"{pair} H1 bars are malformed"
        return bars, None

    def pair(self, pair_a: str, pair_b: str, at: datetime | None = None) -> dict[str, Any]:
        """The estimate between two internal pairs (``EURUSD``, ``GBPUSD``) at ``at``."""
        at = at or self._clock()
        key = tuple(sorted((pair_a, pair_b)))
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and timedelta(0) <= at - hit[0] <= self._ttl:
                return {**hit[1], "pairs": list(key), "from_cache": True}
        if pair_a == pair_b:
            out = {
                "status": "estimated",
                "reason": "same instrument (identity)",
                "rho": 1.0,
                "ci_low": 1.0,
                "ci_high": 1.0,
                "n": None,
                "method": "identity",
                "method_version": CORRELATION_METHOD_VERSION,
            }
        else:
            bars_a, why_a = self._bars(key[0])
            bars_b, why_b = self._bars(key[1])
            if why_a or why_b:
                out = {
                    "status": "unavailable",
                    "reason": why_a or why_b,
                    "rho": None,
                    "ci_low": None,
                    "ci_high": None,
                    "n": 0,
                    "method": METHOD,
                    "method_version": CORRELATION_METHOD_VERSION,
                }
            else:
                out = estimate(bars_a, bars_b, at, self.params)
        with self._lock:
            self._cache[key] = (at, out)
        return {**out, "pairs": list(key), "from_cache": False}
