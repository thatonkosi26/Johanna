"""Read-only Exness MT5 cost evidence capture for D15/D16.

The collector attaches only to an already-running terminal verified by Johanna's
``find_running_terminal`` guard. It never submits orders or reads account history.
Outputs are an inspectable JSON report and a long-form CSV under artifacts/.
"""

from __future__ import annotations

import argparse
import csv
import importlib
import json
import math
import statistics
import sys
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
_FIAT_CURRENCIES = frozenset(
    "AED ARS AUD BGN BHD BRL CAD CHF CLP CNY COP CZK DKK EGP EUR GBP HKD HUF IDR ILS INR "
    "ISK JOD JPY KES KRW KWD KZT MAD MXN MYR NGN NOK NZD OMR PEN PHP PKR PLN QAR RON RUB "
    "SAR SEK SGD THB TRY TWD UAH UGX USD UYU VND XOF ZAR".split()
)

from johanna.integrations.live_market import MarketUnavailable, find_running_terminal  # noqa: E402
from johanna.risk.account_intelligence import (  # noqa: E402
    VERIFIED,
    evaluate_account,
    evaluate_instrument,
)
from johanna.risk.cost_evidence import (  # noqa: E402
    BROKER_TERM_FIELDS,
    SUPPORTED_INSTRUMENTS,
    USC_PER_USD,
    broker_terms_fingerprint,
)
from johanna.risk.risk_engine import pair_legs  # noqa: E402

# Johanna's intended research configuration (D15). Not the user's separate live account.
EXPECTED = {
    "broker": "Exness",
    "account_type": "Standard Cent",
    "account_currency": "USC",
    "platform": "MetaTrader 5",
}
STANDARD_CENT_SOURCE = (
    "https://get.exness.help/hc/en-us/articles/17537782786588-Standard-Cent-account"
)
ACCOUNT_CURRENCIES_SOURCE = (
    "https://get.exness.help/hc/en-us/articles/360011677700-Trading-account-currencies"
)
_ACCOUNT_TRADE_MODES = {0: "demo", 1: "contest", 2: "real"}
_QUOTE_STALE_SECONDS = 60


def utc_now() -> datetime:
    return datetime.now(UTC)


def raw(value: Any) -> Any:
    if value is None or isinstance(value, str | int | bool):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return str(value)


def number(value: Any) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def forex_identity(info: Any) -> tuple[bool, str | None, str | None]:
    base = getattr(info, "currency_base", None) or ""
    quote = getattr(info, "currency_profit", None) or getattr(info, "currency_base", None) or ""
    # MT5's currency_profit is the P/L currency, not necessarily quote currency. The six
    # leading symbol letters are therefore the only safe quote-family fallback.
    symbol = getattr(info, "name", "")
    family = symbol[:6] if len(symbol) >= 6 and symbol[:6].isalpha() else ""
    if len(base) == 3 and len(family) == 6:
        base = base.upper()
        quote = family[3:].upper()
        if family[:3].upper() == base and base in _FIAT_CURRENCIES and quote in _FIAT_CURRENCIES:
            return True, base, quote
    return False, None, None


def _field_rows(
    symbol: str,
    fields: dict[str, Any],
    units: dict[str, str],
    observed_at: datetime,
) -> list[dict[str, Any]]:
    return [
        {
            "symbol": symbol,
            "field": key,
            "raw_value": raw(value),
            "unit": units.get(key),
            "status": "COLLECTED" if value is not None else "UNAVAILABLE",
            "source_type": "LIVE_MARKET_QUOTE"
            if key in {"bid", "ask", "spread_price", "spread_points", "spread_pips"}
            else "MT5_PLATFORM_SPEC",
            "source_description": "MetaTrader 5 Python integration",
            "observed_at_utc": observed_at.isoformat(),
            "freshness": "capture timestamp recorded; reviewer must assess age",
            "broker": "Exness",
            "account_type": "Standard Cent (indicated, not conclusive)",
            "verification_status": "RAW_VALUE_CAPTURED" if value is not None else "MISSING",
        }
        for key, value in fields.items()
    ]


def _quote(mt5: Any, symbol: str, info: Any, observed: datetime) -> dict[str, Any]:
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return {
            "symbol": symbol,
            "status": "UNAVAILABLE",
            "reason": "missing_quote",
            "bid": None,
            "ask": None,
            "quote_at_utc": None,
            "quote_age_seconds": None,
            "observed_at_utc": observed.isoformat(),
            "spread_price": None,
            "spread_points": None,
            "spread_pips": None,
        }
    bid, ask = number(getattr(tick, "bid", None)), number(getattr(tick, "ask", None))
    point = number(getattr(info, "point", None))
    digits = getattr(info, "digits", None)
    if isinstance(digits, int) and not isinstance(digits, bool) and 0 <= digits <= 10:
        # MT5 returns binary floats: quantise to the quote precision so the spread is exact
        quantum = Decimal(1).scaleb(-digits)
        bid = bid.quantize(quantum) if bid is not None else None
        ask = ask.quantize(quantum) if ask is not None else None
        point = point.quantize(quantum) if point is not None else None
    valid = bid is not None and ask is not None and bid > 0 and ask > bid
    spread = ask - bid if valid else None
    points = spread / point if spread is not None and point is not None and point > 0 else None
    pip_size = point * 10 if point is not None and digits in (3, 5) else None
    quote_epoch = getattr(tick, "time", None)
    quote_at = datetime.fromtimestamp(quote_epoch, UTC).isoformat() if quote_epoch else None
    age_seconds = (
        (observed - datetime.fromtimestamp(quote_epoch, UTC)).total_seconds()
        if quote_epoch
        else None
    )
    future_dated = age_seconds is not None and age_seconds < 0
    status = (
        "INVALID"
        if not valid or future_dated
        else "STALE"
        if age_seconds is None or age_seconds > 60
        else "OBSERVED"
    )
    return {
        "symbol": symbol,
        "status": status,
        "reason": "bid_ask_missing_or_invalid"
        if not valid
        else "quote timestamp is later than capture timestamp"
        if future_dated
        else "quote older than 60 seconds or timestamp missing"
        if status == "STALE"
        else None,
        "bid": str(bid) if bid is not None else None,
        "ask": str(ask) if ask is not None else None,
        "spread_price": str(spread) if spread is not None else None,
        "spread_points": str(points) if points is not None else None,
        "spread_pips": str(spread / pip_size) if spread is not None and pip_size else None,
        "pip_conversion": "point*10 for 3/5 digit quote" if pip_size else "UNESTABLISHED",
        "quote_at_utc": quote_at,
        "quote_age_seconds": age_seconds,
        "observed_at_utc": observed.isoformat(),
    }


def collect(
    mt5: Any,
    *,
    terminal_path: str | None = None,
    duration: int = 0,
    interval: float = 1.0,
    symbols: tuple[str, ...] | list[str] | None = None,
    reference_volumes: tuple[Decimal, ...] = (Decimal("0.01"),),
    sleeper=time.sleep,
    clock=time.monotonic,
) -> dict[str, Any]:
    """Capture supported symbols. ``duration`` is bounded to 24 hours and zero means snapshot."""
    if duration < 0 or duration > 86400 or interval <= 0:
        raise ValueError("duration must be 0..86400 seconds and interval must be positive")
    requested = _validate_requested_symbols(symbols)
    try:
        verified_path = find_running_terminal(terminal_path)
    except MarketUnavailable as exc:
        raise RuntimeError(f"MT5 terminal safety check failed: {exc}") from None
    if not mt5.initialize(verified_path):
        err = mt5.last_error() if hasattr(mt5, "last_error") else "unavailable"
        raise RuntimeError(f"MT5 attach failed for the verified running terminal (error {err}).")
    try:
        terminal = mt5.terminal_info()
        account = mt5.account_info()
        if terminal is None or account is None:
            raise RuntimeError("MT5 terminal is not connected to an account.")
        company = str(getattr(terminal, "company", ""))
        server_name = str(getattr(account, "server", ""))
        company_match = "exness" in company.casefold()
        server_match = "exness" in server_name.casefold()
        if not (company_match or server_match):
            raise RuntimeError(
                "Neither terminal company nor connected account server identifies Exness; "
                "collection refused. Server name is intentionally not displayed."
            )
        symbols = mt5.symbols_get()
        if symbols is None:
            raise RuntimeError("MT5 returned no symbol list.")
        available = {str(getattr(info, "name", "")): info for info in symbols}
        unavailable = [symbol for symbol in requested or () if symbol not in available]
        if unavailable:
            raise RuntimeError("Requested MT5 symbol(s) unavailable: " + ", ".join(unavailable))
        account_currency = str(getattr(account, "currency", ""))
        if account_currency != EXPECTED["account_currency"]:
            raise RuntimeError(
                f"Connected account currency {account_currency or 'unknown'} is not "
                f"{EXPECTED['account_currency']}: Johanna's configuration is Exness Standard "
                "Cent (USC). A Standard (USD) or other account is not applicable, so cost "
                "evidence collection is refused."
            )
        currency_field = evaluate_account({"currency": account_currency}, {})["fields"]["currency"]
        if (
            currency_field.get("status") != VERIFIED
            or (currency_field.get("unit") or {}).get("kind") != "cent"
        ):
            raise RuntimeError("USC was not recognised as a cent unit; collection refused.")
        observation_start = utc_now()
        records, rows, sampling = [], [], []
        skipped_non_forex = 0
        info_by_symbol: dict[str, Any] = {}
        for info in symbols:
            symbol = str(getattr(info, "name", ""))
            if requested is not None and symbol not in requested:
                continue
            is_forex, base, quote = forex_identity(info)
            if not is_forex:
                skipped_non_forex += 1
                continue
            spec_fields = {
                "description": getattr(info, "description", None),
                "currency_base": getattr(info, "currency_base", None),
                "currency_profit": getattr(info, "currency_profit", None),
                "currency_margin": getattr(info, "currency_margin", None),
                "trade_calc_mode": getattr(info, "trade_calc_mode", None),
                "trade_mode": getattr(info, "trade_mode", None),
                "point": getattr(info, "point", None),
                "digits": getattr(info, "digits", None),
                "trade_tick_size": getattr(info, "trade_tick_size", None),
                "trade_tick_value": getattr(info, "trade_tick_value", None),
                "spread": getattr(info, "spread", None),
                "trade_contract_size": getattr(info, "trade_contract_size", None),
                "volume_min": getattr(info, "volume_min", None),
                "volume_max": getattr(info, "volume_max", None),
                "volume_step": getattr(info, "volume_step", None),
                "volume_limit": getattr(info, "volume_limit", None),
                "trade_exemode": getattr(info, "trade_exemode", None),
                "trade_fill_flags": getattr(info, "filling_mode", None),
                "swap_mode": getattr(info, "swap_mode", None),
                "swap_long": getattr(info, "swap_long", None),
                "swap_short": getattr(info, "swap_short", None),
                "swap_rollover3days": getattr(info, "swap_rollover3days", None),
                "swap_currency": None,
            }
            contract_size = number(spec_fields["trade_contract_size"])
            point = number(spec_fields["point"])
            tick_size = number(spec_fields["trade_tick_size"])
            volume_min = number(spec_fields["volume_min"])
            volume_max = number(spec_fields["volume_max"])
            volume_step = number(spec_fields["volume_step"])
            volume_limit = number(spec_fields["volume_limit"])
            issues = []
            if contract_size is None or contract_size <= 0:
                issues.append("contract_size_missing_or_nonpositive")
            if point is None or point <= 0 or tick_size is None or tick_size <= 0:
                issues.append("point_or_tick_size_missing_or_nonpositive")
            if (
                volume_min is None
                or volume_max is None
                or volume_step is None
                or volume_min <= 0
                or volume_step <= 0
                or volume_max < volume_min
            ):
                issues.append("volume_limits_missing_or_invalid")
            if volume_limit is None or volume_limit < 0:
                issues.append("volume_limit_missing_or_invalid")
            units = {
                "point": "price units",
                "trade_tick_size": "price units",
                "trade_tick_value": "USC (account currency) per tick per 1.0 lot",
                "spread": "points",
                "trade_contract_size": "MT5 contract units per lot",
                "volume_min": "lots",
                "volume_max": "lots",
                "volume_step": "lots",
                "volume_limit": "lots",
                "swap_long": _swap_unit(spec_fields["swap_mode"]),
                "swap_short": _swap_unit(spec_fields["swap_mode"]),
                "swap_rollover3days": "weekday enum as MT5 exposes",
            }
            rows.extend(_field_rows(symbol, spec_fields, units, observation_start))
            record = {
                "symbol": symbol,
                "classification": "FOREX",
                "base_currency": base,
                "quote_currency": quote,
                "specifications": {k: raw(v) for k, v in spec_fields.items()},
                "specification_unavailable": [k for k, v in spec_fields.items() if v is None],
                "specification_issues": issues,
                "quotes": [],
            }
            records.append(record)
            info_by_symbol[symbol] = info
        end = clock() + duration
        while True:
            stamp = utc_now()
            for record in records:
                q = _quote(mt5, record["symbol"], info_by_symbol[record["symbol"]], stamp)
                record["quotes"].append(q)
                quote_rows = _field_rows(
                    record["symbol"],
                    {
                        k: q.get(k)
                        for k in ("bid", "ask", "spread_price", "spread_points", "spread_pips")
                    },
                    {
                        "bid": "price units",
                        "ask": "price units",
                        "spread_price": "price units",
                        "spread_points": "points",
                        "spread_pips": "pips",
                    },
                    stamp,
                )
                for row in quote_rows:
                    row.update(
                        quote_at_utc=q.get("quote_at_utc"),
                        quote_age_seconds=q.get("quote_age_seconds"),
                        quote_quality_status=q["status"],
                    )
                rows.extend(quote_rows)
            sampling.append(stamp.isoformat())
            if duration == 0 or clock() >= end:
                break
            sleeper(min(interval, max(0.0, end - clock())))
        margin = []
        for record in records:
            for volume in reference_volumes:
                observed = utc_now()
                ask = record["quotes"][-1].get("ask")
                result = (
                    mt5.order_calc_margin(
                        mt5.ORDER_TYPE_BUY, record["symbol"], float(volume), float(ask)
                    )
                    if ask is not None
                    else None
                )
                margin.append(
                    {
                        "symbol": record["symbol"],
                        "volume_lots": str(volume),
                        "order_type": "BUY",
                        "price": record["quotes"][-1].get("ask"),
                        "account_currency": account_currency,
                        "margin": raw(result),
                        "margin_unit": "USC (account currency, as returned by MT5)",
                        "margin_usd_equivalent": _usd(result),
                        "conversion": f"USD = USC / {USC_PER_USD} (cent unit; explicit, "
                        "display only)",
                        "status": "CALCULATED" if result is not None else "UNAVAILABLE",
                        "observed_at_utc": observed.isoformat(),
                        "method": "MT5 order_calc_margin; illustrative",
                    }
                )
        applicability = _production_applicability(
            mt5, currency_field, info_by_symbol, selected_symbols=requested
        )
        verification = _account_verification(account, account_currency, applicability)
        if verification["status"] == "CONTRADICTED":
            raise RuntimeError(
                "Tick values contradict the USC cent unit: account applicability is "
                "contradicted, so no evidence is retained."
            )
        summaries = {}
        for record in records:
            valid_quotes = [q for q in record["quotes"] if q["status"] == "OBSERVED"]
            spreads = [Decimal(q["spread_price"]) for q in valid_quotes]
            if spreads:
                summaries[record["symbol"]] = {
                    "minimum": str(min(spreads)),
                    "median": str(Decimal(str(statistics.median(spreads)))),
                    "mean": str(sum(spreads) / len(spreads)),
                    "maximum": str(max(spreads)),
                    "observations": len(spreads),
                    "period_start_utc": valid_quotes[0]["observed_at_utc"],
                    "period_end_utc": valid_quotes[-1]["observed_at_utc"],
                    "typical_cost_claim": False,
                    "note": (
                        "sampled spreads are not necessarily representative typical trading costs"
                    ),
                }
        return {
            "schema": "johanna.mt5_cost_capture",
            "schema_version": 1,
            "broker": "Exness",
            "broker_verification": {
                "status": "MATCHED",
                "matched_by": "terminal_company" if company_match else "account_server",
                "server_value_excluded": True,
            },
            "expected_configuration": EXPECTED,
            "account_type": verification,
            "account": {
                "currency": account_currency,
                "currency_unit": {"kind": "cent", "major": "USD", "units_per_major": USC_PER_USD},
                "leverage": raw(getattr(account, "leverage", None)),
                "leverage_unit": "1:N (MT5 account leverage)",
                "margin_mode": raw(getattr(account, "margin_mode", None)),
                "trade_mode": _ACCOUNT_TRADE_MODES.get(getattr(account, "trade_mode", None)),
            },
            "production_applicability": applicability,
            "account_identifiers_excluded": True,
            "history_accessed": False,
            "trading_functions_called": [],
            "collected_at_utc": observation_start.isoformat(),
            "sampling": {
                "mode": "bounded" if duration else "snapshot",
                "requested_duration_seconds": duration,
                "interval_seconds": interval if duration else None,
                "completed_samples": len(sampling),
            },
            "symbols_discovered": len(symbols),
            "forex_instruments": len(records),
            "non_forex_excluded": skipped_non_forex,
            "instruments": records,
            "spread_summary_by_symbol_price_units": summaries,
            "margin_calculations": margin,
            "commission": {
                "status": "UNVERIFIED",
                "value": None,
                "applicability": "Exness Standard Cent only (Standard account terms are never "
                "borrowed)",
                "source_url": STANDARD_CENT_SOURCE,
                "source_status": "NOT_RETRIEVED",
                "reason": "the official Standard Cent terms could not be retrieved "
                "automatically (the Exness Help Centre refuses automated requests); the "
                "verbatim, dated statement must be supplied for review",
                "mt5_symbol_specification": "MT5 symbol properties expose no commission rate",
                "account_history": "not read (not authorised)",
            },
            "slippage": {
                "status": "UNVERIFIED",
                "reason": "No trades placed and no execution history accessed",
            },
            "provenance": {
                "source_type": "MT5_PLATFORM_SPEC_AND_LIVE_QUOTES",
                "collection_method": (
                    "MetaTrader5 Python integration attached to verified running terminal"
                ),
                "observation_start_utc": observation_start.isoformat(),
                "validity": "snapshot only; freshness assessed at review; no production approval",
            },
            "csv_rows": rows,
        }
    finally:
        mt5.shutdown()


def _swap_unit(mode: Any) -> str:
    return {
        0: "swap disabled",
        1: "points per lot per rollover",
        4: "USC (deposit currency) per lot per rollover",
    }.get(mode, f"MT5 swap mode {mode} (not converted)")


def _usd(value: Any) -> str | None:
    amount = number(value) if value is not None else None
    return str(amount / USC_PER_USD) if amount is not None else None


def _plain(info: Any) -> dict[str, Any]:
    if hasattr(info, "_asdict"):
        return dict(info._asdict())
    return dict(vars(info))


def _production_applicability(
    mt5: Any,
    currency_field: dict[str, Any],
    info_by_symbol: dict[str, Any],
    *,
    selected_symbols: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Validate Johanna's supported instruments with the production parser
    (``account_intelligence.evaluate_instrument``): the same field checks, tick-value / cent
    reconciliation and broker-terms fingerprint the Risk Engine verifies. Nothing is approved."""
    out: dict[str, Any] = {}
    now = utc_now()
    for symbol in selected_symbols or SUPPORTED_INSTRUMENTS:
        info = info_by_symbol.get(symbol)
        if info is None:
            out[symbol] = {"status": "UNAVAILABLE", "reason": "symbol not offered", "fields": {}}
            continue
        tick = mt5.symbol_info_tick(symbol)
        tick_data = {}
        if tick is not None:
            tick_data = {
                "bid": getattr(tick, "bid", None),
                "ask": getattr(tick, "ask", None),
                "time_utc": datetime.fromtimestamp(tick.time, UTC)
                if getattr(tick, "time", None)
                else None,
            }
        report = evaluate_instrument(
            symbol[:6],
            {"broker_symbol": symbol, "spec": _plain(info), "tick": tick_data, "retrieved_at": now},
            currency_field,
            now=now,
            stale_after=timedelta(seconds=_QUOTE_STALE_SECONDS),
        )
        fields = report["fields"]
        unverified = [
            k for k in BROKER_TERM_FIELDS if (fields.get(k) or {}).get("status") != VERIFIED
        ]
        tick_check = next((c for c in report["checks"] if c["check"] == "tick_value"), None)
        spec = {k: (fields.get(k) or {}).get("value") for k in BROKER_TERM_FIELDS}
        fingerprint = (
            broker_terms_fingerprint(symbol, "USC", "cent", spec) if not unverified else None
        )
        out[symbol] = {
            "status": "VALIDATED" if not unverified else "INCOMPLETE",
            "unverified_broker_term_fields": unverified,
            "tick_value_check": tick_check,
            "broker_terms_fingerprint": fingerprint,
            "fingerprint_basis": "cost_evidence.broker_terms_fingerprint(symbol, USC, cent, "
            "validated spec) -- identical to the Risk Engine's live check",
            "fields": {
                k: {"value": v.get("value"), "status": v.get("status"), "unit": v.get("unit")}
                for k, v in fields.items()
            },
            "quote_freshness": (report.get("quote") or {}).get("freshness"),
        }
    return out


def _account_verification(
    account: Any, currency: str, applicability: dict[str, Any]
) -> dict[str, Any]:
    """Standard Cent applicability: indicated by evidence, never asserted from USC alone."""
    checks = [
        (applicability.get(s) or {}).get("tick_value_check") or {} for s in SUPPORTED_INSTRUMENTS
    ]
    states = {c.get("status") for c in checks if c}
    cent_symbols = all(
        s in applicability and applicability[s]["status"] != "UNAVAILABLE"
        for s in SUPPORTED_INSTRUMENTS
    )
    indicators = {
        "account_currency_usc": currency == "USC",
        "cent_unit_confirmed_by_tick_values": "consistent" in states
        and "discrepancy" not in states,
        "cent_suffix_symbols_present": cent_symbols,
    }
    if "discrepancy" in states:
        status = "CONTRADICTED"
    elif all(indicators.values()):
        status = "INDICATED_NOT_CONCLUSIVE"
    else:
        status = "NOT_ESTABLISHED"
    return {
        "expected": EXPECTED["account_type"],
        "value": None,
        "status": status,
        "conclusive": False,
        "indicators": indicators,
        "reason": "MT5 exposes no account-type field. USC, the cent unit confirmed by tick "
        "values and the c-suffix symbols are consistent with Standard Cent but do not by "
        "themselves prove the account type; conclusive verification needs the account type "
        "as shown in the Exness Personal Area or official Exness confirmation, supplied by "
        "the user. Evidence stays PENDING until then.",
        "sources": [STANDARD_CENT_SOURCE, ACCOUNT_CURRENCIES_SOURCE],
    }


def write_report(report: dict[str, Any], output: Path) -> tuple[Path, Path]:
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(report["collected_at_utc"]).strftime("%Y%m%dT%H%M%SZ")
    payload = {k: v for k, v in report.items() if k != "csv_rows"}
    csv_fields = (
        "symbol",
        "field",
        "raw_value",
        "unit",
        "status",
        "source_type",
        "source_description",
        "observed_at_utc",
        "quote_at_utc",
        "quote_age_seconds",
        "quote_quality_status",
        "freshness",
        "broker",
        "account_type",
        "verification_status",
    )
    for sequence in range(10000):
        suffix = "" if sequence == 0 else f"-{sequence:02d}"
        stem = f"mt5-cost-evidence-{stamp}{suffix}"
        json_path, csv_path = output / f"{stem}.json", output / f"{stem}.csv"
        if json_path.exists() or csv_path.exists():
            continue
        created_json = False
        try:
            with json_path.open("x", encoding="utf-8", newline="\n") as stream:
                created_json = True
                json.dump(payload, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
            with csv_path.open("x", newline="", encoding="utf-8-sig") as stream:
                writer = csv.DictWriter(stream, fieldnames=csv_fields)
                writer.writeheader()
                writer.writerows(report["csv_rows"])
            return json_path, csv_path
        except FileExistsError:
            if created_json:
                json_path.unlink(missing_ok=True)
    raise FileExistsError("Could not allocate a unique JSON/CSV evidence filename.")


def _validate_requested_symbols(
    symbols: tuple[str, ...] | list[str] | None,
) -> tuple[str, ...] | None:
    if symbols is None:
        return None
    if not symbols:
        raise ValueError("--symbols requires one or more supported broker symbols")
    invalid = [symbol for symbol in symbols if pair_legs(symbol) is None]
    if invalid:
        raise ValueError("Invalid instrument symbol(s): " + ", ".join(invalid))
    unsupported = [symbol for symbol in symbols if symbol not in SUPPORTED_INSTRUMENTS]
    if unsupported:
        raise ValueError(
            "Unknown/unsupported broker symbol(s): "
            + ", ".join(unsupported)
            + f"; supported symbols: {', '.join(SUPPORTED_INSTRUMENTS)}"
        )
    if len(set(symbols)) != len(symbols):
        raise ValueError("Duplicate symbols are not allowed")
    return tuple(symbols)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--duration",
        type=int,
        default=0,
        help="bounded sample duration in seconds (0=snapshot, max=86400)",
    )
    parser.add_argument("--interval", type=float, default=1.0, help="sample interval in seconds")
    parser.add_argument(
        "--symbols",
        nargs="+",
        metavar="SYMBOL",
        help="exact supported broker symbol(s); omit to capture every available forex symbol",
    )
    parser.add_argument(
        "--terminal-path", help="full path for the intended already-running terminal"
    )
    parser.add_argument("--output", type=Path, default=REPO / "artifacts" / "mt5-cost-evidence")
    args = parser.parse_args()
    try:
        mt5 = importlib.import_module("MetaTrader5")
    except ImportError:
        print(
            "MetaTrader5 package unavailable. In Windows PowerShell run: "
            '.\\.venv311\\Scripts\\python.exe -m pip install -e ".[mt5]"',
            file=sys.stderr,
        )
        return 2
    try:
        report = collect(
            mt5,
            terminal_path=args.terminal_path,
            duration=args.duration,
            interval=args.interval,
            symbols=args.symbols,
        )
        json_path, csv_path = write_report(report, args.output)
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "forex_instruments": report["forex_instruments"],
                "symbols_discovered": report["symbols_discovered"],
                "json": str(json_path),
                "csv": str(csv_path),
                "account_type": report["account_type"]["status"],
                "production_applicability": {
                    k: v["status"] for k, v in report["production_applicability"].items()
                },
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
