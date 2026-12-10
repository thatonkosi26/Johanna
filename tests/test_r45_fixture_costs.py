"""The R-Phase 4/5 cost fixture uses only supported, valid synthetic test data.

The cost module proposes holding-period values for H1, H4 and D1 only. Phase 7 made M15 a
*supported* holding timeframe (justified requirement change: M15 is the only DECISION ELIGIBLE
timeframe, so an M15 negative swap must be establishable once an M15 value is approved); no M15
value is proposed or invented -- the fixture still carries none, so an M15 proposal is approved
only where no holding assumption is needed.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from r45_fixtures import AT, costs

from johanna.risk.cost_evidence import TIMEFRAMES, CostTerms, HoldingAssumption


def _holding(timeframe: str, **kw) -> HoldingAssumption:
    when = datetime(2026, 11, 1, tzinfo=UTC)
    fields = {
        "timeframe": timeframe,
        "max_hours": 1.0,
        "rationale": "test",
        "status": "APPROVED",
        "effective_utc": when,
        "policy_version": "test",
        "approved_at_utc": when,
    }
    fields.update(kw)
    return HoldingAssumption(**fields)


def test_the_fixture_terms_are_valid_and_carry_no_m15_holding() -> None:
    terms = costs(AT)
    assert isinstance(terms, CostTerms)
    assert "M15" not in terms.holding
    assert set(terms.holding) <= set(TIMEFRAMES)


@pytest.mark.parametrize("timeframe", ["M5", "M30", "W1", ""])
def test_an_unsupported_holding_timeframe_is_rejected(timeframe) -> None:
    with pytest.raises(ValueError, match="timeframe must be one of"):
        _holding(timeframe)


@pytest.mark.parametrize("hours", [0, -1, 1e9, float("nan"), True])
def test_an_invalid_holding_duration_is_rejected(hours) -> None:
    with pytest.raises(ValueError, match="max_hours"):
        _holding("H1", max_hours=hours)


def test_a_supported_holding_assumption_is_accepted() -> None:
    assert _holding("H1").timeframe == "H1"


def test_m15_is_a_supported_holding_timeframe_without_a_proposed_value() -> None:
    # Phase 7: M15 validates like any supported timeframe, but nothing proposes a value for it
    from johanna.risk.cost_evidence import HOLDING_PROPOSALS  # noqa: PLC0415

    assert _holding("M15").timeframe == "M15" and "M15" in TIMEFRAMES
    assert "M15" not in HOLDING_PROPOSALS
