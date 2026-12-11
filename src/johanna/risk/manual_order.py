"""Manual-order mode of the Risk Engine (v10, Milestone A of the manual real-account trading
workstream, 2026-12-09/10). Pure: no I/O, no broker access, nothing here can place an order.

A manual order is the user's own decision: side, volume, stop-loss and take-profit chosen in
the order ticket. It is checked by the SAME engine (``risk_engine.plan_trade``) with every v9
mandatory area unchanged (data, construction, per-trade risk, daily risk, broker, margin, costs,
exposure), plus one additional mandatory area, ``manual``, for the conditions that apply only to
manual orders. Nothing here replaces or relaxes a v9 check.

Owner decisions that are still open are represented as ``None`` in ``ManualOrderPolicy``. An
open decision is never given a default value: every check that depends on it is recorded as
``unverified`` (category ``OWNER_DECISION``), so no manual order can be approved until the
owner decides. ``MANUAL_ORDER_POLICY`` (the production value) has every decision open.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

# The manual-order mode reports this version; strategy-path results keep reporting
# ``risk_engine.RISK_ENGINE_VERSION`` (9) so shadow keys, replay fingerprints and journal rows
# of the v9 path are unchanged (see ``risk_engine`` version notes, 10).
MANUAL_ORDER_ENGINE_VERSION = 10
MANUAL_TIMEFRAME = "MANUAL"  # no analysed timeframe: no holding assumption applies (fails closed)
SIDES = ("buy", "sell")
# M-6: the live account must match every field of the owner's expected profile.
ACCOUNT_PROFILE_FIELDS = ("company", "server", "account_type", "currency")


class ManualOrderError(ValueError):
    """The manual-order request is malformed (refused before any evaluation)."""


def _number(name: str, value: Any, *, positive: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ManualOrderError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number) or (positive and number <= 0):
        raise ManualOrderError(f"{name} must be a finite number greater than zero")
    return number


@dataclass(frozen=True)
class ManualOrderRequest:
    """What the user asked for. Market execution only (v1). Volumes and prices are taken
    exactly as given: the engine never rounds, moves or enlarges them."""

    side: str
    volume: float
    stop_loss: float
    take_profit: float | None

    def __post_init__(self) -> None:
        if self.side not in SIDES:
            raise ManualOrderError(f"side must be one of {', '.join(SIDES)}")
        object.__setattr__(self, "volume", _number("volume", self.volume))
        object.__setattr__(self, "stop_loss", _number("stop_loss", self.stop_loss))
        if self.take_profit is not None:
            object.__setattr__(self, "take_profit", _number("take_profit", self.take_profit))

    @classmethod
    def from_body(cls, body: Mapping[str, Any]) -> ManualOrderRequest:
        """From an API body. Unknown or missing fields are refused (no defaults)."""
        if not isinstance(body, Mapping):
            raise ManualOrderError("the order must be an object")
        allowed = {"side", "volume", "stop_loss", "take_profit"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise ManualOrderError(f"unknown order fields: {', '.join(unknown)}")
        missing = sorted({"side", "volume", "stop_loss"} - set(body))
        if missing:
            raise ManualOrderError(f"missing order fields: {', '.join(missing)}")
        side = body["side"]
        if not isinstance(side, str):
            raise ManualOrderError("side must be text")
        return cls(
            side=side.strip().lower(),
            volume=body["volume"],
            stop_loss=body["stop_loss"],
            take_profit=body.get("take_profit"),
        )

    def view(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DrawdownLimit:
    """M-1 (owner decision): the largest permitted fall from the reference equity, including
    the order's own worst-case loss. ``reference`` names the reference point the owner chose."""

    max_fraction: float
    reference: str

    def __post_init__(self) -> None:
        number = _number("max_fraction", self.max_fraction)
        if number >= 1:
            raise ManualOrderError("max_fraction must be below 1")
        if not isinstance(self.reference, str) or not self.reference.strip():
            raise ManualOrderError("reference must be named")


@dataclass(frozen=True)
class ManualOrderPolicy:
    """Owner decisions for manual orders. ``None`` = not decided: the dependent check blocks.

    M-4 (take-profit) is not a field: under the unchanged v9 policy a take-profit is required,
    because the mandatory ``costs`` area (net reward:risk >= 1:2) and the broker stops-level
    check both need one. Making it optional would be a policy change for the owner to decide.
    """

    drawdown: DrawdownLimit | None = None  # M-1 overall drawdown (from the overall reference)
    max_spread_points: Mapping[str, float] | None = None  # M-2, keyed by broker symbol
    max_deviation_points: int | None = None  # M-3
    confirmation_ttl_seconds: float | None = None  # M-5
    account_type_confirmed: bool | None = None  # M-6 (D14: Standard Cent confirmed by owner)
    # 2026-12-10 (Risk Engine programme). M-1 daily drawdown: the largest permitted fall from the
    # trading day's starting balance (00:00 SAST; realised P&L since then comes from broker
    # history), including open-position risk and the order's own worst case. ``None``: open.
    daily_drawdown: DrawdownLimit | None = None
    # M-6 expected account profile: the broker company, server, account type (MT5 trade mode)
    # and account currency the owner expects. The live account must match every recorded field
    # before a manual order can be approved. ``None``: not recorded (open).
    expected_account: Mapping[str, str] | None = None
    spreads: dict[str, float] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.max_spread_points is not None:
            spreads = {}
            for symbol, value in dict(self.max_spread_points).items():
                if not isinstance(symbol, str) or not symbol:
                    raise ManualOrderError("spread limits are keyed by broker symbol")
                spreads[symbol.upper()] = _number(f"max_spread_points[{symbol}]", value)
            object.__setattr__(self, "spreads", spreads)
        if self.max_deviation_points is not None and (
            isinstance(self.max_deviation_points, bool)
            or not isinstance(self.max_deviation_points, int)
            or not 0 <= self.max_deviation_points <= 1000
        ):
            raise ManualOrderError("max_deviation_points must be a whole number 0-1000")
        if self.confirmation_ttl_seconds is not None:
            ttl = _number("confirmation_ttl_seconds", self.confirmation_ttl_seconds)
            if ttl > 120:
                raise ManualOrderError("confirmation_ttl_seconds must be at most 120")
        if self.account_type_confirmed not in (None, True, False):
            raise ManualOrderError("account_type_confirmed must be true, false or undecided")
        if self.daily_drawdown is not None and not isinstance(self.daily_drawdown, DrawdownLimit):
            raise ManualOrderError("daily_drawdown must be a DrawdownLimit")
        if self.expected_account is not None:
            profile = dict(self.expected_account)
            unknown = sorted(set(profile) - set(ACCOUNT_PROFILE_FIELDS))
            if unknown:
                raise ManualOrderError(f"unknown account profile fields: {', '.join(unknown)}")
            missing = [k for k in ACCOUNT_PROFILE_FIELDS if not str(profile.get(k) or "").strip()]
            if missing:
                raise ManualOrderError(f"the account profile needs: {', '.join(missing)}")
            object.__setattr__(
                self,
                "expected_account",
                {k: str(profile[k]).strip() for k in ACCOUNT_PROFILE_FIELDS},
            )

    def view(self) -> dict[str, Any]:
        return {
            "drawdown": asdict(self.drawdown) if self.drawdown else None,
            "max_spread_points": dict(self.spreads) if self.max_spread_points is not None else None,
            "max_deviation_points": self.max_deviation_points,
            "confirmation_ttl_seconds": self.confirmation_ttl_seconds,
            "account_type_confirmed": self.account_type_confirmed,
            "daily_drawdown": asdict(self.daily_drawdown) if self.daily_drawdown else None,
            "expected_account": dict(self.expected_account) if self.expected_account else None,
            "take_profit_required": True,
        }


# Production: every owner decision open (never invented; see the decision register).
MANUAL_ORDER_POLICY = ManualOrderPolicy()

# The decision register (also in docs/plans/2026-12-09_MANUAL_TRADING_DECISION_REGISTER.md).
# ``field`` names the ManualOrderPolicy field; ``None`` means the decision is not represented
# by a policy field (handled elsewhere, as stated).
DECISIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "M-1",
        "field": "drawdown",
        "title": "Maximum daily and overall drawdown (thresholds, references, reset)",
        "blocks": "manual.drawdown, manual.daily_drawdown",
    },
    {
        "id": "M-2",
        "field": "max_spread_points",
        "title": "Maximum spread per instrument",
        "blocks": "manual.spread",
    },
    {
        "id": "M-3",
        "field": "max_deviation_points",
        "title": "Maximum accepted deviation (slippage) on market orders",
        "blocks": "manual.deviation",
    },
    {
        "id": "M-4",
        "field": None,
        "title": "Is a take-profit mandatory? (required under the unchanged v9 policy)",
        "blocks": "construction.take_profit (when absent)",
    },
    {
        "id": "M-5",
        "field": "confirmation_ttl_seconds",
        "title": "Confirmation expiry",
        "blocks": "manual.confirmation_expiry",
    },
    {
        "id": "M-6",
        "field": "account_type_confirmed",
        "title": "D14: account type confirmed as Standard Cent, and the expected account profile",
        "blocks": "manual.account_type, manual.account_identity",
    },
    {
        "id": "M-7",
        "field": None,
        "title": "Approve cost evidence (commission, slippage, holding assumption)",
        "blocks": "costs (existing v9 area; COST_TERMS stays empty until approved)",
    },
)


def open_decisions(policy: ManualOrderPolicy) -> list[str]:
    """Ids of the decisions this policy leaves open (M-4 and M-7 are reported elsewhere)."""
    out = []
    for item in DECISIONS:
        name = item["field"]
        if name is None:
            continue
        value = getattr(policy, name)
        if value is None or (name == "account_type_confirmed" and value is not True):
            out.append(item["id"])
        elif name == "drawdown" and policy.daily_drawdown is None:
            out.append(item["id"])
        elif name == "account_type_confirmed" and policy.expected_account is None:
            out.append(item["id"])
    return out
