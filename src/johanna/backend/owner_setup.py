"""Owner setup gate (2026-12-10, owner request): an administrator must settle M-1 to M-7 before
using the rest of the platform.

The backend decides whether setup is complete; the browser only follows that answer. Complete
means:

* the manual-order risk policy leaves no decision open (M-1, M-2, M-3, M-5, M-6; M-4 is the v9
  rule and needs no setting), and
* the cost registry holds an APPROVED (not expired, not withdrawn) commission record and an
  APPROVED slippage record (M-7). An approval lapses after 30 days, so the gate comes back by
  itself when one expires.

Anything that cannot be read counts as not complete (fail closed). The gate is a navigation
step for administrators: it changes no setting, approves nothing and does not relax any check.
The Risk Engine refuses manual orders while any decision is open, with or without this gate.
"""

from __future__ import annotations

import logging
from typing import Any

LOGGER = logging.getLogger("johanna.owner_setup")

POLICY_ITEMS = (
    ("M-1", "Daily and overall drawdown limits"),
    ("M-2", "Maximum spread per instrument"),
    ("M-3", "Maximum slippage (deviation)"),
    ("M-5", "Confirmation time limit"),
    ("M-6", "Account confirmation"),
)
COST_ITEMS = (
    ("M-7a", "commission", "Commission approval"),
    ("M-7b", "slippage", "Slippage approval"),
)
POLICY_PAGE = "risk-policy"
COST_PAGE = "evidence"
SETUP_PAGE = "owner-decisions"
# Pages an administrator can open while setup is incomplete (plus sign-out and the emergency
# stop, which are not pages).
ALLOWED_PAGES = (SETUP_PAGE, POLICY_PAGE, COST_PAGE)


# Suggested starting values (owner requests 2026-12-10: "use default values which I can then
# change" and "there should be default values already set"). Applied only to EMPTY policy
# fields, only when the owner asks, as an audited version that stays editable. Points: 10 points
# = 1 pip on these instruments. Kept identical to web/admin/risk_policy.js SUGGESTED_DEFAULTS.
SUGGESTED_POLICY = {
    "daily_drawdown_pct": 3,
    "overall_drawdown_pct": 10,
    "overall_reference": "high_water_mark",
    "max_spread_points": {"EURUSDc": 20, "GBPUSDc": 25, "USDJPYc": 25},
    "max_deviation_points": 10,
    "confirmation_ttl_seconds": 60,
}
SUGGESTED_REASON = "Suggested setup values accepted by the owner (editable at any time)"


def suggested_policy(current: dict[str, Any] | None, live_account: dict[str, Any] | None):
    """The next policy version: the saved values kept, each empty one given its suggestion, and
    the account confirmed from the connected MT5 account when one is given. Never overwrites a
    value the owner set."""
    policy = dict(current or {})
    for key, value in SUGGESTED_POLICY.items():
        if key == "max_spread_points":
            spreads = dict(policy.get(key) or {})
            for symbol, points in value.items():
                spreads.setdefault(symbol, points)
            policy[key] = spreads
        elif policy.get(key) is None:
            policy[key] = value
    if live_account and policy.get("account_type_confirmed") is not True:
        policy["expected_account"] = dict(live_account)
        policy["account_type_confirmed"] = True
    return policy


class OwnerSetupService:
    def __init__(self, risk_policy: Any, costs: Any, *, required: bool = True) -> None:
        self._policy = risk_policy
        self._costs = costs
        self.required = bool(required)

    def status(self) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        problems: list[str] = []
        try:
            # The saved policy only: no MT5 account read (the gate is checked on every page).
            open_ids = set(self._policy.open_decisions())
        except Exception:  # noqa: BLE001 - unreadable policy: every policy item stays open
            LOGGER.exception("owner setup: the risk policy could not be read")
            problems.append("The risk policy could not be read.")
            open_ids = {item_id for item_id, _ in POLICY_ITEMS}
        for item_id, title in POLICY_ITEMS:
            items.append(_item(item_id, title, item_id not in open_ids, POLICY_PAGE))
        try:
            view = self._costs.approval_states()
            records = view.get("records") or []
            if view.get("registry_status") == "unavailable":
                problems.append("The cost registry is not available.")
            approved = {r.get("kind") for r in records if r.get("effective_state") == "APPROVED"}
        except Exception:  # noqa: BLE001 - unreadable registry: no cost item is approved
            LOGGER.exception("owner setup: the cost registry could not be read")
            problems.append("The cost registry could not be read.")
            approved = set()
        for item_id, kind, title in COST_ITEMS:
            items.append(_item(item_id, title, kind in approved, COST_PAGE))
        missing = [item["id"] for item in items if not item["done"]]
        complete = not missing
        return {
            "required": self.required,
            "complete": complete,
            # The browser holds the administrator on the setup pages only when this is true.
            "blocking": self.required and not complete,
            "items": items,
            "missing": missing,
            "problems": problems,
            "allowed_pages": list(ALLOWED_PAGES),
            "setup_page": SETUP_PAGE,
        }


def _item(item_id: str, title: str, done: bool, page: str) -> dict[str, Any]:
    return {"id": item_id, "title": title, "done": bool(done), "page": page}


__all__ = ["ALLOWED_PAGES", "OwnerSetupService"]
