# SPDX-License-Identifier: MIT-0
"""Project a cut or an add in one campaign's weekly spend from its stored curve (ADR-164).

The change starts at the reference spend `s0` and is clipped to the fitted spend range: the
part past it is stated as not projected, never extrapolated, and a cut below the lowest fitted
week isn't projected either. With no carryover modelled, every week of the horizon shows the
same one-week projection; the horizon total sums one independent residual pair per week, so its
range is not the sum of the weekly ranges. Ranges are predictive: per stored draw
`a_d (s1^b_d e^r1 - s0^b_d e^r2)` with residual pairs from the `simulate` stream.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from domain.saturation.fit import SIMULATE_STREAM, DrawSubject
from domain.saturation.policy import SimulationRefusal, WithheldReason
from domain.saturation.readout import Band, band
from domain.saturation.store import Withheld

if TYPE_CHECKING:  # pragma: no cover
    from domain.saturation.policy import SimulationPolicy, SpendResponsePolicy
    from domain.saturation.store import SpendResponseRecord, StoredCurve

SIMULATION_GRAIN: Final = ("campaign", "horizon_week")
_CENTS: Final = -2


class ChangeDirection(StrEnum):
    """Which way one campaign's weekly spend changes."""

    CUT = "cut"
    ADD = "add"


@dataclass(frozen=True, slots=True)
class SpendChangeRequest:
    """A change in one campaign's delivered weekly spend over a declared horizon."""

    direction: ChangeDirection
    weekly_amount: Decimal
    horizon_weeks: int
    limits: SimulationPolicy

    def __post_init__(self) -> None:
        amount = self.weekly_amount
        if not amount.is_finite():
            raise ValueError("a weekly amount is a finite decimal.")
        exponent = amount.as_tuple().exponent
        if not isinstance(exponent, int) or exponent < _CENTS:
            raise ValueError("a weekly amount has at most two decimal places.")
        if not Decimal(0) < amount <= self.limits.max_weekly_amount:
            raise ValueError("a weekly amount is positive and within the declared maximum.")
        if isinstance(self.horizon_weeks, bool) or self.horizon_weeks not in (
            self.limits.horizons_weeks
        ):
            raise ValueError("a horizon is one of the declared horizons.")


@dataclass(frozen=True, slots=True)
class SpendChangeRefusal:
    """Why a change isn't projected: a withheld curve's reason, or a simulation refusal."""

    code: WithheldReason | SimulationRefusal
    text: str
    next_step: str | None


@dataclass(frozen=True, slots=True)
class WeekProjection:
    """One horizon week: the spend change, the amount not projected, the sales change range."""

    week_index: int
    spend_change: float
    not_projected: float
    sales_change: Band


@dataclass(frozen=True, slots=True)
class HorizonTotal:
    """The whole horizon: spend change, amount not projected and the sales change range."""

    spend_change: float
    not_projected: float
    sales_change: Band


@dataclass(frozen=True, slots=True)
class SpendChangeResult:
    """A projected change: weekly entries 1..H in order, the horizon total and ROAS before/after.

    Currency figures are in `currency`, per week at grain `SIMULATION_GRAIN`; ROAS figures are
    ratios. Every figure is attributed, not incremental, and a projection.
    """

    campaign: str
    marketplace: str
    currency: str
    direction: ChangeDirection
    horizon_weeks: int
    reference_spend: float
    new_spend: float
    weeks: tuple[WeekProjection, ...]
    horizon_total: HorizonTotal
    roas_current: Band
    roas_new: Band

    def __post_init__(self) -> None:
        if tuple(week.week_index for week in self.weeks) != tuple(range(1, self.horizon_weeks + 1)):
            raise ValueError("a change holds exactly its horizon's weeks, in order.")


def _roas(curve: StoredCurve, spend: float, policy: SpendResponsePolicy) -> Band:
    """Average ROAS `a_d s^(b_d - 1)` at a weekly spend, over the stored draws."""
    return band(
        [
            math.exp(ln_a) * spend ** (b - 1)
            for ln_a, b in zip(curve.draws_ln_a, curve.draws_b, strict=True)
        ],
        policy,
    )


def simulate(
    request: SpendChangeRequest, record: SpendResponseRecord, policy: SpendResponsePolicy
) -> SpendChangeResult | SpendChangeRefusal:
    """Project the change on the record's curve, or refuse it with server text."""
    if isinstance(record, Withheld):
        text = policy.reason(record.reason)
        return SpendChangeRefusal(record.reason, text.text, text.next_step)
    evidence = record.evidence
    s0, low, high = evidence.reference_spend, evidence.fitted_spend_min, evidence.fitted_spend_max
    currency = evidence.currency
    if s0 is None or low is None or high is None or currency is None:  # pragma: no cover
        raise AssertionError("a published curve states its spend range and currency.")
    amount = float(request.weekly_amount)
    unclipped = s0 - amount if request.direction is ChangeDirection.CUT else s0 + amount
    s1 = min(high, max(low, unclipped))
    change = s1 - s0
    if change == 0:
        refusal = SimulationRefusal.OUTSIDE_FITTED_RANGE
        return SpendChangeRefusal(refusal, policy.refusal(refusal).text, None)
    not_projected = abs(unclipped - s1)
    horizon = request.horizon_weeks
    subject = DrawSubject(policy.fit.seed, evidence.campaign, evidence.span)
    residuals, r = record.residuals, len(record.residuals)
    weekly: list[float] = []
    totals: list[float] = []
    for draw, (ln_a, b) in enumerate(zip(record.draws_ln_a, record.draws_b, strict=True)):
        drawn = subject.positions(SIMULATE_STREAM, draw, 2 * horizon)
        a, up, down = math.exp(ln_a), s1**b, s0**b
        pairs = [
            a
            * (
                up * math.exp(residuals[drawn[2 * j] % r])
                - down * math.exp(residuals[drawn[2 * j + 1] % r])
            )
            for j in range(horizon)
        ]
        weekly.append(pairs[0])
        totals.append(math.fsum(pairs))
    week_band = band(weekly, policy)
    return SpendChangeResult(
        evidence.campaign,
        evidence.marketplace,
        currency,
        request.direction,
        horizon,
        s0,
        s1,
        tuple(
            WeekProjection(index, change, not_projected, week_band)
            for index in range(1, horizon + 1)
        ),
        HorizonTotal(change * horizon, not_projected * horizon, band(totals, policy)),
        _roas(record, s0, policy),
        _roas(record, s1, policy),
    )
