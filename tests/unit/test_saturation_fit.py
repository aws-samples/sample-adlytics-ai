# SPDX-License-Identifier: MIT-0
"""The gated power-curve fit and its withheld reasons.

A gate that passes a straight line, or names the wrong reason, would publish a curve the data
doesn't support or send a vendor to the wrong next step.
"""

from __future__ import annotations

import hashlib
import math
import statistics
from dataclasses import replace
from decimal import Decimal

import pytest
from saturation_support import SPAN, policy, series_of, stepped_series

from domain.saturation.fit import (
    DrawSubject,
    Stream,
    bootstrap,
    fit_campaign,
    fit_estate,
    positions,
    quantile,
)
from domain.saturation.policy import WithheldReason
from domain.saturation.store import CurveState, StoredCurve, Withheld
from domain.saturation.weekly import CampaignWeeklySeries

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

POLICY = policy()
R = WithheldReason


def _reason(series: CampaignWeeklySeries, rules: object = POLICY) -> WithheldReason:
    record = fit_campaign(series, rules)  # type: ignore[arg-type]
    assert isinstance(record, Withheld), record
    return record.reason


def _shaped_weeks(b: float = 0.6) -> tuple[list[float], list[float]]:
    shaped = stepped_series(b=b)
    return list(shaped.spend), list(shaped.sales)


def _unavailable() -> CampaignWeeklySeries:
    return CampaignWeeklySeries("campaign:x", "US", SPAN, (), (), history_available=False)


def _no_sales() -> CampaignWeeklySeries:
    spend, _ = _shaped_weeks()
    return series_of(tuple(spend), (0.0,) * len(spend))


def _late_launch(gap_weeks: int = 0) -> CampaignWeeklySeries:
    """20 usable weeks after 32 paused ones; `gap_weeks` of them spend with no sales."""
    spend, sales = _shaped_weeks()
    spend[:32] = sales[:32] = [0.0] * 32
    for week in range(32, 32 + gap_weeks):
        sales[week] = 0.0
    return series_of(tuple(spend), tuple(sales))


def _one_zero_sales_week(*, steady: bool = False) -> CampaignWeeklySeries:
    spend, sales = _shaped_weeks()
    if steady:
        spend = [1000.0 + (week % 3) for week in range(len(spend))]
        sales = [3 * s**0.6 for s in spend]
    sales[10] = 0.0
    return series_of(tuple(spend), tuple(sales))


def _steady(*, paused_last: bool = False) -> CampaignWeeklySeries:
    spend = [1000.0 + (week % 3) for week in range(SPAN.weeks)]
    sales = [3 * s**0.6 for s in spend]
    if paused_last:
        spend[-1] = sales[-1] = 0.0
    return series_of(tuple(spend), tuple(sales))


def _paused_last(b: float = 0.6) -> CampaignWeeklySeries:
    spend, sales = _shaped_weeks(b)
    spend[-1] = sales[-1] = 0.0
    return series_of(tuple(spend), tuple(sales))


STRICT_RANGE = replace(POLICY, gate=replace(POLICY.gate, min_range_hit_share=Decimal(1)))


@pytest.mark.parametrize(
    ("series", "rules", "expected"),
    [
        pytest.param(_unavailable(), POLICY, R.HISTORY_UNAVAILABLE, id="history_unavailable"),
        pytest.param(_no_sales(), POLICY, R.NO_ATTRIBUTED_SALES, id="no_attributed_sales"),
        pytest.param(_late_launch(), POLICY, R.TOO_FEW_SETTLED_WEEKS, id="too_few"),
        pytest.param(
            series_of((0.0,) * SPAN.weeks, (0.0,) * SPAN.weeks),
            POLICY,
            R.TOO_FEW_SETTLED_WEEKS,
            id="never_spent",
        ),
        pytest.param(_one_zero_sales_week(), POLICY, R.WEEKS_WITHOUT_SALES, id="zero_sales_week"),
        pytest.param(_steady(), POLICY, R.TOO_LITTLE_SPEND_VARIATION, id="steady_spend"),
        pytest.param(_paused_last(), POLICY, R.NOT_DELIVERING_RECENTLY, id="paused_last_week"),
        pytest.param(stepped_series(b=1.0), POLICY, R.NO_BETTER_THAN_STRAIGHT_LINE, id="linear"),
        pytest.param(
            stepped_series(seed=1, noise=0.15), STRICT_RANGE, R.RANGE_NOT_RELIABLE, id="range"
        ),
    ],
)
def test_each_reason_is_the_first_failed_gate(
    series: CampaignWeeklySeries, rules: object, expected: WithheldReason
) -> None:
    assert _reason(series, rules) is expected


@pytest.mark.parametrize(
    ("series", "rules", "expected"),
    [
        pytest.param(_unavailable(), POLICY, R.HISTORY_UNAVAILABLE, id="unavailable>no_sales"),
        pytest.param(_no_sales(), POLICY, R.NO_ATTRIBUTED_SALES, id="no_sales>too_few"),
        pytest.param(_late_launch(2), POLICY, R.TOO_FEW_SETTLED_WEEKS, id="too_few>zero_weeks"),
        pytest.param(
            _one_zero_sales_week(steady=True),
            POLICY,
            R.WEEKS_WITHOUT_SALES,
            id="zero_weeks>variation",
        ),
        pytest.param(
            _steady(paused_last=True),
            POLICY,
            R.TOO_LITTLE_SPEND_VARIATION,
            id="variation>not_delivering",
        ),
        pytest.param(
            _paused_last(1.0), POLICY, R.NOT_DELIVERING_RECENTLY, id="not_delivering>straight"
        ),
        pytest.param(
            stepped_series(b=1.0, seed=1, noise=0.15),
            STRICT_RANGE,
            R.NO_BETTER_THAN_STRAIGHT_LINE,
            id="straight>range",
        ),
    ],
)
def test_a_campaign_failing_two_adjacent_gates_reads_the_earlier_one(
    series: CampaignWeeklySeries, rules: object, expected: WithheldReason
) -> None:
    assert _reason(series, rules) is expected


def test_the_policy_order_not_the_code_decides_which_reason_wins() -> None:
    reordered = replace(
        POLICY,
        withheld_precedence=(
            POLICY.withheld_precedence[2],
            POLICY.withheld_precedence[1],
            *POLICY.withheld_precedence[3:],
            POLICY.withheld_precedence[0],
        ),
    )
    assert _reason(_no_sales(), reordered) is R.TOO_FEW_SETTLED_WEEKS


def test_a_b_of_0_6_publishes_a_flattening_curve_near_its_true_exponent() -> None:
    series = stepped_series(b=0.6)
    record = fit_campaign(series, POLICY)
    assert isinstance(record, StoredCurve)
    assert 0.55 <= record.b <= 0.65
    assert record.state is CurveState.FLATTENING
    assert (len(record.draws_b), len(record.draws_ln_a), len(record.residuals)) == (200, 200, 52)
    evidence = record.evidence
    assert (evidence.usable_weeks, evidence.settled_weeks, evidence.currency) == (52, 52, "USD")
    assert (evidence.first_usable_start, evidence.last_usable_end) == (SPAN.start, SPAN.end)
    assert evidence.fitted_spend_min == min(series.spend)
    assert evidence.fitted_spend_max == max(series.spend)


def test_the_reference_spend_counts_recent_paused_weeks_then_clips_to_the_fitted_range() -> None:
    spend, sales = _shaped_weeks()
    # The latest 4 span weeks average 300 with two paused; 300 sits below every fitted week.
    spend[-4:] = [600.0, 600.0, 0.0, 0.0]
    sales[-4:] = [3 * 600**0.6, 3 * 600**0.6, 0.0, 0.0]
    record = fit_campaign(series_of(tuple(spend), tuple(sales)), POLICY)
    assert record.evidence.reference_spend == min(s for s in spend if s > 0)


def test_the_reference_spend_is_the_mean_of_the_latest_four_weeks_inside_the_range() -> None:
    record = fit_campaign(stepped_series(), POLICY)
    assert record.evidence.reference_spend == pytest.approx(
        sum(stepped_series().spend[-4:]) / 4, rel=1e-4
    )


def test_a_zero_baseline_error_is_never_beaten() -> None:
    # Sales exactly twice spend: constant ROAS has zero held-out error.
    spend = stepped_series().spend
    assert _reason(series_of(spend, tuple(2 * s for s in spend))) is R.NO_BETTER_THAN_STRAIGHT_LINE


def _held_out_mae_ratio(series: CampaignWeeklySeries, held: int) -> float:
    """Return the curve's held-out mean absolute error over constant ROAS's, from scratch."""
    spend, sales = series.spend, series.sales
    slope, intercept = statistics.linear_regression(
        [math.log(s) for s in spend[:-held]], [math.log(r) for r in sales[:-held]]
    )
    roas = sum(sales[:-held]) / sum(spend[:-held])
    pairs = list(zip(spend[-held:], sales[-held:], strict=True))
    line = sum(abs(roas * s - r) for s, r in pairs) / held
    curve = sum(abs(math.exp(intercept) * s**slope - r) for s, r in pairs) / held
    return curve / line


@pytest.mark.parametrize(
    ("factor", "published"), [(1 + 1e-6, True), (1 - 1e-6, False)], ids=["above", "below"]
)
def test_the_curve_publishes_only_while_its_held_out_error_ratio_is_within_the_maximum(
    factor: float, published: bool
) -> None:
    """The gate that keeps a curve no better than constant ROAS from publishing a figure."""
    series = stepped_series()
    ratio = _held_out_mae_ratio(series, POLICY.gate.held_out_weeks)
    assert ratio < float(POLICY.gate.mae_ratio_max)
    rules = replace(POLICY, gate=replace(POLICY.gate, mae_ratio_max=Decimal(repr(ratio * factor))))
    record = fit_campaign(series, rules)
    if published:
        assert isinstance(record, StoredCurve)
    else:
        assert isinstance(record, Withheld)
        assert record.reason is R.NO_BETTER_THAN_STRAIGHT_LINE


def test_a_record_states_average_roas_as_span_sales_over_span_spend_of_usable_weeks() -> None:
    series = stepped_series()
    record = fit_campaign(series, POLICY)
    assert record.evidence.average_roas == pytest.approx(
        sum(series.sales) / sum(series.spend), rel=1e-4
    )


def test_fit_weeks_with_one_spend_level_have_no_slope_and_never_publish() -> None:
    spend = (1000.0,) * 44 + (600.0, 600.0, 900.0, 900.0, 1300.0, 1300.0, 1700.0, 1700.0)
    sales = tuple(3 * s**0.6 for s in spend)
    assert _reason(series_of(spend, sales)) is R.NO_BETTER_THAN_STRAIGHT_LINE


_NEAR_FLAT_FIT = (0.0,) * 28 + (1000.0,) * 14 + (600.0, 1500.0)
_NEAR_FLAT = (*_NEAR_FLAT_FIT, 600.0, 600.0, 900.0, 900.0, 1300.0, 1300.0, 1700.0, 1700.0)


def _near_flat() -> CampaignWeeklySeries:
    sales = tuple(
        round(3 * s**0.6 * (1 + 0.01 * ((i * 7) % 5 - 2)), 2) if s > 0 else 0.0
        for i, s in enumerate(_NEAR_FLAT)
    )
    return series_of(_NEAR_FLAT, sales)


def test_draw_attempts_exhausted_before_200_valid_draws_read_range_not_reliable() -> None:
    tight = replace(POLICY, fit=replace(POLICY.fit, attempts_max=200))
    assert isinstance(fit_campaign(_near_flat(), POLICY), StoredCurve)
    assert _reason(_near_flat(), tight) is R.RANGE_NOT_RELIABLE


def test_invalid_resamples_are_replaced_by_later_attempts_deterministically() -> None:
    subject = DrawSubject(POLICY.fit.seed, "campaign:x", SPAN)
    xs = (1.0,) * 14 + (2.0, 3.0)
    stream = Stream("gate", xs, tuple(2 * x for x in xs), 8)
    first = bootstrap(subject, stream, POLICY)
    assert first is not None and first == bootstrap(subject, stream, POLICY)
    assert len(first.b) == 200 and all(len(extra) == 16 for extra in first.extra)
    tight = replace(POLICY, fit=replace(POLICY.fit, attempts_max=200))
    assert bootstrap(subject, stream, tight) is None


def test_positions_are_big_endian_64_bit_words_of_one_shake_256_call() -> None:
    text = "adlytics-spend-response-v1|campaign:x|2025-11-03|2026-11-01|gate|0"
    raw = hashlib.shake_256(text.encode()).digest(16)
    expected = (int.from_bytes(raw[:8], "big"), int.from_bytes(raw[8:], "big"))
    assert DrawSubject(POLICY.fit.seed, "campaign:x", SPAN).text("gate", 0) == text
    assert positions(text, 2) == expected


def test_nearest_rank_quantiles_of_200_draws_are_the_20th_100th_and_180th_values() -> None:
    values = [float(v) for v in range(200, 0, -1)]
    assert [quantile(values, Decimal(q)) for q in ("0.1", "0.5", "0.9")] == [20.0, 100.0, 180.0]


def test_an_estate_fits_each_campaign_once_and_identically_on_every_call() -> None:
    estate = (stepped_series(campaign="campaign:a"), stepped_series(b=1.0, campaign="campaign:b"))
    first, second = fit_estate(estate, POLICY), fit_estate(estate, POLICY)
    assert first == second
    assert [type(record) for record in first] == [StoredCurve, Withheld]
    with pytest.raises(ValueError, match="each campaign once"):
        fit_estate((estate[0], estate[0]), POLICY)
