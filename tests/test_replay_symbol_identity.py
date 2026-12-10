"""Exact broker-symbol identity in replay registration (synthetic datasets; nothing is
registered -- ``identity_for`` only computes an identity, it writes nothing)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from replay_fixtures import ENTRY, bars_with

from johanna.persistence.replay_registry import RegistrationError, identity_for
from johanna.research.replay import FROZEN_PROTOCOL, ExperimentConfig
from johanna.research.replay.config import DEFAULT_INSTRUMENTS
from johanna.research.replay.identity import IdentityError, check_symbol_identity

DEV = FROZEN_PROTOCOL.development
TIMESTAMPS = {"convention_status": "established", "source_timezone": "UTC"}
EURUSDC = DEFAULT_INSTRUMENTS["EURUSD"]
assert EURUSDC.broker_symbol == "EURUSDc"


@pytest.fixture(scope="module")
def candles():
    return bars_with(ENTRY, "2023-08-31T23:00:00Z")


def dataset(tmp_path: Path, candles, instrument) -> Path:
    meta = {"provenance": {"source": "synthetic"}, "timestamps": TIMESTAMPS}
    if instrument is not None:
        meta["instrument"] = instrument
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"metadata": meta, "candles": candles}), encoding="utf-8")
    return path


def dev(instrument=EURUSDC, symbol="EURUSD"):
    return ExperimentConfig(symbol, "H1", start_utc=DEV[0], end_utc=DEV[1], instrument=instrument)


def test_matching_exact_symbol_is_accepted_and_recorded(tmp_path, candles) -> None:
    data = dataset(tmp_path, candles, {"broker_symbol": "EURUSDc", "price_family": "EURUSD"})
    identity, _ = identity_for(data, dev(), "development")
    assert identity["combination"]["broker_symbol"] == "EURUSDc"
    assert identity["data"]["instrument"]["broker_symbol"] == "EURUSDc"
    assert identity["experiment"]["config"]["instrument"]["broker_symbol"] == "EURUSDc"
    assert list(tmp_path.iterdir()) == [data]  # nothing registered or written


@pytest.mark.parametrize(
    ("declared", "family"),
    [("EURUSD", "EURUSD"), ("EURUSDm", "EURUSD"), ("eurusdc", "EURUSD"), ("EURUSDc ", "EURUSD")],
)
def test_any_other_exact_symbol_is_refused(tmp_path, candles, declared, family) -> None:
    data = dataset(tmp_path, candles, {"broker_symbol": declared, "price_family": family})
    with pytest.raises(RegistrationError, match="does not exactly match"):
        identity_for(data, dev(), "development")


def test_eurusdm_experiment_does_not_accept_an_eurusdc_dataset(tmp_path, candles) -> None:
    data = dataset(tmp_path, candles, {"broker_symbol": "EURUSDc", "price_family": "EURUSD"})
    eurusdm = replace(EURUSDC, broker_symbol="EURUSDm")
    with pytest.raises(RegistrationError, match="'EURUSDc' does not exactly match .*'EURUSDm'"):
        identity_for(data, dev(eurusdm), "development")
    other = dataset(tmp_path, candles, {"broker_symbol": "EURUSDm", "price_family": "EURUSD"})
    identity, _ = identity_for(other, dev(eurusdm), "development")  # exact match: accepted
    assert identity["combination"]["broker_symbol"] == "EURUSDm"


@pytest.mark.parametrize(
    "instrument", [None, {}, {"price_family": "EURUSD"}, {"broker_symbol": ""}]
)
def test_missing_symbol_identity_fails_closed(tmp_path, candles, instrument) -> None:
    data = dataset(tmp_path, candles, instrument)
    with pytest.raises(RegistrationError, match="does not declare its exact broker symbol"):
        identity_for(data, dev(), "development")


def test_symbol_is_never_inferred_from_the_price_family(tmp_path, candles) -> None:
    data = dataset(tmp_path, candles, {"broker_symbol": "EURUSDc", "price_family": "EURUSD"})
    implicit = ExperimentConfig("EURUSD", "H1", start_utc=DEV[0], end_utc=DEV[1])
    with pytest.raises(RegistrationError, match="explicitly"):
        identity_for(data, implicit, "development")


def test_price_family_must_match_too() -> None:
    with pytest.raises(IdentityError, match="price family"):
        check_symbol_identity(dev(), {"broker_symbol": "EURUSDc", "price_family": "GBPUSD"})
    assert check_symbol_identity(dev(), {"broker_symbol": "EURUSDc", "price_family": "EURUSD"}) == {
        "broker_symbol": "EURUSDc",
        "price_family": "EURUSD",
    }
