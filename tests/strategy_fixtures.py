"""Synthetic strategy contexts (tests only): hand-built candles, levels and swings on a known
ATR, so each strategy rule can be exercised exactly. Prices are invented test values.

Since D-2 the strategies reconstruct levels from the confirmed **swings** (T5 clustering,
tolerance 0.25 x ATR = 0.00025 here), so every level built with ``level`` spans at most that
tolerance (as T5 itself guarantees) and its pivots are also exposed as swings."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from johanna.intelligence.analysis.strategy_context import Candle, StrategyContext

T0 = datetime(2026, 3, 2, 0, tzinfo=UTC)  # a Monday
ATR = 0.0010


def t(i: int) -> datetime:
    return T0 + timedelta(hours=i)


def iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def candles(spec, observed=True, atr=ATR):
    """``spec``: list of (o, h, l, c)."""
    return tuple(
        Candle(i, iso(t(i)), t(i), o, h, low, c, observed if isinstance(observed, bool)
               else observed(i), atr)
        for i, (o, h, low, c) in enumerate(spec)
    )  # fmt: skip


def level(price_low, price_high, pivot_indices, confirm_lag=2):
    """A T5-style level whose pivots (one per index) were confirmed ``confirm_lag`` candles
    later (``confirmed_at_utc`` = the confirming candle's close)."""
    prices = [price_low, price_high] + [price_high] * max(0, len(pivot_indices) - 2)
    pivots = [
        {
            "price": prices[k] if k < len(prices) else price_high,
            "pivot_t": iso(t(i)),
            "confirmed_at_utc": iso(t(i + confirm_lag + 1)),
        }
        for k, i in enumerate(pivot_indices)
    ]
    return {
        "low": price_low,
        "high": price_high,
        "strength": len(pivots),
        "latest_confirmed_at_utc": max(p["confirmed_at_utc"] for p in pivots),
        "pivots": pivots,
    }


def flat(n, o=1.1030, h=1.1040, low=1.1020, c=1.1030):
    return [(o, h, low, c)] * n


def swings_from(support=(), resistance=(), pivots=None, extra=()) -> tuple:
    """Confirmed swing records (T5 shape) for the given levels' pivots and last pivots."""
    out = {}
    for side, kind in ((support, "low"), (resistance, "high")):
        for lvl in side:
            for p in lvl["pivots"]:
                out[(kind, p["pivot_t"])] = {"type": kind, **p}
    for p in (pivots or {}).values():
        out[(p["type"], p["pivot_t"])] = {
            "type": p["type"],
            "price": p["price"],
            "pivot_t": p["pivot_t"],
            "confirmed_at_utc": p["confirmed_at_utc"],
        }
    for p in extra:
        out[(p["type"], p["pivot_t"])] = dict(p)
    return tuple(sorted(out.values(), key=lambda p: (p["pivot_t"], p["type"])))


def swing_record(kind, price, index, confirm_lag=2):
    return {
        "type": kind,
        "price": price,
        "pivot_t": iso(t(index)),
        "confirmed_at_utc": iso(t(index + confirm_lag + 1)),
    }


def context(spec, *, support=(), resistance=(), regime="trending", bias="bullish",
            swing="mixed", levels_usable=True, observed=True, pivots=None,
            momentum="neutral", volatility="normal", swings=None) -> StrategyContext:  # fmt: skip
    cs = candles(spec, observed)
    return StrategyContext(
        available=True,
        reason=None,
        as_of=cs[-1].open_t + timedelta(hours=1),
        as_of_utc=iso(cs[-1].open_t + timedelta(hours=1)),
        symbol="EURUSD",
        timeframe="H1",
        candles=cs,
        price=cs[-1].c,
        atr=ATR,
        regime=regime,
        bias=bias,
        swing_state=swing,
        volatility=volatility,
        momentum=momentum,
        trend_strength="moderate",  # a real T6 trend-strength state
        levels_usable=levels_usable,
        levels={"support": tuple(support), "resistance": tuple(resistance)},
        swings=swings_from(support, resistance, pivots) if swings is None else tuple(swings),
        last_pivots=pivots or {},
        step_seconds=3600,
        market_as_of_utc=iso(cs[-1].open_t + timedelta(hours=1)),
    )


# ---- scenario: a resistance at 1.1045-1.1050 (pivots at 2 and 6), broken at candle 30
# (spans <= the T5 tolerance; the edges the scenarios use -- broken/swept edge, near edge of the
# opposing level -- are the original values)
RESISTANCE = level(1.1048, 1.1050, [2, 6])
HIGHER_RESISTANCE = level(1.1100, 1.1102, [1, 4])
SUPPORT_BELOW = level(1.0993, 1.0995, [3, 8])


def breakout_spec(*, retest_low=1.1052, confirm_close=1.1068, break_close=1.1065,
                  hold_close=1.1060):  # fmt: skip
    spec = flat(30)
    spec.append((1.1035, 1.1070, 1.1033, break_close))  # 30: break
    spec.append((1.1065, 1.1072, 1.1062, 1.1068))  # 31: holds beyond
    spec.append((1.1068, 1.1073, 1.1064, 1.1070))  # 32
    spec.append((1.1066, 1.1063, retest_low, hold_close))  # 33: retest (h, l)
    spec.append((1.1061, 1.1070, 1.1059, confirm_close))  # 34: confirmation
    return [(o, max(o, h, low, c), min(o, h, low, c), c) for o, h, low, c in spec]


def sweep_spec(*, sweep_high=1.1060, sweep_close=1.1040, confirm_close=1.1030):
    spec = flat(30)
    spec.append((1.1035, sweep_high, 1.1035, sweep_close))  # 30: sweeps above, closes inside
    spec.append((1.1040, 1.1042, 1.1025, confirm_close))  # 31: closes below the sweep low
    return spec


def range_spec(*, reaction=(1.1005, 1.1012, 1.1001, 1.1010), last_close=1.1015):
    spec = flat(30, o=1.1020, h=1.1030, low=1.1010, c=1.1020)
    spec.append(reaction)  # 30: reaction at support
    spec.append((1.1010, max(1.1016, last_close), 1.1008, last_close))  # 31: confirmation
    return spec


# T5-consistent (each level's pivots within the 0.25 x ATR clustering tolerance, as the
# D-4 causality fixtures): Range v2 reconstructs its boundaries with levels_at (L-P3). The
# edges the scenarios test -- support high 1.1000, resistance low 1.1040 -- are unchanged.
RANGE_SUPPORT = level(1.0998, 1.1000, [4, 12])
RANGE_RESISTANCE = level(1.1040, 1.1042, [6, 16])


def t6_market(moment, *, regime="trending", bias="bullish", swing="mixed", momentum="neutral",
              volatility="normal", trend_strength="moderate", **_) -> dict:  # fmt: skip
    """Synthetic T6 market-condition states stamped for the candle closing at ``moment``
    (the shape ``strategy_context.historical_market`` builds from a T6 result)."""
    return {
        "as_of_utc": iso(moment),
        "dimensions": {
            "trend_regime": {"state": regime},
            "directional_bias": {"state": bias},
            "swing_structure": {"state": swing},
            "volatility": {"state": volatility},
            "momentum": {"state": momentum},
            "trend_strength": {"state": trend_strength},
        },
    }
