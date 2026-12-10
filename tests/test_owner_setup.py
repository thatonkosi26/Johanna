"""Owner setup gate status (2026-12-10): complete only when M-1 to M-7 are settled; fail closed."""

from __future__ import annotations

import pytest

from johanna.backend.owner_setup import ALLOWED_PAGES, OwnerSetupService
from johanna.infrastructure.config import AppConfig, ConfigurationError


class _Policy:
    def __init__(self, open_ids=(), fail=False):
        self.open_ids, self.fail = list(open_ids), fail

    def open_decisions(self):
        if self.fail:
            raise RuntimeError("policy store unreadable")
        return self.open_ids


class _Costs:
    def __init__(self, states=None, status="ok", fail=False):
        self.states, self.status, self.fail = states or {}, status, fail

    def approval_states(self):
        if self.fail:
            raise RuntimeError("registry unreadable")
        return {
            "registry_status": self.status,
            "records": [{"kind": k, "effective_state": s} for k, s in self.states.items()],
        }


APPROVED = {"commission": "APPROVED", "slippage": "APPROVED"}
ALL = ["M-1", "M-2", "M-3", "M-5", "M-6", "M-7a", "M-7b"]


def test_nothing_settled_lists_every_item_and_blocks() -> None:
    status = OwnerSetupService(_Policy(["M-1", "M-2", "M-3", "M-5", "M-6"]), _Costs()).status()
    assert status["blocking"] is True and status["complete"] is False
    assert status["missing"] == ALL
    assert [i["id"] for i in status["items"]] == ALL
    assert {i["page"] for i in status["items"]} == {"risk-policy", "evidence"}
    assert tuple(status["allowed_pages"]) == ALLOWED_PAGES


def test_complete_only_with_an_empty_policy_and_both_cost_approvals() -> None:
    status = OwnerSetupService(_Policy([]), _Costs(APPROVED)).status()
    assert status == {**status, "complete": True, "blocking": False, "missing": []}


@pytest.mark.parametrize("state", ["RECORDED", "EXPIRED", "REJECTED", "INVALIDATED", "SUPERSEDED"])
def test_a_cost_record_that_is_not_currently_approved_keeps_the_gate(state) -> None:
    status = OwnerSetupService(
        _Policy([]), _Costs({"commission": "APPROVED", "slippage": state})
    ).status()
    assert status["blocking"] is True and status["missing"] == ["M-7b"]


def test_one_open_policy_decision_keeps_the_gate() -> None:
    status = OwnerSetupService(_Policy(["M-6"]), _Costs(APPROVED)).status()
    assert status["missing"] == ["M-6"] and status["blocking"] is True


def test_unreadable_sources_fail_closed() -> None:
    status = OwnerSetupService(_Policy(fail=True), _Costs(fail=True)).status()
    assert status["missing"] == ALL and status["blocking"] is True
    assert len(status["problems"]) == 2
    unavailable = OwnerSetupService(_Policy([]), _Costs(APPROVED, status="unavailable")).status()
    assert unavailable["problems"] == ["The cost registry is not available."]


def test_the_gate_can_be_turned_off_but_still_reports_what_is_open() -> None:
    status = OwnerSetupService(_Policy(["M-1"]), _Costs(), required=False).status()
    assert status["required"] is False and status["blocking"] is False
    assert status["complete"] is False and "M-1" in status["missing"]


def test_the_gate_is_on_by_default_and_validated_in_configuration(tmp_path) -> None:
    assert AppConfig.load(environ={}).auth.require_owner_setup is True
    path = tmp_path / "johanna.toml"
    path.write_text("[auth]\nrequire_owner_setup = false\n", encoding="utf-8")
    assert AppConfig.load(path, environ={}).auth.require_owner_setup is False
    path.write_text('[auth]\nrequire_owner_setup = "no"\n', encoding="utf-8")
    with pytest.raises(ConfigurationError, match="require_owner_setup"):
        AppConfig.load(path, environ={})


# ------------------------------------------------------------------ suggested settings
def test_suggestions_fill_only_empty_values_and_confirm_only_a_given_account() -> None:
    from johanna.backend.owner_setup import SUGGESTED_POLICY, suggested_policy

    empty = suggested_policy(None, None)
    assert {k: empty[k] for k in SUGGESTED_POLICY} == SUGGESTED_POLICY
    assert "account_type_confirmed" not in empty  # no account given: M-6 stays open
    mine = suggested_policy({"daily_drawdown_pct": 1.5, "max_spread_points": {"EURUSDc": 12}}, None)
    assert mine["daily_drawdown_pct"] == 1.5  # the owner's value is kept
    assert mine["max_spread_points"] == {"EURUSDc": 12, "GBPUSDc": 25, "USDJPYc": 25}
    account = {"company": "Broker", "server": "S", "account_type": "Standard Cent",
               "currency": "USC"}  # fmt: skip
    confirmed = suggested_policy(None, account)
    assert confirmed["account_type_confirmed"] is True
    assert confirmed["expected_account"] == account
