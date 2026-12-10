from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import scripts.diagnose_m15_history_availability as diagnostic
from johanna.integrations.adapters.mt5 import ServerClock
from scripts.diagnose_m15_history_availability import (
    BOUNDARY_POSITIONS,
    REPRO_REQUESTS,
    SYMBOLS,
    _analyse_rows,
    _coverage_probe,
    build_report,
    classify_boundary_pattern,
    classify_reproducibility,
    inspect_symbol,
    probe_boundary_position,
    probe_boundary_symbol,
    probe_reproducibility,
    resolve_report_path,
    write_report,
)


def bar(timestamp: int, **updates):
    return {
        "time": timestamp,
        "open": 1.1,
        "high": 1.2,
        "low": 1.0,
        "close": 1.15,
        "spread": 8,
        **updates,
    }


MT5_RATE_DTYPE = np.dtype(
    [
        ("time", "<i8"),
        ("open", "<f8"),
        ("high", "<f8"),
        ("low", "<f8"),
        ("close", "<f8"),
        ("tick_volume", "<u8"),
        ("spread", "<i4"),
        ("real_volume", "<u8"),
    ]
)


def structured_rates(*timestamps: int) -> np.ndarray:
    result = np.zeros(len(timestamps), dtype=MT5_RATE_DTYPE)
    result["time"] = timestamps
    result["open"] = 1.1
    result["high"] = 1.2
    result["low"] = 1.0
    result["close"] = 1.15
    result["spread"] = 8
    return result


class MockMT5:
    TIMEFRAME_M15 = 15

    def __init__(self, rows=None, *, name="EURUSDc", visible=True, mode="history"):
        self.rows = rows or []
        self.name = name
        self.visible = visible
        self.mode = mode
        self.selected = []
        self.calls = 0

    def symbol_info(self, symbol):
        return (
            SimpleNamespace(name=self.name, visible=self.visible) if symbol == self.name else None
        )

    def symbol_select(self, symbol, enable):
        self.selected.append((symbol, enable))
        self.visible = enable
        return True

    def last_error(self):
        return (-4401, "private terminal text")

    def copy_rates_from_pos(self, symbol, timeframe, start, count):
        self.calls += 1
        if self.mode == "error":
            return None
        if self.mode == "inconclusive_coverage" and self.calls > 1:
            return None
        if self.mode == "empty":
            return []
        if start == 1 and count > 1:
            return self.rows
        if start <= 4:
            return [bar(1_700_000_000 - (start - 1) * 900)]
        return []


def test_missing_symbol_is_reported_without_substitution():
    result = inspect_symbol(MockMT5(name="EURUSD"), "EURUSDc", ServerClock())
    assert result["availability"] == "UNAVAILABLE"
    assert result["selection_status"] == "NOT_FOUND"


@pytest.mark.parametrize("mode,status", [("empty", "UNAVAILABLE"), ("error", "INCONCLUSIVE")])
def test_empty_and_mt5_error_are_distinguished(mode, status):
    result = inspect_symbol(MockMT5(rows=[bar(1_700_000_000)], mode=mode), "EURUSDc", ServerClock())
    assert result["availability"] == status
    if mode == "error":
        assert result["error_codes"] == [-4401]


def test_unselectable_symbol_history_is_not_requested():
    mt5 = MockMT5(rows=[bar(1_700_000_000)], visible=False)
    mt5.symbol_select = lambda *_: False
    result = inspect_symbol(mt5, "EURUSDc", ServerClock())
    assert result["availability"] == "UNAVAILABLE"
    assert mt5.calls == 0


def test_duplicate_and_unordered_raw_timestamps_are_reported():
    result = _analyse_rows([bar(1800), bar(900), bar(900)], ServerClock())
    assert result["raw_timestamps_ordered"] is False
    assert result["duplicate_timestamp_count"] == 1


def test_numpy_structured_rates_are_analysed():
    result = _analyse_rows(structured_rates(1_700_000_000, 1_700_000_900), ServerClock())
    assert result["earliest_sample_utc"] == "2023-11-14T22:13:20Z"
    assert result["raw_timestamps_ordered"] is True
    assert result["duplicate_timestamp_count"] == 0
    assert result["elapsed_gap_count"] == 0
    assert result["ohlc_valid_count"] == 2
    assert result["spread_field_present"] is True
    assert result["spread_populated_count"] == 2
    assert result["spread_nonzero_count"] == 2


def test_numpy_structured_rates_without_spread_report_field_missing():
    dtype = np.dtype(
        [(name, field_type) for name, field_type in MT5_RATE_DTYPE.descr if name != "spread"]
    )
    rows = np.zeros(1, dtype=dtype)
    rows["time"] = 1_700_000_000
    rows["open"], rows["high"], rows["low"], rows["close"] = 1.1, 1.2, 1.0, 1.15
    result = _analyse_rows(list(rows), ServerClock())
    assert result["spread_field_present"] is False
    assert result["spread_populated_count"] == 0


def test_numpy_structured_rate_order_duplicates_and_gaps():
    result = _analyse_rows(
        structured_rates(1_700_001_800, 1_700_000_000, 1_700_000_000), ServerClock()
    )
    assert result["raw_timestamps_ordered"] is False
    assert result["duplicate_timestamp_count"] == 1
    assert result["elapsed_gap_count"] == 1


def test_coverage_probe_extracts_oldest_numpy_structured_timestamp():
    class StructuredMT5:
        TIMEFRAME_M15 = 15

        def copy_rates_from_pos(self, symbol, timeframe, start, count):
            if start <= 4:
                return structured_rates(1_700_000_000 - (start - 1) * 900)
            return np.array([], dtype=MT5_RATE_DTYPE)

    mt5 = StructuredMT5()
    result = _coverage_probe(mt5, "EURUSDc", ServerClock())
    assert result["status"] == "VERIFIED_TERMINAL_BOUNDARY"
    assert result["oldest_verified_utc"] == "2023-11-14T21:28:20Z"


def test_longer_elapsed_interval_is_reported_without_inferred_missing_candles():
    result = _analyse_rows([bar(0), bar(2700)], ServerClock())
    assert result["elapsed_gap_count"] == 1
    assert result["gap_details"][0]["interval_seconds"] == 2700


def test_weekend_sized_elapsed_gap_is_reported_without_classification():
    weekend_seconds = 2 * 24 * 60 * 60 + 3 * 60 * 60
    result = _analyse_rows([bar(0), bar(weekend_seconds)], ServerClock())
    assert result["elapsed_gap_count"] == 1
    assert result["gap_details"][0]["interval_seconds"] == weekend_seconds


def test_missing_spread_field_is_explicit():
    result = _analyse_rows([bar(900, spread=None) | {"spread": None}], ServerClock())
    assert result["spread_field_present"] is True
    assert result["spread_populated_count"] == 0
    missing = bar(900)
    del missing["spread"]
    assert _analyse_rows([missing], ServerClock())["spread_field_present"] is False


def test_invalid_ohlc_is_counted():
    result = _analyse_rows([bar(900, low=1.16, high=1.2)], ServerClock())
    assert result["ohlc_invalid_count"] == 1


def test_coverage_probe_reports_inconclusive_mt5_error():
    mt5 = MockMT5(rows=[bar(1_700_000_000)], mode="inconclusive_coverage")
    result = _coverage_probe(mt5, "EURUSDc", ServerClock())
    assert result["status"] == "INCONCLUSIVE"
    assert result["error_codes"] == [-4401]
    assert result["last_successful_probe"]["position"] == 1
    assert result["first_failed_probe"]["position"] == 2
    assert result["first_failed_probe"]["response_status"] == "NONE"
    assert result["first_failed_probe"]["error_code"] == -4401
    assert result["first_failed_probe"]["error_description"] == "private terminal text"


class ProbeSequence:
    TIMEFRAME_M15 = 15

    def __init__(self, responses):
        self.responses = responses
        self.events = []

    def copy_rates_from_pos(self, symbol, timeframe, position, count):
        self.events.append(("rates", position, count))
        response = self.responses[position]
        if isinstance(response, Exception):
            raise response
        return response

    def last_error(self):
        self.events.append(("last_error",))
        return (-1, "generic simulated failure")


def test_successful_probe_is_preserved_when_later_probe_fails():
    mt5 = ProbeSequence(
        {
            1: [bar(1_700_000_000)],
            2: [bar(1_699_999_100)],
            4: [bar(1_699_998_200)],
            8: None,
        }
    )
    result = _coverage_probe(mt5, "EURUSDc", ServerClock())
    assert result["last_successful_probe"] == {
        "position": 4,
        "response_nonempty": True,
        "timestamp_utc": "2023-11-14T21:43:20Z",
        "timestamp_valid": True,
    }
    assert result["first_failed_probe"]["position"] == 8
    assert result["first_failed_probe"]["response_status"] == "NONE"
    assert result["first_failed_probe"]["error_code"] == -1
    assert mt5.events[-2:] == [("rates", 8, 1), ("last_error",)]


@pytest.mark.parametrize("row", [{"time": "invalid"}, {"open": 1.1}])
def test_successful_response_with_invalid_or_missing_timestamp_is_preserved(row):
    result = _coverage_probe(ProbeSequence({1: [row], 2: None}), "EURUSDc", ServerClock())
    assert result["last_successful_probe"]["position"] == 1
    assert result["last_successful_probe"]["response_nonempty"] is True
    assert result["last_successful_probe"]["timestamp_utc"] is None
    assert result["last_successful_probe"]["timestamp_valid"] is False


def test_empty_response_is_distinct_from_none_and_does_not_read_last_error():
    mt5 = ProbeSequence({1: []})
    result = _coverage_probe(mt5, "EURUSDc", ServerClock())
    assert result["status"] == "UNAVAILABLE"
    assert result["last_successful_probe"] is None
    assert result["first_empty_probe"] == {
        "position": 1,
        "response_status": "EMPTY",
        "response_nonempty": False,
    }
    assert result["first_failed_probe"] is None
    assert mt5.events == [("rates", 1, 1)]


def test_none_response_before_any_success_records_first_failure():
    result = _coverage_probe(ProbeSequence({1: None}), "EURUSDc", ServerClock())
    assert result["status"] == "INCONCLUSIVE"
    assert result["last_successful_probe"] is None
    assert result["first_failed_probe"]["position"] == 1
    assert result["first_failed_probe"]["response_status"] == "NONE"
    assert result["first_failed_probe"]["error_code"] == -1


def test_coverage_probe_stops_at_bounded_position_cap():
    class AlwaysAvailable(MockMT5):
        def copy_rates_from_pos(self, symbol, timeframe, start, count):
            self.calls += 1
            return [bar(1_700_000_000 - start * 900)]

    result = _coverage_probe(AlwaysAvailable(), "EURUSDc", ServerClock())
    assert result["status"] == "INCOMPLETE_LOWER_BOUND"
    assert result["position_cap"] == 1_048_576
    assert result["oldest_verified_utc"] is not None


def test_report_is_safe_and_collision_protected(tmp_path):
    report = build_report(
        [],
        captured_at=datetime.now(UTC),
        connection_status="INCONCLUSIVE",
        connection_error_code=-1,
    )
    assert "account" not in report.lower()
    assert "server name" not in report.lower()
    destination = tmp_path / "REPORT.md"
    write_report(destination, report)
    assert destination.read_text(encoding="utf-8") == report
    with pytest.raises(FileExistsError):
        write_report(destination, "replacement")
    assert destination.read_text(encoding="utf-8") == report


def test_report_includes_inconclusive_coverage_probe_errors():
    report = build_report(
        [
            {
                "symbol": "EURUSDc",
                "availability": "INCONCLUSIVE",
                "coverage": {
                    "status": "INCONCLUSIVE",
                    "probe_count": 2,
                    "error_codes": [-4401],
                    "last_successful_probe": {
                        "position": 65_536,
                        "response_nonempty": True,
                        "timestamp_utc": "2024-01-01T00:00:00Z",
                        "timestamp_valid": True,
                    },
                    "first_failed_probe": {
                        "position": 131_072,
                        "response_status": "NONE",
                        "error_code": -1,
                        "error_description": "generic failure",
                    },
                },
            }
        ],
        captured_at=datetime.now(UTC),
        connection_status="CONNECTED_TO_ALREADY_RUNNING_TERMINAL",
    )
    assert "Coverage status: INCONCLUSIVE" in report
    assert "Coverage probe MT5 error codes: [-4401]" in report
    assert "Last verified successful probe (sampled position): 65536" in report
    assert "First failed probe (sampled position): 131072" in report
    assert "sampled positions only and do not prove continuous historical" in report


class BoundaryMT5:
    TIMEFRAME_M15 = 15

    def __init__(self, responses=None):
        self.responses = responses or {}
        self.events = []
        self.symbols = {symbol: True for symbol in SYMBOLS}

    def symbol_info(self, symbol):
        self.events.append(("symbol_info", symbol))
        if symbol not in self.symbols:
            return None
        return SimpleNamespace(name=symbol, visible=self.symbols[symbol])

    def symbol_select(self, symbol, enabled):
        self.events.append(("symbol_select", symbol, enabled))
        self.symbols[symbol] = enabled
        return True

    def copy_rates_from_pos(self, symbol, timeframe, position, count):
        self.events.append(("rates", symbol, timeframe, position, count))
        return self.responses.get((symbol, position), structured_rates(1_700_000_000))

    def last_error(self):
        self.events.append(("last_error",))
        return -1, "Terminal: Call failed"


def test_boundary_probe_requests_exact_positions_for_all_exact_symbols():
    mt5 = BoundaryMT5()
    results = [
        item for symbol in SYMBOLS for item in probe_boundary_symbol(mt5, symbol, ServerClock())
    ]
    calls = [event for event in mt5.events if event[0] == "rates"]
    assert [(symbol, position) for _, symbol, _, position, _ in calls] == [
        (symbol, position) for symbol in SYMBOLS for position in BOUNDARY_POSITIONS
    ]
    assert all(event[2] == mt5.TIMEFRAME_M15 and event[4] == 1 for event in calls)
    assert len(results) == len(SYMBOLS) * len(BOUNDARY_POSITIONS)


@pytest.mark.parametrize(
    ("response", "expected_status"),
    [
        (structured_rates(1_700_000_000), "NONEMPTY"),
        (np.array([], dtype=MT5_RATE_DTYPE), "EMPTY"),
        (None, "NONE"),
    ],
)
def test_boundary_probe_distinguishes_nonempty_empty_and_none(response, expected_status):
    mt5 = BoundaryMT5({("EURUSDc", 65_536): response})
    result = probe_boundary_position(mt5, "EURUSDc", 65_536, ServerClock())
    assert result["request_status"] == expected_status


def test_boundary_probe_parses_numpy_timestamp_ohlc_and_spread_presence():
    result = probe_boundary_position(BoundaryMT5(), "EURUSDc", 65_536, ServerClock())
    assert result["timestamp_utc"] == "2023-11-14T22:13:20Z"
    assert result["timestamp_valid"] is True
    assert result["ohlc_fields_present"] is True
    assert result["ohlc_valid"] is True
    assert result["spread_field_present"] is True


@pytest.mark.parametrize(
    ("row", "fields_present"),
    [
        ({"time": "bad", "open": 1, "high": 2, "low": 0.5, "close": 1}, True),
        ({"time": 1_700_000_000, "open": 1, "high": 2, "low": 0.5}, False),
    ],
)
def test_boundary_probe_records_invalid_timestamp_or_missing_ohlc(row, fields_present):
    result = probe_boundary_position(
        BoundaryMT5({("EURUSDc", 65_536): [row]}), "EURUSDc", 65_536, ServerClock()
    )
    assert result["request_status"] == "NONEMPTY"
    assert result["timestamp_valid"] is (row.get("time") == 1_700_000_000)
    assert result["ohlc_fields_present"] is fields_present
    if not fields_present:
        assert result["ohlc_valid"] is False


def test_boundary_probe_captures_error_immediately_and_continues_positions():
    mt5 = BoundaryMT5({("EURUSDc", 73_728): None})
    results = probe_boundary_symbol(mt5, "EURUSDc", ServerClock())
    assert len(results) == len(BOUNDARY_POSITIONS)
    assert results[1]["request_status"] == "NONE"
    assert results[1]["error_code"] == -1
    assert results[1]["error_description"] == "Terminal: Call failed"
    rates_index = mt5.events.index(("rates", "EURUSDc", 15, 73_728, 1))
    assert mt5.events[rates_index + 1] == ("last_error",)
    assert mt5.events[rates_index + 2] == ("rates", "EURUSDc", 15, 81_920, 1)


def _pattern_rows(above_100k_status="EMPTY"):
    rows = []
    for symbol in SYMBOLS:
        for position in BOUNDARY_POSITIONS:
            status = "NONEMPTY" if position <= 100_000 else above_100k_status
            if status == "NONEMPTY":
                result = probe_boundary_position(BoundaryMT5(), symbol, position, ServerClock())
            else:
                result = {
                    "symbol": symbol,
                    "timeframe": "M15",
                    "position": position,
                    "request_status": status,
                    "returned_bar_count": 0 if status == "EMPTY" else None,
                    "timestamp_utc": None,
                    "timestamp_valid": False,
                    "ohlc_fields_present": False,
                    "ohlc_valid": False,
                    "spread_field_present": False,
                    "error_code": -1 if status == "NONE" else None,
                    "error_description": "simulated failure" if status == "NONE" else None,
                }
            rows.append(result)
    return rows


def test_boundary_pattern_verdicts():
    assert classify_boundary_pattern(_pattern_rows()) == "PATTERN CONSISTENT WITH MAX-BARS LIMIT"
    assert (
        classify_boundary_pattern(_pattern_rows("NONEMPTY"))
        == "PATTERN NOT CONSISTENT WITH MAX-BARS LIMIT"
    )
    assert classify_boundary_pattern(_pattern_rows("NONE")) == "INCONCLUSIVE"
    low_empty = _pattern_rows()
    low_empty_result = low_empty[BOUNDARY_POSITIONS.index(73_728)]
    low_empty_result["request_status"] = "EMPTY"
    low_empty_result["returned_bar_count"] = 0
    assert classify_boundary_pattern(low_empty) == "PATTERN NOT CONSISTENT WITH MAX-BARS LIMIT"
    mixed = _pattern_rows()
    mixed[BOUNDARY_POSITIONS.index(106_496) + len(BOUNDARY_POSITIONS)]["request_status"] = (
        "NONEMPTY"
    )
    assert classify_boundary_pattern(mixed) == "INCONCLUSIVE"


def test_boundary_classifier_rejects_missing_symbol_position_result():
    rows = _pattern_rows()
    rows.pop()
    assert classify_boundary_pattern(rows) == "INCONCLUSIVE"


def test_boundary_classifier_rejects_duplicate_even_when_row_count_is_27():
    rows = _pattern_rows()
    rows[-1] = dict(rows[0])
    assert len(rows) == 27
    assert classify_boundary_pattern(rows) == "INCONCLUSIVE"


@pytest.mark.parametrize(
    ("field", "value"),
    [("symbol", "EURUSD"), ("position", 65_537)],
)
def test_boundary_classifier_rejects_unexpected_symbol_or_position(field, value):
    rows = _pattern_rows()
    rows[0][field] = value
    assert classify_boundary_pattern(rows) == "INCONCLUSIVE"


def test_boundary_classifier_rejects_unknown_status():
    rows = _pattern_rows()
    rows[0]["request_status"] = "FAILED"
    assert classify_boundary_pattern(rows) == "INCONCLUSIVE"


@pytest.mark.parametrize("invalid_count", [0, 2, None])
def test_boundary_classifier_rejects_nonempty_result_with_invalid_bar_count(invalid_count):
    rows = _pattern_rows()
    rows[0]["returned_bar_count"] = invalid_count
    assert classify_boundary_pattern(rows) == "INCONCLUSIVE"


def test_boundary_classifier_rejects_empty_result_with_nonzero_bar_count():
    rows = _pattern_rows()
    above_threshold = next(index for index, row in enumerate(rows) if row["position"] > 100_000)
    rows[above_threshold]["returned_bar_count"] = 1
    assert classify_boundary_pattern(rows) == "INCONCLUSIVE"


def test_boundary_report_labels_user_observation_and_point_samples():
    rows = _pattern_rows()
    report = build_report(
        [],
        captured_at=datetime.now(UTC),
        connection_status="CONNECTED_TO_ALREADY_RUNNING_TERMINAL",
        boundary_probe_results=rows,
        boundary_verdict=classify_boundary_pattern(rows),
    )
    assert "USER-OBSERVED CURRENT TERMINAL SETTING" in report
    assert "`max_bars_in_chart = 100000`" in report
    assert "do not prove" in report
    assert "PATTERN CONSISTENT WITH MAX-BARS LIMIT" in report
    assert "| EURUSDc | M15 | 65536 | NONEMPTY |" in report
    assert "Boundary mode does not run the recent sample" in report
    assert "2000 sample bars" not in report


def test_boundary_report_displays_not_requested_explanation():
    row = {
        "symbol": "EURUSDc",
        "timeframe": "M15",
        "position": 65_536,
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
    report = build_report(
        [],
        captured_at=datetime.now(UTC),
        connection_status="CONNECTED_TO_ALREADY_RUNNING_TERMINAL",
        boundary_probe_results=[row],
        boundary_verdict="INCONCLUSIVE",
    )
    assert "Exact symbol unavailable; no rates request was made." in report


def test_boundary_mode_never_accesses_account_information(monkeypatch, tmp_path, capsys):
    class MainBoundaryMT5(BoundaryMT5):
        def initialize(self, terminal_path):
            self.events.append(("initialize", terminal_path))
            return True

        def terminal_info(self):
            self.events.append(("terminal_info",))
            return SimpleNamespace(connected=True)

        def account_info(self):
            raise AssertionError("account information must never be read")

        def shutdown(self):
            self.events.append(("shutdown",))

    mt5 = MainBoundaryMT5()
    monkeypatch.setattr(diagnostic, "REPO", tmp_path)
    monkeypatch.setattr(diagnostic, "find_running_terminal", lambda *_args: "fake-running-terminal")
    monkeypatch.setattr(diagnostic.importlib, "import_module", lambda _name: mt5)
    monkeypatch.setattr(
        diagnostic.AppConfig,
        "load",
        lambda _path: SimpleNamespace(
            integrations=SimpleNamespace(mt5_server_time_zone="UTC", mt5_server_time_shift_hours=0)
        ),
    )
    output_dir = tmp_path / "mocked-boundary-report"
    result = diagnostic.main(["--boundary-probe", "--output-dir", str(output_dir)])
    assert result == 0
    capsys.readouterr()
    assert ("terminal_info",) in mt5.events
    assert not any(event[0] == "account_info" for event in mt5.events)
    assert ("shutdown",) in mt5.events


def test_invalid_cli_argument_fails_before_terminal_discovery(monkeypatch):
    monkeypatch.setattr(
        diagnostic,
        "find_running_terminal",
        lambda *_args, **_kwargs: pytest.fail("terminal discovery must not run"),
    )
    with pytest.raises(SystemExit) as exit_info:
        diagnostic.main(["--invalid-option"])
    assert exit_info.value.code == 2


def test_help_displays_usage_without_mt5_or_filesystem_activity(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(diagnostic, "REPO", tmp_path)
    monkeypatch.setattr(
        diagnostic,
        "find_running_terminal",
        lambda *_args, **_kwargs: pytest.fail("terminal discovery must not run for --help"),
    )
    monkeypatch.setattr(
        diagnostic.importlib,
        "import_module",
        lambda *_args, **_kwargs: pytest.fail("MT5 module must not be imported for --help"),
    )
    with pytest.raises(SystemExit) as exit_info:
        diagnostic.main(["--help"])
    assert exit_info.value.code == 0
    help_text = capsys.readouterr().out.lower()
    assert "usage:" in help_text
    assert "--reproducibility-check" in help_text
    assert list(tmp_path.iterdir()) == []


def test_default_output_path_resolves_to_original_report():
    assert resolve_report_path(diagnostic.DEFAULT_OUTPUT_DIR) == diagnostic.REPORT_PATH.resolve()


def test_custom_relative_output_directory_resolves_from_repository_root(tmp_path):
    path = resolve_report_path(Path("reports/fresh"), tmp_path)
    assert path == (tmp_path / "reports/fresh/REPORT.md").resolve()


def test_custom_absolute_output_directory_is_respected(tmp_path):
    path = resolve_report_path(tmp_path / "absolute/fresh")
    assert path == (tmp_path / "absolute/fresh/REPORT.md").resolve()


@pytest.mark.parametrize("custom", [False, True], ids=["default", "custom"])
def test_existing_report_refuses_before_mt5_interaction(monkeypatch, tmp_path, capsys, custom):
    monkeypatch.setattr(diagnostic, "REPO", tmp_path)
    output_dir = tmp_path / "existing" if custom else tmp_path / diagnostic.DEFAULT_OUTPUT_DIR
    output_dir.mkdir(parents=True)
    report_path = output_dir / "REPORT.md"
    original_content = "preserve this earlier report\n"
    report_path.write_text(original_content, encoding="utf-8")

    def fail_if_called(*_args, **_kwargs):
        pytest.fail("MT5-related operation must not run after a collision")

    monkeypatch.setattr(diagnostic, "find_running_terminal", fail_if_called)
    monkeypatch.setattr(diagnostic.importlib, "import_module", fail_if_called)
    argv = ["--output-dir", str(output_dir)] if custom else []
    assert diagnostic.main(argv) == 2
    assert str(report_path.resolve()) in capsys.readouterr().err
    assert report_path.read_text(encoding="utf-8") == original_content


def test_reproducibility_mode_issues_only_the_six_exact_requests():
    mt5 = BoundaryMT5()
    results = probe_reproducibility(mt5, ServerClock())
    rates_calls = [event for event in mt5.events if event[0] == "rates"]
    assert [(event[1], "M15", event[3], event[4]) for event in rates_calls] == list(REPRO_REQUESTS)
    assert len(rates_calls) == 6
    assert len(results) == 6
    assert not any(event[0] == "symbol_select" for event in mt5.events)


@pytest.mark.parametrize(
    ("response", "status", "returned_count"),
    [
        (structured_rates(1_700_000_000), "NONEMPTY", 1),
        (np.array([], dtype=MT5_RATE_DTYPE), "EMPTY", 0),
        (None, "NONE", None),
    ],
)
def test_reproducibility_mode_preserves_response_categories(response, status, returned_count):
    mt5 = BoundaryMT5({("EURUSDc", 98_304): response})
    result = probe_reproducibility(mt5, ServerClock())[0]
    assert result["request_status"] == status
    assert result["returned_bar_count"] == returned_count
    assert result["requested_bar_count"] == 1
    assert result["capture_timestamp_utc"].endswith("Z")


def test_reproducibility_none_error_is_captured_immediately():
    mt5 = BoundaryMT5({("EURUSDc", 106_496): None})
    results = probe_reproducibility(mt5, ServerClock())
    assert results[1]["request_status"] == "NONE"
    assert results[1]["error_code"] == -1
    assert results[1]["error_description"] == "Terminal: Call failed"
    failed_call = ("rates", "EURUSDc", 15, 106_496, 1)
    failed_index = mt5.events.index(failed_call)
    assert mt5.events[failed_index + 1] == ("last_error",)
    assert mt5.events[failed_index + 2] == ("rates", "GBPUSDc", 15, 65_536, 1)


def test_reproducibility_does_not_select_unavailable_symbols():
    mt5 = BoundaryMT5()
    mt5.symbols["EURUSDc"] = False
    results = probe_reproducibility(mt5, ServerClock())
    assert [row["request_status"] for row in results[:2]] == ["NOT_REQUESTED"] * 2
    assert all("not already visible" in row["not_requested_reason"] for row in results[:2])
    assert all(row["symbol_available"] is True for row in results[:2])
    assert all(row["symbol_visible"] is False for row in results[:2])
    assert not any(event[0] == "symbol_select" for event in mt5.events)
    assert len([event for event in mt5.events if event[0] == "rates"]) == 4


@pytest.mark.parametrize(
    ("row", "expected_timestamp_valid", "expected_ohlc_valid"),
    [
        ({"time": "invalid", "open": 1, "high": 2, "low": 0.5, "close": 1}, False, True),
        ({"time": 1_700_000_000, "open": 2, "high": 1, "low": 0.5, "close": 1}, True, False),
    ],
)
def test_reproducibility_marks_invalid_timestamp_or_ohlc(
    row, expected_timestamp_valid, expected_ohlc_valid
):
    mt5 = BoundaryMT5({("EURUSDc", 98_304): [row]})
    result = probe_reproducibility(mt5, ServerClock())[0]
    assert result["request_status"] == "NONEMPTY"
    assert result["timestamp_valid"] is expected_timestamp_valid
    assert result["ohlc_fields_present"] is True
    assert result["ohlc_valid"] is expected_ohlc_valid
    assert result["spread_field_present"] is False


def _repro_rows(statuses=None):
    statuses = statuses or {}
    rows = []
    for symbol, timeframe, position, count in REPRO_REQUESTS:
        expected_success = (symbol, position) in diagnostic.REPRO_PREVIOUS_SUCCESSES
        status = statuses.get((symbol, position), "NONEMPTY" if expected_success else "NONE")
        rows.append(
            {
                "symbol": symbol,
                "timeframe": timeframe,
                "position": position,
                "requested_bar_count": count,
                "request_status": status,
                "returned_bar_count": 1
                if status == "NONEMPTY"
                else 0
                if status == "EMPTY"
                else None,
                "timestamp_valid": status == "NONEMPTY",
                "ohlc_fields_present": status == "NONEMPTY",
                "ohlc_valid": status == "NONEMPTY",
                "error_code": -1 if status == "NONE" else None,
                "error_description": "Terminal: Call failed" if status == "NONE" else None,
                "timestamp_utc": "2024-01-01T00:00:00Z" if status == "NONEMPTY" else None,
                "spread_field_present": status == "NONEMPTY",
                "capture_timestamp_utc": "2026-12-07T00:00:00Z",
            }
        )
    return rows


def test_reproducibility_classifier_returns_all_four_outcomes():
    assert classify_reproducibility(_repro_rows()) == "REPRODUCIBLE"
    partial = _repro_rows({("EURUSDc", 98_304): "NONE"})
    assert classify_reproducibility(partial) == "PARTIALLY REPRODUCIBLE"
    opposite = {
        (symbol, position): (
            "NONE" if (symbol, position) in diagnostic.REPRO_PREVIOUS_SUCCESSES else "NONEMPTY"
        )
        for symbol, _, position, _ in REPRO_REQUESTS
    }
    assert classify_reproducibility(_repro_rows(opposite)) == "NOT REPRODUCIBLE"
    unavailable = _repro_rows({("EURUSDc", 98_304): "NOT_REQUESTED"})
    assert classify_reproducibility(unavailable) == "INCONCLUSIVE"


def test_reproducibility_classifier_rejects_incomplete_duplicate_and_unexpected_rows():
    rows = _repro_rows()
    assert classify_reproducibility(rows[:-1]) == "INCONCLUSIVE"
    duplicated = [*rows[:-1], dict(rows[0])]
    assert classify_reproducibility(duplicated) == "INCONCLUSIVE"
    unexpected = _repro_rows()
    unexpected[0]["symbol"] = "EURUSD"
    assert classify_reproducibility(unexpected) == "INCONCLUSIVE"


@pytest.mark.parametrize(
    ("symbol", "position", "field", "value"),
    [
        ("EURUSDc", 98_304, "request_status", "MAYBE"),
        ("EURUSDc", 98_304, "returned_bar_count", 2),
        ("EURUSDc", 106_496, "request_status", "EMPTY"),
        ("EURUSDc", 106_496, "error_code", None),
    ],
)
def test_reproducibility_classifier_rejects_malformed_observations(symbol, position, field, value):
    rows = _repro_rows()
    row = next(item for item in rows if item["symbol"] == symbol and item["position"] == position)
    row[field] = value
    assert classify_reproducibility(rows) == "INCONCLUSIVE"


def test_reproducibility_classifier_rejects_empty_with_nonzero_count():
    rows = _repro_rows()
    row = next(item for item in rows if item["symbol"] == "EURUSDc" and item["position"] == 106_496)
    row["request_status"] = "EMPTY"
    row["returned_bar_count"] = 1
    assert classify_reproducibility(rows) == "INCONCLUSIVE"


def test_reproducibility_report_documents_scope_setting_and_results():
    rows = _repro_rows()
    report = build_report(
        [],
        captured_at=datetime.now(UTC),
        connection_status="CONNECTED_TO_ALREADY_RUNNING_TERMINAL",
        reproducibility_results=rows,
        reproducibility_verdict=classify_reproducibility(rows),
    )
    assert "exactly six fixed M15 single-bar requests" in report
    assert "USER-OBSERVED CURRENT TERMINAL SETTING" in report
    assert "`max_bars_in_chart = 100000`" in report
    assert "REPRODUCIBLE" in report
    assert "does not approve data for replay or" in report
    assert "| EURUSDc | M15 | 98304 | 1 | NONEMPTY |" in report


def test_reproducibility_mode_main_never_calls_account_information(monkeypatch, tmp_path, capsys):
    class MainReproMT5(BoundaryMT5):
        def initialize(self, terminal_path):
            self.events.append(("initialize", terminal_path))
            return True

        def terminal_info(self):
            self.events.append(("terminal_info",))
            return SimpleNamespace(connected=True)

        def account_info(self):
            raise AssertionError("account information must never be read")

        def shutdown(self):
            self.events.append(("shutdown",))

    mt5 = MainReproMT5()
    monkeypatch.setattr(diagnostic, "REPO", tmp_path)
    monkeypatch.setattr(diagnostic, "find_running_terminal", lambda *_args: "fake-running-terminal")
    monkeypatch.setattr(diagnostic.importlib, "import_module", lambda _name: mt5)
    monkeypatch.setattr(
        diagnostic.AppConfig,
        "load",
        lambda _path: SimpleNamespace(
            integrations=SimpleNamespace(mt5_server_time_zone="UTC", mt5_server_time_shift_hours=0)
        ),
    )
    out_dir = tmp_path / "mocked-reproducibility-report"
    assert diagnostic.main(["--reproducibility-check", "--output-dir", str(out_dir)]) == 0
    capsys.readouterr()
    assert ("terminal_info",) in mt5.events
    assert not any(event[0] == "account_info" for event in mt5.events)
    assert not any(event[0] == "symbol_select" for event in mt5.events)
    assert len([event for event in mt5.events if event[0] == "rates"]) == 6
    assert ("shutdown",) in mt5.events


def test_reproducibility_mode_default_output_collision_is_safe(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(diagnostic, "REPO", tmp_path)
    output_dir = tmp_path / diagnostic.DEFAULT_REPRO_OUTPUT_DIR
    output_dir.mkdir(parents=True)
    report = output_dir / "REPORT.md"
    report.write_text("keep original", encoding="utf-8")
    monkeypatch.setattr(
        diagnostic,
        "find_running_terminal",
        lambda *_args, **_kwargs: pytest.fail("terminal discovery must not occur on collision"),
    )
    assert diagnostic.main(["--reproducibility-check"]) == 2
    assert report.read_text(encoding="utf-8") == "keep original"
    assert str(report.resolve()) in capsys.readouterr().err


def test_boundary_and_reproducibility_modes_are_mutually_exclusive(monkeypatch):
    monkeypatch.setattr(
        diagnostic,
        "find_running_terminal",
        lambda *_args, **_kwargs: pytest.fail(
            "argument validation must precede terminal discovery"
        ),
    )
    with pytest.raises(SystemExit) as exit_info:
        diagnostic.main(["--boundary-probe", "--reproducibility-check"])
    assert exit_info.value.code == 2
