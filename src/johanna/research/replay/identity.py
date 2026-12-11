"""Experiment identity and out-of-sample protection (pure; no I/O).

The configuration fingerprint (``ExperimentConfig.fingerprint``) covers strategy, parameters,
risk policy, simulation and cost assumptions. A *registered experiment* is identified by more:
the exact data (source file SHA-256, evaluated-slice fingerprint, provenance, timestamp
semantics), the period plan (warm-up boundary included), the validation rules, the protocol
and a fingerprint of the implementation source. ``experiment_id`` is the SHA-256 of that
canonical identity, so any change produces a different experiment.

Out-of-sample protection: ``run_replay`` refuses to evaluate any decision inside the frozen
out-of-sample window unless it is given a ``RegisteredRun`` whose identity matches the run
exactly (``check_authorisation``). ``RegisteredRun`` objects are issued by
``johanna.replay_registry.claim_run`` after verifying an immutable registration artifact and
claiming the single permitted run. This guards against accidental or procedural misuse; it
is not a defence against someone deliberately forging objects in their own Python process.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from johanna.research.replay.config import FROZEN_PROTOCOL, REPLAY_VERSION, ExperimentConfig
from johanna.research.replay.dataset import (
    REPLAY_TIMEFRAMES,
    REQUIRED_KEYS,
    dataset_fingerprint,
    parse_utc,
)
from johanna.research.replay.periods import PeriodPlan

# 2: exact broker-symbol identity (combination.broker_symbol, data.instrument); a dataset must
#    declare its exact broker symbol and it must equal the experiment's (2026-11-21).
# 3: the implementation fingerprint also covers replay_registry.py and scripts/run_replay.py;
#    canonical registry; unauthorised runs may not read out-of-sample candles (2026-11-21).
IDENTITY_VERSION = 3
ROLES = ("development", "out_of_sample")
RUN_POLICY = {"development": "repeatable", "out_of_sample": "single_run"}
ESTABLISHED = "established"


class IdentityError(ValueError):
    """The experiment cannot be identified or registered as requested (fail closed)."""


class ProtectedPeriodError(PermissionError):
    """A decision inside the frozen out-of-sample window without a valid registered run."""


@dataclass(frozen=True)
class RegisteredRun:
    """Authorisation for one replay of one registered experiment (issued by the registry)."""

    experiment_id: str
    identity: Mapping[str, Any]
    claimed: bool


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def experiment_id(identity: Mapping[str, Any]) -> str:
    return sha256_text(canonical(identity))


def readable_fingerprint(candles: Sequence[Mapping[str, Any]], plan: PeriodPlan) -> str:
    """Fingerprint of exactly the candles the run may read (``plan`` slice)."""
    return dataset_fingerprint(list(candles[plan.lo : plan.hi + 1]))


def check_symbol_identity(
    config: ExperimentConfig, instrument: Mapping[str, Any] | None
) -> dict[str, str]:
    """The dataset's exact broker symbol must equal the experiment's (fail closed).

    The experiment must name its broker symbol explicitly (``config.instrument``); it is never
    inferred from the price family or a file name. Comparison is exact and case-sensitive:
    ``EURUSDc`` matches neither ``EURUSD`` nor ``EURUSDm``."""
    if config.instrument is None:
        raise IdentityError(
            "the experiment must name its exact broker symbol explicitly "
            "(ExperimentConfig.instrument); it is never inferred from the price family"
        )
    declared = (instrument or {}).get("broker_symbol") if isinstance(instrument, Mapping) else None
    family = (instrument or {}).get("price_family") if isinstance(instrument, Mapping) else None
    if not isinstance(declared, str) or not declared:
        raise IdentityError(
            "the dataset does not declare its exact broker symbol (metadata.instrument."
            "broker_symbol); a dataset without a symbol identity cannot be registered"
        )
    expected = config.instrument.broker_symbol
    if declared != expected:
        raise IdentityError(
            f"dataset broker symbol {declared!r} does not exactly match the experiment's "
            f"{expected!r} (exact match required; price families are not interchangeable)"
        )
    if family != config.symbol:
        raise IdentityError(
            f"dataset price family {family!r} does not match the experiment's {config.symbol!r}"
        )
    return {"broker_symbol": declared, "price_family": family}


def build_identity(
    *,
    config: ExperimentConfig,
    role: str,
    candles: Sequence[Mapping[str, Any]],
    plan: PeriodPlan,
    source_file_sha256: str,
    provenance: Mapping[str, Any] | None,
    timestamps: Mapping[str, Any] | None,
    implementation_fingerprint: str,
    instrument: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The canonical identity of a registrable experiment. Raises ``IdentityError``.

    ``instrument`` is the dataset's ``metadata.instrument`` (exact broker symbol and price
    family); it must match the experiment exactly (``check_symbol_identity``)."""
    if role not in ROLES:
        raise IdentityError(f"role must be one of {ROLES}")
    start, end = FROZEN_PROTOCOL.period(role)
    if (config.start_utc, config.end_utc) != (start, end):
        raise IdentityError(
            f"a {role} experiment must use the registered period [{start}, {end}); "
            f"got [{config.start_utc}, {config.end_utc})"
        )
    symbol = check_symbol_identity(config, instrument)
    if (plan.start, plan.end) != (parse_utc(start), parse_utc(end)) or (
        plan.timeframe != config.timeframe
    ):
        raise IdentityError("the period plan does not belong to this configuration")
    if not isinstance(source_file_sha256, str) or not source_file_sha256.startswith("sha256:"):
        raise IdentityError("source_file_sha256 must be a 'sha256:<hex>' string")
    if not isinstance(implementation_fingerprint, str) or not implementation_fingerprint:
        raise IdentityError("an implementation fingerprint is required")
    timestamps = dict(timestamps or {})
    if role == "out_of_sample" and timestamps.get("convention_status") != ESTABLISHED:
        raise IdentityError(
            "out-of-sample registration requires timestamp metadata with "
            "convention_status 'established' (source timezone and conversion method recorded)"
        )
    if plan.first_decision is None:
        raise IdentityError("the data contains no decision candle inside the period")
    first_close = parse_utc(candles[plan.first_decision]["t"]) + timedelta(
        seconds=plan.step_seconds
    )
    # The first decision may follow the start by a weekend/holiday, never by more.
    starts_on_time = first_close - parse_utc(start) <= timedelta(days=4)
    complete = bool(plan.reaches_period_end) and starts_on_time
    return {
        "identity_version": IDENTITY_VERSION,
        "role": role,
        "run_policy": RUN_POLICY[role],
        "combination": {
            "symbol": config.symbol,
            "broker_symbol": symbol["broker_symbol"],
            "timeframe": config.timeframe,
        },
        "protocol": FROZEN_PROTOCOL.describe(),
        "experiment": {"config": config.describe(), "config_fingerprint": config.fingerprint()},
        "period": plan.describe(candles),
        "data": {
            "source_file_sha256": source_file_sha256,
            "readable_slice_fingerprint": readable_fingerprint(candles, plan),
            "instrument": dict(instrument or {}),
            "provenance": dict(provenance or {}),
            "timestamps": timestamps,
        },
        "validation": {
            "timeframes": dict(REPLAY_TIMEFRAMES),
            "required_keys": list(REQUIRED_KEYS),
            "window_candles": plan.window,
            "repair": "never (invalid data is rejected)",
            "gaps": "reported, never filled",
        },
        "implementation": {
            "replay_version": REPLAY_VERSION,
            "code_fingerprint": implementation_fingerprint,
        },
        "costs": {"complete": config.costs.complete(), "unknown": config.costs.unknown()},
        "coverage_complete": complete,
        "labels": [
            "gross_only_cost_incomplete"
            if not config.costs.complete()
            else "gross_and_net_under_assumptions",
            "coverage_complete" if complete else "COVERAGE_INCOMPLETE_not_a_baseline",
        ],
    }


def protected_decisions(
    candles: Sequence[Mapping[str, Any]], step_seconds: int, decision_indices: Sequence[int]
) -> bool:
    """True if any planned decision time lies inside the frozen out-of-sample window."""
    start, end = (parse_utc(x) for x in FROZEN_PROTOCOL.out_of_sample)
    step = timedelta(seconds=step_seconds)
    for i in decision_indices:
        decided = parse_utc(candles[i]["t"]) + step
        if start <= decided < end:
            return True
    return False


def reads_protected_candles(
    candles: Sequence[Mapping[str, Any]], step_seconds: int, lo: int, hi: int
) -> bool:
    """True if any readable candle (``candles[lo:hi+1]``) closes after the frozen
    out-of-sample start, i.e. carries price information formed inside (or after) the frozen
    out-of-sample period. Reads only ``t``. A candle closing exactly at the start (formed
    before it) is not protected."""
    start = parse_utc(FROZEN_PROTOCOL.out_of_sample[0])
    step = timedelta(seconds=step_seconds)
    return any(parse_utc(candles[k]["t"]) + step > start for k in range(lo, hi + 1))


def check_authorisation(
    authorisation: Any,
    *,
    config: ExperimentConfig,
    candles: Sequence[Mapping[str, Any]],
    plan: PeriodPlan,
) -> None:
    """Raise ``ProtectedPeriodError`` unless ``authorisation`` matches this run exactly."""
    if authorisation is None:
        raise ProtectedPeriodError(
            "this run would evaluate decisions in, or read candles from, the frozen "
            f"out-of-sample window {list(FROZEN_PROTOCOL.out_of_sample)}; that needs a "
            "registered, claimed out-of-sample experiment (johanna.replay_registry); "
            "none was given"
        )
    if not isinstance(authorisation, RegisteredRun) or authorisation.claimed is not True:
        raise ProtectedPeriodError("the authorisation is not a claimed registered run")
    identity = authorisation.identity
    if experiment_id(identity) != authorisation.experiment_id:
        raise ProtectedPeriodError("the authorisation's identity does not match its id")
    problems = []
    if identity.get("role") != "out_of_sample":
        problems.append("role is not out_of_sample")
    if (identity.get("experiment") or {}).get("config") != json.loads(canonical(config.describe())):
        problems.append("configuration differs from the registered experiment")
    data = identity.get("data") or {}
    if data.get("readable_slice_fingerprint") != readable_fingerprint(candles, plan):
        problems.append("data differ from the registered experiment")
    if (identity.get("period") or {}) != json.loads(canonical(plan.describe(candles))):
        problems.append("period plan differs from the registered experiment")
    if problems:
        raise ProtectedPeriodError("registered run does not match: " + "; ".join(problems))
