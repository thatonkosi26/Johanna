"""Isolated, file-based store for cost evidence (research only; never production ``data/``).

Layout under an explicit root directory (outside the project's ``data/``; refused otherwise):

    evidence/<CATEGORY>/<evidence_id>.json   raw evidence records (immutable)
    derived/<derived_id>.json                derived calculations and reports (immutable)

Record file (format ``johanna.costs.evidence``, version 1)::

    {"format", "format_version", "evidence_id", "record_type", "record", "integrity_sha256"}

- ``evidence_id`` is the content address of the record (``models.Evidence.evidence_id``);
  storing the same record twice is idempotent, a different record can never take its name.
- Writes are atomic and exclusive: a temporary file in the same directory is fsynced and then
  hard-linked to the final name (fails if it exists), so a crash never leaves a partial record.
- Every load re-validates: format, integrity hash, the record's own validation (the dataclass
  constructors) and the content address. Nothing is repaired.
- Derived files name the evidence IDs they were computed from, so every calculation traces
  back to its raw evidence; raw and derived data are never mixed.
- The integrity hash is unkeyed SHA-256: it detects accidental damage, not deliberate forgery.

No credential, password, key or account number is stored: records have no such fields and
free text is screened (``models.text``).
"""

from __future__ import annotations

import hashlib
import json
import os
import types
import typing
import uuid
from dataclasses import fields, is_dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

from johanna.risk.costs.models import RECORD_TYPES, Category, Evidence, Provenance, to_jsonable

FORMAT = "johanna.costs.evidence"
DERIVED_FORMAT = "johanna.costs.derived"
FORMAT_VERSION = 1


class RepositoryError(ValueError):
    """Refused path, malformed, tampered or inconsistent stored evidence."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _decode(tp: Any, value: Any) -> Any:
    """Rebuild a value of type ``tp`` from its JSON form (strict)."""
    origin = typing.get_origin(tp)
    if origin in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(tp) if a is not type(None)]
        if value is None:
            return None
        return _decode(args[0], value)
    if origin is tuple:
        item = typing.get_args(tp)[0]
        if not isinstance(value, list):
            raise RepositoryError("expected a list")
        return tuple(_decode(item, v) for v in value)
    if tp is Decimal:
        if not isinstance(value, str):
            raise RepositoryError("decimal values are stored as strings")
        return Decimal(value)
    if tp is datetime:
        return datetime.fromisoformat(value)
    if isinstance(tp, type) and issubclass(tp, Enum):
        return tp(value)
    if is_dataclass(tp):
        return _from_dict(tp, value)
    return value


def _from_dict(cls: type, data: Any) -> Any:
    if not isinstance(data, dict):
        raise RepositoryError(f"{cls.__name__}: expected an object")
    hints = typing.get_type_hints(cls)
    names = {f.name for f in fields(cls)}
    if set(data) != names:
        raise RepositoryError(f"{cls.__name__}: fields {sorted(set(data) ^ names)} differ")
    return cls(**{n: _decode(hints[n], data[n]) for n in names})


def record_from_dict(record_type: str, data: dict) -> Evidence:
    cls = RECORD_TYPES.get(record_type)
    if cls is None:
        raise RepositoryError(f"unknown record type {record_type!r}")
    try:
        return _from_dict(cls, data)
    except (ValueError, TypeError) as exc:
        raise RepositoryError(f"{record_type}: invalid record ({exc})") from None


def _refuse_protected(path: Path) -> None:
    from johanna.persistence.replay_registry import inside_protected_data  # the shared data/ guard

    if inside_protected_data(path):
        raise RepositoryError(f"refused: {path} is inside the protected data directory")


def _write_once(path: Path, payload: dict) -> bool:
    """Atomically create ``path``; False if it already exists (nothing written)."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".tmp-{uuid.uuid4().hex}"
    try:
        with tmp.open("x", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            return False
        return True
    finally:
        tmp.unlink(missing_ok=True)


class CostEvidenceRepository:
    def __init__(self, root: Path) -> None:
        root = Path(root)
        _refuse_protected(root)
        self.root = root

    # ---- raw evidence
    def _path(self, category: Category, evidence_id: str) -> Path:
        return self.root / "evidence" / category.value / f"{evidence_id}.json"

    def add(self, record: Evidence) -> str:
        if not isinstance(record, Evidence) or not isinstance(record.provenance, Provenance):
            raise RepositoryError("only validated evidence records can be stored")
        body = {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "evidence_id": record.evidence_id,
            **record.to_dict(),
        }
        payload = {**body, "integrity_sha256": _sha(body)}
        path = self._path(record.provenance.category, record.evidence_id)
        if not _write_once(path, payload):
            existing = self._load(path)
            if existing.to_dict() != record.to_dict():  # unreachable for a content address
                raise RepositoryError(f"{path.name} exists with different content")
        return record.evidence_id

    def _load(self, path: Path) -> Evidence:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RepositoryError(f"{path.name}: unreadable ({exc})") from None
        if not isinstance(payload, dict):
            raise RepositoryError(f"{path.name}: not an object")
        body = {k: v for k, v in payload.items() if k != "integrity_sha256"}
        if body.get("format") != FORMAT or body.get("format_version") != FORMAT_VERSION:
            raise RepositoryError(f"{path.name}: unknown format or version")
        if payload.get("integrity_sha256") != _sha(body):
            raise RepositoryError(f"{path.name}: integrity check failed (modified or corrupt)")
        record = record_from_dict(body["record_type"], body["record"])
        if record.evidence_id != body["evidence_id"] or path.stem != record.evidence_id:
            raise RepositoryError(f"{path.name}: evidence id does not match the content")
        return record

    def get(self, evidence_id: str) -> Evidence:
        for category in Category:
            path = self._path(category, evidence_id)
            if path.is_file():
                return self._load(path)
        raise RepositoryError(f"evidence {evidence_id} not found")

    def records(
        self, category: Category | None = None, broker_symbol: str | None = None
    ) -> list[Evidence]:
        """Every stored record (validated on load), optionally filtered; a corrupt file fails
        the whole listing (fail closed)."""
        base = self.root / "evidence"
        if not base.is_dir():
            return []
        cats = [category] if category else list(Category)
        out = []
        for cat in cats:
            for path in sorted((base / cat.value).glob("ev-*.json")):
                record = self._load(path)
                if broker_symbol is None or record.provenance.broker_symbol == broker_symbol:
                    out.append(record)
        return out

    # ---- derived calculations (kept apart from raw evidence)
    def add_derived(self, kind: str, payload: dict, inputs: list[str]) -> str:
        if not isinstance(kind, str) or not kind.strip():
            raise RepositoryError("a derived record needs a kind")
        for evidence_id in inputs:
            self.get(evidence_id)  # every input must exist and validate
        body = {
            "format": DERIVED_FORMAT,
            "format_version": FORMAT_VERSION,
            "kind": kind,
            "inputs": sorted(inputs),
            "payload": to_jsonable(payload),
        }
        derived_id = "dv-" + _sha(body)[7:39]
        record = {**body, "derived_id": derived_id}
        record["integrity_sha256"] = _sha(record)
        _write_once(self.root / "derived" / f"{derived_id}.json", record)
        return derived_id

    def get_derived(self, derived_id: str) -> dict:
        path = self.root / "derived" / f"{derived_id}.json"
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RepositoryError(f"{derived_id}: unreadable ({exc})") from None
        body = {k: v for k, v in record.items() if k != "integrity_sha256"}
        if record.get("integrity_sha256") != _sha(body) or body.get("format") != DERIVED_FORMAT:
            raise RepositoryError(f"{derived_id}: integrity check failed")
        return record
