"""Replay identity, registration and out-of-sample enforcement (c2 safeguards, 2026-11-21).

B-1: every role (development, out-of-sample, exploratory) requires the exact broker symbol of
the dataset; development runs require a matching current registration whose identity is
recomputed from the actual dataset, configuration and code.
B-3: one canonical registry (no directory-scope bypass); a claimed out-of-sample run is final;
unauthorised runs may not read any candle from the frozen out-of-sample period; the
implementation fingerprint covers the registry and the command line.

Synthetic datasets and the per-test isolated canonical registry (``tests/conftest.py``) only.
No real dataset is read, no real registration is created and no real replay is run.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from replay_cli import run_cli
from replay_fixtures import ENTRY, Sealed, bars_with

import johanna.persistence.replay_registry as registry_mod
from johanna.persistence.replay_registry import (
    DuplicateRunError,
    RegistrationError,
    claim_run,
    identity_for,
    register,
)
from johanna.research.replay import (
    FROZEN_PROTOCOL,
    CostAssumptions,
    ExperimentConfig,
    ProtectedPeriodError,
    run_replay,
)
from johanna.research.replay.config import DEFAULT_INSTRUMENTS
from johanna.research.replay.identity import experiment_id

DEV, OOS = FROZEN_PROTOCOL.development, FROZEN_PROTOCOL.out_of_sample
EURUSDC = DEFAULT_INSTRUMENTS["EURUSD"]
TIMESTAMPS = {"convention_status": "established", "source_timezone": "UTC"}
INSTRUMENT = {"broker_symbol": "EURUSDc", "price_family": "EURUSD"}
BASE = ("--symbol", "EURUSD", "--timeframe", "H1")


@pytest.fixture(scope="module")
def dev_candles():
    return bars_with(ENTRY, "2023-08-31T23:00:00Z")  # runs past the development end


@pytest.fixture(scope="module")
def oos_candles():
    return bars_with(ENTRY, "2026-10-30T19:00:00Z")  # the last hours before the OOS end


def write(path: Path, candles, instrument=INSTRUMENT, *, metadata=True) -> Path:
    if not metadata:
        path.write_text(json.dumps(candles), encoding="utf-8")
        return path
    meta = {"provenance": {"source": "synthetic"}, "timestamps": TIMESTAMPS}
    if instrument is not None:
        meta["instrument"] = instrument
    path.write_text(json.dumps({"metadata": meta, "candles": candles}), encoding="utf-8")
    return path


def cfg(role="development", instrument=EURUSDC, **kw):
    start, end = FROZEN_PROTOCOL.period(role)
    return ExperimentConfig(
        "EURUSD", "H1", start_utc=start, end_utc=end, instrument=instrument, **kw
    )


@pytest.fixture
def registry():
    reg = registry_mod.canonical_registry()
    reg.mkdir()
    return reg


@pytest.fixture
def dev_data(tmp_path, dev_candles):
    return write(tmp_path / "dev.json", dev_candles)


@pytest.fixture
def oos_setup(tmp_path, oos_candles, registry):
    data = write(tmp_path / "oos.json", oos_candles)
    identity, _ = identity_for(data, cfg("out_of_sample"), "out_of_sample")
    return registry, data, identity


# ================================================================ B-1 symbol identity, all roles
ROLE_ARGS = {
    "exploratory": ("--start", "2023-08-01T00:00:00Z", "--end", DEV[1]),
    "development": ("--role", "development"),
    "register-development": ("--role", "development", "--register"),
}


@pytest.mark.parametrize("role", ROLE_ARGS)
@pytest.mark.parametrize(
    ("declared", "flag", "code", "message"),
    [
        ("EURUSDc", "EURUSD", 3, "does not exactly match"),  # EURUSDc dataset, EURUSD experiment
        ("EURUSD", "EURUSDc", 3, "does not exactly match"),  # EURUSD dataset, EURUSDc experiment
        ("EURUSDm", "EURUSDc", 3, "does not exactly match"),  # EURUSDm dataset, EURUSDc
        ("EURUSDc", "eurusdc", 2, "must belong"),  # wrong case is not the family's symbol
        ("EURUSDc", "GBPUSDc", 2, "must belong"),  # another family
    ],
)
def test_every_role_refuses_a_symbol_mismatch(
    tmp_path, dev_candles, registry, role, declared, flag, code, message
) -> None:
    data = write(
        tmp_path / "d.json", dev_candles, {"broker_symbol": declared, "price_family": "EURUSD"}
    )
    out = run_cli("--candles", data, *BASE, "--broker-symbol", flag, *ROLE_ARGS[role])
    assert out.returncode == code and message in out.stderr, out.stderr
    assert list(registry.iterdir()) == []  # nothing registered


@pytest.mark.parametrize("role", ROLE_ARGS)
def test_every_role_refuses_missing_instrument_metadata(tmp_path, dev_candles, role) -> None:
    for data in (
        write(tmp_path / "plain.json", dev_candles, metadata=False),  # a bare candle list
        write(tmp_path / "noinst.json", dev_candles, instrument=None),
        write(tmp_path / "empty.json", dev_candles, instrument={"price_family": "EURUSD"}),
        write(tmp_path / "bad.json", dev_candles, instrument="EURUSDc"),  # malformed
    ):
        out = run_cli("--candles", data, *BASE, "--broker-symbol", "EURUSDc", *ROLE_ARGS[role])
        assert out.returncode == 3 and "does not declare its exact broker symbol" in out.stderr


def test_inconsistent_price_family_is_refused(tmp_path, dev_candles) -> None:
    data = write(
        tmp_path / "d.json", dev_candles, {"broker_symbol": "EURUSDc", "price_family": "GBPUSD"}
    )
    out = run_cli("--candles", data, *BASE, "--broker-symbol", "EURUSDc", *ROLE_ARGS["exploratory"])
    assert out.returncode == 3 and "price family" in out.stderr


@pytest.mark.parametrize("role", ROLE_ARGS)
def test_every_role_requires_an_explicit_broker_symbol(dev_data, role) -> None:
    out = run_cli("--candles", dev_data, *BASE, *ROLE_ARGS[role])
    assert out.returncode == 2 and "required for every role" in out.stderr


def test_the_experiment_instrument_is_never_inferred(dev_data) -> None:
    implicit = ExperimentConfig("EURUSD", "H1", start_utc=DEV[0], end_utc=DEV[1])
    with pytest.raises(RegistrationError, match="explicitly"):
        identity_for(dev_data, implicit, "development")
    with pytest.raises(RegistrationError, match="explicitly"):
        registry_mod.dataset_instrument(dev_data, implicit)


# ================================================================ B-1 development registration
def test_development_run_requires_a_registration(dev_data, registry) -> None:
    out = run_cli(
        "--candles", dev_data, *BASE, "--broker-symbol", "EURUSDc", "--role", "development"
    )
    assert out.returncode == 3 and "no registration" in out.stderr


def test_development_run_without_the_canonical_registry_fails_closed(dev_data) -> None:
    # the canonical registry does not exist (nothing is ever created implicitly)
    out = run_cli(
        "--candles", dev_data, *BASE, "--broker-symbol", "EURUSDc", "--role", "development"
    )
    assert out.returncode == 3


def test_registered_development_run_with_the_exact_dataset_runs_repeatably(
    dev_data, registry, tmp_path
) -> None:
    args = ("--candles", dev_data, *BASE, "--broker-symbol", "EURUSDc", "--role", "development")
    reg = run_cli(*args, "--register")
    assert reg.returncode == 0, reg.stderr
    eid = json.loads(reg.stdout)["experiment_id"]
    for n in (1, 2):  # repeatable: no claim file, no result record
        out = tmp_path / f"r{n}.json"
        done = run_cli(*args, "--out", out)
        assert done.returncode == 0, done.stderr
        result = json.loads(out.read_text(encoding="utf-8"))
        assert result["authorisation"] == eid
        assert result["config"]["instrument"]["broker_symbol"] == "EURUSDc"
    assert not list(registry.glob("*.run-claim.json"))


def test_stale_registration_is_refused(dev_data, registry, monkeypatch) -> None:
    args = ("--candles", dev_data, *BASE, "--broker-symbol", "EURUSDc", "--role", "development")
    assert run_cli(*args, "--register").returncode == 0
    changed_cost = run_cli(*args, "--spread", "0.0001")
    assert changed_cost.returncode == 3 and "experiment.config.costs.spread" in changed_cost.stderr
    monkeypatch.setattr(registry_mod, "implementation_fingerprint", lambda: "sha256:newer-code")
    newer_code = run_cli(*args)
    assert newer_code.returncode == 3 and "implementation.code_fingerprint" in newer_code.stderr


def test_modified_dataset_is_refused(dev_data, dev_candles, registry) -> None:
    args = ("--candles", dev_data, *BASE, "--broker-symbol", "EURUSDc", "--role", "development")
    assert run_cli(*args, "--register").returncode == 0
    edited = [dict(c) for c in dev_candles]
    edited[50] = {**edited[50], "h": edited[50]["h"] + 0.001}
    write(dev_data, edited)
    out = run_cli(*args)
    assert out.returncode == 3 and "data.source_file_sha256" in out.stderr


def test_superseded_development_registration_cannot_run(dev_data, registry) -> None:
    first, _ = identity_for(dev_data, cfg(), "development")
    register(registry, first)
    second, _ = identity_for(dev_data, cfg(costs=CostAssumptions(spread=0.0001)), "development")
    register(registry, second, supersedes=(experiment_id(first), "spread assumed"))
    with pytest.raises(RegistrationError, match="superseded"):
        claim_run(registry, first)


# ================================================================ exploratory bypass attempts
BOTH, DEV_ONLY = ("dev", "oos"), ("dev",)


@pytest.mark.parametrize(
    ("window", "datasets"),
    [
        ((), BOTH),  # no period at all
        (("--start", OOS[0]), BOTH),  # start inside the OOS period
        (("--start", "2024-01-02T00:00:00Z", "--end", "2024-03-01T00:00:00Z"), DEV_ONLY),
        (("--start", "2023-08-01T00:00:00Z", "--end", "2023-09-01T01:00:00Z"), DEV_ONLY),
        (("--start", "2023-08-01T00:00:00Z", "--end", "2026-12-01T00:00:00Z"), BOTH),  # beyond
        (("--start", OOS[1]), BOTH),  # decisions after the OOS end: OOS candles as warm-up
        (("--role", "exploratory"), BOTH),  # explicit exploratory role, no period
    ],
)
def test_exploratory_runs_cannot_read_out_of_sample_candles(
    tmp_path, dev_candles, oos_candles, window, datasets
) -> None:
    # (a window lying wholly outside a dataset reads no candle of it at all: such pairs are
    # not listed; the dev dataset ends in September 2023, the oos one in November 2026)
    sources = {"dev": dev_candles, "oos": oos_candles}
    for name in datasets:
        candles = sources[name]
        data = write(tmp_path / f"{name}.json", candles)
        out = run_cli("--candles", data, *BASE, "--broker-symbol", "EURUSDc", *window)
        assert out.returncode == 3 and "out-of-sample window" in out.stderr, (name, out.stderr)


def test_exploratory_run_on_development_data_only_is_allowed(dev_data, tmp_path) -> None:
    out = tmp_path / "r.json"
    done = run_cli(
        "--candles", dev_data, *BASE, "--broker-symbol", "EURUSDc",
        "--start", "2023-08-01T00:00:00Z", "--end", DEV[1], "--out", out,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert json.loads(out.read_text(encoding="utf-8"))["authorisation"] is None


def sealed_from(candles, first_protected_index):
    """Candles from ``first_protected_index`` on may only have ``t`` read."""
    return [
        c if k < first_protected_index else Sealed(c, allow_t=True) for k, c in enumerate(candles)
    ]


def first_closing_after_oos_start(candles) -> int:
    return next(k for k, c in enumerate(candles) if c["t"] >= OOS[0])  # opens at/after 00:00


@pytest.mark.parametrize(
    "period",
    [
        (None, None),
        (None, OOS[1]),
        ("2023-08-01T00:00:00Z", "2023-12-01T00:00:00Z"),
    ],
)
def test_no_out_of_sample_price_is_read_before_refusal(dev_candles, period) -> None:
    first = first_closing_after_oos_start(dev_candles)
    sealed = sealed_from(dev_candles, first)
    config = ExperimentConfig("EURUSD", "H1", start_utc=period[0], end_utc=period[1])
    with pytest.raises(ProtectedPeriodError, match="none was given"):
        run_replay(sealed, config)  # Sealed raises AssertionError on any price read
    assert all(set(c.reads) <= {"t"} for c in sealed[first:])


def test_out_of_sample_candles_cannot_be_exploratory_warm_up(oos_candles) -> None:
    # decisions after the OOS end would need 660 warm-up candles from inside the OOS period
    sealed = sealed_from(oos_candles, 0)
    with pytest.raises(ProtectedPeriodError):
        run_replay(sealed, ExperimentConfig("EURUSD", "H1", start_utc=OOS[1]))
    assert all(set(c.reads) <= {"t"} for c in sealed)


def test_boundary_marker_prices_are_not_readable_by_exploratory_runs(oos_candles) -> None:
    marker = len(oos_candles) - 1  # the dataset ends with candles after the OOS end
    assert oos_candles[marker]["t"] > OOS[1]
    candles = [*oos_candles[:marker], Sealed(oos_candles[marker], allow_t=True)]
    with pytest.raises(ProtectedPeriodError):
        run_replay(candles, ExperimentConfig("EURUSD", "H1", start_utc="2026-11-01T22:00:00Z"))
    assert set(candles[-1].reads) <= {"t"}


def test_a_development_registration_cannot_unlock_out_of_sample_reads(
    dev_data, dev_candles, registry
) -> None:
    identity, _ = identity_for(dev_data, cfg(), "development")
    register(registry, identity)
    dev_run = claim_run(registry, identity)
    with pytest.raises(ProtectedPeriodError, match="role is not out_of_sample"):
        run_replay(dev_candles, ExperimentConfig("EURUSD", "H1"), authorisation=dev_run)


def test_role_arguments_cannot_be_modified_or_combined(dev_data) -> None:
    sym = ("--broker-symbol", "EURUSDc")
    fixed = run_cli("--candles", dev_data, *BASE, *sym, "--role", "development", "--end", OOS[1])
    assert fixed.returncode == 2 and "fixed by the protocol" in fixed.stderr
    reg = run_cli("--candles", dev_data, *BASE, *sym, "--register")
    assert reg.returncode == 2 and "only development or out_of_sample" in reg.stderr
    unknown = run_cli("--candles", dev_data, *BASE, *sym, "--role", "oos")
    assert unknown.returncode == 2


# ================================================================ C1 canonical registry
def test_a_new_registry_directory_cannot_bypass_the_canonical_guard(oos_setup, tmp_path) -> None:
    registry, data, identity = oos_setup
    fresh = tmp_path / "fresh_registry"
    fresh.mkdir()
    with pytest.raises(RegistrationError, match="canonical registry"):
        register(fresh, identity)
    with pytest.raises(RegistrationError, match="canonical registry"):
        claim_run(fresh, identity)
    register(registry, identity)
    claim_run(registry, identity)
    with pytest.raises(RegistrationError, match="canonical registry"):
        claim_run(fresh, identity)  # a second claim elsewhere
    assert list(fresh.iterdir()) == []
    out = run_cli("--candles", data, *BASE, "--broker-symbol", "EURUSDc", "--role",
                  "out_of_sample", "--registry", fresh)  # fmt: skip
    assert out.returncode == 2 and "not accepted" in out.stderr


def test_the_registry_location_is_isolated_in_tests(tmp_path_factory) -> None:
    location = registry_mod.canonical_registry()
    assert tmp_path_factory.getbasetemp() in location.parents
    assert Path.home() / "JohannaResearch" not in [location, *location.parents]


# ================================================================ C2 claimed OOS is final
def test_second_out_of_sample_claim_is_rejected(oos_setup) -> None:
    registry, _, identity = oos_setup
    register(registry, identity)
    claim_run(registry, identity)
    with pytest.raises(DuplicateRunError):
        claim_run(registry, identity)


def test_claimed_out_of_sample_cannot_be_superseded(oos_setup) -> None:
    registry, data, identity = oos_setup
    register(registry, identity)
    claim_run(registry, identity)
    changed, _ = identity_for(
        data, cfg("out_of_sample", costs=CostAssumptions(spread=0.0001)), "out_of_sample"
    )
    with pytest.raises(RegistrationError, match="already had its out-of-sample run claimed"):
        register(registry, changed, supersedes=(experiment_id(identity), "corrected spread"))
    out = run_cli(
        "--candles", data, *BASE, "--broker-symbol", "EURUSDc", "--role", "out_of_sample",
        "--register", "--spread", "0.0001", "--supersedes", experiment_id(identity),
        "--reason", "corrected spread",
    )  # fmt: skip
    assert out.returncode == 3 and "already had its out-of-sample run claimed" in out.stderr


def test_changed_configuration_cannot_obtain_another_claim(oos_setup) -> None:
    registry, data, identity = oos_setup
    register(registry, identity)
    claim_run(registry, identity)
    changed, _ = identity_for(
        data, cfg("out_of_sample", simulation=replace(cfg().simulation, max_holding_candles=12)),
        "out_of_sample",
    )  # fmt: skip
    with pytest.raises(RegistrationError, match="claimed"):
        register(registry, changed)
    with pytest.raises(RegistrationError):
        claim_run(registry, changed)


def test_changed_dataset_cannot_obtain_another_claim(oos_setup, oos_candles) -> None:
    registry, data, identity = oos_setup
    register(registry, identity)
    claim_run(registry, identity)
    edited = [dict(c) for c in oos_candles]
    edited[10] = {**edited[10], "v": (edited[10].get("v") or 0) + 1}
    write(data, edited)
    changed, _ = identity_for(data, cfg("out_of_sample"), "out_of_sample")
    assert experiment_id(changed) != experiment_id(identity)
    with pytest.raises(RegistrationError, match="claimed"):
        register(registry, changed)
    with pytest.raises(RegistrationError):
        claim_run(registry, changed)


def test_any_existing_claim_blocks_a_further_claim_of_the_combination(oos_setup) -> None:
    registry, _, identity = oos_setup
    register(registry, identity)
    (registry / "EURUSDc_H1_out_of_sample_0000000000000000.run-claim.json").write_text("{}")
    with pytest.raises(DuplicateRunError, match="already had its single permitted"):
        claim_run(registry, identity)


def test_unclaimed_out_of_sample_may_still_be_superseded_with_a_record(oos_setup) -> None:
    registry, data, identity = oos_setup
    register(registry, identity)
    changed, _ = identity_for(
        data, cfg("out_of_sample", costs=CostAssumptions(spread=0.0001)), "out_of_sample"
    )
    register(registry, changed, supersedes=(experiment_id(identity), "spread assumed"))
    assert claim_run(registry, changed).claimed is True
    assert len(list(registry.glob("*.registration.json"))) == 2  # the chain stays on disk


# ================================================================ missing identity fields
@pytest.mark.parametrize(
    "mutate",
    [
        lambda i: i.pop("role"),
        lambda i: i.pop("run_policy"),
        lambda i: i.update(run_policy="repeatable"),  # OOS identity claiming a repeatable run
        lambda i: i["combination"].pop("broker_symbol"),
        lambda i: i["combination"].pop("timeframe"),
        lambda i: i.pop("combination"),
    ],
)
def test_missing_identity_fields_fail_closed(oos_setup, mutate) -> None:
    registry, _, identity = oos_setup
    broken = json.loads(json.dumps(identity))
    mutate(broken)
    with pytest.raises(RegistrationError):
        register(registry, broken)
    with pytest.raises(RegistrationError):
        claim_run(registry, broken)
    assert list(registry.iterdir()) == []


# ================================================================ roles stay distinct
def test_development_and_out_of_sample_roles_are_distinct(tmp_path, registry) -> None:
    candles = bars_with(ENTRY, "2026-10-30T19:00:00Z")
    data = write(tmp_path / "both.json", candles)
    oos, _ = identity_for(data, cfg("out_of_sample"), "out_of_sample")
    dev_data = write(tmp_path / "dev.json", bars_with(ENTRY, "2023-08-31T23:00:00Z"))
    dev, _ = identity_for(dev_data, cfg(), "development")
    assert (dev["role"], dev["run_policy"]) == ("development", "repeatable")
    assert (oos["role"], oos["run_policy"]) == ("out_of_sample", "single_run")
    dev_path, oos_path = register(registry, dev), register(registry, oos)
    assert "_development_" in dev_path.name and "_out_of_sample_" in oos_path.name
    claim_run(registry, dev)
    assert not list(registry.glob("*.run-claim.json"))  # development writes no claim
    claim_run(registry, oos)
    assert len(list(registry.glob("*out_of_sample*.run-claim.json"))) == 1
    claim_run(registry, dev)  # development stays repeatable after the OOS claim


# ================================================================ C4 implementation fingerprint
def test_fingerprint_covers_registry_and_command_line_sources() -> None:
    assert "persistence/replay_registry.py" in registry_mod.IMPLEMENTATION_SOURCES
    assert "scripts/run_replay.py" in registry_mod.SCRIPT_SOURCES
    names = {
        p.as_posix()
        for pat in registry_mod.IMPLEMENTATION_SOURCES
        for p in (q.relative_to(registry_mod.PACKAGE) for q in registry_mod.PACKAGE.glob(pat))
    }
    expected = {
        "persistence/replay_registry.py", "research/replay/identity.py",
        "research/replay/periods.py", "research/replay/dataset.py", "research/replay/runner.py",
        "research/replay/simulation.py", "research/replay/metrics.py",
        "research/replay/config.py", "research/replay/assessment.py",
        "intelligence/analysis/decision.py", "risk/risk_engine.py", "risk/cost_evidence.py",
    }  # fmt: skip
    assert expected <= names


def copy_sources(root: Path) -> tuple[Path, Path]:
    package, project = root / "src" / "johanna", root
    for pattern in registry_mod.IMPLEMENTATION_SOURCES:
        for path in registry_mod.PACKAGE.glob(pattern):
            target = package / path.relative_to(registry_mod.PACKAGE)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    for relative in registry_mod.SCRIPT_SOURCES:
        target = project / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(registry_mod.PROJECT / relative, target)
    return package, project


@pytest.mark.parametrize(
    "changed",
    ["persistence/replay_registry.py", "scripts/run_replay.py", "research/replay/identity.py"],
)
def test_enforcement_code_changes_alter_the_fingerprint(tmp_path, changed) -> None:
    package, project = copy_sources(tmp_path)
    real = registry_mod.implementation_fingerprint()
    assert registry_mod.implementation_fingerprint(package, project) == real  # deterministic
    target = (project if changed.startswith("scripts/") else package) / changed
    target.write_bytes(target.read_bytes() + b"\n# changed enforcement\n")
    assert registry_mod.implementation_fingerprint(package, project) != real


def test_fingerprint_fails_closed_without_the_command_line_source(tmp_path) -> None:
    package, project = copy_sources(tmp_path)
    (project / "scripts" / "run_replay.py").unlink()
    with pytest.raises(RegistrationError, match="missing"):
        registry_mod.implementation_fingerprint(package, project)
