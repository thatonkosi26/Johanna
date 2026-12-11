"""Assessment, selection and quality of cost evidence (pure; the evaluation time is explicit).

``assess`` derives a record's *effective* status at a time:

- ``UNKNOWN`` records stay unknown and are never usable;
- outside ``[effective_from, effective_to)`` -> ``EXPIRED``;
- older (or newer) than the category's ``max_age`` around the evaluation time -> ``EXPIRED``;
- no validity bound at all (no ``effective_to`` and no ``max_age``) -> not usable: an
  open-ended observation is never silently treated as current;
- a stated account type that differs from the requested one -> ``INVALID``;
- a record-specific check against the instrument specification fails -> ``INVALID``.

``select`` picks the evidence for one category: among usable records only the highest status
rank counts (VERIFIED > OBSERVED > ESTIMATED); two such records that disagree are a
**conflict** -- both are reported and neither is used. Samples (spread, slippage
observations) of the same kind are combined instead.

``quality`` explains confidence with categories and reasons, never with an invented
percentage.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from johanna.risk.costs.models import (
    Category,
    Evidence,
    InstrumentSpec,
    SourceType,
    Status,
    TimestampBasis,
    aware,
)

RANK = {Status.VERIFIED: 3, Status.OBSERVED: 2, Status.ESTIMATED: 1}


@dataclass(frozen=True)
class ValidityPolicy:
    """Maximum evidence age per category (around the evaluation time, both directions).
    A category without an entry relies on the records' own ``effective_to``."""

    max_age: Mapping[Category, timedelta] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for key, value in self.max_age.items():
            Category(key)
            if not isinstance(value, timedelta) or value <= timedelta(0):
                raise ValueError("max ages must be positive timedeltas")


class Grade(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    NONE = "NONE"


@dataclass(frozen=True)
class Quality:
    grade: Grade
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Assessment:
    evidence_id: str
    category: Category
    declared: Status
    effective: Status
    usable: bool
    reasons: tuple[str, ...]
    quality: Quality

    def describe(self) -> dict:
        return {
            "evidence_id": self.evidence_id,
            "category": self.category.value,
            "declared": self.declared.value,
            "effective": self.effective.value,
            "usable": self.usable,
            "reasons": list(self.reasons),
            "quality": {"grade": self.quality.grade.value, "reasons": list(self.quality.reasons)},
        }


def _quality(
    record: Evidence,
    usable: bool,
    account_type: str | None,
    extra: list[str],
    at: datetime | None = None,
) -> Quality:
    p = record.provenance
    reasons = list(extra)
    if not usable:
        return Quality(Grade.NONE, tuple(reasons or ["not usable"]))
    authority = {
        SourceType.BROKER_DOCUMENT: "broker document",
        SourceType.BROKER_PLATFORM_SPEC: "broker platform specification",
        SourceType.ACCOUNT_STATEMENT: "account statement",
        SourceType.EXECUTION_FILLS: "measured from real fills",
        SourceType.MARKET_QUOTES: "measured from captured quotes",
        SourceType.HISTORICAL_BARS: "bar data (indirect)",
        SourceType.ESTIMATE: "estimate",
    }[p.source_type]
    reasons.append(f"source: {authority}")
    if at is not None:
        reasons.append(f"age at evaluation: {abs(at - p.observed_at)}")
    size = len(getattr(record, "observations", ()) or getattr(record, "fills", ()) or ())
    if size:
        reasons.append(f"sample size: {size} (sufficiency is enforced by the estimate)")
    grade = Grade.HIGH if p.status == Status.VERIFIED else Grade.MEDIUM
    if p.status == Status.ESTIMATED:
        grade = Grade.LOW
        reasons.append(f"estimated: {p.estimation_method}")
    if p.source_type == SourceType.HISTORICAL_BARS:
        grade = min(grade, Grade.LOW, key=_order)
        reasons.append("bar spread field: minimum spread of the bar, not an executable quote")
    if p.timestamp_basis != TimestampBasis.UTC_VERIFIED:
        grade = min(grade, Grade.MEDIUM, key=_order)
        reasons.append(f"timestamps: {p.timestamp_basis.value}")
    if account_type is not None and p.account_type is None:
        grade = min(grade, Grade.MEDIUM, key=_order)
        reasons.append("account type not stated by the evidence")
    return Quality(grade, tuple(reasons))


def _order(grade: Grade) -> int:
    return {Grade.NONE: 0, Grade.LOW: 1, Grade.MEDIUM: 2, Grade.HIGH: 3}[grade]


def assess(
    record: Evidence,
    at: datetime,
    *,
    policy: ValidityPolicy,
    account_type: str | None = None,
    spec: InstrumentSpec | None = None,
    check: Callable[[Evidence, InstrumentSpec | None], str | None] | None = None,
    account_currency: str | None = None,
) -> Assessment:
    """Effective status of ``record`` at ``at`` (see the module docstring)."""
    aware(at, "evaluation time")
    p = record.provenance
    reasons: list[str] = []
    effective = p.status
    if p.status == Status.UNKNOWN:
        effective = Status.UNKNOWN
        reasons.append("the evidence states that this cost is unknown")
    else:
        max_age = policy.max_age.get(p.category)
        if at < p.effective_from:
            effective = Status.EXPIRED
            reasons.append(f"not effective before {p.effective_from.isoformat()}")
        elif p.effective_to is not None and at >= p.effective_to:
            effective = Status.EXPIRED
            reasons.append(f"effective period ended {p.effective_to.isoformat()}")
        elif max_age is not None and abs(at - p.observed_at) > max_age:
            effective = Status.EXPIRED
            reasons.append(
                f"observed {p.observed_at.isoformat()}, more than {max_age} from the evaluation"
            )
        elif max_age is None and p.effective_to is None:
            effective = Status.EXPIRED
            reasons.append("no validity bound (neither effective_to nor a max age): not current")
        if effective not in (Status.EXPIRED,):
            if account_type is not None and p.account_type not in (None, account_type):
                effective = Status.INVALID
                reasons.append(f"account type {p.account_type!r} is not {account_type!r}")
            elif account_currency is not None and p.account_currency not in (
                None,
                account_currency,
            ):
                effective = Status.INVALID
                reasons.append(
                    f"evidence applies to {p.account_currency} accounts, not {account_currency}"
                )
            elif check is not None:
                problem = check(record, spec)
                if problem:
                    effective = Status.INVALID
                    reasons.append(problem)
    usable = effective in RANK
    return Assessment(
        evidence_id=record.evidence_id,
        category=p.category,
        declared=p.status,
        effective=effective,
        usable=usable,
        reasons=tuple(reasons),
        quality=_quality(record, usable, account_type, [] if usable else reasons, at),
    )


class SelectionState(StrEnum):
    SELECTED = "SELECTED"
    NO_EVIDENCE = "NO_EVIDENCE"
    NOT_USABLE = "NOT_USABLE"  # records exist; none usable (unknown, expired, invalid)
    CONFLICT = "CONFLICT"


@dataclass(frozen=True)
class Selection:
    state: SelectionState
    chosen: tuple[Evidence, ...]  # one record, or several combinable samples
    assessments: tuple[Assessment, ...]
    reasons: tuple[str, ...]

    @property
    def status(self) -> Status | None:
        if not self.chosen:
            return None
        return min((r.provenance.status for r in self.chosen), key=lambda s: RANK[s])


def select(
    records: Iterable[Evidence],
    *,
    at: datetime,
    policy: ValidityPolicy,
    account_type: str | None = None,
    spec: InstrumentSpec | None = None,
    check: Callable[[Evidence, InstrumentSpec | None], str | None] | None = None,
    combinable: Callable[[Evidence], object] | None = None,
    account_currency: str | None = None,
) -> Selection:
    """Choose evidence among ``records`` (already filtered to one category and symbol)."""
    records = list(records)
    if not records:
        return Selection(SelectionState.NO_EVIDENCE, (), (), ("no evidence",))
    assessments = [
        assess(
            r,
            at,
            policy=policy,
            account_type=account_type,
            spec=spec,
            check=check,
            account_currency=account_currency,
        )
        for r in records
    ]
    usable = [(r, a) for r, a in zip(records, assessments, strict=True) if a.usable]
    if not usable:
        reasons = tuple(
            f"{a.evidence_id}: {a.effective.value}: {'; '.join(a.reasons)}" for a in assessments
        )
        return Selection(SelectionState.NOT_USABLE, (), tuple(assessments), reasons)
    best = max(RANK[r.provenance.status] for r, _ in usable)
    top = [r for r, _ in usable if RANK[r.provenance.status] == best]
    if combinable is not None:
        groups: dict[object, list[Evidence]] = {}
        for r in top:
            groups.setdefault(combinable(r), []).append(r)
        if len(groups) == 1:
            return Selection(SelectionState.SELECTED, tuple(top), tuple(assessments), ())
        return Selection(
            SelectionState.CONFLICT,
            (),
            tuple(assessments),
            (f"{len(groups)} incompatible kinds of samples: {sorted(map(str, groups))}",),
        )
    keys = {r.value_key() for r in top}
    if len(keys) == 1:
        return Selection(SelectionState.SELECTED, (top[0],), tuple(assessments), ())
    ids = ", ".join(r.evidence_id for r in top)
    return Selection(
        SelectionState.CONFLICT,
        (),
        tuple(assessments),
        (f"conflicting {top[0].provenance.status.value} evidence: {ids}; none is used",),
    )
