"""Bounded, read-only diagnostic for locally accessible MT5 M15 history.

Run from the repository root while the intended MT5 terminal is already open and connected.
This attaches only to a terminal verified as running; it never launches or repairs MT5.
"""

from __future__ import annotations

import argparse
import importlib
import math
import os
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from johanna.infrastructure.config import AppConfig  # noqa: E402
from johanna.integrations.adapters.mt5 import ServerClock  # noqa: E402
from johanna.integrations.live_market import MarketUnavailable, find_running_terminal  # noqa: E402

SYMBOLS = ("EURUSDc", "GBPUSDc", "USDJPYc")
SAMPLE_BARS = 2_000
POSITION_CAP = 1_048_576
MAX_GAP_DETAILS = 20
BOUNDARY_POSITIONS = (
    65_536,
    73_728,
    81_920,
    90_112,
    98_304,
    106_496,
    114_688,
    122_880,
    131_072,
)
USER_OBSERVED_MAX_BARS = 100_000
DEFAULT_OUTPUT_DIR = Path("artifacts/mt5-cost-evidence/m15-history-availability")
DEFAULT_REPRO_OUTPUT_DIR = Path("artifacts/mt5-cost-evidence/m15-reproducibility-check")
REPORT_PATH = REPO / DEFAULT_OUTPUT_DIR / "REPORT.md"
REPRO_REQUESTS = (
    ("EURUSDc", "M15", 98_304, 1),
    ("EURUSDc", "M15", 106_496, 1),
    ("GBPUSDc", "M15", 65_536, 1),
    ("GBPUSDc", "M15", 73_728, 1),
    ("USDJPYc", "M15", 65_536, 1),
    ("USDJPYc", "M15", 73_728, 1),
)
REPRO_PREVIOUS_SUCCESSES = {
    ("EURUSDc", 98_304),
    ("GBPUSDc", 65_536),
    ("USDJPYc", 65_536),
}


def _field(row: Any, name: str) -> Any:
    if isinstance(row, dict):
        return row.get(name)
    dtype = getattr(row, "dtype", None)
    field_names = getattr(dtype, "names", None)
    if field_names is not None:
        return row[name] if name in field_names else None
    return getattr(row, name, None)


def _has_field(row: Any, name: str) -> bool:
    if isinstance(row, dict):
        return name in row
    dtype = getattr(row, "dtype", None)
    field_names = getattr(dtype, "names", None)
    if field_names is not None:
        return name in field_names
    return hasattr(row, name)


def _error_code(mt5: Any) -> int | None:
    return _last_error(mt5)[0]


def _last_error(mt5: Any) -> tuple[int | None, str | None]:
    try:
        value = mt5.last_error()
        code = value[0] if value else None
        if isinstance(code, int) and not isinstance(code, bool):
            numeric_code = code
        elif isinstance(code, str) and code.lstrip("-").isdigit():
            numeric_code = int(code)
        else:
            numeric_code = None
        description = value[1] if value and len(value) > 1 else None
        if not isinstance(description, str):
            description = None
        elif description:
            description = " ".join(description.split())[:300]
        return numeric_code, description
    except Exception:
        return None, None


def _utc(epoch: Any, clock: ServerClock) -> str | None:
    try:
        return clock.to_utc(float(epoch)).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError):
        return None


def _analyse_rows(rows: list[Any], clock: ServerClock) -> dict[str, Any]:
    rows = list(rows)
    epochs: list[float] = []
    for row in rows:
        try:
            epochs.append(float(_field(row, "time")))
        except (TypeError, ValueError):
            continue
    duplicates = sum(count - 1 for count in Counter(epochs).values() if count > 1)
    ordered = len(epochs) == len(rows) and all(a < b for a, b in zip(epochs, epochs[1:]))
    sorted_epochs = sorted(set(epochs))
    gaps: list[dict[str, Any]] = []
    elapsed_gap_count = 0
    for start, end in zip(sorted_epochs, sorted_epochs[1:]):
        delta = end - start
        if delta > 900:
            elapsed_gap_count += 1
            if len(gaps) < MAX_GAP_DETAILS:
                gaps.append(
                    {
                        "from_utc": _utc(start, clock),
                        "to_utc": _utc(end, clock),
                        "interval_seconds": int(delta),
                    }
                )

    spread_present = bool(rows) and all(_has_field(row, "spread") for row in rows)
    spreads = []
    if spread_present:
        for row in rows:
            try:
                value = float(_field(row, "spread"))
                if value == value and abs(value) != float("inf"):
                    spreads.append(value)
            except (TypeError, ValueError):
                pass

    valid_ohlc = 0
    for row in rows:
        try:
            o, h, low, c = (float(_field(row, key)) for key in ("open", "high", "low", "close"))
            if all(value > 0 and abs(value) != float("inf") for value in (o, h, low, c)) and (
                low <= min(o, c) <= max(o, c) <= h
            ):
                valid_ohlc += 1
        except (TypeError, ValueError):
            pass
    return {
        "bars_examined": len(rows),
        "raw_timestamps_ordered": ordered,
        "duplicate_timestamp_count": duplicates,
        "earliest_sample_utc": _utc(min(epochs), clock) if epochs else None,
        "latest_sample_utc": _utc(max(epochs), clock) if epochs else None,
        "elapsed_gap_count": elapsed_gap_count,
        "gap_details": gaps,
        "gap_details_truncated": elapsed_gap_count > len(gaps),
        "spread_field_present": spread_present,
        "spread_populated_count": len(spreads),
        "spread_nonzero_count": sum(value != 0 for value in spreads),
        "ohlc_valid_count": valid_ohlc,
        "ohlc_invalid_count": len(rows) - valid_ohlc,
    }


def _coverage_probe(mt5: Any, symbol: str, clock: ServerClock) -> dict[str, Any]:
    """Exponential then binary single-bar probes, capped at POSITION_CAP."""
    calls = 0
    codes: list[int] = []
    last_successful_probe: dict[str, Any] | None = None
    first_failed_probe: dict[str, Any] | None = None
    first_empty_probe: dict[str, Any] | None = None

    def read(position: int) -> list[Any] | None:
        nonlocal calls, last_successful_probe, first_failed_probe, first_empty_probe
        calls += 1
        try:
            result = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, position, 1)
        except Exception as exc:
            result = None
            failure_kind = "EXCEPTION"
            failure_type = type(exc).__name__
        else:
            failure_kind = "NONE"
            failure_type = None
        if result is None:
            code, description = _last_error(mt5)
            if code is not None:
                codes.append(code)
            if first_failed_probe is None:
                first_failed_probe = {
                    "position": position,
                    "response_status": failure_kind,
                    "failure_type": failure_type,
                    "error_code": code,
                    "error_description": description,
                }
            return None
        rows = list(result)
        if not rows:
            if first_empty_probe is None:
                first_empty_probe = {
                    "position": position,
                    "response_status": "EMPTY",
                    "response_nonempty": False,
                }
            return rows
        try:
            timestamp = _utc(_field(rows[0], "time"), clock)
        except Exception:
            timestamp = None
        last_successful_probe = {
            "position": position,
            "response_nonempty": True,
            "timestamp_utc": timestamp,
            "timestamp_valid": timestamp is not None,
        }
        return rows

    def observations() -> dict[str, Any]:
        return {
            "last_successful_probe": last_successful_probe,
            "first_failed_probe": first_failed_probe,
            "first_empty_probe": first_empty_probe,
        }

    first = read(1)
    if first is None:
        return {
            "status": "INCONCLUSIVE",
            "probe_count": calls,
            "error_codes": codes,
            **observations(),
        }
    if not first:
        return {
            "status": "UNAVAILABLE",
            "probe_count": calls,
            "error_codes": codes,
            **observations(),
        }
    known, candidate = 1, 2
    while candidate <= POSITION_CAP:
        result = read(candidate)
        if result is None:
            return {
                "status": "INCONCLUSIVE",
                "probe_count": calls,
                "error_codes": codes,
                **observations(),
            }
        if not result:
            break
        known, candidate = candidate, candidate * 2
    if candidate > POSITION_CAP:
        row = read(POSITION_CAP)
        stamp = _utc(_field(row[0], "time"), clock) if row else None
        return {
            "status": "INCOMPLETE_LOWER_BOUND",
            "oldest_verified_utc": stamp,
            "probe_count": calls,
            "position_cap": POSITION_CAP,
            "error_codes": codes,
            **observations(),
        }

    # Locate the oldest accessible position without fetching a bulk historical range.
    low, high = known, candidate
    while high - low > 1:
        middle = (low + high) // 2
        result = read(middle)
        if result is None:
            return {
                "status": "INCONCLUSIVE",
                "probe_count": calls,
                "error_codes": codes,
                **observations(),
            }
        if result:
            low = middle
        else:
            high = middle
    oldest = read(low)
    stamp = _utc(_field(oldest[0], "time"), clock) if oldest else None
    return {
        "status": "VERIFIED_TERMINAL_BOUNDARY",
        "oldest_verified_utc": stamp,
        "probe_count": calls,
        "warning": "Terminal-accessible boundary only; broker-wide history is not proven.",
        "error_codes": codes,
        **observations(),
    }


def _ohlc_quality(row: Any) -> tuple[bool, bool]:
    names = ("open", "high", "low", "close")
    present = all(_has_field(row, name) for name in names)
    if not present:
        return False, False
    try:
        open_, high, low, close = (float(_field(row, name)) for name in names)
    except (TypeError, ValueError):
        return True, False
    valid = all(math.isfinite(value) and value > 0 for value in (open_, high, low, close))
    valid = valid and low <= min(open_, close) <= max(open_, close) <= high
    return True, valid


def probe_boundary_position(
    mt5: Any, symbol: str, position: int, clock: ServerClock
) -> dict[str, Any]:
    """Request one bounded M15 position and preserve its result without inferring continuity."""
    try:
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, position, 1)
    except Exception as exc:
        code, description = _last_error(mt5)
        return {
            "symbol": symbol,
            "timeframe": "M15",
            "position": position,
            "request_status": "NONE",
            "returned_bar_count": None,
            "timestamp_utc": None,
            "timestamp_valid": False,
            "ohlc_fields_present": False,
            "ohlc_valid": False,
            "spread_field_present": False,
            "error_code": code,
            "error_description": description,
            "request_exception_type": type(exc).__name__,
        }
    if rates is None:
        code, description = _last_error(mt5)
        return {
            "symbol": symbol,
            "timeframe": "M15",
            "position": position,
            "request_status": "NONE",
            "returned_bar_count": None,
            "timestamp_utc": None,
            "timestamp_valid": False,
            "ohlc_fields_present": False,
            "ohlc_valid": False,
            "spread_field_present": False,
            "error_code": code,
            "error_description": description,
        }
    rows = list(rates)
    if not rows:
        return {
            "symbol": symbol,
            "timeframe": "M15",
            "position": position,
            "request_status": "EMPTY",
            "returned_bar_count": 0,
            "timestamp_utc": None,
            "timestamp_valid": False,
            "ohlc_fields_present": False,
            "ohlc_valid": False,
            "spread_field_present": False,
            "error_code": None,
            "error_description": None,
        }
    row = rows[0]
    try:
        timestamp = _utc(_field(row, "time"), clock)
    except Exception:
        timestamp = None
    ohlc_present, ohlc_valid = _ohlc_quality(row)
    return {
        "symbol": symbol,
        "timeframe": "M15",
        "position": position,
        "request_status": "NONEMPTY",
        "returned_bar_count": len(rows),
        "timestamp_utc": timestamp,
        "timestamp_valid": timestamp is not None,
        "ohlc_fields_present": ohlc_present,
        "ohlc_valid": ohlc_valid,
        "spread_field_present": _has_field(row, "spread"),
        "error_code": None,
        "error_description": None,
    }


def probe_boundary_symbol(mt5: Any, symbol: str, clock: ServerClock) -> list[dict[str, Any]]:
    """Check an exact symbol and request only the fixed boundary positions for it."""
    try:
        info = mt5.symbol_info(symbol)
    except Exception:
        info = None
    if info is None or _field(info, "name") != symbol:
        return [
            {
                "symbol": symbol,
                "timeframe": "M15",
                "position": position,
                "request_status": "NOT_REQUESTED",
                "returned_bar_count": None,
                "timestamp_utc": None,
                "timestamp_valid": False,
                "ohlc_fields_present": False,
                "ohlc_valid": False,
                "spread_field_present": False,
                "error_code": None,
                "error_description": "Exact symbol unavailable; no rates request was made.",
            }
            for position in BOUNDARY_POSITIONS
        ]
    was_visible = bool(_field(info, "visible"))
    selected_here = False
    try:
        if not was_visible:
            selected_here = bool(mt5.symbol_select(symbol, True))
        if not was_visible and not selected_here:
            return [
                {
                    "symbol": symbol,
                    "timeframe": "M15",
                    "position": position,
                    "request_status": "NOT_REQUESTED",
                    "returned_bar_count": None,
                    "timestamp_utc": None,
                    "timestamp_valid": False,
                    "ohlc_fields_present": False,
                    "ohlc_valid": False,
                    "spread_field_present": False,
                    "error_code": None,
                    "error_description": (
                        "Exact symbol was not selectable; no rates request was made."
                    ),
                }
                for position in BOUNDARY_POSITIONS
            ]
        return [
            probe_boundary_position(mt5, symbol, position, clock) for position in BOUNDARY_POSITIONS
        ]
    finally:
        if selected_here:
            try:
                mt5.symbol_select(symbol, False)
            except Exception:
                pass


def classify_boundary_pattern(results: list[dict[str, Any]]) -> str:
    """Compare point results with the user-observed 100,000 setting; never infer causality."""
    expected = {(symbol, position) for symbol in SYMBOLS for position in BOUNDARY_POSITIONS}
    if len(results) != len(expected) or any(not isinstance(item, dict) for item in results):
        return "INCONCLUSIVE"
    try:
        combinations = Counter((item.get("symbol"), item.get("position")) for item in results)
    except TypeError:
        return "INCONCLUSIVE"
    if set(combinations) != expected or any(count != 1 for count in combinations.values()):
        return "INCONCLUSIVE"

    recognized_statuses = {"NONEMPTY", "EMPTY", "NONE", "NOT_REQUESTED"}
    if any(
        not isinstance(item.get("request_status"), str)
        or item.get("request_status") not in recognized_statuses
        for item in results
    ):
        return "INCONCLUSIVE"
    if any(item["request_status"] in {"NONE", "NOT_REQUESTED"} for item in results):
        return "INCONCLUSIVE"
    if any(
        item["request_status"] == "NONEMPTY"
        and (
            item.get("returned_bar_count") != 1
            or item.get("timestamp_valid") is not True
            or item.get("ohlc_valid") is not True
        )
        for item in results
    ):
        return "INCONCLUSIVE"
    if any(
        item["request_status"] == "EMPTY" and item.get("returned_bar_count") != 0
        for item in results
    ):
        return "INCONCLUSIVE"
    contradictions = [
        item
        for item in results
        if (item["position"] <= USER_OBSERVED_MAX_BARS and item["request_status"] != "NONEMPTY")
        or (item["position"] > USER_OBSERVED_MAX_BARS and item["request_status"] == "NONEMPTY")
    ]
    if any(
        item["position"] <= USER_OBSERVED_MAX_BARS and item["request_status"] == "EMPTY"
        for item in results
    ):
        return "PATTERN NOT CONSISTENT WITH MAX-BARS LIMIT"
    if any(
        len({item["request_status"] for item in results if item["position"] == position}) > 1
        for position in BOUNDARY_POSITIONS
    ):
        return "INCONCLUSIVE"
    if contradictions:
        return "PATTERN NOT CONSISTENT WITH MAX-BARS LIMIT"
    if all(
        item["request_status"]
        == ("NONEMPTY" if item["position"] <= USER_OBSERVED_MAX_BARS else "EMPTY")
        for item in results
    ):
        return "PATTERN CONSISTENT WITH MAX-BARS LIMIT"
    return "INCONCLUSIVE"


def _repro_result(
    symbol: str,
    timeframe: str,
    position: int,
    requested_count: int,
    capture_time: datetime,
    status: str,
    *,
    returned_count: int | None = None,
    timestamp: str | None = None,
    timestamp_valid: bool = False,
    ohlc_present: bool = False,
    ohlc_valid: bool = False,
    spread_present: bool = False,
    error_code: int | None = None,
    error_description: str | None = None,
    reason: str | None = None,
    symbol_available: bool | None = None,
    symbol_visible: bool | None = None,
) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "position": position,
        "requested_bar_count": requested_count,
        "request_status": status,
        "returned_bar_count": returned_count,
        "timestamp_utc": timestamp,
        "timestamp_valid": timestamp_valid,
        "ohlc_fields_present": ohlc_present,
        "ohlc_valid": ohlc_valid,
        "spread_field_present": spread_present,
        "error_code": error_code,
        "error_description": error_description,
        "not_requested_reason": reason,
        "symbol_available": symbol_available,
        "symbol_visible": symbol_visible,
        "capture_timestamp_utc": (
            capture_time.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        ),
    }


def probe_reproducibility(mt5: Any, clock: ServerClock) -> list[dict[str, Any]]:
    """Make only the six fixed, single-bar M15 requests without selecting symbols."""
    symbol_state: dict[str, tuple[bool, str | None, bool | None, bool | None]] = {}
    for symbol in dict.fromkeys(request[0] for request in REPRO_REQUESTS):
        try:
            info = mt5.symbol_info(symbol)
        except Exception:
            info = None
        if info is None or _field(info, "name") != symbol:
            symbol_state[symbol] = (
                False,
                "Exact symbol unavailable; no rates request was made.",
                False,
                None,
            )
        elif _field(info, "visible") is not True:
            symbol_state[symbol] = (
                False,
                "Exact symbol is not already visible; no selection change or rates request"
                " was made.",
                True,
                bool(_field(info, "visible")) if _field(info, "visible") is not None else None,
            )
        else:
            symbol_state[symbol] = (True, None, True, True)

    output: list[dict[str, Any]] = []
    for symbol, timeframe, position, requested_count in REPRO_REQUESTS:
        captured_at = datetime.now(UTC)
        available, reason, symbol_available, symbol_visible = symbol_state[symbol]
        if not available:
            output.append(
                _repro_result(
                    symbol,
                    timeframe,
                    position,
                    requested_count,
                    captured_at,
                    "NOT_REQUESTED",
                    reason=reason,
                    symbol_available=symbol_available,
                    symbol_visible=symbol_visible,
                )
            )
            continue
        timeframe_code = getattr(mt5, "TIMEFRAME_M15", None)
        if timeframe_code is None:
            output.append(
                _repro_result(
                    symbol,
                    timeframe,
                    position,
                    requested_count,
                    captured_at,
                    "NOT_REQUESTED",
                    reason="MT5 package does not expose TIMEFRAME_M15.",
                    symbol_available=symbol_available,
                    symbol_visible=symbol_visible,
                )
            )
            continue
        try:
            rates = mt5.copy_rates_from_pos(symbol, timeframe_code, position, requested_count)
        except Exception as exc:
            code, description = _last_error(mt5)
            output.append(
                _repro_result(
                    symbol,
                    timeframe,
                    position,
                    requested_count,
                    captured_at,
                    "NONE",
                    error_code=code,
                    error_description=description,
                    reason=f"Request raised {type(exc).__name__}.",
                    symbol_available=symbol_available,
                    symbol_visible=symbol_visible,
                )
            )
            continue
        if rates is None:
            code, description = _last_error(mt5)
            output.append(
                _repro_result(
                    symbol,
                    timeframe,
                    position,
                    requested_count,
                    captured_at,
                    "NONE",
                    error_code=code,
                    error_description=description,
                    symbol_available=symbol_available,
                    symbol_visible=symbol_visible,
                )
            )
            continue
        rows = list(rates)
        if not rows:
            output.append(
                _repro_result(
                    symbol,
                    timeframe,
                    position,
                    requested_count,
                    captured_at,
                    "EMPTY",
                    returned_count=0,
                    symbol_available=symbol_available,
                    symbol_visible=symbol_visible,
                )
            )
            continue
        row = rows[0]
        try:
            timestamp = _utc(_field(row, "time"), clock)
        except Exception:
            timestamp = None
        ohlc_present, ohlc_valid = _ohlc_quality(row)
        output.append(
            _repro_result(
                symbol,
                timeframe,
                position,
                requested_count,
                captured_at,
                "NONEMPTY",
                returned_count=len(rows),
                timestamp=timestamp,
                timestamp_valid=timestamp is not None,
                ohlc_present=ohlc_present,
                ohlc_valid=ohlc_valid,
                spread_present=_has_field(row, "spread"),
                symbol_available=symbol_available,
                symbol_visible=symbol_visible,
            )
        )
    return output


def classify_reproducibility(results: list[dict[str, Any]]) -> str:
    """Compare six exact observations with prior broad success/failure outcomes."""
    if len(results) != len(REPRO_REQUESTS) or any(not isinstance(item, dict) for item in results):
        return "INCONCLUSIVE"
    try:
        observed = Counter(
            (item.get("symbol"), item.get("timeframe"), item.get("position")) for item in results
        )
    except TypeError:
        return "INCONCLUSIVE"
    expected = {(symbol, timeframe, position) for symbol, timeframe, position, _ in REPRO_REQUESTS}
    if set(observed) != expected or any(count != 1 for count in observed.values()):
        return "INCONCLUSIVE"
    by_request = {(item["symbol"], item["timeframe"], item["position"]): item for item in results}
    recognized = {"NONEMPTY", "EMPTY", "NONE", "NOT_REQUESTED"}
    matches: list[bool] = []
    for symbol, timeframe, position, count in REPRO_REQUESTS:
        item = by_request[(symbol, timeframe, position)]
        status = item.get("request_status")
        if (
            not isinstance(status, str)
            or status not in recognized
            or item.get("requested_bar_count") != count
        ):
            return "INCONCLUSIVE"
        if status == "NOT_REQUESTED":
            return "INCONCLUSIVE"
        if status == "NONEMPTY":
            if (
                item.get("returned_bar_count") != 1
                or item.get("timestamp_valid") is not True
                or item.get("ohlc_fields_present") is not True
                or item.get("ohlc_valid") is not True
            ):
                return "INCONCLUSIVE"
            current_success = True
        elif status == "EMPTY":
            if item.get("returned_bar_count") != 0:
                return "INCONCLUSIVE"
            current_success = False
        else:
            if item.get("error_code") is None:
                return "INCONCLUSIVE"
            current_success = False
        previous_success = (symbol, position) in REPRO_PREVIOUS_SUCCESSES
        matches.append(current_success == previous_success)
    if all(matches):
        return "REPRODUCIBLE"
    if any(matches):
        return "PARTIALLY REPRODUCIBLE"
    return "NOT REPRODUCIBLE"


def _not_requested_repro_results(reason: str) -> list[dict[str, Any]]:
    captured_at = datetime.now(UTC)
    return [
        _repro_result(
            symbol,
            timeframe,
            position,
            count,
            captured_at,
            "NOT_REQUESTED",
            reason=reason,
            symbol_available=None,
            symbol_visible=None,
        )
        for symbol, timeframe, position, count in REPRO_REQUESTS
    ]


def _not_requested_boundary_results(reason: str) -> list[dict[str, Any]]:
    return [
        {
            "symbol": symbol,
            "timeframe": "M15",
            "position": position,
            "request_status": "NOT_REQUESTED",
            "returned_bar_count": None,
            "timestamp_utc": None,
            "timestamp_valid": False,
            "ohlc_fields_present": False,
            "ohlc_valid": False,
            "spread_field_present": False,
            "error_code": None,
            "error_description": reason,
        }
        for symbol in SYMBOLS
        for position in BOUNDARY_POSITIONS
    ]


def inspect_symbol(mt5: Any, symbol: str, clock: ServerClock) -> dict[str, Any]:
    result: dict[str, Any] = {"symbol": symbol, "availability": "INCONCLUSIVE", "warnings": []}
    try:
        info = mt5.symbol_info(symbol)
    except Exception:
        info = None
    if info is None or _field(info, "name") != symbol:
        result.update(
            availability="UNAVAILABLE",
            selection_status="NOT_FOUND",
            warning="Exact symbol is not available in this terminal.",
        )
        return result

    was_visible = bool(_field(info, "visible"))
    selected_here = False
    try:
        if not was_visible:
            selected_here = bool(mt5.symbol_select(symbol, True))
        result["selection_status"] = (
            "ALREADY_SELECTED"
            if was_visible
            else ("SELECTABLE" if selected_here else "UNAVAILABLE")
        )
        if not was_visible and not selected_here:
            result["availability"] = "UNAVAILABLE"
            result["warning"] = "Exact symbol could not be selected in Market Watch."
            return result

        result["availability"] = "AVAILABLE"
        if not hasattr(mt5, "TIMEFRAME_M15"):
            result.update(
                availability="INCONCLUSIVE", warning="MT5 package exposes no M15 timeframe."
            )
            return result
        try:
            rows_value = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 1, SAMPLE_BARS)
        except Exception:
            rows_value = None
        if rows_value is None:
            code = _error_code(mt5)
            result.update(
                availability="INCONCLUSIVE",
                history_status="MT5_ERROR",
                error_codes=[code] if code is not None else [],
            )
            return result
        rows = list(rows_value)
        result.update(_analyse_rows(rows, clock))
        if not rows:
            result.update(
                availability="UNAVAILABLE",
                history_status="EMPTY",
                warning="M15 history query returned no bars.",
            )
            return result
        result["history_status"] = "VERIFIED_SAMPLE"
        coverage = _coverage_probe(mt5, symbol, clock)
        result["coverage"] = coverage
        result["availability"] = (
            "VERIFIED" if coverage["status"] == "VERIFIED_TERMINAL_BOUNDARY" else "INCONCLUSIVE"
        )
        if coverage["status"] == "INCONCLUSIVE":
            result["warnings"].append("Oldest accessible history could not be established.")
        return result
    finally:
        if selected_here:
            try:
                if not mt5.symbol_select(symbol, False):
                    result.setdefault("warnings", []).append(
                        "Could not restore original Market Watch selection."
                    )
            except Exception:
                result.setdefault("warnings", []).append(
                    "Could not restore original Market Watch selection."
                )


def build_report(
    results: list[dict[str, Any]],
    *,
    captured_at: datetime,
    connection_status: str,
    connection_error_code: Any = None,
    boundary_probe_results: list[dict[str, Any]] | None = None,
    boundary_verdict: str | None = None,
    reproducibility_results: list[dict[str, Any]] | None = None,
    reproducibility_verdict: str | None = None,
) -> str:
    captured_text = captured_at.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    error_text = str(connection_error_code) if connection_error_code is not None else "not reported"
    if reproducibility_results is not None:
        query_scope = [
            "- Query scope: exactly six fixed M15 single-bar requests; no recent sample, boundary",
            "  probe, retry, or search is run in reproducibility mode.",
        ]
        scope_label = f"- Exact symbols: {', '.join(SYMBOLS)}; timeframe: M15; targeted positions."
    elif boundary_probe_results is not None:
        query_scope = [
            "- Query scope: exact symbols; M15 single-bar requests at positions "
            + ", ".join(str(position) for position in BOUNDARY_POSITIONS)
            + ".",
            "- Boundary mode does not run the recent sample or exponential coverage probe.",
        ]
        scope_label = f"- Exact symbols: {', '.join(SYMBOLS)}; timeframe: M15; targeted positions."
    else:
        query_scope = [
            f"- Query limits: {SAMPLE_BARS} sample bars per symbol; logarithmic single-bar probes",
            f"  capped at position {POSITION_CAP}.",
        ]
        scope_label = (
            f"- Exact symbols: {', '.join(SYMBOLS)}; timeframe: M15; latest closed bars only."
        )
    lines = [
        "# M15 Historical Data Availability Diagnostic",
        "",
        f"- Captured at (UTC): {captured_text}",
        f"- Connection: {connection_status}",
        scope_label,
        *query_scope,
        f"- MT5 error code: {error_text}",
        "",
        "This is a history-availability diagnostic only. It does not approve data for replay or",
        "production cost assumptions.",
        "Coverage probes are sampled positions only and do not prove continuous historical",
        "coverage or establish that a failed probe is the oldest available candle.",
        "A spread field/value does not establish historical ask prices or an executable-side",
        "spread. Coverage boundaries describe data accessible through this terminal, not all",
        "broker history.",
        "Elapsed gaps are time differences between returned candles; they are not classified as",
        "missing candles and may include normal market closures or breaks.",
        "",
        "## Results",
        "",
    ]
    if reproducibility_results is not None:
        lines.extend(
            [
                "## Six-request reproducibility check",
                "",
                "**USER-OBSERVED CURRENT TERMINAL SETTING**",
                f"`max_bars_in_chart = {USER_OBSERVED_MAX_BARS}` "
                "(user-confirmed; not programmatically verified).",
                "This setting observation is not an API measurement and does not establish",
                "causation. Repeated responses establish only reproducibility of these point",
                "requests; they do not establish continuous history or broker-wide availability.",
                "- Reproducibility classification: "
                f"**{reproducibility_verdict or 'INCONCLUSIVE'}**",
                "",
                (
                    "| Symbol | TF | Position | Requested bars | Status | Returned bars | "
                    "Timestamp UTC | Time valid | OHLC fields | OHLC valid | Spread | "
                    "Error | Previous broad result | Comparison | Capture UTC | "
                    "Symbol available | Already visible |"
                ),
                "|---|---|---:|---:|---|---:|---|---|---|---|---|---|---|---|---|",
            ]
        )
        match_count = 0
        for item in reproducibility_results:
            previous_success = (item["symbol"], item["position"]) in REPRO_PREVIOUS_SUCCESSES
            previous = "SUCCESS" if previous_success else "FAILURE (NONE)"
            status = item["request_status"]
            current_success = status == "NONEMPTY"
            valid_observation = (
                (
                    status == "NONEMPTY"
                    and item.get("returned_bar_count") == 1
                    and item.get("timestamp_valid") is True
                    and item.get("ohlc_fields_present") is True
                    and item.get("ohlc_valid") is True
                )
                or (status == "EMPTY" and item.get("returned_bar_count") == 0)
                or (status == "NONE" and item.get("error_code") is not None)
            )
            comparable = status in {"NONEMPTY", "EMPTY", "NONE"} and valid_observation
            matches = comparable and current_success == previous_success
            match_count += int(matches)
            comparison = "MATCH" if matches else ("DIFFERS" if comparable else "INCONCLUSIVE")
            error = "—"
            if status == "NONE":
                error = f"{item.get('error_code')}: {item.get('error_description')}"
            elif status == "NOT_REQUESTED":
                error = item.get("not_requested_reason") or "not requested"
            bars = item.get("returned_bar_count")
            bars_text = str(bars) if bars is not None else "—"
            lines.append(
                f"| {item['symbol']} | {item['timeframe']} | {item['position']} | "
                f"{item['requested_bar_count']} | {status} | "
                f"{bars_text} | "
                f"{item.get('timestamp_utc') or '—'} | {item.get('timestamp_valid')} | "
                f"{item.get('ohlc_fields_present')} | {item.get('ohlc_valid')} | "
                f"{item.get('spread_field_present')} | {error} | {previous} | {comparison} | "
                f"{item['capture_timestamp_utc']} | {item.get('symbol_available')} | "
                f"{item.get('symbol_visible')} |"
            )
        lines.extend(
            [
                "",
                f"- Broad-status matches: {match_count} of {len(reproducibility_results)}.",
                "- NONEMPTY is broad success; EMPTY and NONE are broad failures for comparison,",
                "  but remain distinct response statuses in the table. NONE error details do not",
                "  identify the cause. NOT_REQUESTED and invalid observations make the result",
                "  INCONCLUSIVE.",
                "- A reproducible result does not explain why a request failed and does not prove",
                "  that older broker history is unavailable.",
                "- Remaining unknowns include API position semantics/limits, per-symbol history",
                "  synchronization/cache state, and whether the broker retains older bars.",
                "",
            ]
        )
    if boundary_probe_results is not None:
        lines.extend(
            [
                "## Targeted historical boundary probes",
                "",
                "**USER-OBSERVED CURRENT TERMINAL SETTING**",
                f"`max_bars_in_chart = {USER_OBSERVED_MAX_BARS}` "
                "(user-confirmed; not programmatically verified).",
                "The setting observation, individual Python API responses, and any inferred",
                "relationship are separate evidence. Successful point samples do not prove",
                "continuous historical coverage or establish the broker's oldest history.",
                "Requested timeframe: M15. Requested positions per exact symbol: "
                + ", ".join(str(position) for position in BOUNDARY_POSITIONS)
                + ".",
                f"- Overall pattern verdict: **{boundary_verdict or 'INCONCLUSIVE'}**",
                "- A consistent pattern is correlation only; it does not establish causation by",
                "  the Max bars in chart setting.",
                "",
                (
                    "| Symbol | TF | Position | Status | Bars | Timestamp UTC | Time valid | "
                    "OHLC fields | OHLC valid | Spread field | Error | Pattern comparison |"
                ),
                "|---|---|---:|---|---:|---|---|---|---|---|---|---|",
            ]
        )
        for item in boundary_probe_results:
            pos = item["position"]
            expected = "NONEMPTY" if pos <= USER_OBSERVED_MAX_BARS else "EMPTY"
            status = item["request_status"]
            comparison = (
                "INCONCLUSIVE"
                if status in {"NONE", "NOT_REQUESTED"}
                else ("CONSISTENT" if status == expected else "CONTRADICTS")
            )
            error = "—"
            if status == "NONE":
                error = f"{item.get('error_code')}: {item.get('error_description')}"
            elif status == "NOT_REQUESTED":
                error = item.get("error_description") or "not requested"
            bars = item.get("returned_bar_count")
            bars_text = str(bars) if bars is not None else "—"
            lines.append(
                f"| {item['symbol']} | {item['timeframe']} | {pos} | {status} | "
                f"{bars_text} | "
                f"{item.get('timestamp_utc') or '—'} | {item.get('timestamp_valid')} | "
                f"{item.get('ohlc_fields_present')} | {item.get('ohlc_valid')} | "
                f"{item.get('spread_field_present')} | {error} | {comparison} |"
            )
        lines.extend(["", "### Per-symbol summaries", ""])
        for symbol in SYMBOLS:
            rows = [item for item in boundary_probe_results if item["symbol"] == symbol]
            counts = {
                status: sum(item["request_status"] == status for item in rows)
                for status in ("NONEMPTY", "EMPTY", "NONE", "NOT_REQUESTED")
            }
            lines.append(
                f"- {symbol}: {counts['NONEMPTY']} NONEMPTY, {counts['EMPTY']} EMPTY, "
                f"{counts['NONE']} NONE, {counts['NOT_REQUESTED']} NOT_REQUESTED. "
                "Previous observations: position 65,536 returned a row and position "
                "131,072 returned None with error -1. Current point results are shown above; "
                "neither these nor the previous samples establish continuity."
            )
        lines.extend(
            [
                "",
                "NONE responses include the error description when available. EMPTY is distinct",
                "and does not imply the same failure cause.",
                "Spread-field presence is descriptive only; it does not establish an executable-",
                "side historical spread.",
                "",
            ]
        )
    for item in results:
        lines.extend([f"### {item['symbol']}", "", f"- Availability: {item.get('availability')}"])
        for key, label in (
            ("selection_status", "Selection"),
            ("history_status", "History query"),
            ("bars_examined", "Bars examined"),
            ("earliest_sample_utc", "Earliest sample bar UTC"),
            ("latest_sample_utc", "Latest sample bar UTC"),
            ("raw_timestamps_ordered", "Raw timestamps strictly ordered"),
            ("duplicate_timestamp_count", "Duplicate timestamps"),
            ("elapsed_gap_count", "Elapsed gaps over 900 seconds"),
            ("spread_field_present", "Spread field present on all rows"),
            ("spread_populated_count", "Populated spread values"),
            ("spread_nonzero_count", "Non-zero spread values"),
            ("ohlc_valid_count", "Valid OHLC rows"),
            ("ohlc_invalid_count", "Invalid OHLC rows"),
        ):
            if key in item:
                lines.append(f"- {label}: {item[key]}")
        coverage = item.get("coverage")
        if coverage:
            lines.extend([f"- Coverage status: {coverage['status']}"])
            last_success = coverage.get("last_successful_probe")
            if last_success:
                lines.extend(
                    [
                        "- Last verified successful probe (sampled position): "
                        f"{last_success.get('position')}",
                        f"  - Response nonempty: {last_success.get('response_nonempty')}",
                        "  - Returned bar timestamp UTC: "
                        f"{last_success.get('timestamp_utc') or 'not parsed'}",
                        f"  - Timestamp valid and parsed: {last_success.get('timestamp_valid')}",
                    ]
                )
            else:
                lines.append("- Last verified successful probe (sampled position): none observed")
            first_failed = coverage.get("first_failed_probe")
            if first_failed:
                lines.extend(
                    [
                        f"- First failed probe (sampled position): {first_failed.get('position')}",
                        f"  - Response status: {first_failed.get('response_status')}",
                        f"  - MT5 error code: {first_failed.get('error_code')}",
                        "  - MT5 error description: "
                        f"{first_failed.get('error_description') or 'not available'}",
                    ]
                )
            else:
                lines.append("- First failed probe (sampled position): none observed")
            first_empty = coverage.get("first_empty_probe")
            if first_empty:
                lines.extend(
                    [
                        f"- First empty probe (sampled position): {first_empty.get('position')}",
                        "  - Response status: EMPTY (distinct from None/API failure)",
                    ]
                )
            lines.append(f"- Coverage probe requests: {coverage.get('probe_count')}")
            if coverage.get("warning"):
                lines.append(f"- Coverage warning: {coverage['warning']}")
            if coverage.get("error_codes"):
                lines.append(f"- Coverage probe MT5 error codes: {coverage['error_codes']}")
        if item.get("error_codes"):
            lines.append(f"- MT5 error codes: {item['error_codes']}")
        if item.get("gap_details"):
            lines.append(f"- Gap examples (up to {MAX_GAP_DETAILS}): {item['gap_details']}")
        if item.get("warning"):
            lines.append(f"- Warning: {item['warning']}")
        lines.extend(f"- Warning: {warning}" for warning in item.get("warnings", []))
        lines.append("")
    lines.extend(
        [
            "## Interpretation",
            "",
            "Verified means a successful bounded query directly returned the reported bars. Not",
            "verified means a field or extent could not be established. Unavailable means the",
            "exact symbol or requested history was absent. Inconclusive means terminal or data",
            "limitations",
            "prevented a reliable conclusion.",
            "",
        ]
    )
    return "\n".join(lines)


def write_report(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(content)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect bounded M15 history availability in an already-running MT5 terminal."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "directory for REPORT.md (relative paths resolve from the repository root; "
            "default depends on diagnostic mode)"
        ),
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--boundary-probe",
        action="store_true",
        help="run only the fixed M15 historical boundary position probes",
    )
    modes.add_argument(
        "--reproducibility-check",
        action="store_true",
        help="run only the six fixed M15 history reproducibility requests",
    )
    return parser.parse_args(argv)


def resolve_report_path(output_dir: Path, repo_root: Path | None = None) -> Path:
    directory = Path(output_dir)
    if not directory.is_absolute():
        directory = (repo_root or REPO) / directory
    return directory.resolve() / "REPORT.md"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    default_output = DEFAULT_REPRO_OUTPUT_DIR if args.reproducibility_check else DEFAULT_OUTPUT_DIR
    report_path = resolve_report_path(args.output_dir or default_output)
    # Fail before attaching if an earlier report exists. Exclusive creation below also closes
    # the race between this preflight and another simultaneous run.
    if report_path.exists():
        print(
            f"Refusing to overwrite existing report: {report_path}. "
            "Choose a different directory with --output-dir PATH.",
            file=sys.stderr,
        )
        return 2
    now = datetime.now(UTC)
    results: list[dict[str, Any]] = []
    boundary_probe_results: list[dict[str, Any]] | None = None
    boundary_verdict: str | None = None
    reproducibility_results: list[dict[str, Any]] | None = None
    reproducibility_verdict: str | None = None
    connection = "INCONCLUSIVE"
    error_code = None
    mt5 = None
    initialized = False
    try:
        terminal_path = find_running_terminal(os.environ.get("MT5_TERMINAL_PATH"))
        mt5 = importlib.import_module("MetaTrader5")
        if not mt5.initialize(terminal_path):
            error_code = _error_code(mt5)
            raise RuntimeError("MT5 attach failed")
        initialized = True
        terminal = mt5.terminal_info()
        if terminal is None or not bool(_field(terminal, "connected")):
            error_code = _error_code(mt5)
            raise RuntimeError("MT5 terminal is not connected")
        config = AppConfig.load(REPO / "johanna.toml")
        clock = ServerClock(
            config.integrations.mt5_server_time_zone,
            config.integrations.mt5_server_time_shift_hours,
        )
        connection = "CONNECTED_TO_ALREADY_RUNNING_TERMINAL"
        if args.reproducibility_check:
            reproducibility_results = probe_reproducibility(mt5, clock)
            reproducibility_verdict = classify_reproducibility(reproducibility_results)
        elif args.boundary_probe:
            boundary_probe_results = [
                row for symbol in SYMBOLS for row in probe_boundary_symbol(mt5, symbol, clock)
            ]
            boundary_verdict = classify_boundary_pattern(boundary_probe_results)
        else:
            results = [inspect_symbol(mt5, symbol, clock) for symbol in SYMBOLS]
    except (MarketUnavailable, ImportError, RuntimeError, OSError, ValueError) as exc:
        if mt5 is not None:
            error_code = _error_code(mt5)
        # Use only a generic category; exception text may contain terminal/account identity.
        results = [
            {
                "symbol": symbol,
                "availability": "INCONCLUSIVE",
                "warning": "Diagnostic could not establish MT5 availability "
                f"({type(exc).__name__}).",
            }
            for symbol in SYMBOLS
        ]
        if args.boundary_probe:
            boundary_probe_results = _not_requested_boundary_results(
                f"Probe not run because terminal setup failed ({type(exc).__name__})."
            )
            boundary_verdict = "INCONCLUSIVE"
        if args.reproducibility_check:
            reproducibility_results = _not_requested_repro_results(
                f"Requests not run because terminal setup failed ({type(exc).__name__})."
            )
            reproducibility_verdict = "INCONCLUSIVE"
    finally:
        if initialized and mt5 is not None:
            try:
                mt5.shutdown()
            except Exception:
                pass
    try:
        write_report(
            report_path,
            build_report(
                results,
                captured_at=now,
                connection_status=connection,
                connection_error_code=error_code,
                boundary_probe_results=boundary_probe_results,
                boundary_verdict=boundary_verdict,
                reproducibility_results=reproducibility_results,
                reproducibility_verdict=reproducibility_verdict,
            ),
        )
    except FileExistsError:
        print(
            f"Refusing to overwrite existing report: {report_path}. "
            "Choose a different directory with --output-dir PATH.",
            file=sys.stderr,
        )
        return 2
    print(f"Diagnostic report written: {report_path}")
    return 0 if connection == "CONNECTED_TO_ALREADY_RUNNING_TERMINAL" else 1


if __name__ == "__main__":
    raise SystemExit(main())
