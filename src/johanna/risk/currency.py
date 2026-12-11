"""Account-currency-aware money: amounts, timestamped exchange rates and normalisation.

Pure (no I/O, no clock of its own). Every monetary value carries its currency; nothing here
assumes an account currency. Conversion between two currencies needs an explicit, timestamped
rate that is fresh at the moment of use -- otherwise ``CurrencyConversionError`` (fail closed).
No fixed multiplier or hard-coded exchange rate exists.

The only built-in relation is the definition of broker *cent units* (``USC`` = 1/100 ``USD``,
``EUC`` = 1/100 ``EUR``). That is a unit definition published by the broker for the account
type, not an exchange rate; it is applied only between a cent unit and its own major currency.

Normalised forms (percent of equity, R-multiples) let results be compared across accounts in
different currencies (for example USC today and ZAR later) without comparing raw magnitudes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

CENT_UNITS = {"USC": "USD", "EUC": "EUR"}
_CODE = re.compile(r"[A-Z]{3}")
DEFAULT_MAX_RATE_AGE = timedelta(seconds=60)


class CurrencyError(ValueError):
    """Malformed currency code or amount."""


class CurrencyConversionError(CurrencyError):
    """A conversion could not be made from verified, fresh evidence (fail closed)."""


def currency_code(value: object) -> str:
    if not isinstance(value, str) or not _CODE.fullmatch(value):
        raise CurrencyError(f"{value!r} is not a three-letter upper-case currency code")
    return value


def _decimal(value: object, what: str) -> Decimal:
    if isinstance(value, bool):
        raise CurrencyError(f"{what} must be a number")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise CurrencyError(f"{what} must be a number") from None
    if not number.is_finite():
        raise CurrencyError(f"{what} must be finite")
    return number


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str

    @classmethod
    def of(cls, amount: object, currency: object) -> Money:
        return cls(_decimal(amount, "amount"), currency_code(currency))

    def __add__(self, other: Money) -> Money:
        if not isinstance(other, Money) or other.currency != self.currency:
            raise CurrencyError("amounts in different currencies cannot be added unconverted")
        return Money(self.amount + other.amount, self.currency)

    def to_dict(self) -> dict[str, str]:
        return {"amount": str(self.amount), "currency": self.currency}


@dataclass(frozen=True)
class ExchangeRate:
    """``1 base = rate quote`` observed at ``observed_at`` from ``source`` (e.g. an MT5 quote)."""

    base: str
    quote: str
    rate: Decimal
    observed_at: datetime
    source: str

    @classmethod
    def of(cls, base: object, quote: object, rate: object, observed_at: datetime, source: str):
        value = _decimal(rate, "rate")
        if value <= 0:
            raise CurrencyError("an exchange rate must be positive")
        if not isinstance(observed_at, datetime) or observed_at.tzinfo is None:
            raise CurrencyError("an exchange rate needs a timezone-aware observation time")
        if not source:
            raise CurrencyError("an exchange rate needs a source")
        return cls(currency_code(base), currency_code(quote), value, observed_at, source)


@dataclass(frozen=True)
class Conversion:
    """A converted amount with every step recorded (original value preserved for audit)."""

    original: Money
    result: Money
    steps: tuple[dict[str, str], ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "original": self.original.to_dict(),
            "result": self.result.to_dict(),
            "steps": list(self.steps),
        }


def _major(code: str) -> tuple[str, Decimal]:
    """(major currency, units of ``code`` per 1 major)."""
    if code in CENT_UNITS:
        return CENT_UNITS[code], Decimal(100)
    return code, Decimal(1)


def convert(
    money: Money,
    to: str,
    rates: list[ExchangeRate] | tuple[ExchangeRate, ...],
    *,
    now: datetime,
    max_age: timedelta = DEFAULT_MAX_RATE_AGE,
) -> Conversion:
    """Convert ``money`` into ``to`` using one direct (or inverse) fresh rate between the major
    currencies. Fails closed when no such rate exists, or the only ones are stale or from the
    future."""
    target = currency_code(to)
    steps: list[dict[str, str]] = []
    if money.currency == target:
        return Conversion(money, money, ())
    src_major, src_units = _major(money.currency)
    dst_major, dst_units = _major(target)
    amount = money.amount
    if src_units != 1:
        amount = amount / src_units
        steps.append(
            {"step": "unit", "detail": f"1 {src_major} = {src_units} {money.currency} (definition)"}
        )
    if src_major != dst_major:
        rate = _fresh_rate(src_major, dst_major, rates, now, max_age)
        if rate.base == src_major:
            amount = amount * rate.rate
            used = f"1 {rate.base} = {rate.rate} {rate.quote}"
        else:
            amount = amount / rate.rate
            used = f"1 {rate.base} = {rate.rate} {rate.quote} (inverted)"
        steps.append(
            {
                "step": "rate",
                "detail": used,
                "observed_at": rate.observed_at.isoformat(),
                "source": rate.source,
            }
        )
    if dst_units != 1:
        amount = amount * dst_units
        steps.append(
            {"step": "unit", "detail": f"1 {dst_major} = {dst_units} {target} (definition)"}
        )
    return Conversion(money, Money(amount, target), tuple(steps))


def _fresh_rate(base: str, quote: str, rates, now: datetime, max_age: timedelta) -> ExchangeRate:
    candidates = [r for r in rates if {r.base, r.quote} == {base, quote}]
    if not candidates:
        raise CurrencyConversionError(f"no exchange rate between {base} and {quote} is available")
    usable = [r for r in candidates if timedelta(0) <= now - r.observed_at <= max_age]
    if not usable:
        newest = max(candidates, key=lambda r: r.observed_at)
        raise CurrencyConversionError(
            f"the {base}/{quote} rate is stale or not yet valid (observed "
            f"{newest.observed_at.isoformat()}, maximum age {int(max_age.total_seconds())} s)"
        )
    return max(usable, key=lambda r: r.observed_at)


# ---------------------------------------------------------------- normalisation
def percent_of(amount: Money, base: Money) -> Decimal:
    """``amount`` as a percentage of ``base`` (same currency; e.g. P&L as % of equity)."""
    if amount.currency != base.currency:
        raise CurrencyError("percent of a base in another currency needs a conversion first")
    if base.amount <= 0:
        raise CurrencyError("the base amount must be positive")
    return amount.amount / base.amount * 100


def r_multiple(entry: object, exit_: object, stop: object, direction: str) -> Decimal:
    """Result in units of initial risk, from prices only (independent of account currency and
    position size). Requires a stop on the losing side of the entry."""
    e, x, s = _decimal(entry, "entry"), _decimal(exit_, "exit"), _decimal(stop, "stop")
    if direction not in ("buy", "sell", "long", "short", "BUY", "SELL"):
        raise CurrencyError("direction must be buy or sell")
    long = direction.lower() in ("buy", "long")
    risk = (e - s) if long else (s - e)
    if risk <= 0:
        raise CurrencyError("the initial stop is not on the losing side of the entry")
    move = (x - e) if long else (e - x)
    return move / risk
