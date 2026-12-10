"""Pre-registration of replay experiments: local, immutable, integrity-checked artifacts.

A registration is a JSON file in an explicit registry directory **outside** the production
``data/`` directory (no database, no journal, no migration). It holds the experiment's canonical
identity (``johanna.replay.identity.build_identity``), its ``experiment_id`` (SHA-256 of the
identity), the registration time, an optional explicit supersession, and an integrity hash.

Rules (all fail closed):
- **Immutable:** files are created with exclusive creation; an existing registration is never
  overwritten. The integrity hash and the id are re-verified on every load.
- **Distinct identities:** any change of settings, data, provenance, timestamp semantics,
  period plan or implementation changes the ``experiment_id``. A new identity for a
  combination and role that already has a registration must be registered explicitly with
  ``supersedes=(current_id, reason)``; the chain stays on disk and must be reported.
- **Single run:** an out-of-sample experiment may be claimed once. The claim is an
  exclusively created file; a second claim -- including after a crash -- is refused.
- **Exact match:** a claim recomputes the identity from the actual inputs and current code and
  refuses any difference, naming the differing fields.

- **One canonical registry** (``CANONICAL_REGISTRY``, outside the project and ``data/``):
  ``register``, ``claim_run`` and ``record_result`` refuse any other directory, so a fresh
  directory can never hold a second registration or claim. There is no CLI override; tests
  redirect it in-process only (``tests/conftest.py``). The directory is never created here.
- **Claimed out-of-sample is final:** once any out-of-sample run of a combination (exact
  broker symbol + timeframe) has been claimed, no further out-of-sample registration --
  new or superseding, with any data, settings or code -- and no further claim is accepted
  through these functions. There is no administrative override in code; an exception would
  need a deliberate, separately approved code change (which changes the implementation
  fingerprint), as documented in ``docs/JOHANNA_OOS_REGISTRATION_REPORT.md``.

Limitations: the integrity hash is an unkeyed SHA-256. It detects accidental edits and naive
tampering, not a person who recomputes the hash; keys are deliberately not used here. The
registry is a set of local files: deleting or editing them, or calling these functions from a
modified Python process, is not prevented (procedural, code-level protection only).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from johanna.research.replay.config import ExperimentConfig
from johanna.research.replay.identity import (
    IDENTITY_VERSION,
    RUN_POLICY,
    IdentityError,
    RegisteredRun,
    build_identity,
    canonical,
    check_symbol_identity,
    experiment_id,
    sha256_text,
)
from johanna.research.replay.periods import plan_period

FORMAT = "johanna.research.replay.registration"
CLAIM_FORMAT = "johanna.research.replay.run_claim"
RESULT_FORMAT = "johanna.research.replay.run_result"
FORMAT_VERSION = 1
# The johanna package root (src/johanna) and the repository root. This module lives in
# src/johanna/persistence/ since the 2026-12-09 package restructure.
PACKAGE = Path(__file__).resolve().parents[1]
PROJECT = PACKAGE.parent.parent
# Everything whose change can alter a replay result or its eligibility (package-relative):
# the replay engine (dataset validation, period planning, runner, simulation, metrics,
# assessment, configuration, identity and OOS guard), T0-T6 (TC1-TC6), the structural-target
# contract (intelligence/analysis/targets.py), Phase 4 (risk/risk_engine.py), the rollover
# schedule (risk/cost_evidence.py) and this registry (registration, claims, dataset loader).
# The restructure changes these relative paths, so fingerprints recorded before it differ.
IMPLEMENTATION_SOURCES = (
    "research/replay/*.py",
    "intelligence/analysis/*.py",
    "risk/risk_engine.py",
    "risk/cost_evidence.py",
    "persistence/replay_registry.py",
)
# Project-relative: the command-line entry point that enforces roles, symbol identity and the
# registration requirement.
SCRIPT_SOURCES = ("scripts/run_replay.py",)
# The single registry for all registrations, claims and result records (never created here).
CANONICAL_REGISTRY = Path.home() / "JohannaResearch" / "replay_registry"


class RegistrationError(ValueError):
    """Missing, malformed, tampered, inconsistent or refused registration (fail closed)."""


class DuplicateRunError(RegistrationError):
    """The single permitted run of this registered experiment was already claimed."""


def inside_protected_data(path: str | os.PathLike[str], project: Path = PROJECT) -> bool:
    """True for any path inside the project's ``data/`` directory.

    The lexical check runs first, so a path naming ``data/`` is refused without touching the
    filesystem; ``resolve`` then also catches links pointing into it.

    Comparison is case-insensitive on every platform (fail-closed): ``os.path.normcase`` folds
    case only on Windows, yet macOS volumes are usually case-insensitive too, so ``DATA/`` may
    be the protected directory itself."""

    def fold(p: str) -> Path:
        return Path(os.path.normcase(p).casefold())

    path = Path(path)
    data = fold(os.path.normpath(os.path.abspath(project / "data")))
    lexical = fold(os.path.normpath(os.path.abspath(path)))
    if lexical == data or data in lexical.parents:
        return True
    resolved = fold(str(path.resolve()))
    return resolved == data or data in resolved.parents


def _refuse_protected(path: Path) -> None:
    if inside_protected_data(path):
        raise RegistrationError(f"refused: {path} is inside the protected data directory")


def implementation_fingerprint(package: Path = PACKAGE, project: Path = PROJECT) -> str:
    """SHA-256 over the implementation sources (line endings normalised; deterministic).

    Covers ``IMPLEMENTATION_SOURCES`` under ``package`` and ``SCRIPT_SOURCES`` under
    ``project``. Not circular: it hashes source files, and no source file stores a hash."""
    lines = []
    for pattern in IMPLEMENTATION_SOURCES:
        for path in sorted(package.glob(pattern)):
            content = path.read_bytes().replace(b"\r\n", b"\n")
            relative = path.relative_to(package).as_posix()
            lines.append(f"{relative}\0{hashlib.sha256(content).hexdigest()}")
    for relative in SCRIPT_SOURCES:
        path = project / relative
        if not path.is_file():
            raise RegistrationError(f"implementation source {relative} is missing")
        content = path.read_bytes().replace(b"\r\n", b"\n")
        lines.append(f"{relative}\0{hashlib.sha256(content).hexdigest()}")
    return sha256_text("\n".join(lines))


def canonical_registry() -> Path:
    """The single registry directory (read at call time; tests redirect it in-process)."""
    return Path(CANONICAL_REGISTRY)


def _normalised(path: Path) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def _require_canonical(registry: Path) -> None:
    """Refuse any registry other than the canonical one (no directory-scope bypass)."""
    _refuse_protected(registry)
    canonical = canonical_registry()
    if _normalised(registry) != _normalised(canonical):
        raise RegistrationError(
            f"registrations, claims and results live only in the canonical registry "
            f"{canonical}; {registry} is not it (no other registry directory is accepted)"
        )


def _oos_claims(registry: Path, broker_symbol: str, timeframe: str) -> list[Path]:
    """Every out-of-sample run claim of one exact broker symbol and timeframe."""
    return sorted(registry.glob(f"{broker_symbol}_{timeframe}_out_of_sample_*.run-claim.json"))


def dataset_instrument(dataset_path: Path, config: ExperimentConfig) -> dict[str, str]:
    """Check the dataset's exact broker-symbol identity against the experiment (every role,
    exploratory included). Raises ``RegistrationError``."""
    _, metadata = load_dataset(dataset_path)
    try:
        return check_symbol_identity(config, metadata.get("instrument"))
    except IdentityError as exc:
        raise RegistrationError(str(exc)) from None


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def load_dataset(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """A replay dataset file: a JSON list of candles, or ``{"metadata": {...}, "candles": [...]}``.

    ``metadata`` may carry ``provenance`` and ``timestamps`` (as the future converter writes
    them, ``docs/JOHANNA_EXNESS_HISTORICAL_DATA_GUIDE.md``)."""
    _refuse_protected(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return payload, {}
    if isinstance(payload, dict) and isinstance(payload.get("candles"), list):
        metadata = payload.get("metadata") or {}
        if not isinstance(metadata, dict):
            raise RegistrationError("dataset metadata must be an object")
        return payload["candles"], metadata
    raise RegistrationError("dataset must be a JSON list of candles or {metadata, candles}")


def identity_for(
    dataset_path: Path, config: ExperimentConfig, role: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The identity of running ``config`` (role) on the dataset file, with the current code."""
    from johanna.intelligence.analysis.features import required_candles

    candles, metadata = load_dataset(dataset_path)
    plan = plan_period(
        candles,
        config.timeframe,
        config.start_utc,
        config.end_utc,
        required_candles(config.parameters),
    )
    try:
        identity = build_identity(
            config=config,
            role=role,
            candles=candles,
            plan=plan,
            source_file_sha256=file_sha256(dataset_path),
            provenance=metadata.get("provenance"),
            timestamps=metadata.get("timestamps"),
            implementation_fingerprint=implementation_fingerprint(),
            instrument=metadata.get("instrument"),
        )
    except IdentityError as exc:
        raise RegistrationError(str(exc)) from None
    return identity, candles


def _seal(body: Mapping[str, Any]) -> dict[str, Any]:
    return {**body, "integrity_sha256": sha256_text(canonical(body))}


def _unseal(record: Any, expected_format: str, where: Path) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise RegistrationError(f"{where.name}: not a JSON object")
    body = {k: v for k, v in record.items() if k != "integrity_sha256"}
    if record.get("format") != expected_format or record.get("format_version") != FORMAT_VERSION:
        raise RegistrationError(f"{where.name}: unknown format or version")
    if record.get("integrity_sha256") != sha256_text(canonical(body)):
        raise RegistrationError(f"{where.name}: integrity check failed (modified or corrupt)")
    return body


def _prefix(identity: Mapping[str, Any], eid: str) -> str:
    combo = identity["combination"]  # file names carry the exact broker symbol (EURUSDc)
    return f"{combo['broker_symbol']}_{combo['timeframe']}_{identity['role']}_{eid[7:23]}"


def _write_exclusive(path: Path, record: Mapping[str, Any], what: str) -> None:
    text = json.dumps(record, indent=2, sort_keys=True, allow_nan=False) + "\n"
    try:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
    except FileExistsError:
        raise RegistrationError(f"{what} {path.name} already exists; it is never overwritten")


def load_registration(path: Path) -> dict[str, Any]:
    """Load and verify one registration file (format, integrity, id, file name)."""
    _refuse_protected(path)
    if not path.is_file():
        raise RegistrationError(f"registration {path} is missing")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RegistrationError(f"{path.name}: unreadable or malformed JSON ({exc})") from None
    body = _unseal(record, FORMAT, path)
    identity = body.get("identity")
    if not isinstance(identity, dict) or body.get("experiment_id") != experiment_id(identity):
        raise RegistrationError(f"{path.name}: experiment_id does not match the identity")
    try:
        name = _prefix(identity, body["experiment_id"]) + ".registration.json"
    except (KeyError, TypeError):
        raise RegistrationError(f"{path.name}: identity lacks combination or role") from None
    if path.name != name:
        raise RegistrationError(f"{path.name}: file name does not match the registration")
    return record


def registrations(registry: Path, broker_symbol: str, timeframe: str, role: str) -> list[dict]:
    """All verified registrations of one exact broker symbol, timeframe and role (any corrupt
    file: refused)."""
    _refuse_protected(registry)
    if not registry.is_dir():
        return []
    found = sorted(registry.glob(f"{broker_symbol}_{timeframe}_{role}_*.registration.json"))
    return [load_registration(path) for path in found]


def _current(records: list[dict]) -> dict | None:
    superseded = {(r.get("supersedes") or {}).get("experiment_id") for r in records}
    live = [r for r in records if r["experiment_id"] not in superseded]
    if len(live) > 1:
        raise RegistrationError("inconsistent registry: more than one current registration")
    return live[0] if live else None


def register(
    registry: Path,
    identity: Mapping[str, Any],
    *,
    registered_at: datetime | None = None,
    supersedes: tuple[str, str] | None = None,
) -> Path:
    """Create the immutable registration of ``identity`` in the canonical registry; return its
    path. Out-of-sample: refused once any out-of-sample run of the combination was claimed."""
    _require_canonical(registry)
    if not registry.is_dir():
        raise RegistrationError(f"registry directory {registry} does not exist")
    combo, role = identity.get("combination") or {}, identity.get("role")
    if role not in RUN_POLICY or not all(
        combo.get(k) for k in ("symbol", "broker_symbol", "timeframe")
    ):
        raise RegistrationError("identity lacks a valid combination (exact broker symbol) or role")
    if identity.get("run_policy") != RUN_POLICY[role]:
        raise RegistrationError(f"identity run policy must be {RUN_POLICY[role]!r} for {role}")
    if identity.get("identity_version") != IDENTITY_VERSION:
        raise RegistrationError(
            f"identity version {identity.get('identity_version')!r} is not the current "
            f"{IDENTITY_VERSION}; recompute the identity with the current code"
        )
    eid = experiment_id(identity)
    if role == "out_of_sample":
        claims = _oos_claims(registry, combo["broker_symbol"], combo["timeframe"])
        if claims:
            raise RegistrationError(
                f"{combo['broker_symbol']} {combo['timeframe']} already had its out-of-sample "
                f"run claimed ({claims[0].name}); no further out-of-sample registration, new or "
                "superseding, is accepted"
            )
    existing = registrations(registry, combo["broker_symbol"], combo["timeframe"], role)
    if any(r["experiment_id"] == eid for r in existing):
        raise RegistrationError(f"experiment {eid} is already registered (immutable)")
    current = _current(existing)
    if current is not None:
        if supersedes is None:
            raise RegistrationError(
                f"{combo['broker_symbol']} {combo['timeframe']} {role} already has registration "
                f"{current['experiment_id']}; a changed experiment must be registered "
                "explicitly with supersedes=(that id, reason)"
            )
        if supersedes[0] != current["experiment_id"] or not str(supersedes[1]).strip():
            raise RegistrationError("supersedes must name the current registration and a reason")
    elif supersedes is not None:
        raise RegistrationError("supersedes names a registration that does not exist")
    moment = (registered_at or datetime.now(UTC)).astimezone(UTC)
    record = _seal(
        {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "experiment_id": eid,
            "registered_at_utc": moment.isoformat().replace("+00:00", "Z"),
            "supersedes": (
                {"experiment_id": supersedes[0], "reason": supersedes[1]} if supersedes else None
            ),
            "identity": json.loads(canonical(identity)),
        }
    )
    path = registry / (_prefix(identity, eid) + ".registration.json")
    _write_exclusive(path, record, "registration")
    return path


def _differences(a: Any, b: Any, where: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for key in sorted(set(a) | set(b)):
            out += _differences(a.get(key), b.get(key), f"{where}.{key}" if where else key)
        return out
    return [] if a == b else [where or "<root>"]


def claim_run(
    registry: Path,
    identity_now: Mapping[str, Any],
    *,
    claimed_at: datetime | None = None,
) -> RegisteredRun:
    """Verify the registration matching ``identity_now`` and claim its run.

    Fails closed if the registration is missing, invalid, superseded or different, or if a
    single-run experiment was already claimed."""
    _require_canonical(registry)
    combo, role = identity_now.get("combination") or {}, identity_now.get("role")
    if role not in RUN_POLICY or identity_now.get("run_policy") != RUN_POLICY[role]:
        raise RegistrationError("identity lacks a valid role and run policy")
    eid = experiment_id(identity_now)
    if not combo.get("broker_symbol") or not combo.get("timeframe"):
        raise RegistrationError("identity lacks the exact broker symbol or timeframe")
    records = registrations(registry, combo["broker_symbol"], combo.get("timeframe"), role)
    match = next((r for r in records if r["experiment_id"] == eid), None)
    if match is None:
        current = _current(records)
        if current is None:
            raise RegistrationError(f"no registration for experiment {eid}")
        changed = _differences(current["identity"], json.loads(canonical(identity_now)))
        raise RegistrationError(
            f"this run differs from registered experiment {current['experiment_id']} in: "
            + ", ".join(changed[:12])
        )
    if _current(records) is not match:
        raise RegistrationError(f"experiment {eid} was superseded and can no longer run")
    prefix = _prefix(identity_now, eid)
    if identity_now["run_policy"] == "single_run":
        claims = _oos_claims(registry, combo["broker_symbol"], combo["timeframe"])
        if claims:
            raise DuplicateRunError(
                f"{combo['broker_symbol']} {combo['timeframe']} already had its single permitted "
                f"out-of-sample run (claim {claims[0].name}); no second claim is accepted"
            )
        moment = (claimed_at or datetime.now(UTC)).astimezone(UTC)
        claim = _seal(
            {
                "format": CLAIM_FORMAT,
                "format_version": FORMAT_VERSION,
                "experiment_id": eid,
                "registration_integrity_sha256": match["integrity_sha256"],
                "claimed_at_utc": moment.isoformat().replace("+00:00", "Z"),
                "note": "single permitted run claimed; a second run is refused",
            }
        )
        path = registry / f"{prefix}.run-claim.json"
        try:
            _write_exclusive(path, claim, "run claim")
        except RegistrationError:
            raise DuplicateRunError(
                f"experiment {eid} already had its single permitted run (claim {path.name})"
            ) from None
    return RegisteredRun(experiment_id=eid, identity=match["identity"], claimed=True)


def record_result(registry: Path, run: RegisteredRun, result: Mapping[str, Any]) -> Path:
    """Write the immutable result record (fingerprint of the full result) for a claimed run."""
    _require_canonical(registry)
    if result.get("authorisation") != run.experiment_id:
        raise RegistrationError("the result was not produced under this registered run")
    record = _seal(
        {
            "format": RESULT_FORMAT,
            "format_version": FORMAT_VERSION,
            "experiment_id": run.experiment_id,
            "result_sha256": sha256_text(canonical(result)),
            "labels": list((result.get("metrics") or {}).get("labels") or []),
        }
    )
    path = registry / f"{_prefix(run.identity, run.experiment_id)}.result.json"
    _write_exclusive(path, record, "result record")
    return path
