"""Account profiles: user-supplied account configuration reconciled with verified broker data.

Pure (no I/O, no clock of its own). The source-of-truth hierarchy:

1. Verified MT5 account information (``AccountIntelligenceService.summary``) is authoritative
   for currency, leverage, balance, equity, margin, trading permissions and account status.
2. Verified MT5 instrument specifications are authoritative for contract size, tick size,
   tick value, volume limits, margin and swap characteristics (the Risk Engine reads those
   directly; this module records which instruments the profile expects).
3. User-supplied values are used only where the broker exposes nothing (broker name as the
   user calls it, platform, account type label, commission schedule, risk preferences) and are
   always labelled ``user``.
4. Derived values record their inputs.
5. Missing, stale, conflicting or unverified *critical* values make the profile
   ``not_verified`` -- autonomous readiness fails closed; manual use of the application is
   never blocked by this.

Nothing here substitutes a default to make a calculation succeed. The account identifier is
never stored or returned in clear: callers keep only a keyed digest and a masked hint.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from johanna.risk.currency import CENT_UNITS

BROKER, USER, DERIVED = "broker", "user", "derived"
VERIFIED, USER_PROVIDED, MISSING, STALE, CONFLICT, UNVERIFIED = (
    "verified",
    "user_provided",
    "missing",
    "stale",
    "conflict",
    "unverified",
)
PROFILE_VERIFIED, PROFILE_NOT_VERIFIED = "verified", "not_verified"
DEFAULT_MAX_BROKER_AGE = timedelta(minutes=5)


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    critical: bool  # must be broker-verified (or verified user input) for autonomous readiness
    material: bool  # a change triggers recalibration/readiness and needs autonomy disabled
    broker_field: str | None  # field in the verified account summary, when MT5 reports it
    editable: bool = True
    unit: str | None = None
    choices: tuple[str, ...] | None = None


FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("broker", "Broker", True, True, "company"),
    FieldSpec("platform", "Trading platform", False, True, None, choices=("MetaTrader 5",)),
    FieldSpec("account_type", "Account type", True, True, None),
    FieldSpec("account_currency", "Account currency", True, True, "currency"),
    FieldSpec("server", "Broker server", True, True, "server"),
    FieldSpec("leverage", "Leverage", True, True, "leverage", unit="1:x"),
    FieldSpec("margin_mode", "Margin mode", False, True, "margin_mode"),
    FieldSpec("stop_out_level", "Stop-out level", False, True, "margin_so_so"),
    FieldSpec("trade_mode", "Account mode (demo or real)", True, True, "trade_mode"),
    FieldSpec(
        "trade_allowed",
        "Trading permitted by the broker",
        False,
        False,
        "trade_allowed",
        editable=False,
    ),
    FieldSpec("instruments", "Instruments", True, True, None),
    FieldSpec("commission_per_lot_side", "Commission per lot per side", False, True, None),
    FieldSpec("commission_currency", "Commission currency", False, True, None),
    FieldSpec("execution_mode", "Execution characteristics", False, False, None),
    FieldSpec("max_risk_per_trade_pct", "Preferred risk per trade", False, True, None, unit="%"),
    FieldSpec("restrictions", "Account-level restrictions", False, False, None),
)
SPEC = {f.key: f for f in FIELDS}
MATERIAL = frozenset(f.key for f in FIELDS if f.material)


class ProfileError(ValueError):
    """An invalid profile value (the message names the field)."""


# ---------------------------------------------------------------- user input validation
def validate_manual(values: Mapping[str, Any]) -> dict[str, Any]:
    """Validate user-supplied fields; unknown keys and malformed values are refused."""
    out: dict[str, Any] = {}
    for key, value in values.items():
        spec = SPEC.get(key)
        if spec is None:
            raise ProfileError(f"{key}: not an account configuration field")
        if not spec.editable:
            raise ProfileError(f"{key}: reported by the broker; it cannot be edited")
        if value is None or value == "":
            out[key] = None
            continue
        out[key] = _validate(spec, value)
    return out


def _validate(spec: FieldSpec, value: Any) -> Any:
    key = spec.key
    if key in ("account_currency", "commission_currency"):
        if (
            not isinstance(value, str)
            or len(value) != 3
            or not value.isalpha()
            or not value.isupper()
        ):
            raise ProfileError(f"{key}: a three-letter upper-case code such as USC or ZAR")
        return value
    if key == "leverage":
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5000:
            raise ProfileError(f"{key}: a whole number between 1 and 5000 (1:x)")
        return value
    if key in ("commission_per_lot_side", "max_risk_per_trade_pct", "stop_out_level"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ProfileError(f"{key}: a non-negative number")
        if key == "max_risk_per_trade_pct" and value > 5:
            raise ProfileError(f"{key}: at most 5 (%); the Risk Engine limit applies anyway")
        return value
    if key == "instruments":
        if not isinstance(value, list) or not value or len(value) > 50:
            raise ProfileError(f"{key}: a list of 1-50 broker symbols")
        symbols = []
        for symbol in value:
            if not isinstance(symbol, str) or not 3 <= len(symbol.strip()) <= 20:
                raise ProfileError(f"{key}: symbols are 3-20 characters")
            symbols.append(symbol.strip())
        return symbols
    if key == "trade_mode":
        if value not in ("demo", "real", "contest"):
            raise ProfileError(f"{key}: demo, real or contest")
        return value
    if key == "restrictions":
        if not isinstance(value, str) or len(value) > 500:
            raise ProfileError(f"{key}: text of at most 500 characters")
        return value
    if spec.choices and value not in spec.choices:
        raise ProfileError(f"{key}: one of {', '.join(spec.choices)}")
    if not isinstance(value, str) or not value.strip() or len(value) > 120:
        raise ProfileError(f"{key}: text of 1-120 characters")
    return value.strip()


def identifier_digest(secret: bytes, identifier: str) -> dict[str, str]:
    """A keyed digest and a masked hint for an account identifier (never kept in clear)."""
    cleaned = identifier.strip()
    if not 3 <= len(cleaned) <= 40:
        raise ProfileError("account_identifier: 3-40 characters")
    digest = hmac.new(secret, cleaned.encode("utf-8"), hashlib.sha256).hexdigest()
    return {"digest": digest, "hint": "•" * max(0, min(6, len(cleaned) - 3)) + cleaned[-3:]}


# ---------------------------------------------------------------- reconciliation
def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _same(key: str, manual: Any, broker: Any) -> bool:
    if key == "broker" and isinstance(manual, str) and isinstance(broker, str):
        # The broker reports its legal company name; the user may type a short name.
        a, b = manual.strip().lower(), broker.strip().lower()
        return a == b or a in b or b in a
    return manual == broker


def _broker_values(summary: Mapping[str, Any] | None) -> tuple[dict[str, dict], str | None, str]:
    """Verified broker values keyed by profile field, the read time and the read status."""
    if not summary or summary.get("status") in (None, "UNAVAILABLE"):
        return {}, None, "UNAVAILABLE"
    fields = summary.get("account") or {}
    provenance = summary.get("provenance") or {}
    out: dict[str, dict] = {}
    for spec in FIELDS:
        if spec.broker_field in ("company", "server"):
            value = provenance.get(spec.broker_field)
            established = provenance.get("status") == "established"
            out[spec.key] = {"value": value, "verified": bool(value) and established}
        elif spec.broker_field:
            item = fields.get(spec.broker_field) or {}
            out[spec.key] = {
                "value": item.get("value"),
                "verified": item.get("status") == "verified",
            }
    return out, summary.get("retrieved_at_utc"), str(summary.get("status"))


def reconcile(
    manual: Mapping[str, Any],
    summary: Mapping[str, Any] | None,
    instruments: Mapping[str, Any] | None,
    *,
    now: datetime,
    max_broker_age: timedelta = DEFAULT_MAX_BROKER_AGE,
) -> dict[str, Any]:
    """The effective profile: every field with value, source, status and timestamp, the
    discrepancies between user and broker values, and the overall verification state."""
    broker, read_at, read_status = _broker_values(summary)
    read_time = _parse(read_at)
    fresh = read_time is not None and timedelta(0) <= now - read_time <= max_broker_age
    effective: dict[str, dict[str, Any]] = {}
    discrepancies: list[dict[str, Any]] = []
    for spec in FIELDS:
        user_value = manual.get(spec.key)
        b = broker.get(spec.key)
        entry: dict[str, Any] = {
            "key": spec.key,
            "label": spec.label,
            "unit": spec.unit,
            "critical": spec.critical,
            "user_value": user_value,
            "broker_value": b["value"] if b else None,
        }
        if b and b["verified"] and b["value"] is not None:
            entry.update(
                value=b["value"],
                source=BROKER,
                observed_at=read_at,
                status=VERIFIED if fresh else STALE,
            )
            if user_value is not None and not _same(spec.key, user_value, b["value"]):
                entry["status"] = CONFLICT
                discrepancies.append(_discrepancy(spec, user_value, b["value"]))
        elif user_value is not None:
            entry.update(value=user_value, source=USER, observed_at=None, status=USER_PROVIDED)
            if b is not None:  # the broker can report it but has not (verified) yet
                entry["status"] = UNVERIFIED
        else:
            entry.update(value=None, source=None, observed_at=None, status=MISSING)
        effective[spec.key] = entry

    # Instruments: every configured symbol must be one the broker reports with verified specs.
    configured = list(manual.get("instruments") or [])
    reported = {
        item.get("symbol"): item.get("validation")
        for item in (instruments or {}).get("instruments") or []
        if item.get("symbol")
    }
    instrument_rows = []
    for symbol in configured:
        validation = reported.get(symbol)
        status = (
            VERIFIED
            if validation == "verified" and fresh
            else (
                STALE
                if validation == "verified"
                else (MISSING if validation is None else UNVERIFIED)
            )
        )
        instrument_rows.append({"symbol": symbol, "status": status, "validation": validation})
        if validation is None and reported:
            discrepancies.append(
                {
                    "field": "instruments",
                    "label": "Instruments",
                    "user_value": symbol,
                    "broker_value": None,
                    "impact": f"{symbol} is not a symbol the connected broker reports; it "
                    "cannot be analysed or sized until corrected.",
                    "severity": "critical",
                }
            )
    effective["instruments"]["instrument_status"] = instrument_rows
    if configured:
        effective["instruments"]["status"] = (
            VERIFIED
            if instrument_rows and all(r["status"] == VERIFIED for r in instrument_rows)
            else UNVERIFIED
        )

    blocking = [
        f"{e['label']}: {e['status'].replace('_', ' ')}"
        for e in effective.values()
        if e["critical"]
        and e["status"] != VERIFIED
        and not (e["key"] == "account_type" and e["status"] == USER_PROVIDED)
    ]
    currency = effective["account_currency"]["value"]
    return {
        "fields": effective,
        "discrepancies": discrepancies,
        "broker_read": {"status": read_status, "retrieved_at_utc": read_at, "fresh": fresh},
        "account_currency": currency,
        "currency_kind": None
        if not currency
        else ("cent" if currency in CENT_UNITS else "standard"),
        "status": PROFILE_VERIFIED if not blocking else PROFILE_NOT_VERIFIED,
        "blocking": blocking,
    }


_IMPACT = {
    "account_currency": "Monetary values, position sizes and cost conversions would be computed "
    "in the wrong currency. Johanna uses the broker's currency; correct the profile.",
    "leverage": "Margin requirements and free-margin estimates differ from what you configured. "
    "Johanna uses the broker's leverage.",
    "server": "The connected terminal is on a different server than the configured account; this "
    "may be a different account. Autonomous readiness is refused until resolved.",
    "broker": "The connected broker differs from the configured one; specifications and costs are "
    "broker-specific.",
    "trade_mode": "The terminal is connected to a different account mode (demo or real).",
}


def _discrepancy(spec: FieldSpec, user_value: Any, broker_value: Any) -> dict[str, Any]:
    return {
        "field": spec.key,
        "label": spec.label,
        "user_value": user_value,
        "broker_value": broker_value,
        "impact": _IMPACT.get(spec.key, "The broker-reported value is used."),
        "severity": "critical" if spec.critical else "warning",
    }


def material_changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    """Material fields whose user-supplied value changed (recalibration needed)."""
    return sorted(k for k in MATERIAL if before.get(k) != after.get(k))


def fingerprint(effective: Mapping[str, Any]) -> str:
    """Identity of the effective account (currency, leverage, server, broker, type, mode,
    instruments): readiness evidence is valid only for the account it was made for."""
    fields = effective.get("fields") or {}
    parts = [
        f"{k}={fields.get(k, {}).get('value')!r}"
        for k in (
            "broker",
            "server",
            "account_type",
            "account_currency",
            "leverage",
            "trade_mode",
            "instruments",
        )
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
