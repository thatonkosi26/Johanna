from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import collect_mt5_cost_evidence as collector


def cent_info(name="EURUSDc", base="EUR", profit="USD", **overrides):
    """A Standard Cent symbol: 1 lot = 1,000 units, tick value in USC (Phase 3 observation)."""
    data = dict(
        name=name,
        description="Euro vs US Dollar",
        trade_calc_mode=0,
        trade_mode=4,
        point=0.00001,
        digits=5,
        trade_tick_size=0.00001,
        trade_tick_value=1.0,
        trade_tick_value_profit=1.0,
        trade_tick_value_loss=1.0,
        spread=12,
        trade_contract_size=1000.0,
        volume_min=0.01,
        volume_max=200.0,
        volume_step=0.01,
        volume_limit=0.0,
        trade_exemode=2,
        filling_mode=1,
        swap_mode=0,
        swap_long=-5.0,
        swap_short=1.0,
        swap_rollover3days=3,
        path="Forex\\" + name,
        spread_float=True,
        trade_stops_level=0,
        trade_freeze_level=0,
    )
    data.update(currency_base=base, currency_profit=profit, currency_margin=base)
    data.update(overrides)
    return SimpleNamespace(**data)


def fake_mt5(*, symbols=None, tick=None, currency="USC"):
    info = cent_info()

    class MT5:
        ORDER_TYPE_BUY = 0

        def __init__(self):
            self.tick_symbols = []

        def initialize(self, path):
            return True

        def shutdown(self):
            pass

        def terminal_info(self):
            return SimpleNamespace(company="Exness")

        def account_info(self):
            return SimpleNamespace(currency=currency, leverage=200, margin_mode=2, trade_mode=0)

        def symbols_get(self):
            return [info] if symbols is None else symbols

        def symbol_info_tick(self, symbol):
            self.tick_symbols.append(symbol)
            if tick is False:
                return None
            return (
                tick
                if tick is not None
                else SimpleNamespace(bid=1.1, ask=1.10012, time=int(datetime.now(UTC).timestamp()))
            )

        def order_calc_margin(self, *args):
            return 110.0

        def last_error(self):
            return (1, "failed")

    return MT5(), info


def setup_guard(monkeypatch):
    monkeypatch.setattr(collector, "find_running_terminal", lambda path: "C:/terminal64.exe")


def test_collector_captures_and_serializes_read_only_evidence(tmp_path, monkeypatch):
    setup_guard(monkeypatch)
    mt5, _ = fake_mt5()
    result = collector.collect(mt5)
    assert result["forex_instruments"] == 1
    assert result["instruments"][0]["symbol"] == "EURUSDc"
    assert result["account_type"]["status"] == "NOT_ESTABLISHED"  # GBPUSDc/USDJPYc absent
    assert result["account_type"]["conclusive"] is False
    assert result["instruments"][0]["quotes"][0]["spread_points"] == "12"
    point_row = next(row for row in result["csv_rows"] if row["field"] == "point")
    assert point_row["unit"] == "price units"
    assert result["margin_calculations"][0]["margin"] == 110.0
    assert result["trading_functions_called"] == [] and result["history_accessed"] is False
    js, csv = collector.write_report(result, tmp_path)
    assert json.loads(js.read_text())["account_identifiers_excluded"] is True
    assert "raw_value" in csv.read_text(encoding="utf-8-sig")


def test_terminal_attach_failure_is_reported(monkeypatch):
    setup_guard(monkeypatch)
    mt5, _ = fake_mt5()
    mt5.initialize = lambda path: False
    with pytest.raises(RuntimeError, match="attach failed"):
        collector.collect(mt5)


def test_disconnected_and_wrong_broker_fail_closed(monkeypatch):
    setup_guard(monkeypatch)
    mt5, _ = fake_mt5()
    mt5.terminal_info = lambda: None
    with pytest.raises(RuntimeError, match="not connected"):
        collector.collect(mt5)
    mt5, _ = fake_mt5()
    mt5.terminal_info = lambda: SimpleNamespace(company="Other Broker")
    with pytest.raises(RuntimeError, match="identifies Exness"):
        collector.collect(mt5)


@pytest.mark.parametrize("currency", ["USD", "EUC", "EUR", ""])
def test_standard_or_other_currency_accounts_are_refused(monkeypatch, currency):
    """Standard (USD) and every non-USC account are not Johanna's configuration."""
    setup_guard(monkeypatch)
    mt5, _ = fake_mt5(currency=currency)
    with pytest.raises(RuntimeError, match="not USC"):
        collector.collect(mt5)


@pytest.mark.parametrize(
    "tick",
    [False, SimpleNamespace(bid=1.1, ask=1.1, time=1), SimpleNamespace(bid=0, ask=1.1, time=1)],
)
def test_missing_or_invalid_quotes_are_explicit(monkeypatch, tick):
    setup_guard(monkeypatch)
    mt5, _ = fake_mt5(tick=tick)
    report = collector.collect(mt5)
    assert report["instruments"][0]["quotes"][0]["status"] in {"INVALID", "UNAVAILABLE"}
    assert report["instruments"][0]["quotes"][0]["spread_price"] is None


def test_missing_symbols_and_unsupported_accounting_fields_are_visible(monkeypatch):
    setup_guard(monkeypatch)
    mt5, _ = fake_mt5(symbols=[])
    report = collector.collect(mt5)
    assert report["symbols_discovered"] == report["forex_instruments"] == 0
    # corrected: Standard Cent commission is UNVERIFIED (Standard terms are never borrowed)
    assert report["commission"]["status"] == "UNVERIFIED"
    assert report["slippage"]["status"] == "UNVERIFIED"


def test_non_fiat_cross_is_not_misclassified_as_forex(monkeypatch):
    setup_guard(monkeypatch)
    mt5, info = fake_mt5()
    info.name = "BTCUSDc"
    info.currency_base = "BTC"
    info.currency_margin = "BTC"
    report = collector.collect(mt5)
    assert report["forex_instruments"] == 0
    assert report["non_forex_excluded"] == 1


def test_invalid_contract_and_volume_values_are_reported(monkeypatch):
    setup_guard(monkeypatch)
    mt5, info = fake_mt5()
    info.trade_contract_size = 0
    info.volume_min = 0.1
    info.volume_max = 0.01
    report = collector.collect(mt5)
    issues = report["instruments"][0]["specification_issues"]
    assert "contract_size_missing_or_nonpositive" in issues
    assert "volume_limits_missing_or_invalid" in issues


def test_missing_specification_field_is_explicit(monkeypatch):
    setup_guard(monkeypatch)
    mt5, info = fake_mt5()
    info.trade_tick_size = None
    report = collector.collect(mt5)
    instrument = report["instruments"][0]
    assert "trade_tick_size" in instrument["specification_unavailable"]
    assert "point_or_tick_size_missing_or_nonpositive" in instrument["specification_issues"]


def test_old_quote_is_marked_stale(monkeypatch):
    setup_guard(monkeypatch)
    captured_at = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(collector, "utc_now", lambda: captured_at)
    mt5, _ = fake_mt5(
        tick=SimpleNamespace(bid=1.1, ask=1.1001, time=int(captured_at.timestamp()) - 61)
    )
    result = collector.collect(mt5)
    quote = result["instruments"][0]["quotes"][0]
    assert quote["status"] == "STALE"
    assert quote["quote_age_seconds"] == 61


def test_fresh_quote_is_observed(monkeypatch):
    setup_guard(monkeypatch)
    captured_at = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(collector, "utc_now", lambda: captured_at)
    mt5, _ = fake_mt5(tick=SimpleNamespace(bid=1.1, ask=1.1001, time=int(captured_at.timestamp())))
    quote = collector.collect(mt5)["instruments"][0]["quotes"][0]
    assert quote["status"] == "OBSERVED"
    assert quote["quote_age_seconds"] == 0


def test_future_dated_quote_is_invalid_and_keeps_original_times_and_age(monkeypatch):
    setup_guard(monkeypatch)
    captured_at = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(collector, "utc_now", lambda: captured_at)
    future_epoch = int(captured_at.timestamp()) + 120
    mt5, _ = fake_mt5(tick=SimpleNamespace(bid=1.1, ask=1.1001, time=future_epoch))
    quote = collector.collect(mt5)["instruments"][0]["quotes"][0]
    assert quote["status"] == "INVALID"
    assert quote["reason"] == "quote timestamp is later than capture timestamp"
    assert quote["quote_at_utc"] == datetime.fromtimestamp(future_epoch, UTC).isoformat()
    assert quote["observed_at_utc"] == captured_at.isoformat()
    assert quote["quote_age_seconds"] == -120


def test_future_dated_quote_is_excluded_from_spread_summary(monkeypatch):
    setup_guard(monkeypatch)
    captured_at = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(collector, "utc_now", lambda: captured_at)
    mt5, _ = fake_mt5(
        tick=SimpleNamespace(bid=1.1, ask=1.1001, time=int(captured_at.timestamp()) + 120)
    )
    report = collector.collect(mt5)
    assert report["instruments"][0]["quotes"][0]["status"] == "INVALID"
    assert "EURUSDc" not in report["spread_summary_by_symbol_price_units"]


def test_invalid_sampling_bounds_refused():
    mt5, _ = fake_mt5()
    with pytest.raises(ValueError, match="duration"):
        collector.collect(mt5, duration=86401)


def test_no_production_db_or_order_history_or_trade_api_in_collector_source():
    source = Path(collector.__file__).read_text(encoding="utf-8")
    assert "order_send" not in source
    assert "history_deals" not in source and "history_orders" not in source
    assert "sqlite3" not in source and "johanna.persistence.app_store" not in source


# ---------------------------------------------------------------- Standard Cent / USC (D15)
def three_pairs(**eur):
    return [
        cent_info("EURUSDc", "EUR", "USD", **eur),
        cent_info("GBPUSDc", "GBP", "USD"),
        cent_info(
            "USDJPYc",
            "USD",
            "JPY",
            point=0.001,
            digits=3,
            trade_tick_size=0.001,
            trade_tick_value=0.6667,
            trade_tick_value_profit=0.6667,
            trade_tick_value_loss=0.6667,
        ),
    ]


def jpy_tick(symbol):
    now = int(datetime.now(UTC).timestamp())
    if symbol.startswith("USDJPY"):
        return SimpleNamespace(bid=149.990, ask=150.000, time=now)
    return SimpleNamespace(bid=1.1, ask=1.10012, time=now)


def cent_mt5(symbols=None):
    mt5, _ = fake_mt5(symbols=symbols or three_pairs())

    def tick(symbol):
        mt5.tick_symbols.append(symbol)
        return jpy_tick(symbol)

    mt5.symbol_info_tick = tick
    return mt5


def test_standard_cent_usc_account_is_accepted_but_not_conclusive(monkeypatch):
    setup_guard(monkeypatch)
    report = collector.collect(cent_mt5())
    verification = report["account_type"]
    assert report["expected_configuration"]["account_type"] == "Standard Cent"
    assert report["account"]["currency"] == "USC"
    assert verification["status"] == "INDICATED_NOT_CONCLUSIVE"
    assert verification["conclusive"] is False and verification["value"] is None
    assert all(verification["indicators"].values())
    assert "17537782786588-Standard-Cent-account" in verification["sources"][0]


def test_fingerprints_match_the_risk_engine_check(monkeypatch):
    """The collector's fingerprint is computed exactly as the Risk Engine's live check."""
    from johanna.risk.cost_evidence import broker_terms_fingerprint

    setup_guard(monkeypatch)
    report = collector.collect(cent_mt5())
    eur = report["production_applicability"]["EURUSDc"]
    assert eur["status"] == "VALIDATED" and eur["tick_value_check"]["status"] == "consistent"
    expected = broker_terms_fingerprint(
        "EURUSDc",
        "USC",
        "cent",
        {
            "contract_size": 1000.0,
            "digits": 5,
            "point": 0.00001,
            "tick_size": 0.00001,
            "currency_base": "EUR",
            "currency_profit": "USD",
            "currency_margin": "EUR",
            "execution_mode": "market",
        },
    )
    assert eur["broker_terms_fingerprint"] == expected
    assert eur["fields"]["tick_value"]["unit"] in (None, "USC")


def test_tick_values_in_usd_contradict_the_cent_unit_and_nothing_is_retained(monkeypatch):
    """A USD-valued tick (0.01 per tick for 1,000 units) would mean USC was treated as USD."""
    setup_guard(monkeypatch)
    pairs = three_pairs(
        trade_tick_value=0.01, trade_tick_value_profit=0.01, trade_tick_value_loss=0.01
    )
    with pytest.raises(RuntimeError, match="contradict"):
        collector.collect(cent_mt5(pairs))


def test_margin_keeps_usc_and_states_the_usd_conversion(monkeypatch):
    setup_guard(monkeypatch)
    report = collector.collect(cent_mt5())
    row = report["margin_calculations"][0]
    assert row["account_currency"] == "USC" and row["margin"] == 110.0
    assert row["margin_unit"].startswith("USC")
    assert row["margin_usd_equivalent"] == "1.1"  # 110 USC / 100, explicit
    assert "USC / 100" in row["conversion"]


def test_commission_is_standard_cent_specific_and_unverified(monkeypatch):
    setup_guard(monkeypatch)
    report = collector.collect(cent_mt5())
    commission = report["commission"]
    assert commission["status"] == "UNVERIFIED" and commission["value"] is None
    assert "Standard-Cent-account" in commission["source_url"]
    assert "17537782738460" not in json.dumps(report)  # the Standard account page
    assert report["slippage"]["status"] == "UNVERIFIED"


def test_missing_supported_symbol_and_missing_spec_field_leave_applicability_incomplete(
    monkeypatch,
):
    setup_guard(monkeypatch)
    pairs = three_pairs(trade_contract_size=None)[:2]  # no USDJPYc; EURUSDc without contract
    report = collector.collect(cent_mt5(pairs))
    applicability = report["production_applicability"]
    assert applicability["USDJPYc"]["status"] == "UNAVAILABLE"
    assert applicability["EURUSDc"]["status"] == "INCOMPLETE"
    assert applicability["EURUSDc"]["broker_terms_fingerprint"] is None
    assert "contract_size" in applicability["EURUSDc"]["unverified_broker_term_fields"]
    assert report["account_type"]["status"] == "NOT_ESTABLISHED"


def test_account_identifiers_are_never_emitted(monkeypatch):
    setup_guard(monkeypatch)
    mt5 = cent_mt5()
    mt5.account_info = lambda: SimpleNamespace(
        currency="USC",
        leverage=200,
        margin_mode=2,
        trade_mode=2,
        login=12345678,
        name="Account Holder",
        server="Exness-MT5Real99",
        balance=1234.5,
    )
    text = json.dumps(collector.collect(mt5), default=str)
    for secret in ("12345678", "Account Holder", "Exness-MT5Real99", "1234.5"):
        assert secret not in text


def test_float_quotes_are_quantised_to_the_quote_precision(monkeypatch):
    setup_guard(monkeypatch)
    now = int(datetime.now(UTC).timestamp())
    mt5, _ = fake_mt5(tick=SimpleNamespace(bid=1.29875, ask=1.2990599999999999, time=now))
    quote = collector.collect(mt5)["instruments"][0]["quotes"][0]
    assert quote["ask"] == "1.29906" and quote["spread_points"] == "31"
    assert quote["spread_pips"] == "3.1"


def test_targeted_symbols_only_collect_requested_instrument_and_ticks(monkeypatch):
    setup_guard(monkeypatch)
    mt5 = cent_mt5()
    report = collector.collect(mt5, symbols=["GBPUSDc"])
    assert [item["symbol"] for item in report["instruments"]] == ["GBPUSDc"]
    assert [item["symbol"] for item in report["margin_calculations"]] == ["GBPUSDc"]
    assert set(mt5.tick_symbols) == {"GBPUSDc"}


@pytest.mark.parametrize(
    ("symbol", "message"),
    [("not-a-symbol", "Invalid instrument"), ("EURUSDm", "Unknown/unsupported")],
)
def test_invalid_and_unknown_requested_symbols_are_rejected_before_attach(
    monkeypatch, symbol, message
):
    setup_guard(monkeypatch)
    mt5 = cent_mt5()
    mt5.initialize = lambda path: pytest.fail("invalid symbol should be rejected before attach")
    with pytest.raises(ValueError, match=message):
        collector.collect(mt5, symbols=[symbol])


def test_requested_symbol_missing_from_mt5_is_rejected(monkeypatch):
    setup_guard(monkeypatch)
    mt5 = cent_mt5(symbols=three_pairs()[:2])
    with pytest.raises(RuntimeError, match="symbol.*unavailable.*USDJPYc"):
        collector.collect(mt5, symbols=["USDJPYc"])


def test_csv_quote_rows_include_tick_and_capture_quality_fields(tmp_path, monkeypatch):
    setup_guard(monkeypatch)
    report = collector.collect(cent_mt5(), symbols=["EURUSDc"])
    _, csv_path = collector.write_report(report, tmp_path)
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    bid_row = next(row for row in rows if row["field"] == "bid")
    assert bid_row["quote_at_utc"]
    assert bid_row["observed_at_utc"]
    assert bid_row["raw_value"] == "1.10000"
    assert bid_row["quote_age_seconds"] is not None
    assert bid_row["quote_quality_status"] == "OBSERVED"
    assert next(row for row in rows if row["field"] == "spread_price")["raw_value"] == "0.00012"


def test_output_collision_uses_unique_filenames_and_preserves_prior_files(tmp_path):
    report = {
        "collected_at_utc": "2026-12-05T12:30:00+00:00",
        "csv_rows": [{"symbol": "EURUSDc", "field": "bid", "raw_value": "1.1"}],
    }
    first = collector.write_report(report, tmp_path)
    before = tuple(path.read_bytes() for path in first)
    second = collector.write_report(report, tmp_path)
    assert first != second
    assert all(path.exists() for path in (*first, *second))
    assert tuple(path.read_bytes() for path in first) == before
