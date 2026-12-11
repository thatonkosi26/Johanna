"""The owner's manual-order risk policy (Risk Engine programme, 2026-12-10).

Owner decisions M-1 (drawdown), M-2 (spread), M-3 (deviation), M-5 (confirmation expiry) and
M-6 (account type and expected account profile) are configured here by the owner (Admin >
Risk policy). Nothing is pre-filled: a field left empty is an open decision and the Risk Engine
check that depends on it stays ``unverified`` (no manual order can be approved).

- **Append-only versions.** Every save is a new version with the actor, a reason and a
  fingerprint; nothing is updated or deleted (triggers). The latest version is the policy.
- **Separate file.** Its own SQLite file beside the workspace store (never ``data/``, never the
  production journal; no journal migration).
- **Equity observations** for the high-water-mark drawdown reference are kept in the same file,
  append-only and keyed by account, so a restart or reconnection never resets the reference.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

from johanna.risk.manual_order import (
    ACCOUNT_PROFILE_FIELDS,
    DrawdownLimit,
    ManualOrderError,
    ManualOrderPolicy,
)

POLICY_VERSION = 1
SYMBOLS = ("EURUSDc", "GBPUSDc", "USDJPYc")
REFERENCES = ("fixed_amount", "high_water_mark")
DAILY_REFERENCE = "trading day's starting balance (00:00 SAST)"
FIELDS = (
    "daily_drawdown_pct",
    "overall_drawdown_pct",
    "overall_reference",
    "overall_reference_amount",
    "max_spread_points",
    "max_deviation_points",
    "confirmation_ttl_seconds",
    "account_type_confirmed",
    "expected_account",
)
EMPTY: dict[str, Any] = dict.fromkeys(FIELDS)


class PolicyError(ValueError):
    pass


def _num(name: str, value: Any, low: float, high: float) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PolicyError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number) or not low < number <= high:
        raise PolicyError(f"{name} must be greater than {low:g} and at most {high:g}")
    return number


def validate(raw: Any) -> dict[str, Any]:
    """A complete, normalised policy (every field present; ``None`` = open decision)."""
    if not isinstance(raw, Mapping):
        raise PolicyError("the policy must be an object")
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise PolicyError(f"unknown policy fields: {', '.join(unknown)}")
    out = dict(EMPTY)
    out["daily_drawdown_pct"] = _num("daily_drawdown_pct", raw.get("daily_drawdown_pct"), 0, 50)
    out["overall_drawdown_pct"] = _num(
        "overall_drawdown_pct", raw.get("overall_drawdown_pct"), 0, 90
    )
    ref = raw.get("overall_reference")
    if ref in (None, ""):
        ref = None
    elif ref not in REFERENCES:
        raise PolicyError(f"overall_reference must be one of {', '.join(REFERENCES)}")
    out["overall_reference"] = ref
    out["overall_reference_amount"] = _num(
        "overall_reference_amount", raw.get("overall_reference_amount"), 0, 1e12
    )
    if ref == "fixed_amount" and out["overall_reference_amount"] is None:
        raise PolicyError("a fixed reference needs overall_reference_amount")
    if ref != "fixed_amount" and out["overall_reference_amount"] is not None:
        raise PolicyError("overall_reference_amount applies only to a fixed reference")
    if out["overall_drawdown_pct"] is not None and ref is None:
        raise PolicyError("an overall drawdown limit needs its reference (overall_reference)")
    spreads = raw.get("max_spread_points")
    if spreads in (None, {}):
        out["max_spread_points"] = None
    else:
        if not isinstance(spreads, Mapping):
            raise PolicyError("max_spread_points must map instruments to points")
        clean = {}
        for symbol, value in spreads.items():
            if symbol not in SYMBOLS:
                raise PolicyError(f"max_spread_points: unsupported instrument {symbol!r}")
            number = _num(f"max_spread_points[{symbol}]", value, 0, 10000)
            if number is not None:
                clean[symbol] = number
        out["max_spread_points"] = clean or None
    deviation = raw.get("max_deviation_points")
    if deviation in (None, ""):
        out["max_deviation_points"] = None
    elif (
        isinstance(deviation, bool) or not isinstance(deviation, int) or not 0 <= deviation <= 1000
    ):
        raise PolicyError("max_deviation_points must be a whole number from 0 to 1000")
    else:
        out["max_deviation_points"] = deviation
    out["confirmation_ttl_seconds"] = _num(
        "confirmation_ttl_seconds", raw.get("confirmation_ttl_seconds"), 0, 120
    )
    confirmed = raw.get("account_type_confirmed")
    if confirmed not in (None, True, False):
        raise PolicyError("account_type_confirmed must be true, false or empty")
    out["account_type_confirmed"] = confirmed
    profile = raw.get("expected_account")
    if profile in (None, {}):
        out["expected_account"] = None
    else:
        if not isinstance(profile, Mapping):
            raise PolicyError("expected_account must be an object")
        bad = sorted(set(profile) - set(ACCOUNT_PROFILE_FIELDS))
        if bad:
            raise PolicyError(f"expected_account: unknown fields {', '.join(bad)}")
        values = {k: str(profile.get(k) or "").strip() for k in ACCOUNT_PROFILE_FIELDS}
        missing = [k for k, v in values.items() if not v or len(v) > 120]
        if missing:
            raise PolicyError(f"expected_account needs: {', '.join(missing)}")
        out["expected_account"] = values
    return out


def to_policy(saved: Mapping[str, Any] | None) -> ManualOrderPolicy:
    """The Risk Engine's ``ManualOrderPolicy`` for a validated saved policy."""
    if not saved:
        return ManualOrderPolicy()
    try:
        overall = None
        if saved.get("overall_drawdown_pct") is not None:
            label = (
                "fixed reference amount"
                if saved["overall_reference"] == "fixed_amount"
                else "equity high-water mark"
            )
            overall = DrawdownLimit(saved["overall_drawdown_pct"] / 100.0, label)
        daily = None
        if saved.get("daily_drawdown_pct") is not None:
            daily = DrawdownLimit(saved["daily_drawdown_pct"] / 100.0, DAILY_REFERENCE)
        return ManualOrderPolicy(
            drawdown=overall,
            max_spread_points=saved.get("max_spread_points"),
            max_deviation_points=saved.get("max_deviation_points"),
            confirmation_ttl_seconds=saved.get("confirmation_ttl_seconds"),
            account_type_confirmed=saved.get("account_type_confirmed"),
            daily_drawdown=daily,
            expected_account=saved.get("expected_account"),
        )
    except ManualOrderError as exc:
        raise PolicyError(str(exc)) from None


def fingerprint(policy: Mapping[str, Any]) -> str:
    text = json.dumps(policy, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS policy_version (
    version INTEGER PRIMARY KEY AUTOINCREMENT,
    saved_at TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_username TEXT NOT NULL,
    reason TEXT NOT NULL,
    policy TEXT NOT NULL,
    fingerprint TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS policy_version_no_update
BEFORE UPDATE ON policy_version BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS policy_version_no_delete
BEFORE DELETE ON policy_version BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TABLE IF NOT EXISTS equity_observation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_key TEXT NOT NULL,
    at TEXT NOT NULL,
    equity REAL NOT NULL CHECK (equity > 0)
);
CREATE INDEX IF NOT EXISTS equity_observation_account ON equity_observation (account_key, at);
CREATE TRIGGER IF NOT EXISTS equity_observation_no_update
BEFORE UPDATE ON equity_observation BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS equity_observation_no_delete
BEFORE DELETE ON equity_observation BEGIN SELECT RAISE(ABORT, 'append-only'); END;
"""


class RiskPolicyStore:
    """Append-only owner risk policy versions and equity observations (opened lazily)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        return conn

    def save(
        self, policy: Any, *, actor_id: str, actor_username: str, reason: str, at: str
    ) -> dict:
        clean = validate(policy)
        to_policy(clean)  # the engine must accept it
        reason = str(reason or "").strip()
        if not 3 <= len(reason) <= 500:
            raise PolicyError("a reason of 3-500 characters is required")
        text = json.dumps(clean, sort_keys=True)
        with self._lock, closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO policy_version (saved_at, actor_id, actor_username, reason, policy,"
                " fingerprint) VALUES (?, ?, ?, ?, ?, ?)",
                (at, str(actor_id), str(actor_username), reason, text, fingerprint(clean)),
            )
            version = cur.lastrowid
        return self.version(int(version or 0)) or {}

    def _row(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        out = dict(row)
        out["policy"] = json.loads(out["policy"])
        return out

    def version(self, version: int) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM policy_version WHERE version = ?", (version,)
            ).fetchone()
        return self._row(row)

    def latest(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM policy_version ORDER BY version DESC LIMIT 1"
            ).fetchone()
        return self._row(row)

    def history(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM policy_version ORDER BY version DESC LIMIT ?", (limit,)
            ).fetchall()
        return [r for r in (self._row(x) for x in rows) if r]

    def observe(self, account_key: str, at: str, equity: float) -> None:
        if not (isinstance(equity, int | float) and math.isfinite(equity) and equity > 0):
            return
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO equity_observation (account_key, at, equity) VALUES (?, ?, ?)",
                (account_key, at, float(equity)),
            )

    def high_water_mark(self, account_key: str, since: str) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT MAX(equity) AS hwm, COUNT(*) AS n, MIN(at) AS first FROM"
                " equity_observation WHERE account_key = ? AND at >= ?",
                (account_key, since),
            ).fetchone()
        if row is None or row["hwm"] is None:
            return None
        return {"value": float(row["hwm"]), "observations": row["n"], "since": row["first"]}
