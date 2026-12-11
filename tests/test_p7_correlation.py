"""Phase 7: statistical correlation estimates (``johanna.correlation``). Pure synthetic series."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest

from johanna.intelligence.correlation import (
    CORRELATION_METHOD_VERSION,
    CorrelationParameters,
    CorrelationService,
    effective,
    estimate,
    usable_closes,
)

AT = datetime(2026, 11, 18, 12, 0, 30, tzinfo=UTC)
NEWEST_OPEN = datetime(2026, 11, 18, 11, 0, tzinfo=UTC)  # closed 12:00, before AT


def iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def series(fn, n=400, *, newest=NEWEST_OPEN, complete=True, valid=True):
    bars = []
    for i in range(n):
        t = newest - timedelta(hours=n - 1 - i)
        bars.append(
            {
                "t": iso(t),
                "close_t": iso(t + timedelta(hours=1)),
                "c": fn(i),
                "complete": complete,
                "valid": valid,
            }
        )
    return bars


def wave(i: int, scale: float = 1.0, base: float = 1.2) -> float:
    return base * math.exp(scale * 0.001 * (math.sin(i * 0.7) + 0.3 * math.cos(i * 1.3)))


def test_identical_dynamics_give_rho_one_with_an_interval() -> None:  # CR-5
    a = series(wave)
    b = series(lambda i: wave(i, base=150.0))
    out = estimate(a, b, AT)
    assert out["status"] == "estimated" and out["rho"] == pytest.approx(1.0, abs=1e-6)
    assert out["n"] == 399 and out["ci_low"] <= out["rho"] <= out["ci_high"]
    assert out["method_version"] == CORRELATION_METHOD_VERSION


def test_inverse_dynamics_give_negative_rho_and_effective_flips_for_opposite_sides() -> None:
    a = series(wave)
    b = series(lambda i: 1.0 / wave(i))
    out = estimate(a, b, AT)
    assert out["rho"] == pytest.approx(-1.0, abs=1e-6)
    same, opposite = effective(out, True), effective(out, False)
    assert same["upper"] < 0 and opposite["rho"] == pytest.approx(1.0, abs=1e-6)


def test_insufficient_observations_are_never_zero() -> None:
    out = estimate(series(wave, n=100), series(wave, n=100), AT)
    assert out["status"] == "insufficient" and out["rho"] is None
    assert "at least 250 required" in out["reason"]
    assert effective(out, True) == {"rho": None, "upper": None, "lower": None}


def test_stale_history_is_insufficient() -> None:
    old = NEWEST_OPEN - timedelta(hours=10)
    out = estimate(series(wave, newest=old), series(wave, newest=old), AT)
    assert out["status"] == "insufficient" and "before the evaluation" in out["reason"]


def test_no_look_ahead_and_no_forming_bar() -> None:
    a = series(wave)
    future = {"t": iso(AT), "close_t": iso(AT + timedelta(hours=1)), "c": 9.9,
              "complete": True, "valid": True}  # fmt: skip
    forming = {**a[-1], "t": iso(NEWEST_OPEN + timedelta(hours=1)), "complete": False}
    closes, _ = usable_closes([*a, future, forming], AT)
    assert len(closes) == len(a)  # the future and the forming bar are excluded


def test_invalid_or_incomplete_bars_are_excluded() -> None:
    _, reason = usable_closes(series(wave, valid=False), AT)
    assert reason and "no complete, valid bar" in reason
    _, reason = usable_closes(series(wave, complete=False), AT)
    assert reason


def test_returns_are_only_paired_on_common_timestamps() -> None:
    a = series(wave)
    b = [bar for i, bar in enumerate(series(lambda i: wave(i, base=150.0))) if i % 5]
    out = estimate(a, b, AT)
    assert out["status"] == "estimated" and out["n"] == len(b) - 1


def test_a_flat_series_is_degenerate() -> None:
    out = estimate(series(lambda i: 1.2), series(wave), AT)
    assert out["status"] == "insufficient" and "degenerate" in out["reason"]


@pytest.mark.parametrize("bad", [None, "bars", [None, 1], [{"c": float("nan")}]])
def test_malformed_input_never_raises(bad) -> None:
    out = estimate(bad, series(wave), AT)
    assert out["status"] == "insufficient"


def test_naive_evaluation_time_is_refused() -> None:
    out = estimate(series(wave), series(wave), AT.replace(tzinfo=None))
    assert out["status"] == "insufficient" and "timezone" in out["reason"]


def test_parameters_are_validated() -> None:
    with pytest.raises(ValueError):
        CorrelationParameters(timeframe="M15")
    with pytest.raises(ValueError):
        CorrelationParameters(min_observations=600, lookback_bars=500)


class Live:
    def __init__(self, payloads):
        self.payloads, self.calls = payloads, []

    def bars(self, pair, timeframe, count):
        self.calls.append((pair, timeframe, count))
        got = self.payloads[pair]
        if isinstance(got, Exception):
            raise got
        return got


def test_service_estimates_caches_and_reports_unavailable() -> None:
    ok = {"status": "LIVE", "bars": series(wave)}
    live = Live({"EURUSD": ok, "GBPUSD": ok, "USDJPY": {"status": "CACHED", "bars": []}})
    service = CorrelationService(live, clock=lambda: AT)
    first = service.pair("EURUSD", "GBPUSD")
    assert first["status"] == "estimated" and first["from_cache"] is False
    assert service.pair("GBPUSD", "EURUSD")["from_cache"] is True  # order-independent key
    assert live.calls[0] == ("EURUSD", "H1", 500)
    bad = service.pair("EURUSD", "USDJPY")
    assert bad["status"] == "unavailable" and "CACHED" in bad["reason"]
    assert service.pair("EURUSD", "EURUSD")["rho"] == 1.0


def test_service_read_failure_is_unavailable() -> None:
    live = Live({"EURUSD": RuntimeError("down"), "GBPUSD": {"status": "LIVE", "bars": []}})
    out = CorrelationService(live, clock=lambda: AT).pair("EURUSD", "GBPUSD")
    assert out["status"] == "unavailable" and "RuntimeError" in out["reason"]
