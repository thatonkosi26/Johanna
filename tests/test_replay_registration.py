"""Fix B: out-of-sample pre-registration (isolated canonical registry, synthetic data only).

The canonical registry is redirected per test by ``tests/conftest.py``; ``setup`` creates it.

The synthetic dataset places its strategy candidate in the last trading hours before the
frozen out-of-sample end (2026-11-01), so the protected period contains real decisions.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from replay_cli import run_cli
from replay_fixtures import ENTRY, bars_with

import johanna.persistence.replay_registry as registry_mod
from johanna.persistence.replay_registry import (
    DuplicateRunError,
    RegistrationError,
    claim_run,
    identity_for,
    inside_protected_data,
    load_registration,
    record_result,
    register,
    registrations,
)
from johanna.research.replay import (
    FROZEN_PROTOCOL,
    CostAssumptions,
    ExperimentConfig,
    ProtectedPeriodError,
    RegisteredRun,
    run_replay,
)
from johanna.research.replay.config import DEFAULT_INSTRUMENTS
from johanna.research.replay.identity import experiment_id

ROOT = Path(__file__).resolve().parent.parent
OOS = FROZEN_PROTOCOL.out_of_sample
DEV = FROZEN_PROTOCOL.development
WHEN = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
TIMESTAMPS = {
    "convention_status": "established",
    "source_timezone": "UTC",
    "conversion": "none: synthetic data generated in UTC",
    "original_convention": "bar_open",
}
PROVENANCE = {"source": "synthetic test fixture", "broker": None, "server": None}
INSTRUMENT = {"broker_symbol": "EURUSDc", "price_family": "EURUSD"}
EURUSDC = DEFAULT_INSTRUMENTS["EURUSD"]  # explicit: broker_symbol EURUSDc


@pytest.fixture(scope="module")
def candles():
    return bars_with(ENTRY, "2026-10-30T19:00:00Z")


def write_dataset(path: Path, candles, timestamps=TIMESTAMPS, instrument=INSTRUMENT) -> Path:
    meta = {"provenance": PROVENANCE, "timestamps": timestamps} if timestamps else {}
    if instrument is not None:
        meta["instrument"] = instrument
    path.write_text(json.dumps({"metadata": meta, "candles": candles}), encoding="utf-8")
    return path


def oos_config(symbol="EURUSD", **kw):
    kw.setdefault("instrument", EURUSDC)
    return ExperimentConfig(symbol, "H1", start_utc=OOS[0], end_utc=OOS[1], **kw)


@pytest.fixture
def setup(tmp_path, candles):
    reg = registry_mod.canonical_registry()  # isolated per test (conftest)
    reg.mkdir()
    data = write_dataset(tmp_path / "eurusd_h1.json", candles)
    identity, _ = identity_for(data, oos_config(), "out_of_sample")
    return reg, data, identity


def test_identity_is_complete_and_deterministic(setup) -> None:
    reg, data, identity = setup
    again, _ = identity_for(data, oos_config(), "out_of_sample")
    assert again == identity and experiment_id(again) == experiment_id(identity)
    assert identity["combination"] == {
        "symbol": "EURUSD",
        "broker_symbol": "EURUSDc",
        "timeframe": "H1",
    }
    assert identity["data"]["instrument"] == INSTRUMENT
    assert identity["data"]["source_file_sha256"].startswith("sha256:")
    assert identity["data"]["provenance"] == PROVENANCE
    assert identity["data"]["timestamps"]["convention_status"] == "established"
    assert identity["period"]["warmup_candles"] == 660
    assert identity["period"]["end_utc"] == OOS[1]
    assert identity["implementation"]["code_fingerprint"].startswith("sha256:")
    strategy = identity["experiment"]["config"]["strategy"]
    assert strategy["parameters"]["min_level_strength"] == 2  # TC1-TC6 configuration recorded
    assert identity["experiment"]["config"]["risk_policy"]["min_reward_risk"] == 2.0
    assert identity["experiment"]["config"]["simulation"]["entry"] == "next_candle_open"
    assert identity["costs"] == {
        "complete": False,
        "unknown": ["spread", "commission_round_trip", "slippage_per_side", "swap_per_rollover"],
    }
    assert identity["run_policy"] == "single_run"
    assert identity["coverage_complete"] is False  # synthetic data start long after 2023-09-01
    assert "COVERAGE_INCOMPLETE_not_a_baseline" in identity["labels"]


def test_registered_run_end_to_end_and_duplicate_refused(setup, candles) -> None:
    reg, _, identity = setup
    path = register(reg, identity, registered_at=WHEN)
    record = load_registration(path)
    assert record["experiment_id"] == experiment_id(identity)
    run = claim_run(reg, identity, claimed_at=WHEN)
    result = run_replay(candles, oos_config(), authorisation=run)
    assert result["authorisation"] == run.experiment_id
    assert result["metrics"]["unresolved_trades"] == 1  # still open at the period end
    assert result["trades"][0]["censor_reason"] == "period_end"
    assert record_result(reg, run, result).exists()
    with pytest.raises(DuplicateRunError):
        claim_run(reg, identity, claimed_at=WHEN)
    with pytest.raises(RegistrationError):
        record_result(reg, run, result)  # immutable too


def test_out_of_sample_decisions_need_a_matching_registered_run(setup, candles) -> None:
    reg, _, identity = setup
    with pytest.raises(ProtectedPeriodError, match="none was given"):
        run_replay(candles, oos_config())
    unclaimed = RegisteredRun(experiment_id(identity), identity, claimed=False)
    with pytest.raises(ProtectedPeriodError, match="not a claimed"):
        run_replay(candles, oos_config(), authorisation=unclaimed)
    forged = RegisteredRun("sha256:" + "0" * 64, identity, claimed=True)
    with pytest.raises(ProtectedPeriodError, match="does not match its id"):
        run_replay(candles, oos_config(), authorisation=forged)
    register(reg, identity, registered_at=WHEN)
    run = claim_run(reg, identity, claimed_at=WHEN)
    with pytest.raises(ProtectedPeriodError, match="configuration differs"):
        run_replay(candles, oos_config(costs=CostAssumptions(spread=0.0001)), authorisation=run)
    other = [dict(c) for c in candles]
    other[-200]["c"] = other[-200]["c"]  # same values: still matches
    run_replay(other, oos_config(), authorisation=run)
    other[-200] = {**other[-200], "h": other[-200]["h"] + 0.01}
    with pytest.raises(ProtectedPeriodError, match="data differ"):
        run_replay(other, oos_config(), authorisation=run)


def test_changed_settings_need_their_own_registration(setup, tmp_path) -> None:
    reg, data, identity = setup
    register(reg, identity, registered_at=WHEN)
    changed, _ = identity_for(
        data, oos_config(costs=CostAssumptions(spread=0.0001)), "out_of_sample"
    )
    assert experiment_id(changed) != experiment_id(identity)
    with pytest.raises(RegistrationError, match=r"experiment\.config\.costs\.spread"):
        claim_run(reg, changed)
    with pytest.raises(RegistrationError, match="supersedes"):
        register(reg, changed)  # no silent replacement


def test_changed_dataset_hash_is_refused(setup, candles, tmp_path) -> None:
    reg, data, identity = setup
    register(reg, identity, registered_at=WHEN)
    edited = [dict(c) for c in candles]
    edited[100]["v"] = (edited[100]["v"] or 0) + 1
    write_dataset(data, edited)
    changed, _ = identity_for(data, oos_config(), "out_of_sample")
    with pytest.raises(RegistrationError, match=r"data\.source_file_sha256"):
        claim_run(reg, changed)


def test_changed_implementation_fingerprint_is_refused(setup, monkeypatch) -> None:
    reg, data, identity = setup
    register(reg, identity, registered_at=WHEN)
    monkeypatch.setattr(registry_mod, "implementation_fingerprint", lambda: "sha256:changed")
    changed, _ = identity_for(data, oos_config(), "out_of_sample")
    with pytest.raises(RegistrationError, match=r"implementation\.code_fingerprint"):
        claim_run(reg, changed)


def test_implementation_fingerprint_covers_strategy_and_risk_sources() -> None:
    fp = registry_mod.implementation_fingerprint()
    assert fp == registry_mod.implementation_fingerprint() and fp.startswith("sha256:")
    names = {
        p.name
        for pat in registry_mod.IMPLEMENTATION_SOURCES
        for p in registry_mod.PACKAGE.glob(pat)
    }
    assert {"decision.py", "targets.py", "risk_engine.py", "runner.py", "periods.py"} <= names


def test_missing_and_malformed_registrations_fail_closed(setup) -> None:
    reg, _, identity = setup
    with pytest.raises(RegistrationError, match="no registration"):
        claim_run(reg, identity)
    path = register(reg, identity, registered_at=WHEN)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(RegistrationError, match="malformed"):
        claim_run(reg, identity)
    with pytest.raises(RegistrationError, match="missing"):
        load_registration(reg / "nothing.registration.json")


def test_tampered_registrations_are_detected(setup) -> None:
    reg, _, identity = setup
    path = register(reg, identity, registered_at=WHEN)
    record = json.loads(path.read_text(encoding="utf-8"))
    record["identity"]["experiment"]["config"]["costs"]["spread"] = 0.0001
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(RegistrationError, match="integrity"):
        load_registration(path)
    # re-sealed by hand: the id no longer matches the identity
    body = {k: v for k, v in record.items() if k != "integrity_sha256"}
    record["integrity_sha256"] = registry_mod.sha256_text(registry_mod.canonical(body))
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(RegistrationError, match="experiment_id"):
        load_registration(path)


def test_registration_is_immutable_and_supersession_is_explicit(setup) -> None:
    reg, data, identity = setup
    first = register(reg, identity, registered_at=WHEN)
    with pytest.raises(RegistrationError, match="already registered"):
        register(reg, identity, registered_at=WHEN)
    changed, _ = identity_for(
        data, oos_config(costs=CostAssumptions(spread=0.0001)), "out_of_sample"
    )
    with pytest.raises(RegistrationError, match="current registration and a reason"):
        register(reg, changed, supersedes=(experiment_id(identity), " "))
    second = register(
        reg, changed, registered_at=WHEN, supersedes=(experiment_id(identity), "spread assumed")
    )
    assert first.exists() and second.exists()  # the chain stays on disk
    assert len(registrations(reg, "EURUSDc", "H1", "out_of_sample")) == 2
    with pytest.raises(RegistrationError, match="superseded"):
        claim_run(reg, identity)
    assert claim_run(reg, changed).claimed is True


def test_combinations_register_independently(setup, candles, tmp_path) -> None:
    reg, data, identity = setup
    register(reg, identity, registered_at=WHEN)
    # a separate dataset declaring GBPUSDc (synthetic candles reused; identity is exact)
    gbp_data = write_dataset(
        tmp_path / "gbpusdc_h1.json",
        candles,
        instrument={"broker_symbol": "GBPUSDc", "price_family": "GBPUSD"},
    )
    gbp_config = oos_config("GBPUSD", instrument=DEFAULT_INSTRUMENTS["GBPUSD"])
    gbp, _ = identity_for(gbp_data, gbp_config, "out_of_sample")
    register(reg, gbp, registered_at=WHEN)
    assert claim_run(reg, gbp).experiment_id != claim_run(reg, identity).experiment_id
    with pytest.raises(DuplicateRunError):
        claim_run(reg, gbp)


def test_out_of_sample_requires_established_timestamps(tmp_path, candles) -> None:
    data = write_dataset(tmp_path / "d.json", candles, timestamps=None)
    with pytest.raises(RegistrationError, match="established"):
        identity_for(data, oos_config(), "out_of_sample")
    unknown = write_dataset(tmp_path / "u.json", candles, {"convention_status": "UNKNOWN"})
    with pytest.raises(RegistrationError, match="established"):
        identity_for(unknown, oos_config(), "out_of_sample")


def test_roles_must_use_the_registered_periods(setup) -> None:
    _, data, _ = setup
    with pytest.raises(RegistrationError, match="registered period"):
        identity_for(data, ExperimentConfig("EURUSD", "H1", start_utc=OOS[0]), "out_of_sample")
    with pytest.raises(RegistrationError, match="role"):
        identity_for(data, oos_config(), "exploratory")


def test_development_registration_is_repeatable(tmp_path) -> None:
    reg = registry_mod.canonical_registry()
    reg.mkdir()
    data = write_dataset(tmp_path / "dev.json", bars_with(ENTRY, "2023-08-31T23:00:00Z"))
    cfg = ExperimentConfig("EURUSD", "H1", start_utc=DEV[0], end_utc=DEV[1], instrument=EURUSDC)
    identity, _ = identity_for(data, cfg, "development")
    assert identity["run_policy"] == "repeatable"
    register(reg, identity, registered_at=WHEN)
    assert claim_run(reg, identity).claimed and claim_run(reg, identity).claimed


def test_registry_inside_data_is_refused_without_touching_it(setup) -> None:
    _, _, identity = setup
    target = ROOT / "data" / "replay_registry"
    assert inside_protected_data(target) and inside_protected_data(ROOT / "DATA" / "x")
    with pytest.raises(RegistrationError, match="protected data"):
        register(target, identity)


def _script(*args):
    return run_cli(*args)  # in-process: keeps the isolated canonical registry


def test_script_registers_runs_once_and_refuses_a_second_run(setup, tmp_path) -> None:
    reg, data, _ = setup
    base = (
        "--candles",
        data,
        "--symbol",
        "EURUSD",
        "--broker-symbol",
        "EURUSDc",
        "--timeframe",
        "H1",
    )
    unregistered = _script(*base, "--role", "out_of_sample")
    assert unregistered.returncode == 3 and "no registration" in unregistered.stderr
    done = _script(*base, "--role", "out_of_sample", "--register")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["registered"].startswith(str(reg))
    out = tmp_path / "result.json"
    first = _script(*base, "--role", "out_of_sample", "--out", out)
    assert first.returncode == 0, first.stderr
    assert json.loads(out.read_text(encoding="utf-8"))["authorisation"].startswith("sha256:")
    second = _script(*base, "--role", "out_of_sample")
    assert second.returncode == 3 and "single permitted" in second.stderr
    elsewhere = _script(*base, "--role", "out_of_sample", "--registry", tmp_path / "fresh")
    assert elsewhere.returncode == 2 and "not accepted" in elsewhere.stderr
    exploratory = _script(*base)  # no period: decisions inside the window
    assert exploratory.returncode == 3 and "out-of-sample window" in exploratory.stderr
    fixed = _script(*base, "--role", "development", "--start", DEV[0])
    assert fixed.returncode == 2 and "fixed by the protocol" in fixed.stderr
