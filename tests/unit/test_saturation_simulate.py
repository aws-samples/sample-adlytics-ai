# SPDX-License-Identifier: MIT-0
"""The one-campaign spend-change simulation.

An unclipped change would extrapolate past observed spend; a horizon total built by adding weekly
ranges would invent a range; a withheld curve that still projected would publish an unsupported
figure.
"""

from __future__ import annotations

from array import array
from dataclasses import replace
from decimal import Decimal
from typing import cast

import pytest
from saturation_support import policy, stepped_series

from domain.saturation.fit import fit_campaign
from domain.saturation.policy import SimulationRefusal, WithheldReason
from domain.saturation.simulate import (
    SIMULATION_GRAIN,
    ChangeDirection,
    MoveRecords,
    MoveSide,
    SpendChangeRefusal,
    SpendChangeRequest,
    SpendChangeResult,
    SpendMoveRequest,
    SpendMoveResult,
    simulate,
    simulate_move,
)
from domain.saturation.store import StoredCurve

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

POLICY = policy()
_FITTED = fit_campaign(stepped_series(), POLICY)
assert isinstance(_FITTED, StoredCurve)
CURVE: StoredCurve = _FITTED
S0 = cast("float", CURVE.evidence.reference_spend)
LOW = cast("float", CURVE.evidence.fitted_spend_min)
HIGH = cast("float", CURVE.evidence.fitted_spend_max)


def _request(direction: ChangeDirection, amount: str, horizon: int = 4) -> SpendChangeRequest:
    return SpendChangeRequest(direction, Decimal(amount), horizon, POLICY.simulation)


def _result(request: SpendChangeRequest, curve: StoredCurve = CURVE) -> SpendChangeResult:
    result = simulate(request, curve, POLICY)
    assert isinstance(result, SpendChangeResult), result
    return result


def test_an_add_inside_the_fitted_range_is_fully_projected_for_each_week() -> None:
    result = _result(_request(ChangeDirection.ADD, "100"))
    assert (result.reference_spend, result.new_spend) == (S0, S0 + 100)
    assert [week.week_index for week in result.weeks] == [1, 2, 3, 4]
    assert [(w.spend_change, w.not_projected) for w in result.weeks] == [
        (pytest.approx(100.0), 0.0)
    ] * 4
    assert len({week.sales_change for week in result.weeks}) == 1
    assert result.weeks[0].sales_change.p50 > 0
    assert result.horizon_total.spend_change == pytest.approx(400.0)
    assert (result.currency, SIMULATION_GRAIN) == ("USD", ("campaign", "horizon_week"))


def test_an_add_past_the_highest_fitted_week_projects_only_up_to_it() -> None:
    result = _result(_request(ChangeDirection.ADD, "5000", horizon=8))
    assert result.new_spend == HIGH
    week = result.weeks[0]
    assert week.spend_change == pytest.approx(HIGH - S0)
    assert week.not_projected == pytest.approx(5000 - (HIGH - S0))
    assert len(result.weeks) == 8
    assert result.horizon_total.not_projected == pytest.approx(8 * week.not_projected)


def test_a_cut_below_the_lowest_fitted_week_projects_only_down_to_it() -> None:
    result = _result(_request(ChangeDirection.CUT, "5000"))
    assert result.new_spend == LOW
    assert result.weeks[0].spend_change == pytest.approx(LOW - S0)
    assert result.weeks[0].not_projected == pytest.approx(5000 - (S0 - LOW))
    assert result.weeks[0].sales_change.p50 < 0
    # The curve flattens, so cutting spend raises average ROAS.
    assert result.roas_new.p50 > result.roas_current.p50


def test_an_add_at_the_highest_fitted_week_is_outside_the_fitted_range() -> None:
    at_top = replace(CURVE, evidence=replace(CURVE.evidence, reference_spend=HIGH))
    refusal = simulate(_request(ChangeDirection.ADD, "10"), at_top, POLICY)
    assert refusal == SpendChangeRefusal(
        SimulationRefusal.OUTSIDE_FITTED_RANGE,
        POLICY.refusal(SimulationRefusal.OUTSIDE_FITTED_RANGE).text,
        None,
    )


def test_a_withheld_campaign_is_refused_with_its_reason_and_next_step() -> None:
    withheld = fit_campaign(stepped_series(b=1.0), POLICY)
    refusal = simulate(_request(ChangeDirection.ADD, "10"), withheld, POLICY)
    text = POLICY.reason(WithheldReason.NO_BETTER_THAN_STRAIGHT_LINE)
    assert refusal == SpendChangeRefusal(
        WithheldReason.NO_BETTER_THAN_STRAIGHT_LINE, text.text, text.next_step
    )


@pytest.mark.parametrize("horizon", [4, 8])
def test_with_no_residual_swing_the_horizon_total_is_the_horizon_times_one_week(
    horizon: int,
) -> None:
    """Weekly ranges don't add in general; with zero residuals every week is identical."""
    still = replace(CURVE, residuals=array("d", [0.0] * len(CURVE.residuals)))
    result = _result(_request(ChangeDirection.ADD, "50", horizon), still)
    week, total = result.weeks[0].sales_change, result.horizon_total.sales_change
    assert (total.p10, total.p50, total.p90) == (
        horizon * week.p10,
        horizon * week.p50,
        horizon * week.p90,
    )


def test_with_residual_swings_the_horizon_range_is_narrower_than_summed_weekly_ranges() -> None:
    result = _result(_request(ChangeDirection.ADD, "100", 8))
    week, total = result.weeks[0].sales_change, result.horizon_total.sales_change
    assert total.p90 - total.p10 < 8 * (week.p90 - week.p10)


def test_the_same_request_projects_the_same_figures() -> None:
    request = _request(ChangeDirection.CUT, "75.25", 8)
    assert simulate(request, CURVE, POLICY) == simulate(request, CURVE, POLICY)


@pytest.mark.parametrize(
    ("amount", "horizon"),
    [("0", 4), ("-5", 4), ("1.005", 4), ("1000000000.01", 4), ("10", 6), ("NaN", 4), ("10", True)],
)
def test_an_invalid_amount_or_horizon_is_refused_at_the_request(amount: str, horizon: int) -> None:
    with pytest.raises(ValueError):
        SpendChangeRequest(ChangeDirection.ADD, Decimal(amount), horizon, POLICY.simulation)


def _grouped(campaign: str, seed: int, group: int | None) -> StoredCurve:
    fitted = fit_campaign(stepped_series(campaign=campaign, seed=seed), POLICY)
    assert isinstance(fitted, StoredCurve)
    return replace(fitted, evidence=replace(fitted.evidence, overlap_group=group))


SOURCE = _grouped("campaign:a", 7, 0)
"""Reference spend 800.98 in a fitted range of 589.86-1522.07: it can fall 211.12 a week."""
TARGET = _grouped("campaign:b", 3, 1)
"""Reference spend 801.44 in a fitted range of 593.90-1525.02: it can rise 723.58 a week."""


def _move(amount: str, horizon: int = 4) -> SpendMoveRequest:
    return SpendMoveRequest(Decimal(amount), horizon, POLICY.simulation)


def _moved(request: SpendMoveRequest, source: StoredCurve = SOURCE) -> SpendMoveResult:
    result = simulate_move(request, MoveRecords(source, TARGET), POLICY)
    assert isinstance(result, SpendMoveResult), result
    return result


def test_a_move_inside_both_ranges_cuts_one_campaign_and_adds_the_same_to_the_other() -> None:
    result = _moved(_move("100.50"))
    assert (result.weekly_amount, result.moved, result.not_projected) == (100.5, 100.5, 0.0)
    assert (result.currency, result.horizon_weeks) == ("USD", 4)
    # Each line is exactly the one-campaign change of the amount moved.
    assert result.cut == _result(_request(ChangeDirection.CUT, "100.50"), SOURCE)
    assert result.add == _result(_request(ChangeDirection.ADD, "100.50"), TARGET)
    assert result.net_spend_change == pytest.approx(0.0, abs=1e-9)
    assert result.horizon_net_spend_change == pytest.approx(0.0, abs=1e-9)


def test_a_move_past_what_the_source_can_cut_moves_only_that_and_states_the_rest() -> None:
    result = _moved(_move("500", 8))
    assert (result.moved, result.not_projected) == (211.12, 288.88)
    assert result.cut.new_spend == 589.86
    assert result.add.new_spend == pytest.approx(801.44 + 211.12)
    assert len(result.cut.weeks) == len(result.add.weeks) == 8


def test_a_move_past_what_the_target_can_add_moves_only_that() -> None:
    high_source = replace(SOURCE, evidence=replace(SOURCE.evidence, reference_spend=1522.07))
    result = _moved(_move("1000"), high_source)
    assert (result.moved, result.not_projected) == (723.58, 276.42)
    assert result.add.new_spend == 1525.02


def test_a_move_from_the_lowest_fitted_week_is_outside_the_fitted_range() -> None:
    at_bottom = replace(SOURCE, evidence=replace(SOURCE.evidence, reference_spend=589.86))
    refusal = simulate_move(_move("10"), MoveRecords(at_bottom, TARGET), POLICY)
    assert isinstance(refusal, SpendChangeRefusal)
    assert refusal.code is SimulationRefusal.OUTSIDE_FITTED_RANGE


@pytest.mark.parametrize(
    ("source_group", "target_group", "refused"),
    [
        (2, 2, SimulationRefusal.PRODUCTS_OVERLAP),
        (None, 1, SimulationRefusal.OVERLAP_UNVERIFIED),
        (0, None, SimulationRefusal.OVERLAP_UNVERIFIED),
    ],
    ids=["same-group", "source-unread", "target-unread"],
)
def test_a_move_without_evidence_of_disjoint_products_is_refused(
    source_group: int | None, target_group: int | None, refused: SimulationRefusal
) -> None:
    records = MoveRecords(
        replace(SOURCE, evidence=replace(SOURCE.evidence, overlap_group=source_group)),
        replace(TARGET, evidence=replace(TARGET.evidence, overlap_group=target_group)),
    )
    refusal = simulate_move(_move("10"), records, POLICY)
    assert refusal == SpendChangeRefusal(refused, POLICY.refusal(refused).text, None)
    assert "on its own can't stand in" in POLICY.refusal(refused).text


def test_a_move_between_marketplaces_is_refused_before_the_products_check() -> None:
    other = replace(TARGET, evidence=replace(TARGET.evidence, marketplace="UK", overlap_group=0))
    refusal = simulate_move(_move("10"), MoveRecords(SOURCE, other), POLICY)
    assert isinstance(refusal, SpendChangeRefusal)
    assert refusal.code is SimulationRefusal.DIFFERENT_MARKETPLACE


@pytest.mark.parametrize(
    ("source_changes", "target_changes"),
    [
        pytest.param({"marketplace": "UK"}, {}, id="source_marketplace_first"),
        pytest.param({}, {"marketplace": "UK"}, id="target_marketplace_first"),
        pytest.param({"currency": "GBP"}, {}, id="source_currency_first"),
        pytest.param({}, {"currency": "GBP"}, id="target_currency_first"),
    ],
)
def test_a_move_never_combines_two_marketplaces_or_currencies_in_either_order(
    source_changes: dict[str, str], target_changes: dict[str, str]
) -> None:
    """Moving spend between currencies would net two money amounts of different units."""
    assert isinstance(
        simulate_move(_move("10"), MoveRecords(SOURCE, TARGET), POLICY), SpendMoveResult
    )
    records = MoveRecords(
        replace(SOURCE, evidence=replace(SOURCE.evidence, **source_changes)),
        replace(TARGET, evidence=replace(TARGET.evidence, **target_changes)),
    )
    refusal = simulate_move(_move("10"), records, POLICY)
    assert isinstance(refusal, SpendChangeRefusal)
    assert refusal.code is SimulationRefusal.DIFFERENT_MARKETPLACE


def test_a_withheld_campaign_refuses_the_move_and_names_its_side() -> None:
    withheld = fit_campaign(stepped_series(b=1.0, campaign="campaign:c"), POLICY)
    refusal = simulate_move(_move("10"), MoveRecords(SOURCE, withheld), POLICY)
    text = POLICY.reason(WithheldReason.NO_BETTER_THAN_STRAIGHT_LINE)
    assert refusal == SpendChangeRefusal(
        WithheldReason.NO_BETTER_THAN_STRAIGHT_LINE, text.text, text.next_step, MoveSide.TO
    )


def test_a_move_names_two_campaigns_of_one_span() -> None:
    with pytest.raises(ValueError, match="two different campaigns"):
        MoveRecords(SOURCE, SOURCE)
