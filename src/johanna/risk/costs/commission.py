"""Commission per execution leg, with the charging convention applied explicitly.

Every leg (the entry fill and each exit fill, so partial closes are supported) is charged once:

| Convention | Charge for one leg of ``lots`` |
|---|---|
| ``PER_LOT_PER_SIDE`` | value x lots |
| ``PER_LOT_ROUND_TRIP`` | value / 2 x lots (half allocated to each side; never charged twice) |
| ``PER_MILLION_NOTIONAL_PER_SIDE`` | value x notional / 1,000,000 |
| ``PER_MILLION_NOTIONAL_ROUND_TRIP`` | value / 2 x notional / 1,000,000 |
| ``PER_TRANSACTION`` | value (per fill, whatever its size) |
| ``PERCENT_OF_NOTIONAL_PER_SIDE`` | value / 100 x notional |

Notional: ``BASE_UNITS`` = lots x contract size; ``PROFIT_CURRENCY`` = lots x contract size x
fill price. The charge is in the evidence's ``currency``. A per-lot value applies only when its
``lot_units`` equals the instrument's verified contract size.
"""

from __future__ import annotations

from decimal import Decimal

from johanna.risk.costs.models import (
    CommissionConvention,
    CommissionTerms,
    InstrumentSpec,
    NotionalBasis,
)

MILLION = Decimal(1_000_000)


def check(terms, spec: InstrumentSpec | None) -> str | None:
    """Record-specific validity against the instrument (``validation.assess`` hook)."""
    if not isinstance(terms, CommissionTerms) or terms.lot_units is None:
        return None
    if spec is None:
        return "per-lot commission needs a verified instrument contract size"
    if terms.lot_units != spec.contract_size:
        return (
            f"commission is per {terms.lot_units} units but one {spec.provenance.broker_symbol} "
            f"lot is {spec.contract_size} units"
        )
    return None


def leg_charge(
    terms: CommissionTerms, spec: InstrumentSpec, lots: Decimal, price: Decimal
) -> Decimal:
    if terms.value is None:
        raise ValueError("commission is unknown")
    problem = check(terms, spec)
    if problem:
        raise ValueError(problem)
    c = terms.convention
    if c == CommissionConvention.PER_LOT_PER_SIDE:
        return terms.value * lots
    if c == CommissionConvention.PER_LOT_ROUND_TRIP:
        return terms.value / 2 * lots
    if c == CommissionConvention.PER_TRANSACTION:
        return terms.value
    notional = lots * spec.contract_size
    if terms.notional_basis == NotionalBasis.PROFIT_CURRENCY:
        notional *= price
    if c == CommissionConvention.PER_MILLION_NOTIONAL_PER_SIDE:
        return terms.value * notional / MILLION
    if c == CommissionConvention.PER_MILLION_NOTIONAL_ROUND_TRIP:
        return terms.value / 2 * notional / MILLION
    if c == CommissionConvention.PERCENT_OF_NOTIONAL_PER_SIDE:
        return terms.value / 100 * notional
    raise ValueError(f"unsupported convention {c}")  # pragma: no cover (enum is closed)


def describe(terms: CommissionTerms) -> str:
    return (
        f"{terms.value} {terms.currency} {terms.convention.value}"
        + (f" (per {terms.lot_units} units)" if terms.lot_units is not None else "")
        + (f" (notional {terms.notional_basis.value})" if terms.notional_basis else "")
    )
