"""Authoritative T6 market-condition state vocabularies (single source of truth).

Each value below is exactly a value an existing classifier returns; the classifiers return these
constants, and historical-state validation (``strategy_context``) accepts only these sets.
Dependency-free so every producer can import it without a cycle:

| Dimension         | Classifier                                                     |
|-------------------|----------------------------------------------------------------|
| trend_regime      | ``conditions.trend_regime``                                    |
| directional_bias  | ``conditions.directional_bias``                                |
| trend_strength    | ``conditions.trend_strength``                                  |
| momentum          | ``conditions.momentum``                                        |
| volatility        | ``conditions.volatility`` <- T5 ``volatility.classify`` (only  |
|                   | when T5's regime status is ``available``), else undetermined   |
| swing_structure   | ``conditions.swing_structure`` <- ``features.swing_sequence``  |

``location`` (a list of zone states) is not one of the six strategy-context dimensions and is
not covered here.
"""

from __future__ import annotations

# shared fallback: an input the dimension needs is not usable
UNDETERMINED = "undetermined"

# trend regime
TRENDING = "trending"
RANGING = "ranging"
TRANSITIONAL = "transitional"

# directional bias
BULLISH = "bullish"
BEARISH = "bearish"
CONFLICTING = "conflicting"
NEUTRAL = "neutral"  # also a momentum state

# trend strength
WEAK = "weak"
MODERATE = "moderate"
STRONG = "strong"
EXTENDED = "extended"

# momentum
OVERBOUGHT = "overbought"
OVERSOLD = "oversold"

# volatility (T5 regime)
LOW = "low"
NORMAL = "normal"
HIGH = "high"

# swing structure
SWING_UNAVAILABLE = "unavailable"
HIGHER_HIGHS_HIGHER_LOWS = "higher_highs_higher_lows"
LOWER_HIGHS_LOWER_LOWS = "lower_highs_lower_lows"
MIXED = "mixed"

TREND_REGIME_STATES = frozenset({UNDETERMINED, TRENDING, RANGING, TRANSITIONAL})
DIRECTIONAL_BIAS_STATES = frozenset({UNDETERMINED, BULLISH, BEARISH, CONFLICTING, NEUTRAL})
TREND_STRENGTH_STATES = frozenset({UNDETERMINED, WEAK, MODERATE, STRONG, EXTENDED})
MOMENTUM_STATES = frozenset({UNDETERMINED, OVERBOUGHT, OVERSOLD, NEUTRAL})
VOLATILITY_REGIMES = frozenset({LOW, NORMAL, HIGH})  # T5 classify()
VOLATILITY_STATES = frozenset({UNDETERMINED, *VOLATILITY_REGIMES})
SWING_STRUCTURE_STATES = frozenset(
    {SWING_UNAVAILABLE, HIGHER_HIGHS_HIGHER_LOWS, LOWER_HIGHS_LOWER_LOWS, MIXED}
)

# T6 market-condition dimension -> allowed states
MARKET_STATE_VOCABULARIES: dict[str, frozenset[str]] = {
    "trend_regime": TREND_REGIME_STATES,
    "directional_bias": DIRECTIONAL_BIAS_STATES,
    "swing_structure": SWING_STRUCTURE_STATES,
    "volatility": VOLATILITY_STATES,
    "momentum": MOMENTUM_STATES,
    "trend_strength": TREND_STRENGTH_STATES,
}
