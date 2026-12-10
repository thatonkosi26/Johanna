"""P6.2b.10: swap rollovers around the daily rollover boundary, at pinned evaluation instants.

The H-2 swap window is [evaluated_at, max(entry expiry, evaluated_at) + max holding], where the
entry expiry is the next candle close. These tests pin the evaluation instant (through the
existing clock parameters, never by patching the global clock) so the conservative boundary
behaviour is verified at fixed times instead of depending on when the suite runs.

Rollover: 17:00 New York (and the alternative 22:00 London reading; the larger count is used),
i.e. 22:00 UTC in November 2026 and 21:00 UTC in July 2026. Long swap -5.7 USC per lot per
rollover (synthetic fake rate); BUY stop distance 366 USC per lot; commission 20 USC per lot.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from risk_fixtures import INTRADAY_HOURS, evidence_time
from test_risk_corrections import run, terms
from test_risk_safeguards import rich

from johanna.risk.cost_evidence import holding_window, rollover_charges
from johanna.risk.risk_engine import APPROVED, REJECTED

WEDNESDAY = 2  # the fake broker's triple-swap day


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def swap_at(moment: datetime, holding: int = 0, commission: float = 20.0) -> dict:
    result = run(
        rich(at=moment),
        costs=terms(commission=commission, holding=holding, when=evidence_time(moment)),
        at=moment,
    )
    return result


@pytest.mark.parametrize(
    ("moment", "units", "why"),
    [
        (at(2026, 11, 17, 20, 59, 30), 0, "expiry 21:00, before the 22:00 rollover"),
        (at(2026, 11, 17, 21, 0, 30), 1, "expiry 22:00: the rollover falls inside entry validity"),
        (at(2026, 11, 17, 21, 59, 30), 1, "seconds before the rollover"),
        (at(2026, 11, 17, 22, 0, 0), 1, "exactly at the rollover: the window start is inclusive"),
        (at(2026, 11, 17, 22, 0, 30), 0, "just after: next rollover is Wednesday 22:00"),
        (at(2026, 11, 18, 21, 30, 0), 3, "Wednesday rollover is triple"),
        (at(2026, 7, 14, 20, 30, 0), 1, "summer: rollover at 21:00 UTC"),
        (at(2026, 7, 14, 21, 30, 0), 0, "summer: just after the 21:00 UTC rollover"),
    ],
)
def test_intraday_swap_counts_every_rollover_before_the_proposal_expires(
    moment, units, why
) -> None:
    result = swap_at(moment)
    swap = result["costs"]["swap"]
    assert swap["status"] == "established", why
    assert swap["charge_units"] == units, why
    assert swap["cost_per_lot"] == pytest.approx(5.7 * units), why
    lpl = result["sizing"]["loss_per_lot"]
    assert lpl["swap"] == pytest.approx(5.7 * units), why
    assert lpl["total"] == pytest.approx(366.0 + 20.0 + 5.7 * units), why  # spread inside 366


def test_a_rollover_inside_entry_validity_is_a_cost_and_can_reject_on_net_reward_risk() -> None:
    before = swap_at(at(2026, 11, 17, 20, 59, 30))  # no rollover: 500 / 386
    inside = swap_at(at(2026, 11, 17, 21, 30, 0))  # one rollover: 500 / 391.7
    assert before["sizing"]["volume"] == 1.29 and before["status"] == APPROVED
    # the same setup one rollover later: smaller volume, and the extra swap takes the net
    # reward:risk below the 1:2 minimum, so Phase 4 rejects it (conservative, fail-closed)
    assert inside["sizing"]["volume"] == 1.27
    assert inside["sizing"]["estimated_loss"] <= inside["sizing"]["risk_budget"]
    assert inside["status"] == REJECTED
    assert [r["id"] for r in inside["rejection_reasons"]] == ["net_reward_risk"]
    assert inside["net_reward_risk"]["value"] < 2.0 <= before["net_reward_risk"]["value"]
    assert inside["costs"]["swap"]["entry_valid_until_utc"] == "2026-11-17T22:00:00Z"


@pytest.mark.parametrize(
    ("moment", "units", "why"),
    [
        (at(2026, 11, 20, 21, 30, 0), 1, "Friday rollover"),
        (at(2026, 11, 20, 22, 0, 30), 0, "after Friday's rollover: none until Monday"),
        (at(2026, 11, 21, 12, 0, 0), 0, "Saturday: no rollover"),
        (at(2026, 11, 22, 21, 30, 0), 0, "Sunday 22:00 is not a rollover"),
    ],
)
def test_h2_window_around_friday_and_the_weekend(moment, units, why) -> None:
    # at these times the full engine already fails closed (broker clock not verifiable against
    # live ticks), so the production window and schedule functions are checked directly
    expiry = moment.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    start, end = holding_window(moment, expiry, INTRADAY_HOURS)
    assert rollover_charges(start, end, WEDNESDAY)["units"] == units, why


@pytest.mark.parametrize(
    ("moment", "units"),
    [
        (at(2026, 11, 18, 12, 0, 30), 7),  # PINNED_AT: Wed x3, Thu, Fri, Mon, Tue
        (at(2026, 11, 17, 22, 0, 30), 7),  # just after Tuesday's rollover
        # before Tuesday's rollover, expiring at it: both Tuesdays fall inside the window
        (at(2026, 11, 17, 21, 30, 0), 8),
    ],
)
def test_a_full_week_holding_counts_the_window_edges_conservatively(moment, units) -> None:
    swap = swap_at(moment, holding=7, commission=0.0)["costs"]["swap"]
    assert swap["charge_units"] == units
    assert swap["cost_per_lot"] == pytest.approx(5.7 * units)
    assert swap["holding"]["max_hours"] == 168.0


def test_pinned_results_do_not_depend_on_the_real_clock() -> None:
    first = swap_at(at(2026, 11, 17, 21, 30, 0))
    second = swap_at(at(2026, 11, 17, 21, 30, 0))
    keys = ("charge_units", "cost_per_lot", "entry_valid_until_utc", "rollovers")
    assert {k: first["costs"]["swap"][k] for k in keys} == {
        k: second["costs"]["swap"][k] for k in keys
    }
    assert first["sizing"] == second["sizing"]
