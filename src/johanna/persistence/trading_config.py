"""Versioned trading configuration: the user's saved preferences and the owner's guardrails.

Scope (UI/UX redesign, 2026-12-01): store and validate the user's trading preferences and
present them next to what the backend actually enforces.

**Risk preferences override the built-in policy (owner decision, 2026-12-10, full override):**
risk per trade, its capital reference (balance or equity), minimum reward:risk, maximum open
positions, and the optional daily risk, currency exposure, correlated-group risk and correlation
limits replace the built-in ``risk_engine.RiskPolicy`` values in live evaluation
(``effective_policy``, installed through ``risk_engine.set_policy_provider``). Looser values
are allowed within the Risk Engine's own hard bounds; a combination the engine cannot accept is
refused at save time. Research and replay keep the built-in policy. Timeframe preferences,
trade-management text and the maximum aggregate open risk are stored and shown only.

**Guardrails (owner decision, 2026-12-10):** the daily/weekly loss limits, the daily profit
limit, the maximum trades per day, trading-window enforcement and consecutive-loss protection
are applied by ``risk.guardrails`` (owner value only; an empty limit is not applied). They can
only restrict: they hold opportunities (WAIT, final-decision resolver) and block manual orders
(Risk Engine v10 ``manual.guardrails``). Outcomes come from broker-verified MT5 deal history.

- **Store:** an append-only SQLite table of versions in its own file
  (``<data_dir>/trading_config.sqlite3``). Every save is a new version with a UTC timestamp;
  versions are never updated or deleted (triggers). A save names the version it was based on
  (``expected_version``) so a stale editor cannot overwrite a newer save.
- **Validation (fail closed):** a configuration with any invalid or missing mandatory value is
  rejected as a whole; nothing is saved. Optional preferences are ``None`` (Unconfigured); no
  default is invented for them.
- **Status:** each setting is reported as enforced, matching the active policy, saved but not
  active, conflicting, unsupported by the current backend, awaiting approval, or unconfigured.
- **Sessions:** London and New York windows (08:00-17:00 local, indicative) are computed from
  the IANA zones on every request, so UK and US daylight-saving changes apply automatically; no
  UTC offset is stored. Weekends have no session; broker closures come from the configured
  session calendar, which knows only 25 December and 1 January.
- **Consecutive-loss protection:** a pure function over *verified* outcomes, enforced by the
  guardrails over broker-verified MT5 closed positions (manual journal records are never used).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from johanna.intelligence.analysis.engine import SUPPORTED_TIMEFRAMES
from johanna.intelligence.analysis.sessions import closures_overlapping
from johanna.risk.risk_engine import RISK_POLICY, RiskPolicy

CONFIG_SCHEMA_VERSION = 1
TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
CAPITAL_REFERENCES = ("balance", "equity")
TRADING_DAY_ZONE = "Africa/Johannesburg"  # the approved trading day: 00:00 SAST
SAST = ZoneInfo(TRADING_DAY_ZONE)
SESSIONS: dict[str, dict[str, str]] = {
    "london": {"name": "London", "zone": "Europe/London", "open": "08:00", "close": "17:00"},
    "new_york": {"name": "New York", "zone": "America/New_York", "open": "08:00", "close": "17:00"},
}
OPTIONAL_NUMBERS: dict[str, tuple[str, float, float]] = {
    # key: (section, exclusive lower bound, inclusive upper bound)
    "daily_loss_limit_pct": ("restrictions", 0.0, 100.0),
    "weekly_loss_limit_pct": ("restrictions", 0.0, 100.0),
    "max_spread_pips": ("restrictions", 0.0, 1000.0),
    "signal_expiry_minutes": ("restrictions", 0.0, 10_080.0),
    "slippage_tolerance_pips": ("restrictions", 0.0, 1000.0),
    "currency_exposure_limit_pct": ("restrictions", 0.0, 10.0),
    "correlation_limit": ("restrictions", 0.0, 0.99),
    # 2026-12-10 risk overrides (empty = the built-in limit applies)
    "daily_risk_limit_pct": ("restrictions", 0.0, 10.0),
    "correlated_risk_limit_pct": ("restrictions", 0.0, 10.0),
    # 2026-12-10 guardrails (owner-set; empty = not set = not applied)
    "daily_profit_limit_pct": ("restrictions", 0.0, 1000.0),
}
# 2026-12-10 guardrails: whole-number and yes/no settings (empty = not set = not applied).
OPTIONAL_INTEGERS: dict[str, tuple[str, int, int]] = {
    "max_trades_per_day": ("restrictions", 1, 100),
}
OPTIONAL_BOOLEANS: dict[str, str] = {
    "trading_window_enforced": "restrictions",
}
# The saved settings the guardrails enforce (johanna.risk.guardrails).
GUARDRAIL_FIELDS = (
    "restrictions.daily_loss_limit_pct",
    "restrictions.weekly_loss_limit_pct",
    "restrictions.daily_profit_limit_pct",
    "restrictions.max_trades_per_day",
    "restrictions.trading_window_enforced",
    "consecutive_loss.enabled",
)
OPTIONAL_TEXT: dict[str, str] = {
    "news_restrictions": "restrictions",
    "stop_loss_method": "trade_management",
    "take_profit_method": "trade_management",
    "break_even_rule": "trade_management",
    "trailing_stop_rule": "trade_management",
    "partial_profit_rule": "trade_management",
}
MAX_TEXT = 300


class ConfigError(ValueError):
    """A configuration was refused; ``errors`` lists ``{"field", "message"}``."""

    def __init__(self, errors: list[dict[str, str]]) -> None:
        super().__init__("; ".join(f"{e['field']}: {e['message']}" for e in errors))
        self.errors = errors


class VersionConflict(RuntimeError):
    def __init__(self, expected: int | None, current: int | None) -> None:
        super().__init__(f"configuration changed: expected version {expected}, now {current}")
        self.expected, self.current = expected, current


# ---------------------------------------------------------------- validation
def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    value = float(value)
    return value if value == value and value not in (float("inf"), float("-inf")) else None


def validate(raw: Any) -> dict[str, Any]:
    """The normalised configuration, or ``ConfigError`` (nothing partial is ever returned)."""
    errors: list[dict[str, str]] = []

    def err(field: str, message: str) -> None:
        errors.append({"field": field, "message": message})

    if not isinstance(raw, Mapping):
        raise ConfigError([{"field": "config", "message": "must be an object"}])
    known = {
        "trading_profile",
        "risk",
        "consecutive_loss",
        "sessions",
        "trade_management",
        "restrictions",
    }
    for key in raw:
        if key not in known:
            err(str(key), "unknown section")

    def section(name: str) -> Mapping[str, Any]:
        value = raw.get(name)
        if not isinstance(value, Mapping):
            err(name, "missing or not an object")
            return {}
        return value

    # trading profile (mandatory)
    tp = section("trading_profile")
    direction, setup = tp.get("direction_timeframe"), tp.get("setup_timeframe")
    confirmation = tp.get("confirmation_timeframes")
    for field, value in (("direction_timeframe", direction), ("setup_timeframe", setup)):
        if value not in TIMEFRAMES:
            err(f"trading_profile.{field}", f"must be one of {', '.join(TIMEFRAMES)}")
    if not isinstance(confirmation, list) or not confirmation or len(confirmation) > 2:
        err("trading_profile.confirmation_timeframes", "choose one or two timeframes")
        confirmation = []
    elif any(c not in TIMEFRAMES for c in confirmation) or len(set(confirmation)) != len(
        confirmation
    ):
        err("trading_profile.confirmation_timeframes", "unknown or repeated timeframe")
        confirmation = []
    if direction in TIMEFRAMES and setup in TIMEFRAMES and _MINUTES[setup] >= _MINUTES[direction]:
        err("trading_profile.setup_timeframe", "must be lower than the direction timeframe")
    if setup in TIMEFRAMES and any(
        c in TIMEFRAMES and _MINUTES[c] >= _MINUTES[setup] for c in confirmation
    ):
        err("trading_profile.confirmation_timeframes", "must be lower than the setup timeframe")

    # risk preferences (mandatory)
    rk = section("risk")
    risk_pct = _number(rk.get("risk_per_trade_pct"))
    if risk_pct is None or not 0 < risk_pct <= 5:
        err("risk.risk_per_trade_pct", "must be a number above 0 and at most 5 (%)")
    if rk.get("risk_capital_reference") not in CAPITAL_REFERENCES:
        err("risk.risk_capital_reference", "must be balance or equity")
    rr = _number(rk.get("min_reward_risk"))
    if rr is None or not 1 <= rr <= 10:
        err("risk.min_reward_risk", "must be a number from 1 to 10 (reward per unit of risk)")
    aggregate = _number(rk.get("max_aggregate_open_risk_pct"))
    if aggregate is None or not 0 < aggregate <= 100:
        err("risk.max_aggregate_open_risk_pct", "must be a number above 0 and at most 100 (%)")
    elif risk_pct is not None and aggregate < risk_pct:
        err("risk.max_aggregate_open_risk_pct", "cannot be below the risk per trade")
    positions = rk.get("max_open_positions")
    if isinstance(positions, bool) or not isinstance(positions, int) or not 1 <= positions <= 50:
        err("risk.max_open_positions", "must be a whole number from 1 to 50")

    # consecutive-loss protection (mandatory; the rule itself is fixed)
    cl = section("consecutive_loss")
    if not isinstance(cl.get("enabled"), bool):
        err("consecutive_loss.enabled", "must be true or false")
    if cl.get("trading_day_timezone", TRADING_DAY_ZONE) != TRADING_DAY_ZONE:
        err("consecutive_loss.trading_day_timezone", f"must be {TRADING_DAY_ZONE}")

    # sessions (mandatory enable flags; hours and zones are fixed reference values)
    ss = section("sessions")
    for key in SESSIONS:
        entry = ss.get(key)
        if not isinstance(entry, Mapping) or not isinstance(entry.get("enabled"), bool):
            err(f"sessions.{key}.enabled", "must be true or false")
    for key in ss:
        if key not in SESSIONS:
            err(f"sessions.{key}", "unknown session")

    # optional preferences: null means Unconfigured; no defaults
    groups: dict[str, dict[str, Any]] = {"trade_management": {}, "restrictions": {}}
    tm, rs = raw.get("trade_management", {}), raw.get("restrictions", {})
    for name, value in (("trade_management", tm), ("restrictions", rs)):
        if not isinstance(value, Mapping):
            err(name, "must be an object")
    allowed = {
        "trade_management": {k for k, s in OPTIONAL_TEXT.items() if s == "trade_management"},
        "restrictions": set(OPTIONAL_NUMBERS)
        | set(OPTIONAL_INTEGERS)
        | set(OPTIONAL_BOOLEANS)
        | {"news_restrictions"},
    }
    for name, value in (("trade_management", tm), ("restrictions", rs)):
        if not isinstance(value, Mapping):
            continue
        for key in value:
            if key not in allowed[name]:
                err(f"{name}.{key}", "unknown setting")
    for key, (sec, low, high) in OPTIONAL_NUMBERS.items():
        value = (rs if isinstance(rs, Mapping) else {}).get(key)
        if value is None:
            groups[sec][key] = None
            continue
        number = _number(value)
        if number is None or not low < number <= high:
            err(f"{sec}.{key}", f"must be empty or a number above {low:g} and at most {high:g}")
        else:
            groups[sec][key] = number
    for key, (sec, low_i, high_i) in OPTIONAL_INTEGERS.items():
        value = (rs if isinstance(rs, Mapping) else {}).get(key)
        if value is None:
            groups[sec][key] = None
        elif isinstance(value, bool) or not isinstance(value, int) or not low_i <= value <= high_i:
            err(f"{sec}.{key}", f"must be empty or a whole number from {low_i} to {high_i}")
        else:
            groups[sec][key] = value
    for key, sec in OPTIONAL_BOOLEANS.items():
        value = (rs if isinstance(rs, Mapping) else {}).get(key)
        if value is None:
            groups[sec][key] = None
        elif not isinstance(value, bool):
            err(f"{sec}.{key}", "must be empty, true or false")
        else:
            groups[sec][key] = value
    for key, sec in OPTIONAL_TEXT.items():
        container = tm if sec == "trade_management" else rs
        value = (container if isinstance(container, Mapping) else {}).get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            groups[sec][key] = None
        elif not isinstance(value, str) or len(value) > MAX_TEXT:
            err(f"{sec}.{key}", f"must be empty or text of at most {MAX_TEXT} characters")
        else:
            groups[sec][key] = value.strip()

    if errors:
        raise ConfigError(errors)
    normalised = {
        "trading_profile": {
            "direction_timeframe": direction,
            "setup_timeframe": setup,
            "confirmation_timeframes": list(confirmation),
        },
        "risk": {
            "risk_per_trade_pct": risk_pct,
            "risk_capital_reference": rk["risk_capital_reference"],
            "min_reward_risk": rr,
            "max_aggregate_open_risk_pct": aggregate,
            "max_open_positions": positions,
        },
        "consecutive_loss": {"enabled": cl["enabled"], "trading_day_timezone": TRADING_DAY_ZONE},
        "sessions": {key: {"enabled": ss[key]["enabled"]} for key in SESSIONS},
        "trade_management": groups["trade_management"],
        "restrictions": groups["restrictions"],
    }
    try:  # the saved risk values must form a policy the Risk Engine accepts (they apply live)
        effective_policy(normalised)
    except ValueError as exc:
        raise ConfigError(
            [{"field": "risk.risk_per_trade_pct", "message": _policy_message(exc)}]
        ) from None
    return normalised


# ---------------------------------------------------------------- risk overrides
def effective_policy(saved: Mapping[str, Any] | None) -> RiskPolicy:
    """The Risk Engine policy with the owner's saved risk preferences applied (full override).

    Nothing saved, or a setting left empty: the built-in value. Raises ``ValueError`` when the
    combination is outside the engine's bounds (refused at save time; fail closed when live)."""
    if not saved:
        return RISK_POLICY
    rk = saved.get("risk") or {}
    rs = saved.get("restrictions") or {}
    values: dict[str, Any] = {}
    if rk.get("risk_per_trade_pct") is not None:
        values["max_risk_per_trade"] = float(rk["risk_per_trade_pct"]) / 100
    if rk.get("risk_capital_reference") in ("balance", "equity"):
        values["risk_capital"] = rk["risk_capital_reference"]
    if rk.get("min_reward_risk") is not None:
        values["min_reward_risk"] = float(rk["min_reward_risk"])
    if rk.get("max_open_positions") is not None:
        values["max_open_positions"] = int(rk["max_open_positions"])
    for key, name in (
        ("daily_risk_limit_pct", "max_daily_risk"),
        ("currency_exposure_limit_pct", "max_currency_risk"),
        ("correlated_risk_limit_pct", "max_correlated_risk"),
    ):
        if rs.get(key) is not None:
            values[name] = float(rs[key]) / 100
    if rs.get("correlation_limit") is not None:
        values["correlation_threshold"] = float(rs["correlation_limit"])
    return replace(RISK_POLICY, **values) if values else RISK_POLICY


def _policy_message(exc: ValueError) -> str:
    text = str(exc)
    hints = {
        "per-trade risk cannot exceed the daily risk limit": "risk per trade is above the daily "
        "risk limit (built-in 2%): raise the daily risk limit under Restrictions too",
        "exposure limits cannot be below the per-trade risk limit": "risk per trade is above the "
        "currency exposure or correlated-group limit (built-in 1.5% each): raise those under "
        "Restrictions too",
    }
    return hints.get(text, f"the Risk Engine cannot use these values: {text}")


def policy_overrides(saved: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Each built-in value the saved preferences replace (for display and the audit)."""
    try:
        policy = effective_policy(saved)
    except ValueError:
        return []
    out = []
    for name in (
        "max_risk_per_trade",
        "risk_capital",
        "max_daily_risk",
        "min_reward_risk",
        "max_open_positions",
        "max_currency_risk",
        "max_correlated_risk",
        "correlation_threshold",
    ):
        built_in, value = getattr(RISK_POLICY, name), getattr(policy, name)
        if value != built_in:
            out.append({"setting": name, "built_in": built_in, "applied": value})
    return out


# ---------------------------------------------------------------- store
class TradingConfigStore:
    """Append-only versions in their own SQLite file (created on first use)."""

    def __init__(self, path: str | Path, clock=lambda: datetime.now(UTC)) -> None:
        self.path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS config_version (
                version INTEGER PRIMARY KEY CHECK (version >= 1),
                schema_version INTEGER NOT NULL,
                saved_at_utc TEXT NOT NULL,
                config_json TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS config_version_no_update BEFORE UPDATE ON config_version
            BEGIN SELECT RAISE(ABORT, 'configuration versions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS config_version_no_delete BEFORE DELETE ON config_version
            BEGIN SELECT RAISE(ABORT, 'configuration versions are append-only'); END;
            """
        )
        return conn

    def latest(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT version, schema_version, saved_at_utc, config_json FROM config_version "
                "ORDER BY version DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return {
            "version": row[0],
            "schema_version": row[1],
            "saved_at_utc": row[2],
            "config": json.loads(row[3]),
        }

    def save(self, raw: Any, expected_version: int | None) -> dict[str, Any]:
        config = validate(raw)  # fail closed: nothing is written for an invalid configuration
        with self._lock, closing(self._connect()) as conn, conn:
            current = conn.execute("SELECT max(version) FROM config_version").fetchone()[0]
            if current != expected_version:
                raise VersionConflict(expected_version, current)
            version = (current or 0) + 1
            saved_at = self._clock().astimezone(UTC).isoformat().replace("+00:00", "Z")
            conn.execute(
                "INSERT INTO config_version VALUES (?, ?, ?, ?)",
                (version, CONFIG_SCHEMA_VERSION, saved_at, json.dumps(config, sort_keys=True)),
            )
        return {
            "version": version,
            "schema_version": CONFIG_SCHEMA_VERSION,
            "saved_at_utc": saved_at,
            "config": config,
        }


# ---------------------------------------------------------------- saved vs active
ENFORCED, MATCHES, SAVED_ONLY, CONFLICT, UNSUPPORTED, AWAITING, UNCONFIGURED = (
    "enforced",
    "matches_active",
    "saved_not_active",
    "conflict",
    "unsupported",
    "awaiting_approval",
    "unconfigured",
)


def active_policy(policy: RiskPolicy | None = None) -> dict[str, Any]:
    """What the Risk Engine applies (the owner's saved risk values when set, else built-in)."""
    p = policy or RiskPolicy()
    return {
        "source": "your saved risk preferences over the built-in risk_engine.RiskPolicy"
        if p != RISK_POLICY
        else "risk_engine.RiskPolicy (built-in values; your saved preferences replace them)",
        "risk_per_trade_pct": round(p.max_risk_per_trade * 100, 6),
        "risk_capital_reference": p.risk_capital,
        "daily_risk_limit_pct": round(p.max_daily_risk * 100, 6),
        "min_reward_risk": p.min_reward_risk,
        "max_aggregate_open_risk_pct": None,  # not implemented
        # Phase 7: enforced by the Risk Engine's ``exposure`` area and simultaneous allocation
        "max_open_positions": p.max_open_positions,
        "currency_exposure_limit_pct": round(p.max_currency_risk * 100, 6),
        "correlated_risk_limit_pct": round(p.max_correlated_risk * 100, 6),
        "correlation_limit": p.correlation_threshold,
        "analysis_timeframes": list(SUPPORTED_TIMEFRAMES),
        "execution": p.execution,
        "consecutive_loss_protection": "not implemented",
    }


def field_status(saved: Mapping[str, Any] | None, policy: RiskPolicy | None = None) -> dict:
    """``{field: {"status", "saved", "active", "reason"}}`` for every displayed setting."""
    if policy is None:
        try:
            policy = effective_policy(saved)
        except ValueError:
            policy = RISK_POLICY
    active = active_policy(policy)
    built_in = active_policy(RISK_POLICY)
    out: dict[str, dict[str, Any]] = {}

    def put(field, status, saved_value, active_value, reason):
        out[field] = {
            "status": status,
            "saved": saved_value,
            "active": active_value,
            "reason": reason,
        }

    cfg = saved or {}
    tp, rk = cfg.get("trading_profile") or {}, cfg.get("risk") or {}
    supported = set(SUPPORTED_TIMEFRAMES)
    for field, label in (("direction_timeframe", "direction"), ("setup_timeframe", "setup")):
        value = tp.get(field)
        if value is None:
            put(f"trading_profile.{field}", UNCONFIGURED, None, None, "not saved")
        elif value in supported:
            put(
                f"trading_profile.{field}",
                SAVED_ONLY,
                value,
                value,
                f"{value} is analysed by the backend, but no strategy uses a separate {label} "
                "timeframe yet; the preference is saved, not applied",
            )
        else:
            put(
                f"trading_profile.{field}",
                UNSUPPORTED,
                value,
                None,
                f"the analysis pipeline evaluates only {', '.join(SUPPORTED_TIMEFRAMES)}; "
                f"{value} is not analysed",
            )
    conf = tp.get("confirmation_timeframes")
    if conf is None:
        put("trading_profile.confirmation_timeframes", UNCONFIGURED, None, None, "not saved")
    else:
        unsupported = [c for c in conf if c not in supported]
        put(
            "trading_profile.confirmation_timeframes",
            UNSUPPORTED if unsupported else SAVED_ONLY,
            conf,
            None,
            f"the analysis pipeline evaluates only {', '.join(SUPPORTED_TIMEFRAMES)}"
            if unsupported
            else "saved; no confirmation stage is implemented",
        )

    def applied(path, field, value, explain):
        """A saved risk value: applied by the Risk Engine in place of the built-in one."""
        if value is None:
            put(path, UNCONFIGURED, None, active[field], f"not saved: built-in {built_in[field]}")
        else:
            put(
                path,
                ENFORCED,
                value,
                active[field],
                f"applied by the Risk Engine ({explain}; built-in {built_in[field]})",
            )

    def compare(field, active_value, reason_if_conflict):
        value = rk.get(field)
        if value is None:
            put(f"risk.{field}", UNCONFIGURED, None, active_value, "not saved")
        elif active_value is None:
            put(f"risk.{field}", AWAITING, value, None, reason_if_conflict)

    applied(
        "risk.risk_per_trade_pct",
        "risk_per_trade_pct",
        rk.get("risk_per_trade_pct"),
        "the most a single trade may risk",
    )
    applied(
        "risk.risk_capital_reference",
        "risk_capital_reference",
        rk.get("risk_capital_reference"),
        "what the per-trade percentage is taken of",
    )
    applied(
        "risk.min_reward_risk",
        "min_reward_risk",
        rk.get("min_reward_risk"),
        "setups below it are not proposed",
    )
    compare(
        "max_aggregate_open_risk_pct",
        None,
        "not implemented by the risk engine (the 2% daily risk limit is a different rule); "
        "needs implementation and approval",
    )
    applied(
        "risk.max_open_positions",
        "max_open_positions",
        rk.get("max_open_positions"),
        "open positions, pending orders and the proposal together",
    )
    applied(
        "risk.daily_risk_limit_pct",
        "daily_risk_limit_pct",
        (cfg.get("restrictions") or {}).get("daily_risk_limit_pct"),
        "realised loss plus open and pending risk for the day, of min(balance, equity)",
    )
    cl = cfg.get("consecutive_loss") or {}
    if "enabled" not in cl:
        put("consecutive_loss.enabled", UNCONFIGURED, None, None, "not saved")
    elif cl.get("enabled") is True:
        put(
            "consecutive_loss.enabled",
            ENFORCED,
            True,
            True,
            "enforced by the guardrails over broker-verified (MT5) outcomes: a third "
            "consecutive loss blocks new entries until 00:00 SAST",
        )
    else:
        put("consecutive_loss.enabled", SAVED_ONLY, False, None, "switched off by the owner")
    window = (cfg.get("restrictions") or {}).get("trading_window_enforced") is True
    for key in SESSIONS:
        entry = (cfg.get("sessions") or {}).get(key)
        put(
            f"sessions.{key}.enabled",
            UNCONFIGURED if entry is None else (ENFORCED if window else SAVED_ONLY),
            None if entry is None else entry.get("enabled"),
            None,
            "an allowed trading window: new entries are blocked outside the enabled sessions"
            if window
            else "a preferred trading window; not enforced (trading window enforcement is off)",
        )
    guardrail_reasons = {
        "daily_loss_limit_pct": "enforced by the guardrails: realised loss since 00:00 SAST "
        "(broker-verified) at or beyond this share of the day's starting balance blocks new "
        "entries until the next trading day",
        "weekly_loss_limit_pct": "enforced by the guardrails: realised loss since Monday 00:00 "
        "SAST (broker-verified) at or beyond this share of the week's starting balance blocks "
        "new entries until next Monday",
        "daily_profit_limit_pct": "enforced by the guardrails: realised profit since 00:00 SAST "
        "at or beyond this share of the day's starting balance stops new entries for the day",
        "max_trades_per_day": "enforced by the guardrails: positions opened since 00:00 SAST "
        "(broker-verified, open or closed) at this count block further entries for the day",
        "trading_window_enforced": "enforced by the guardrails: new entries only while an "
        "enabled session is open",
    }
    for key in (*OPTIONAL_INTEGERS, *OPTIONAL_BOOLEANS):
        value = (cfg.get("restrictions") or {}).get(key)
        if value is None:
            put(f"restrictions.{key}", UNCONFIGURED, None, None, "not set: not applied")
        elif value is False:
            put(f"restrictions.{key}", SAVED_ONLY, False, None, "switched off by the owner")
        else:
            put(f"restrictions.{key}", ENFORCED, value, value, guardrail_reasons[key])
    risk_restrictions = {
        "currency_exposure_limit_pct": "risk per currency direction, of min(balance, equity)",
        "correlated_risk_limit_pct": "risk in one correlated group, of min(balance, equity)",
        "correlation_limit": "pairs at or above this correlation form one group",
    }
    for key, sec in {**{k: v[0] for k, v in OPTIONAL_NUMBERS.items()}, **OPTIONAL_TEXT}.items():
        value = (cfg.get(sec) or {}).get(key)
        if key == "daily_risk_limit_pct":
            continue  # shown with the risk settings above
        if key in risk_restrictions:
            applied(f"{sec}.{key}", key, value, risk_restrictions[key])
            continue
        if key in guardrail_reasons:
            put(
                f"{sec}.{key}",
                UNCONFIGURED if value is None else ENFORCED,
                value,
                value,
                "not set: not applied" if value is None else guardrail_reasons[key],
            )
            continue
        put(
            f"{sec}.{key}",
            UNCONFIGURED if value is None else SAVED_ONLY,
            value,
            None,
            "not configured" if value is None else "saved; not enforced by the backend",
        )
    return out


# ---------------------------------------------------------------- sessions
def _hm(text: str) -> time:
    hours, minutes = text.split(":")
    return time(int(hours), int(minutes))


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def session_occurrences(
    now: datetime, *, days: int = 8, sessions: Mapping[str, Mapping[str, str]] = SESSIONS
) -> list[dict[str, Any]]:
    """Weekday occurrences of each session from yesterday to ``days`` ahead (local dates), as
    UTC instants computed from the session's IANA zone. Weekend days have no session."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    out = []
    for key, spec in sessions.items():
        zone = ZoneInfo(spec["zone"])
        today = now.astimezone(zone).date()
        for offset in range(-1, days + 1):
            day = today + timedelta(days=offset)
            if day.weekday() >= 5:
                continue
            opens = datetime.combine(day, _hm(spec["open"]), tzinfo=zone)
            closes = datetime.combine(day, _hm(spec["close"]), tzinfo=zone)
            closures = closures_overlapping(opens.astimezone(UTC), closes.astimezone(UTC))
            holiday = [
                c for c in closures if c.kind == "holiday" and c.start < closes and c.end > opens
            ]
            out.append(
                {
                    "session": key,
                    "name": spec["name"],
                    "zone": spec["zone"],
                    "local_date": day.isoformat(),
                    "open_utc": _iso(opens),
                    "close_utc": _iso(closes),
                    "local_open": opens.strftime("%H:%M"),
                    "local_close": closes.strftime("%H:%M"),
                    "utc_offset": opens.strftime("%z"),
                    "broker_holiday": bool(holiday),
                }
            )
    out.sort(key=lambda o: (o["open_utc"], o["session"]))
    return out


def session_state(now: datetime, occurrences: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Per session: ``active`` (with close time), else ``upcoming`` (next opening) or
    ``closed``; plus the London/New York overlap of the current or next shared day."""

    def parse(text: str) -> datetime:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))

    states: dict[str, Any] = {}
    for key in SESSIONS:
        mine = [o for o in occurrences if o["session"] == key and not o["broker_holiday"]]
        current = next(
            (o for o in mine if parse(o["open_utc"]) <= now < parse(o["close_utc"])), None
        )
        upcoming = next((o for o in mine if parse(o["open_utc"]) > now), None)
        today = now.astimezone(ZoneInfo(SESSIONS[key]["zone"])).date().isoformat()
        if current:
            status = "active"
        elif upcoming and upcoming["local_date"] == today:
            status = "upcoming"
        else:
            status = "closed"
        states[key] = {"status": status, "current": current, "next": upcoming}
    overlap = None
    london = [o for o in occurrences if o["session"] == "london" and not o["broker_holiday"]]
    for o in london:
        ny = next(
            (
                n
                for n in occurrences
                if n["session"] == "new_york"
                and n["local_date"] == o["local_date"]
                and not n["broker_holiday"]
            ),
            None,
        )
        if ny is None:
            continue
        start = max(parse(o["open_utc"]), parse(ny["open_utc"]))
        end = min(parse(o["close_utc"]), parse(ny["close_utc"]))
        if end <= start or end <= now:
            continue
        overlap = {
            "start_utc": _iso(start),
            "end_utc": _iso(end),
            "local_date": o["local_date"],
            "active": start <= now < end,
            "minutes": int((end - start).total_seconds() // 60),
        }
        break
    return {"sessions": states, "overlap": overlap}


def sessions_payload(now: datetime, saved: Mapping[str, Any] | None) -> dict[str, Any]:
    occurrences = session_occurrences(now)
    enabled = {k: ((saved or {}).get("sessions") or {}).get(k, {}).get("enabled") for k in SESSIONS}
    return {
        "computed_at_utc": _iso(now),
        "reference_hours": {
            k: {"open": v["open"], "close": v["close"], "zone": v["zone"], "name": v["name"]}
            for k, v in SESSIONS.items()
        },
        "display_zones": {"utc": "UTC", "sast": TRADING_DAY_ZONE},
        "enabled": enabled,
        "occurrences": occurrences,
        **session_state(now, occurrences),
        "holiday_note": "Broker holidays: the configured session calendar knows only 25 December "
        "and 1 January; other broker holidays are not known.",
        "permission_note": "Session preferences are preferred trading windows; they never "
        "activate trading, the scheduler, autonomy or execution.",
    }


# ---------------------------------------------------------------- consecutive losses
def next_trading_day_reset(now: datetime) -> datetime:
    """The next 00:00 in Africa/Johannesburg (the approved trading-day boundary)."""
    local = now.astimezone(SAST)
    midnight = datetime.combine(local.date() + timedelta(days=1), time(0), tzinfo=SAST)
    return midnight.astimezone(UTC)


def consecutive_loss_state(outcomes: Iterable[Mapping[str, Any]], now: datetime) -> dict[str, Any]:
    """The approved rule over **verified, completed** outcomes (oldest first): a loss is negative
    net realised P&L after costs; break-even is not a loss; anything unverified or incomplete is
    ignored. After two consecutive losses one more trade may be evaluated; a third consecutive
    loss blocks new entries until the next 00:00 SAST; a win resets the count. Pure: it enforces
    nothing and is not called by any trading path."""
    count, blocked_until = 0, None
    for o in outcomes:
        if not o.get("verified") or not o.get("completed"):
            continue
        pnl = o.get("net_realised_pnl")
        if not isinstance(pnl, int | float) or isinstance(pnl, bool):
            continue
        closed = o.get("closed_at")
        if pnl < 0:
            count += 1
            if count >= 3 and isinstance(closed, datetime):
                blocked_until = next_trading_day_reset(closed)
        elif pnl > 0:
            count, blocked_until = 0, None
    blocked = blocked_until is not None and now < blocked_until
    if blocked_until is not None and not blocked:
        count = 0  # a new trading day began after the block
    return {
        "consecutive_losses": count,
        "third_trade_allowance_available": count == 2,
        "new_entries_blocked": blocked,
        "blocked_until_utc": _iso(blocked_until) if blocked else None,
    }


def consecutive_loss_payload(saved: Mapping[str, Any] | None, now: datetime) -> dict[str, Any]:
    """Display state of the rule. The live count needs the MT5 history, so it is served by the
    guardrails (``GET /api/workspace/guardrails/today``), never computed from manual records."""
    cl = (saved or {}).get("consecutive_loss") or {}
    enabled = cl.get("enabled") is True
    return {
        "enabled_preference": cl.get("enabled"),
        "enforcement": "enforced_by_guardrails" if enabled else "off",
        "outcome_source": "MT5 deal history (broker-verified closed positions)",
        "outcomes_verified": True,
        "consecutive_losses": None,
        "third_trade_allowance_available": None,
        "new_entries_blocked": None,
        "live_state": "/api/workspace/guardrails/today",
        "next_reset_utc": _iso(next_trading_day_reset(now)),
        "trading_day": "00:00-24:00 Africa/Johannesburg (SAST, UTC+2 all year)",
        "reason": "A third consecutive broker-verified loss blocks new entries until 00:00 SAST; "
        "unreadable history blocks too (it is never read as no losses)."
        if enabled
        else "Switched off by the owner: not applied.",
    }


def configuration_payload(store: TradingConfigStore, now: datetime) -> dict[str, Any]:
    latest = store.latest()
    saved = latest["config"] if latest else None
    validation = {"state": "unsaved", "errors": []}
    if latest:
        try:
            validate(saved)
            validation = {"state": "valid", "errors": []}
        except ConfigError as exc:  # a stored version that no longer validates fails closed
            validation = {"state": "invalid", "errors": exc.errors}
    return {
        "schema_version": CONFIG_SCHEMA_VERSION,
        "saved": latest,
        "validation": validation,
        "active": active_policy(_safe_policy(saved, validation["state"])),
        "built_in": active_policy(RISK_POLICY),
        "overrides": policy_overrides(saved) if validation["state"] == "valid" else [],
        "fields": field_status(saved if validation["state"] == "valid" else None),
        "sessions": sessions_payload(now, saved if validation["state"] == "valid" else None),
        "consecutive_loss": consecutive_loss_payload(saved, now),
        "enforcement_note": "Guardrail settings marked Enforced (loss, profit and trade-count "
        "limits, trading window, consecutive losses) restrict opportunities and manual orders; "
        "an empty limit is not applied. Your risk settings (risk per trade and its capital "
        "reference, minimum reward:risk, open positions, daily risk, currency and correlation "
        "limits) replace the built-in Risk Engine values. Timeframe and trade-management "
        "preferences are stored and shown only.",
    }


def _safe_policy(saved: Mapping[str, Any] | None, state: str) -> RiskPolicy:
    if state != "valid":
        return RISK_POLICY
    try:
        return effective_policy(saved)
    except ValueError:
        return RISK_POLICY
