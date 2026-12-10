"""DQ-A (approved 2026-12-08, option (a)): the cost-evidence operator workbench.

The workbench gives the operator a complete record -> review -> approve/reject workflow for
commission, slippage and holding-period evidence **on temporary journals only**. It exists so
the D16 pathway can be exercised end to end before any production write is authorised.

The temporary-store boundary is enforced in code, not in documentation:

- ``PRODUCTION_WRITES_ENABLED`` is the constant ``False``. Nothing reads a setting for it, and
  no code path accepts a journal or registry from the caller: every session builds its **own**
  ``JournalStore`` in a fresh directory that this module created with ``tempfile.mkdtemp``.
- Before a session store is created, and again before every write, ``assert_temporary``
  checks that the session directory resolves inside the workbench root, that the root
  resolves inside the system temporary directory, and that neither lies inside the project's
  protected ``data/`` directory or any production directory passed in (the application
  passes its ``data_dir``, which holds the production journal). Any violation raises
  ``BoundaryViolation`` and nothing is written.
- The production ``ProductionCostGate`` reads only the production registry; a workbench
  approval can never reach ``RiskService``, a proposal, ``COST_TERMS`` or the production
  journal.

Workflow, using the existing D16 registry semantics unchanged (``cost_policy``):

- evidence is recorded ``PROVISIONAL`` and holding periods ``PROPOSED``, never VERIFIED on
  entry: a request that names a status is refused, so no evidence is promoted automatically;
- the review shows provenance, instruments, currency, units, basis, effective date, approval
  time and expiry, the conversion steps, the converted value the operator must type back, a
  per-instrument assessment (out of scope, lot-size mismatch, broker-terms changed or unknown,
  not yet effective, expired) against the session's reference broker terms, and what the gate
  would supply from this temporary registry, with every exclusion reason (synthetic evidence,
  conflicting approvals);
- only the operator (actor ``user``) approves or rejects; approval needs the exact converted
  value typed back and per-instrument broker-terms fingerprints; a reason is mandatory;
- records and decisions are append-only (database triggers) and every write is in the
  journal's hash-chained audit log, whose verification the review reports.

Authorisation: creating a session returns a random token once; only its SHA-256 is kept.
Every write to that session needs the token (constant-time comparison). The HTTP layer adds
the existing loopback-host, same-origin and JSON-only protections.

No MT5 read, no network, no production file. The workbench does not import ``johanna.costs``
(research evidence enters only through ``costs.admission``; the API never imports it).
"""

from __future__ import annotations

import hashlib
import hmac
import math
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from johanna.persistence.journal_store import MIGRATIONS, JournalError, JournalStore
from johanna.risk.cost_evidence import (
    ACCOUNT_TYPE,
    MAX_EVIDENCE_AGE,
    PIP_DIGITS,
    SUPPORTED_INSTRUMENTS,
    CostComponent,
    HoldingAssumption,
    assess_component,
    commission_round_trip_usc,
    slippage_points_per_side,
)
from johanna.risk.cost_gate import ProductionCostGate, evidence_class
from johanna.risk.cost_policy import CostPolicyRegistry, confirmation_value

WORKBENCH_VERSION = 1
# The boundary: there is deliberately no setting, argument or method that changes this.
PRODUCTION_WRITES_ENABLED = False
MODE = "temporary_only"
TEMP_PREFIX = "johanna-cost-workbench-"
SESSION_PREFIX = "session-"
MAX_SESSIONS = 8
MAX_RECORDS_PER_SESSION = 500  # review WB-4: bounded journals and review payloads
MAX_DECISIONS_PER_RECORD = 20  # final review WB-4: re-approval (renewal) is bounded too
TOKEN_HEADER = "X-Johanna-Workbench-Token"
SESSION_ID = re.compile(r"[0-9a-f]{16}")
REGISTRY_HOLDING_TIMEFRAMES = ("H1", "H4", "D1")  # the v5/v6 registry CHECK constraint
OPERATOR_DECISIONS = ("APPROVED", "REJECTED")  # INVALIDATED is Johanna's, never the operator's
_FINGERPRINT = re.compile(r"sha256:[0-9a-f]{64}")
_EVIDENCE_FIELDS = frozenset(
    {
        "component",
        "value",
        "currency",
        "unit",
        "basis",
        "instruments",
        "source_reference",
        "source_description",
        "evidence_date",
        "effective_utc",
        "lot_units",
        "broker_terms",
        "supersedes",
    }
)
_HOLDING_FIELDS = frozenset(
    {"timeframe", "max_hours", "rationale", "policy_version", "effective_utc", "supersedes"}
)
_MAX_TEXT = 2000


class WorkbenchError(Exception):
    """A refused workbench request: ``code`` (stable), ``message`` and an HTTP ``status``."""

    status = 422

    def __init__(self, code: str, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        if status is not None:
            self.status = status


class BoundaryViolation(WorkbenchError):
    """A path outside the temporary-store boundary: nothing is created or written."""

    status = 403


PROJECT = (
    Path(__file__).resolve().parents[3]
)  # src/johanna/risk/cost_workbench.py -> repository root


def inside_protected_data(path: str | os.PathLike[str], project: Path = PROJECT) -> bool:
    """True for any path inside the project's protected ``data/`` directory.

    The same rule as ``replay_registry.inside_protected_data`` (lexical check first, then the
    resolved path, case-insensitive on every platform), kept here so the backend does not import
    the replay package; ``tests/test_cost_workbench.py`` checks that both agree."""

    def fold(p: str) -> Path:
        return Path(os.path.normcase(p).casefold())

    path = Path(path)
    data = fold(os.path.normpath(os.path.abspath(project / "data")))
    lexical = fold(os.path.normpath(os.path.abspath(path)))
    if lexical == data or data in lexical.parents:
        return True
    resolved = fold(str(path.resolve()))
    return resolved == data or data in resolved.parents


def _fold(path: Path) -> Path:
    return Path(os.path.normcase(os.path.normpath(str(path))).casefold())


def _inside(child: Path, parent: Path) -> bool:
    child, parent = _fold(child), _fold(parent)
    return child == parent or parent in child.parents


def assert_temporary(path: Path, root: Path, protected: Iterable[Path]) -> None:
    """Refuse (``BoundaryViolation``) unless ``path`` is a workbench session location.

    ``path`` must resolve strictly inside ``root``; ``root`` must resolve inside the system
    temporary directory and carry the workbench prefix; neither may lie inside the project's
    protected ``data/`` directory or inside, or contain, any ``protected`` directory (the
    production data directory and its journal)."""
    resolved = Path(path).resolve()
    root_resolved = Path(root).resolve()
    temp = Path(tempfile.gettempdir()).resolve()
    if not _inside(root_resolved, temp) or _fold(root_resolved) == _fold(temp):
        raise BoundaryViolation(
            "outside_temporary_directory",
            "the workbench root is not inside the system temporary directory",
        )
    if not root_resolved.name.startswith(TEMP_PREFIX):
        raise BoundaryViolation("not_a_workbench_root", "the root is not a workbench directory")
    if not _inside(resolved, root_resolved) or _fold(resolved) == _fold(root_resolved):
        raise BoundaryViolation(
            "outside_workbench_root", "the session store is not inside the workbench root"
        )
    for candidate in (resolved, root_resolved):
        if inside_protected_data(candidate):
            raise BoundaryViolation(
                "protected_data", "workbench stores never live in the protected data directory"
            )
        for item in protected:
            other = Path(item).resolve()
            if _inside(candidate, other) or _inside(other, candidate):
                raise BoundaryViolation(
                    "production_location",
                    "workbench stores never live in, or contain, a production directory",
                )


# ====================================================================== parsing helpers
def _utc(value: Any, name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise WorkbenchError("invalid_field", f"{name} is required (ISO 8601 with a time zone)")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise WorkbenchError("invalid_field", f"{name} is not an ISO 8601 date-time") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise WorkbenchError("invalid_field", f"{name} must state its time zone (e.g. Z)")
    return parsed.astimezone(UTC)


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WorkbenchError("invalid_field", f"{name} is required")
    if len(value) > _MAX_TEXT:
        raise WorkbenchError("invalid_field", f"{name} is longer than {_MAX_TEXT} characters")
    return value.strip()


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise WorkbenchError("invalid_field", f"{name} must be a finite number")
    return float(value)


def _unknown(payload: Mapping[str, Any], allowed: frozenset[str]) -> None:
    if "status" in payload:
        raise WorkbenchError(
            "status_not_accepted",
            "evidence is always recorded PROVISIONAL (holding periods PROPOSED); approval is a "
            "separate operator decision",
        )
    if "account_type" in payload and payload["account_type"] != ACCOUNT_TYPE:
        raise WorkbenchError(
            "account_type_refused",
            f"only {ACCOUNT_TYPE} evidence is accepted; Standard-account terms are never "
            "substituted",
        )
    extra = sorted(set(payload) - allowed - {"account_type"})
    if extra:
        raise WorkbenchError("unknown_field", f"unknown field(s): {', '.join(extra)}")


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value else None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ====================================================================== sessions
@dataclass
class _Session:
    session_id: str
    directory: Path
    store: JournalStore
    registry: CostPolicyRegistry
    token_hash: str
    created_utc: datetime
    reference_terms: dict[str, dict[str, Any]] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)
    closed: bool = False


class CostEvidenceWorkbench:
    """Temporary-journal cost-evidence workbench (see the module docstring)."""

    def __init__(
        self,
        *,
        protected_dirs: Iterable[Path] = (),
        clock: Callable[[], datetime] | None = None,
        temp_parent: Path | None = None,
        store_factory: Callable[[Path], JournalStore] | None = None,
    ) -> None:
        self._protected = tuple(Path(p) for p in protected_dirs)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._temp_parent = temp_parent
        self._store_factory = store_factory or (
            lambda directory: JournalStore(directory, clock=self._clock, migrations=MIGRATIONS)
        )
        self._root: Path | None = None
        self._sessions: dict[str, _Session] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ boundary
    @property
    def production_writes_enabled(self) -> bool:
        return PRODUCTION_WRITES_ENABLED

    def _ensure_root(self) -> Path:
        if self._root is None:
            parent = self._temp_parent
            if parent is not None and not _inside(
                Path(parent).resolve(), Path(tempfile.gettempdir()).resolve()
            ):
                raise BoundaryViolation(
                    "outside_temporary_directory",
                    "the workbench parent is not inside the system temporary directory",
                )
            self._root = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=parent))
        return self._root

    def _check(self, session: _Session) -> None:
        root = self._root
        if root is None or session.closed:  # explicit, not an assert (review WB-6)
            raise WorkbenchError("unknown_session", "the workbench session has ended", 404)
        assert_temporary(session.directory, root, self._protected)

    # ------------------------------------------------------------------ status
    def status(self) -> dict[str, Any]:
        with self._lock:
            sessions = [self._summary(s) for s in self._sessions.values()]
        return {
            "workbench_version": WORKBENCH_VERSION,
            "mode": MODE,
            "production_writes": "disabled",
            "production_writes_enabled": PRODUCTION_WRITES_ENABLED,
            "label": "COST EVIDENCE WORKBENCH — TEMPORARY JOURNALS ONLY",
            "note": "Records and decisions here are written to throw-away journals in the system "
            "temporary directory. They never reach the production journal, the production cost "
            "gate, COST_TERMS or any risk proposal. Production approval needs a separate "
            "authorisation.",
            "token_header": TOKEN_HEADER,
            "max_sessions": MAX_SESSIONS,
            "max_evidence_age_days": MAX_EVIDENCE_AGE.days,
            "account_type": ACCOUNT_TYPE,
            "instruments": list(SUPPORTED_INSTRUMENTS),
            "holding_timeframes": list(REGISTRY_HOLDING_TIMEFRAMES),
            "sessions": sessions,
        }

    def _summary(self, s: _Session) -> dict[str, Any]:
        return {
            "session_id": s.session_id,
            "created_utc": _iso(s.created_utc),
            "store_state": s.store.status().get("state"),
            "reference_instruments": sorted(s.reference_terms),
        }

    # ------------------------------------------------------------------ session lifecycle
    def create_session(self) -> dict[str, Any]:
        with self._lock:
            if len(self._sessions) >= MAX_SESSIONS:
                raise WorkbenchError(
                    "too_many_sessions",
                    f"at most {MAX_SESSIONS} temporary sessions per backend run",
                    409,
                )
            root = self._ensure_root()
            session_id = secrets.token_hex(8)
            directory = root / f"{SESSION_PREFIX}{session_id}"
            assert_temporary(directory, root, self._protected)
            store = self._store_factory(directory)
            if Path(store.data_dir).resolve() != directory.resolve():
                raise BoundaryViolation(
                    "store_location", "the session store is not at the session directory"
                )
            store.start()
            if not store.ready:
                raise WorkbenchError(
                    "store_unavailable",
                    f"the temporary journal could not be created ({store.status().get('reason')})",
                    503,
                )
            registry = CostPolicyRegistry(store, clock=self._clock)
            if not registry.installed():
                raise WorkbenchError(
                    "store_unavailable", "the temporary journal has no cost-policy registry", 503
                )
            token = secrets.token_urlsafe(32)
            session = _Session(
                session_id=session_id,
                directory=directory,
                store=store,
                registry=registry,
                token_hash=_token_hash(token),
                created_utc=self._clock(),
            )
            self._sessions[session_id] = session
        return {**self._summary(session), "token": token, "token_header": TOKEN_HEADER}

    def _session(self, session_id: str) -> _Session:
        if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
            raise WorkbenchError("unknown_session", "unknown workbench session", 404)
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise WorkbenchError("unknown_session", "unknown workbench session", 404)
        return session

    def _authorised(self, session_id: str, token: str | None) -> _Session:
        session = self._session(session_id)
        if not isinstance(token, str) or not token:
            raise WorkbenchError(
                "token_required", f"writes need the session token ({TOKEN_HEADER})", 401
            )
        if not hmac.compare_digest(_token_hash(token), session.token_hash):
            raise WorkbenchError("token_invalid", "the session token is not valid", 403)
        self._check(session)
        if not session.store.ready:
            raise WorkbenchError("store_unavailable", "the temporary journal is not ready", 503)
        return session

    def shutdown(self) -> None:
        """Stop every temporary journal and remove the workbench root (backend stop)."""
        with self._lock:
            sessions, self._sessions = list(self._sessions.values()), {}
            root, self._root = self._root, None
        for session in sessions:
            session.store.stop()
        if root is not None and root.name.startswith(TEMP_PREFIX):
            temp = Path(tempfile.gettempdir()).resolve()
            if _inside(root.resolve(), temp) and not inside_protected_data(root):
                shutil.rmtree(root, ignore_errors=True)

    def close_session(
        self, session_id: str, token: str | None, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        """End a session (token required; review WB-2): stop its temporary journal, delete
        its directory and free the slot. The body must be empty (``{}``)."""
        if payload:
            raise WorkbenchError("unknown_field", "closing a session takes an empty body")
        session = self._authorised(session_id, token)
        with session.lock:
            self._check(session)
            session.closed = True
            with self._lock:
                self._sessions.pop(session_id, None)
            session.store.stop()
            root = self._root
            removed = False
            if root is not None and _inside(session.directory.resolve(), root.resolve()):
                for _ in range(5):  # Windows may hold a just-closed SQLite file briefly
                    shutil.rmtree(session.directory, ignore_errors=True)
                    if not session.directory.exists():
                        removed = True
                        break
                    time.sleep(0.1)
        # reported, never hidden: a leftover directory is removed at backend shutdown
        return {"session_id": session_id, "closed": True, "directory_removed": removed}

    # ------------------------------------------------------------------ writes
    def set_reference_terms(
        self, session_id: str, token: str | None, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        """The broker terms each record is assessed against (operator-entered; no MT5 read):
        ``{"terms": {broker symbol: {"fingerprint", "contract_size", "digits"}}}``."""
        session = self._authorised(session_id, token)
        terms = payload.get("terms") if isinstance(payload, Mapping) else None
        if set(payload) - {"terms"} or not isinstance(terms, Mapping) or not terms:
            raise WorkbenchError("invalid_field", "terms must map broker symbols to their terms")
        parsed: dict[str, dict[str, Any]] = {}
        for symbol, item in terms.items():
            if symbol not in SUPPORTED_INSTRUMENTS:
                raise WorkbenchError(
                    "invalid_field", f"unsupported instrument {symbol!r} ({SUPPORTED_INSTRUMENTS})"
                )
            if not isinstance(item, Mapping) or set(item) - {
                "fingerprint",
                "contract_size",
                "digits",
            }:
                raise WorkbenchError(
                    "invalid_field", f"{symbol}: fingerprint, contract_size and digits only"
                )
            fingerprint = item.get("fingerprint")
            if not isinstance(fingerprint, str) or not _FINGERPRINT.fullmatch(fingerprint):
                raise WorkbenchError(
                    "invalid_field", f"{symbol}: fingerprint must be sha256:<64 hex digits>"
                )
            contract = _number(item.get("contract_size"), f"{symbol} contract_size")
            if contract <= 0:
                raise WorkbenchError("invalid_field", f"{symbol}: contract_size must be positive")
            digits = item.get("digits")
            if isinstance(digits, bool) or not isinstance(digits, int) or not 0 <= digits <= 8:
                raise WorkbenchError("invalid_field", f"{symbol}: digits must be 0-8")
            parsed[symbol] = {
                "fingerprint": fingerprint,
                "contract_size": contract,
                "digits": digits,
            }
        with session.lock:
            session.reference_terms.update(parsed)
        return {"reference_terms": dict(sorted(session.reference_terms.items()))}

    def record_evidence(
        self, session_id: str, token: str | None, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        session = self._authorised(session_id, token)
        _unknown(payload, _EVIDENCE_FIELDS)
        instruments = payload.get("instruments")
        if not isinstance(instruments, list) or not all(isinstance(i, str) for i in instruments):
            raise WorkbenchError("invalid_field", "instruments must be a list of broker symbols")
        broker_terms = payload.get("broker_terms")
        if broker_terms is not None and not isinstance(broker_terms, Mapping):
            raise WorkbenchError("invalid_field", "broker_terms must map symbols to fingerprints")
        lot_units = payload.get("lot_units")
        try:
            component = CostComponent(
                component=_text(payload.get("component"), "component"),
                value=_number(payload.get("value"), "value"),
                currency=payload.get("currency"),
                unit=_text(payload.get("unit"), "unit"),
                basis=_text(payload.get("basis"), "basis"),
                instruments=tuple(instruments),
                account_type=ACCOUNT_TYPE,
                source_reference=_text(payload.get("source_reference"), "source_reference"),
                source_description=_text(payload.get("source_description"), "source_description"),
                evidence_date=_utc(payload.get("evidence_date"), "evidence_date"),
                effective_utc=_utc(payload.get("effective_utc"), "effective_utc"),
                status="PROVISIONAL",
                lot_units=None if lot_units is None else _number(lot_units, "lot_units"),
                broker_terms=dict(broker_terms) if broker_terms else None,
            )
        except ValueError as exc:
            raise WorkbenchError("invalid_evidence", str(exc)) from None
        if component.evidence_date > self._clock():
            raise WorkbenchError("invalid_evidence", "evidence_date is in the future")
        return self._write(
            session,
            lambda: session.registry.record_evidence(
                component, supersedes=self._supersedes(payload), actor="user"
            ),
        )

    def record_holding(
        self, session_id: str, token: str | None, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        session = self._authorised(session_id, token)
        _unknown(payload, _HOLDING_FIELDS)
        timeframe = payload.get("timeframe")
        if timeframe not in REGISTRY_HOLDING_TIMEFRAMES:
            raise WorkbenchError(
                "invalid_holding",
                f"the registry records holding periods for {', '.join(REGISTRY_HOLDING_TIMEFRAMES)}"
                " only (M15 needs an approved method and a separately authorised schema change)",
            )
        try:
            holding = HoldingAssumption(
                timeframe=timeframe,
                max_hours=_number(payload.get("max_hours"), "max_hours"),
                rationale=_text(payload.get("rationale"), "rationale"),
                status="PROPOSED",
                effective_utc=_utc(payload.get("effective_utc"), "effective_utc"),
                policy_version=_text(payload.get("policy_version"), "policy_version"),
            )
        except ValueError as exc:
            raise WorkbenchError("invalid_holding", str(exc)) from None
        return self._write(
            session,
            lambda: session.registry.record_holding(
                holding, supersedes=self._supersedes(payload), actor="user"
            ),
        )

    @staticmethod
    def _supersedes(payload: Mapping[str, Any]) -> str | None:
        value = payload.get("supersedes")
        if value is None:
            return None
        if not isinstance(value, str) or not re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", value):
            raise WorkbenchError("invalid_field", "supersedes must be a record id")
        return value

    def _write(self, session: _Session, action: Callable[[], str]) -> dict[str, Any]:
        with session.lock:
            self._check(session)  # re-checked immediately before the write
            before = self._record_ids(session)
            if len(before) >= MAX_RECORDS_PER_SESSION:
                raise WorkbenchError(
                    "too_many_records",
                    f"at most {MAX_RECORDS_PER_SESSION} records per temporary session",
                    409,
                )
            try:
                record_id = action()
            except ValueError as exc:
                raise WorkbenchError("registry_refused", str(exc)) from None
            except JournalError as exc:
                raise WorkbenchError("store_unavailable", exc.code, 503) from None
        return {"record_id": record_id, "duplicate": record_id in before}

    @staticmethod
    def _record_ids(session: _Session) -> set[str]:
        with session.store.read() as conn:
            return {row["id"] for row in conn.execute("SELECT id FROM cost_policy_record")}

    def decide(
        self,
        session_id: str,
        token: str | None,
        record_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        session = self._authorised(session_id, token)
        if set(payload) - {"decision", "reason", "confirmed_value"}:
            raise WorkbenchError("unknown_field", "decision, reason and confirmed_value only")
        decision = payload.get("decision")
        if decision not in OPERATOR_DECISIONS:
            raise WorkbenchError(
                "invalid_decision", "the operator may only APPROVE or REJECT a record"
            )
        reason = _text(payload.get("reason"), "reason")
        confirmed = payload.get("confirmed_value")
        if decision == "APPROVED":
            confirmed = _text(confirmed, "confirmed_value")
        elif confirmed is not None:
            raise WorkbenchError("invalid_field", "a rejection carries no confirmed value")
        # every check and the write run under the session lock (review WB-3: no TOCTOU)
        with session.lock:
            self._check(session)
            item = self._history_item(session, record_id)
            if item["effective_state"] in ("REJECTED", "INVALIDATED"):
                raise WorkbenchError(
                    "record_closed",
                    f"the record is {item['effective_state']}: nothing follows",
                    409,
                )
            if item["effective_state"] == "SUPERSEDED":
                raise WorkbenchError(
                    "record_superseded", "a superseded record cannot be decided", 409
                )
            if len(item.get("decisions") or []) >= MAX_DECISIONS_PER_RECORD:
                raise WorkbenchError(
                    "too_many_decisions",
                    f"at most {MAX_DECISIONS_PER_RECORD} decisions per record",
                    409,
                )
            digits = self._digits(session, item)
            if decision == "APPROVED" and self._needs_digits(item) and digits is None:
                raise WorkbenchError(
                    "unconvertible",
                    "pips cannot be converted: enter reference terms with 3- or 5-digit quotes "
                    "for every covered instrument first",
                )
            if decision == "APPROVED":
                # review WB-1: approval needs current, matching broker terms for every covered
                # instrument (fingerprint, and for commission the lot size); fail closed
                problems = [
                    p
                    for p in self._terms_problems(session, item)
                    if p["code"] != "NOT_YET_EFFECTIVE"
                ]
                if problems:
                    raise WorkbenchError(
                        "terms_mismatch",
                        "approval needs matching reference terms: "
                        + "; ".join(f"{p['instrument']}: {p['reason']}" for p in problems),
                    )
            try:
                decision_id = session.registry.decide(
                    record_id,
                    decision,
                    reason,
                    actor="user",
                    confirmed_value=confirmed,
                    digits=digits,
                )
            except ValueError as exc:
                raise WorkbenchError("decision_refused", str(exc)) from None
            except JournalError as exc:
                raise WorkbenchError("store_unavailable", exc.code, 503) from None
        return {"decision_id": decision_id, "record_id": record_id, "decision": decision}

    # ------------------------------------------------------------------ reads
    def _history_item(self, session: _Session, record_id: str) -> dict[str, Any]:
        for item in session.registry.history(self._live_terms(session))["records"]:
            if item["id"] == record_id:
                return item
        raise WorkbenchError("unknown_record", "unknown record", 404)

    @staticmethod
    def _live_terms(session: _Session) -> dict[str, str]:
        return {s: t["fingerprint"] for s, t in session.reference_terms.items()}

    @staticmethod
    def _digits(session: _Session, item: Mapping[str, Any]) -> int | None:
        """Quote digits for a pips conversion, or ``None`` when it cannot be established.

        Every covered instrument's digits must be known from the reference terms and be 3 or
        5 (both convert at the same 10 points per pip, so a 3- and a 5-digit instrument share
        one converted value). ``cost_policy.confirmation_value`` would otherwise assume 5
        digits; the workbench never relies on that default."""
        instruments = (item.get("record") or {}).get("instruments") or []
        values = [session.reference_terms.get(s, {}).get("digits") for s in instruments]
        if not values or any(v not in PIP_DIGITS for v in values):
            return None
        return min(values)

    @staticmethod
    def _needs_digits(item: Mapping[str, Any]) -> bool:
        return item.get("kind") == "slippage" and (item.get("record") or {}).get("unit") == "pips"

    def _terms_problems(
        self, session: _Session, item: Mapping[str, Any], now: datetime | None = None
    ) -> list[dict[str, str]]:
        """Per-instrument reasons the record cannot be used against the session's reference
        terms (shown as exclusions; all but NOT_YET_EFFECTIVE also refuse approval)."""
        if item.get("kind") == "holding":
            return []
        record = item.get("record") or {}
        statuses = item.get("instrument_terms") or {}
        out: list[dict[str, str]] = []
        for symbol in record.get("instruments") or []:
            terms = session.reference_terms.get(symbol)
            if terms is None:
                out.append(
                    {
                        "code": "BROKER_TERMS_UNKNOWN",
                        "instrument": symbol,
                        "reason": "no reference terms entered for this instrument",
                    }
                )
                continue
            if statuses.get(symbol) != "MATCH":
                out.append(
                    {
                        "code": "BROKER_TERMS_CHANGED",
                        "instrument": symbol,
                        "reason": "the recorded broker-terms fingerprint does not match the "
                        "reference terms",
                    }
                )
            lot_units = record.get("lot_units")
            if item.get("kind") == "commission" and (
                lot_units is None or float(lot_units) != float(terms["contract_size"])
            ):
                out.append(
                    {
                        "code": "LOT_SIZE_MISMATCH",
                        "instrument": symbol,
                        "reason": f"evidence lot size {lot_units} differs from the contract size "
                        f"{terms['contract_size']:g}",
                    }
                )
        effective = record.get("effective_utc")
        moment = now or self._clock()
        if effective and datetime.fromisoformat(effective.replace("Z", "+00:00")) > moment:
            out.append(
                {
                    "code": "NOT_YET_EFFECTIVE",
                    "instrument": ", ".join(record.get("instruments") or []),
                    "reason": f"effective only from {effective}",
                }
            )
        return out

    def review(self, session_id: str) -> dict[str, Any]:
        session = self._session(session_id)
        # final review WB-1: reads run under the session lock and after the boundary check, so
        # a review never races a close (no 500 from a stopped store, no open SQLite handle
        # left on Windows that would stop the directory being removed)
        with session.lock:
            self._check(session)
            try:
                return self._review_locked(session)
            except JournalError as exc:
                raise WorkbenchError("store_unavailable", exc.code, 503) from None

    def _review_locked(self, session: _Session) -> dict[str, Any]:
        now = self._clock()
        live = self._live_terms(session)
        history = session.registry.history(live)
        records = [self._reviewed(session, item, now) for item in history["records"]]
        gate_terms, gate_view = ProductionCostGate(session.registry).snapshot()
        audit = self._audit(session)
        # review WB-1: an approved record the reference terms now make unusable is flagged
        warnings = [
            {"record_id": r["id"], "code": e["code"], "reason": e["reason"]}
            for r in records
            if r["effective_state"] == "APPROVED"
            for e in r["exclusions"]
        ]
        return {
            **self.status_header(),
            "session": self._summary(session),
            "evaluated_at_utc": _iso(now),
            "reference_terms": dict(sorted(session.reference_terms.items())),
            "records": records,
            "gate_simulation": {
                "label": "what ProductionCostGate would supply from THIS temporary registry",
                "applies_to_production": False,
                "configured": gate_terms.configured,
                "reference_terms_warnings": warnings,
                **gate_view,
            },
            "audit": audit,
        }

    @staticmethod
    def status_header() -> dict[str, Any]:
        return {
            "workbench_version": WORKBENCH_VERSION,
            "mode": MODE,
            "production_writes": "disabled",
            "production_writes_enabled": PRODUCTION_WRITES_ENABLED,
        }

    def _reviewed(self, session: _Session, item: dict[str, Any], now: datetime) -> dict[str, Any]:
        record = item["record"]
        kind = item["kind"]
        approvals = [d for d in item["decisions"] if d["decision"] == "APPROVED"]
        approved_at = (
            datetime.fromisoformat(approvals[-1]["decided_utc"].replace("Z", "+00:00"))
            if approvals
            else None
        )
        out: dict[str, Any] = {
            **item,
            "approved_at_utc": _iso(approved_at),
            "expires_utc": _iso(approved_at + MAX_EVIDENCE_AGE) if approved_at else None,
            "confirmation": None,
            "conversion": None,
            "assessments": [],
            "exclusions": [],
            "evidence_class": None,
        }
        if kind == "holding":
            out["confirmation"] = confirmation_value("holding", record)
            out["conversion"] = {"steps": [f"{float(record['value']):g} hours per position"]}
            if item["effective_state"] != "APPROVED":
                out["exclusions"].append(_state_exclusion(item["effective_state"]))
            return out
        digits = self._digits(session, item)
        try:
            out["confirmation"] = (
                None
                if self._needs_digits(item) and digits is None
                else confirmation_value(kind, record, digits)
            )
        except (KeyError, TypeError, ValueError):
            out["confirmation"] = None
        component = _as_component(record, item["effective_state"], approved_at)
        out["evidence_class"] = evidence_class(component)
        if kind == "commission":
            out["conversion"] = commission_round_trip_usc(component)
        else:
            out["conversion"] = slippage_points_per_side(component, digits)
            if out["conversion"] is None:
                out["exclusions"].append(
                    {
                        "code": "UNCONVERTIBLE",
                        "reason": "pips cannot be converted: every covered instrument needs "
                        "reference terms with 3- or 5-digit quotes",
                    }
                )
        if item["effective_state"] != "APPROVED":
            out["exclusions"].append(_state_exclusion(item["effective_state"]))
        for problem in self._terms_problems(session, item, now):
            out["exclusions"].append(
                {
                    "code": problem["code"],
                    "reason": f"{problem['instrument']}: {problem['reason']}",
                }
            )
        if out["evidence_class"] == "synthetic":
            out["exclusions"].append(
                {
                    "code": "SYNTHETIC_EVIDENCE",
                    "reason": "synthetic evidence is never production evidence",
                }
            )
        if set(record.get("broker_terms") or {}) != set(record.get("instruments") or []):
            out["exclusions"].append(
                {
                    "code": "BROKER_TERMS_MISSING",
                    "reason": "approval needs one broker-terms fingerprint per covered instrument",
                }
            )
        for symbol in record.get("instruments") or []:
            terms = session.reference_terms.get(symbol, {})
            assessed = assess_component(
                component,
                kind,
                now,
                symbol,
                digits=terms.get("digits"),
                live_terms=terms.get("fingerprint"),
                contract_size=terms.get("contract_size"),
            )
            out["assessments"].append(
                {
                    "instrument": symbol,
                    "status": assessed["status"],
                    "usable": assessed["usable"],
                    "reason": assessed["reason"],
                }
            )
        return out

    @staticmethod
    def _audit(session: _Session) -> dict[str, Any]:
        with session.store.read() as conn:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY seq").fetchall()
        entries = [
            {
                key: row[key]
                for key in row.keys()
                if key in ("seq", "recorded_utc", "actor", "action", "table_name", "record_id")
            }
            for row in rows
            if str(row["action"]).startswith("cost_policy.")
        ]
        return {"entries": entries, "chain": session.store.verify_audit_chain()}


def _state_exclusion(state: str) -> dict[str, str]:
    reasons = {
        "RECORDED": (
            "NOT_APPROVED",
            "recorded evidence is not used until the operator approves it",
        ),
        "REJECTED": ("REJECTED", "the operator rejected this record"),
        "INVALIDATED": ("INVALIDATED", "this record was invalidated"),
        "SUPERSEDED": ("SUPERSEDED", "a newer record supersedes this one"),
        "EXPIRED": (
            "EXPIRED",
            f"the approval is older than {MAX_EVIDENCE_AGE.days} days: it must be renewed",
        ),
    }
    code, reason = reasons.get(state, (state, f"record state {state}"))
    return {"code": code, "reason": reason}


def _as_component(
    record: Mapping[str, Any], state: str, approved_at: datetime | None
) -> CostComponent:
    """The record as a component for assessment: VERIFIED only while currently APPROVED with
    complete fingerprints (exactly as the registry hands it to the gate); otherwise its
    recorded status, so it is never usable."""
    fingerprints = record.get("broker_terms")
    complete = bool(fingerprints) and set(fingerprints) == set(record.get("instruments") or [])
    verified = state in ("APPROVED", "EXPIRED") and approved_at is not None and complete
    return CostComponent(
        component=record["kind"],
        value=float(record["value"]),
        currency=record["currency"],
        unit=record["unit"],
        basis=record["basis"],
        instruments=tuple(record["instruments"]),
        account_type=record["account_type"],
        source_reference=record["source_reference"],
        source_description=record["source_description"],
        evidence_date=datetime.fromisoformat(record["evidence_date"].replace("Z", "+00:00")),
        effective_utc=datetime.fromisoformat(record["effective_utc"].replace("Z", "+00:00")),
        status="VERIFIED" if verified else "PROVISIONAL",
        approved_at_utc=approved_at if verified else None,
        lot_units=record.get("lot_units"),
        broker_terms=fingerprints if fingerprints else None,
    )
