"""Currency conversion of costs with timestamp-aware rate evidence (fail closed).

A rate record quotes ``base``/``quote``: 1 base = bid..ask quote. To convert an amount of
currency ``src`` into ``dst``:

- direct pair ``src/dst``: amount x rate;
- inverse pair ``dst/src``: amount / rate;
- same currency: unchanged (no evidence needed);
- anything else (crosses through a third currency): **unavailable** -- not inferred.

Rate side: ``conservative`` (default) makes a cost larger and a credit smaller -- paying a cost
in ``src`` means buying ``src``: direct pair at the ask, inverse pair at the bid; a credit
(negative amount) uses the other side. ``mid`` uses (bid + ask) / 2 and is labelled as such.

Only rates usable at the cost's own time are considered (``validation.assess`` with the
``CONVERSION`` max age, so a current rate is never used for an old cost); among them the one
observed nearest to that time is used; equally near rates that disagree are a conflict.
Missing or conflicting rates raise ``ConversionUnavailable``: nothing is converted implicitly.

Rounding: amounts keep full Decimal precision through every calculation; ``round_money``
rounds for display only, upwards (``ROUND_CEILING``: a cost never looks smaller), to the
currency's minor units (ISO table for common currencies; any other unit must be given).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_CEILING, Decimal

from johanna.risk.costs.models import ConversionRate
from johanna.risk.costs.validation import ValidityPolicy, assess

ISO_MINOR_UNITS = {"USD": 2, "EUR": 2, "GBP": 2, "JPY": 0, "CHF": 2, "AUD": 2, "CAD": 2, "NZD": 2}


class ConversionUnavailable(ValueError):
    """No usable rate evidence for the requested conversion."""


@dataclass(frozen=True)
class Conversion:
    amount: Decimal
    source_currency: str
    target_currency: str
    rate: Decimal | None
    direction: str  # "identity" | "direct" | "inverse"
    side: str  # "bid" | "ask" | "mid" | "none"
    evidence_id: str | None


def round_money(
    amount: Decimal, currency: str, minor_units: Mapping[str, int] | None = None
) -> Decimal:
    units = (minor_units or {}).get(currency, ISO_MINOR_UNITS.get(currency))
    if units is None:
        raise ValueError(f"minor units of {currency} are not known; state them explicitly")
    return amount.quantize(Decimal(1).scaleb(-units), rounding=ROUND_CEILING)


class Converter:
    def __init__(
        self,
        rates: Iterable[ConversionRate],
        policy: ValidityPolicy,
        side: str = "conservative",
    ) -> None:
        if side not in ("conservative", "mid"):
            raise ValueError("side must be 'conservative' or 'mid'")
        self.rates = tuple(rates)
        self.policy = policy
        self.side = side

    def convert(self, amount: Decimal, src: str, dst: str, at: datetime) -> Conversion:
        if src == dst:
            return Conversion(amount, src, dst, None, "identity", "none", None)
        usable = []
        for r in self.rates:
            pair = (r.base, r.quote)
            if pair not in ((src, dst), (dst, src)):
                continue
            if assess(r, at, policy=self.policy).usable:
                usable.append(r)
        if not usable:
            raise ConversionUnavailable(
                f"no usable {src}/{dst} or {dst}/{src} rate at {at.isoformat()} "
                "(missing, stale, outside its period or without a validity bound)"
            )
        nearest = min(abs(r.provenance.observed_at - at) for r in usable)
        best = [r for r in usable if abs(r.provenance.observed_at - at) == nearest]
        if len({(r.base, r.bid, r.ask) for r in best}) > 1:
            raise ConversionUnavailable(f"conflicting {src}/{dst} rates at the same distance")
        r = best[0]
        direct = (r.base, r.quote) == (src, dst)
        cost = amount >= 0
        if self.side == "mid":
            rate, side = (r.bid + r.ask) / 2, "mid"
        elif direct:
            rate, side = (r.ask, "ask") if cost else (r.bid, "bid")
        else:
            rate, side = (r.bid, "bid") if cost else (r.ask, "ask")
        value = amount * rate if direct else amount / rate
        return Conversion(
            value, src, dst, rate, "direct" if direct else "inverse", side, r.evidence_id
        )
