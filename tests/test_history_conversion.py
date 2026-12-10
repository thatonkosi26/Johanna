"""Controlled history conversion (synthetic exports only; temporary directories only).

The synthetic export reproduces, on a true-UTC clock, every pattern the approved EURUSDc rules
handle: an initial block of daily rows, Sunday 00:00 rows aggregating the Sunday session,
one-ended session-boundary weeks and one unexplained missing hour. A short test protocol
keeps the run small; the real conversion always uses the frozen protocol.
"""

from __future__ import annotations

import hashlib
import json
import stat
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_history_exports import trading_opens

from johanna.persistence.replay_registry import load_dataset
from johanna.research.history_conversion import (
    FLAG_AFTER_GAP,
    FLAG_CLOSE_EARLY,
    FLAG_OPEN_EARLY,
    RULE_AGGREGATE,
    RULE_DAILY,
    ApprovedRules,
    ConversionBlocked,
    convert,
    rules_to_json,
    verify_output,
    write_output,
)
from johanna.research.history_exports import classify_isolated_rows, parse_export
from johanna.research.replay.config import DEFAULT_INSTRUMENTS, EvaluationProtocol, ExperimentConfig
from johanna.research.replay.identity import IdentityError, check_symbol_identity

ROOT = Path(__file__).resolve().parent.parent
HEAD = "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>"
NAME = "EURUSDc_H1_202310020000_202405102100.csv"
PROTOCOL = EvaluationProtocol(
    development=("2024-03-04T00:00:00Z", "2024-04-01T00:00:00Z"),
    out_of_sample=("2024-04-01T00:00:00Z", "2024-04-28T00:00:00Z"),  # ends on a Sunday
)
MTIME = "2026-11-20T22:40:17Z"
CODE = "sha256:" + "0" * 64


def fmt(wall: datetime, o: float, h: float, low: float, c: float, tv: int = 100, sp: int = 12):
    return f"{wall:%Y.%m.%d}\t{wall:%H:%M:%S}\t{o:.5f}\t{h:.5f}\t{low:.5f}\t{c:.5f}\t{tv}\t0\t{sp}"


def build(
    *,
    aggregate_sundays=("2024-02-11", "2024-03-10", "2024-03-17"),
    open_early=(datetime(2024, 2, 18, 21, tzinfo=UTC),),  # week ending Fri 2024-02-23
    close_early=(datetime(2024, 3, 8, 21, tzinfo=UTC),),  # week ending Fri 2024-03-08
    missing=(datetime(2024, 4, 10, 10, tzinfo=UTC),),
    extra_lines=(),
):
    """Return (export bytes, ApprovedRules) for a synthetic EURUSDc export."""
    daily = [datetime(2023, 10, 2) + timedelta(days=d) for d in range(19)]
    daily = [d for d in daily if d.weekday() < 5]  # 15 weekday rows at 00:00
    opens = trading_opens(datetime(2024, 1, 8, tzinfo=UTC), datetime(2024, 5, 11, tzinfo=UTC), 3600)
    opens = sorted((set(opens) | set(open_early)) - set(close_early) - set(missing))
    lines = [fmt(d, 1.05, 1.06, 1.04, 1.055, 1, 0) for d in daily]
    bars = []
    for i, t in enumerate(opens):
        o = 1.1 + 0.0001 * (i % 37)
        bars.append((t, o, o + 0.0008, o - 0.0007, o + 0.0002))
    agg_rows = []
    for t, o, h, low, c in bars:
        day = t.date().isoformat()
        if (
            day in aggregate_sundays
            and t.hour in (21, 22)
            and not any(r[1].startswith(t.strftime("%Y.%m.%d")) for r in agg_rows)
        ):
            session = [b for b in bars if b[0].date() == t.date()]
            agg = (
                session[0][1],
                max(b[2] for b in session),
                min(b[3] for b in session),
                session[-1][4],
            )
            wall = datetime(t.year, t.month, t.day)
            lines.append(fmt(wall, *agg, tv=180, sp=0))
            agg_rows.append((len(lines) + 1, f"{wall:%Y.%m.%d %H:%M:%S}"))
        lines.append(fmt(t.replace(tzinfo=None), o, h, low, c))
    lines.extend(extra_lines)
    text = HEAD + "\n" + "\n".join(lines) + "\n"
    raw = text.encode("utf-8")
    gaps = tuple(
        (
            f"{(m - timedelta(hours=1)):%Y.%m.%d %H:%M:%S}",
            f"{(m + timedelta(hours=1)):%Y.%m.%d %H:%M:%S}",
        )
        for m in missing
    )
    rules = ApprovedRules(
        broker_symbol="EURUSDc",
        timeframe="H1",
        server_label="Synthetic-Server",
        source_file_name=NAME,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        daily_block={
            "first_line": 2,
            "last_line": 1 + len(daily),
            "rows": len(daily),
            "first_time": f"{daily[0]:%Y.%m.%d %H:%M:%S}",
            "last_time": f"{daily[-1]:%Y.%m.%d %H:%M:%S}",
        },
        aggregate_rows=tuple(agg_rows),
        open_early_weeks=tuple((t + timedelta(days=5)).date().isoformat() for t in open_early),
        close_early_weeks=tuple(t.date().isoformat() for t in close_early),
        unexplained_gaps=gaps,
        timestamp_basis="synthetic UTC",
        approvals=("synthetic test",),
        protocol=PROTOCOL,
    )
    return raw, rules


def run(raw, rules, name=NAME):
    return convert(
        raw,
        file_name=name,
        source_mtime_utc=MTIME,
        rules=rules,
        code_fingerprint=CODE,
        rules_sha256="1" * 64,
    )


@pytest.fixture(scope="module")
def built():
    return build()


@pytest.fixture(scope="module")
def result(built):
    return run(*built)


def payload(result):
    return json.loads(result.dataset)


# ------------------------------------------------------------------ exclusions


def test_exactly_the_approved_rows_are_excluded_and_reconciled(built, result) -> None:
    raw, rules = built
    meta = payload(result)["metadata"]
    assert meta["exclusions"]["counts"] == {RULE_DAILY: 15, RULE_AGGREGATE: 3}
    rows = result.exclusions_csv.decode().splitlines()
    assert len(rows) == 1 + 15 + 3
    aggregates = [r for r in rows if r.startswith(RULE_AGGREGATE)]
    assert {r.split(",")[4] for r in aggregates} == {t for _, t in rules.aggregate_rows}
    assert all(",True," in r for r in aggregates)  # open/high/low equal the session
    rec = meta["reconciliation"]
    assert rec["balanced"] and rec["source_rows"] == len(parse_export(raw.decode())["rows"])
    assert (
        meta["exclusions"]["manifest_sha256"]
        == "sha256:" + hashlib.sha256(result.exclusions_csv).hexdigest()
    )


def test_an_isolated_sunday_row_that_is_not_an_aggregate_blocks() -> None:
    odd = fmt(datetime(2024, 5, 5), 1.5, 1.6, 1.4, 1.55)  # isolated, prices unrelated
    raw, rules = build(extra_lines=())
    text = raw.decode()
    anchor = "2024.05.05\t21:00:00"
    raw2 = text.replace(anchor, odd.replace("\t", "\t", 1) + "\n" + anchor, 1).encode()
    with pytest.raises(ConversionBlocked, match="unexpected weekend_isolated_row"):
        run(raw2, replace(rules, source_sha256=hashlib.sha256(raw2).hexdigest()))


def test_a_sunday_midnight_row_inside_an_hourly_run_is_never_classified() -> None:
    walls = [datetime(2024, 3, 9, 20) + timedelta(hours=k) for k in range(8)]  # Sat 20 - Sun 03
    text = HEAD + "\n" + "\n".join(fmt(w, 1.1, 1.11, 1.09, 1.105) for w in walls)
    rows = parse_export(text)["rows"]
    assert classify_isolated_rows(rows, 3600) == {}


def test_aggregate_rows_must_match_the_approved_evidence_exactly(built) -> None:
    raw, rules = built
    with pytest.raises(ConversionBlocked, match="not in the approved evidence"):
        run(raw, replace(rules, aggregate_rows=rules.aggregate_rows[:-1]))
    with pytest.raises(ConversionBlocked, match="was not detected"):
        run(
            raw,
            replace(rules, aggregate_rows=(*rules.aggregate_rows, (None, "2024.03.24 00:00:00"))),
        )
    wrong_line = (
        (rules.aggregate_rows[0][0] + 1, rules.aggregate_rows[0][1]),
        *rules.aggregate_rows[1:],
    )
    with pytest.raises(ConversionBlocked, match="line"):
        run(raw, replace(rules, aggregate_rows=wrong_line))


def test_the_initial_daily_block_is_detected_and_must_match(built) -> None:
    raw, rules = built
    with pytest.raises(ConversionBlocked, match="daily block"):
        run(raw, replace(rules, daily_block={**rules.daily_block, "rows": 14}))


# ------------------------------------------------------------------ periods and warm-up


def test_warmup_counts_only_valid_candles_after_exclusions(result) -> None:
    data = payload(result)
    candles, seg = data["candles"], data["metadata"]["segments"]
    assert all(c["source_time"] not in ("2024.02.11 00:00:00",) for c in candles)
    dev_warm = [c for c in candles if "development:warmup" in c["roles"]]
    assert len(dev_warm) == 660 and candles[:660] == dev_warm  # starts exactly at the warm-up
    assert seg["development"]["warmup_candles"] == seg["out_of_sample"]["warmup_candles"] == 660
    assert candles[660]["roles"][0] == "development:decision"
    oos_warm = [c for c in candles if "out_of_sample:warmup" in c["roles"]]
    assert len(oos_warm) == 660
    # the OOS warm-up is earlier data (here partly development warm-up, because the short
    # test development period has fewer than 660 candles), never an OOS decision
    assert not any("out_of_sample:decision" in c["roles"] for c in oos_warm)
    first_oos = next(i for i, c in enumerate(candles) if "out_of_sample:decision" in c["roles"])
    assert candles[first_oos - 660 : first_oos] == oos_warm


def test_period_boundaries_and_the_single_boundary_marker(result) -> None:
    candles = payload(result)["candles"]
    marker = candles[-1]
    assert marker["roles"] == ["out_of_sample:boundary_marker_time_only"]
    assert marker["t"] == "2024-04-28T21:00:00Z"  # first candle beyond the Sunday end
    end = datetime(2024, 4, 28, tzinfo=UTC)
    closes = [datetime.fromisoformat(c["t"][:-1] + "+00:00") + timedelta(hours=1) for c in candles]
    assert sum(1 for c in closes if c > end) == 1
    for c, close in zip(candles, closes, strict=True):
        if "development:decision" in c["roles"]:
            assert datetime(2024, 3, 4, tzinfo=UTC) <= close < datetime(2024, 4, 1, tzinfo=UTC)
        if "out_of_sample:decision" in c["roles"]:
            assert datetime(2024, 4, 1, tzinfo=UTC) <= close < end
    checks = payload(result)["metadata"]["validation"]["period_checks"]
    assert all(checks.values())


def test_insufficient_valid_warmup_blocks() -> None:
    raw, rules = build()
    short = replace(
        rules,
        protocol=EvaluationProtocol(
            development=("2024-01-15T00:00:00Z", "2024-04-01T00:00:00Z"),
            out_of_sample=PROTOCOL.out_of_sample,
        ),
    )
    with pytest.raises(ConversionBlocked, match="660 needed"):
        run(raw, short)


# ------------------------------------------------------------------ anomalies and gaps


def test_session_anomalies_are_kept_flagged_and_unverified(result) -> None:
    data = payload(result)
    quality = json.loads(result.quality)
    weeks = {w["week_ending_friday"]: w for w in quality["session_boundary_anomalies"]}
    assert set(weeks) == {"2024-02-23", "2024-03-08"}
    early = weeks["2024-02-23"]
    assert early["flag"] == FLAG_OPEN_EARLY and early["verified"] is False
    assert early["observed_opening_bar_t"] == "2024-02-18T21:00:00Z"
    assert early["expected_gmt0_opening_bar_t"] == "2024-02-18T22:00:00Z"
    assert "not treated as a clock offset" in early["explanation"]
    late = weeks["2024-03-08"]
    assert (
        late["flag"] == FLAG_CLOSE_EARLY and late["observed_last_bar_t"] == "2024-03-08T20:00:00Z"
    )
    assert (
        "ambiguous between shorter trading hours and missing historical candles"
        in late["explanation"]
    )
    flagged = [c for c in data["candles"] if FLAG_OPEN_EARLY in c["quality_flags"]]
    assert flagged and flagged[0]["t"] == "2024-02-18T21:00:00Z"  # kept, unshifted
    assert all(
        c["t"][:19].replace("-", ".").replace("T", " ") == c["source_time"] for c in data["candles"]
    )


def test_unapproved_or_unobserved_session_weeks_block(built) -> None:
    raw, rules = built
    with pytest.raises(ConversionBlocked, match="unapproved session deviation"):
        run(raw, replace(rules, close_early_weeks=()))
    with pytest.raises(ConversionBlocked, match="was not observed"):
        run(raw, replace(rules, close_early_weeks=("2024-03-08", "2024-03-22")))


def test_the_unexplained_gap_is_recorded_not_filled(result) -> None:
    data = payload(result)
    (gap,) = data["metadata"]["quality"]["unexplained_gaps"]
    assert gap["previous_t"] == "2024-04-10T09:00:00Z" and gap["next_t"] == "2024-04-10T11:00:00Z"
    assert gap["missing_h1_candles"] == 1 and gap["filled"] is False
    assert "out_of_sample:decision" in gap["roles"] and gap["affects_chronology"] is False
    assert not any(c["t"] == "2024-04-10T10:00:00Z" for c in data["candles"])
    after = next(c for c in data["candles"] if c["t"] == "2024-04-10T11:00:00Z")
    assert FLAG_AFTER_GAP in after["quality_flags"]


def test_an_unapproved_gap_blocks() -> None:
    raw, rules = build(
        missing=(datetime(2024, 4, 10, 10, tzinfo=UTC), datetime(2024, 3, 13, 14, tzinfo=UTC))
    )
    with pytest.raises(ConversionBlocked, match="unexplained gaps"):
        run(raw, replace(rules, unexplained_gaps=rules.unexplained_gaps[:1]))


# ------------------------------------------------------------------ identity, costs, integrity


def test_exact_symbol_is_preserved_and_costs_stay_unknown(result) -> None:
    meta = payload(result)["metadata"]
    assert meta["instrument"]["broker_symbol"] == meta["provenance"]["broker_symbol"] == "EURUSDc"
    assert meta["instrument"]["price_family"] == "EURUSD"
    assert (
        meta["costs"]
        == {
            "status": "unknown",
            "complete": False,
            "note": meta["costs"]["note"],
        }
        and "never treated as zero" in meta["costs"]["note"]
    )
    assert "cost_incomplete_gross_only" in meta["labels"]
    eurusdc = ExperimentConfig("EURUSD", "H1", instrument=DEFAULT_INSTRUMENTS["EURUSD"])
    assert check_symbol_identity(eurusdc, meta["instrument"])["broker_symbol"] == "EURUSDc"
    eurusd = ExperimentConfig(
        "EURUSD", "H1", instrument=replace(DEFAULT_INSTRUMENTS["EURUSD"], broker_symbol="EURUSD")
    )
    with pytest.raises(IdentityError, match="does not exactly match"):
        check_symbol_identity(eurusd, meta["instrument"])


def test_source_hash_name_and_symbol_mismatches_block(built) -> None:
    raw, rules = built
    with pytest.raises(ConversionBlocked, match="SHA-256"):
        run(raw + b"\n", rules)
    with pytest.raises(ConversionBlocked, match="file name"):
        run(raw, rules, name="EURUSDc_H1_other.csv")
    renamed = "EURUSD_H1_202310020000_202405102100.csv"
    with pytest.raises(ConversionBlocked, match="does not exactly match EURUSDc"):
        run(raw, replace(rules, source_file_name=renamed), name=renamed)


def test_dataset_identity_is_reproducible(built, result) -> None:
    raw, rules = built
    again = run(raw, rules)
    assert again.dataset == result.dataset and again.manifest == result.manifest
    other_raw, other_rules = build(
        missing=(datetime(2024, 4, 10, 10, tzinfo=UTC),),
        aggregate_sundays=("2024-02-11", "2024-03-10"),
    )
    other = run(other_raw, other_rules)
    assert other.manifest["dataset_sha256"] != result.manifest["dataset_sha256"]


def test_output_is_exclusive_read_only_verified_and_never_in_data(built, result, tmp_path) -> None:
    raw, rules = built
    target = write_output(tmp_path / "converted", result, "EURUSDc")
    files = sorted(p.name for p in target.iterdir())
    assert files == [
        "EURUSDc_H1_baseline_v1.dataset.json",
        "EURUSDc_H1_exclusions.csv",
        "EURUSDc_H1_manifest.json",
        "EURUSDc_H1_quality.json",
    ]
    assert all(not (p.stat().st_mode & stat.S_IWRITE) for p in target.iterdir())
    with pytest.raises(ConversionBlocked, match="never overwritten"):
        write_output(tmp_path / "converted", result, "EURUSDc")
    with pytest.raises(ConversionBlocked, match="protected data"):
        write_output(ROOT / "data" / "converted", result, "EURUSDc")
    report = verify_output(
        target,
        raw,
        file_name=NAME,
        source_mtime_utc=MTIME,
        rules=rules,
        code_fingerprint=CODE,
        rules_sha256="1" * 64,
    )
    assert report["passed"], {k: v for k, v in report["checks"].items() if not v}
    candles, meta = load_dataset(target / files[0])  # the replay's own loader accepts it
    assert meta["instrument"]["broker_symbol"] == "EURUSDc" and len(candles) > 660


def test_rules_round_trip(built) -> None:
    _, rules = built
    data = rules_to_json(rules)
    back = ApprovedRules.from_mapping(json.loads(json.dumps(data)))
    assert back == replace(rules, protocol=back.protocol)
    with pytest.raises(ValueError, match="unknown rules keys"):
        ApprovedRules.from_mapping({**data, "protocol": {}})
