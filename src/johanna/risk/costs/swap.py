"""Swap (overnight financing) for a holding period.

Rollovers are counted with the existing broker schedule ``johanna.cost_evidence.
rollover_charges`` (17:00 New York, Monday-Friday, with the alternative 22:00 London reading in
the weeks the clocks differ; the larger count is used; bank holidays are not modelled). The
triple-swap weekday always comes from the evidence -- it is never assumed to be Wednesday.

Amount per rollover per lot (MT5 sign convention: positive = credit, negative = charge):
- ``POINTS``: rate x point x contract size, in the profit currency;
- ``CURRENCY_PER_LOT``: rate, in the evidence currency;
- ``DISABLED``: zero (verified evidence that the symbol has no swap).

Swap for a leg = amount per rollover per lot x lots x charge units in ``[entry, exit]``.
A holding period with no rollover has a swap of exactly zero whatever the rates (stated as such,
not as "missing = zero"). Credits are reported separately and, by default, not counted in the
trade's favour (conservative, as in the production risk engine).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from johanna.risk.cost_evidence import rollover_charges
from johanna.risk.costs.models import InstrumentSpec, SwapMode, SwapTerms


def has_rollover(start: datetime, end: datetime) -> bool:
    """Whether any broker rollover (either schedule reading) falls in ``[start, end]``.
    The triple day does not affect whether a rollover exists. Raises ValueError for an invalid
    or over-long window."""
    probe = rollover_charges(start, end, 0)
    return probe["units_primary"] > 0 or probe["units_alternative"] > 0


def rollover_units(start: datetime, end: datetime, triple_weekday: int | None) -> dict:
    """Charge units in ``[start, end]``. Raises ValueError when they cannot be established
    (invalid window, holding longer than the schedule supports, or rollovers present but the
    triple day unknown)."""
    probe = rollover_charges(start, end, 0 if triple_weekday is None else triple_weekday)
    if not probe["events"] and probe["units_alternative"] == 0:
        return {**probe, "units": 0}
    if triple_weekday is None:
        raise ValueError("rollovers fall in the holding period but the triple-swap day is unknown")
    return probe


def per_rollover_per_lot(terms: SwapTerms, spec: InstrumentSpec, long: bool) -> tuple[Decimal, str]:
    if terms.mode == SwapMode.DISABLED:
        return Decimal(0), spec.profit_currency
    rate = terms.long_rate if long else terms.short_rate
    if rate is None:
        raise ValueError("swap rate for this direction is unknown")
    if terms.mode == SwapMode.POINTS:
        return rate * spec.point * spec.contract_size, spec.profit_currency
    return rate, terms.currency
