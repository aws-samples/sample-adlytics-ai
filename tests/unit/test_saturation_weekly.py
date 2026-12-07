# SPDX-License-Identifier: MIT-0
"""The spend-response span, weekly fold and read acceptance.

A wrong span fits unsettled weeks; an accepted partial, suppressed or quarantined read would fit
a curve to figures the product may not answer from.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from saturation_support import policy

from domain.measurement.figures import Figure
from domain.measurement.folds import FOLD_UNDECLARED_CELL, FoldResult
from domain.narrative.shaped_response import Metadata, UnitKind, Units
from domain.saturation.weekly import (
    SpendResponseSpan,
    WeeklyReads,
    WeeklySums,
    WeeklySumsValue,
    join_weekly,
    resolve_span,
)
from domain.shared_kernel.errors import InvariantError
from domain.shared_kernel.provenance import FreshnessStatus, MeasurementBasis, Suppression
from domain.shared_kernel.values import DateRange

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

POLICY = policy()
SPAN = SpendResponseSpan(date(2026, 9, 7), date(2026, 10, 4))
"""4 weeks: a fold-sized span for the acceptance tests."""
KEY = ("campaign:a", "US")
COLUMNS = ("campaign", "marketplace")


def test_the_span_is_the_latest_52_settled_iso_weeks_of_the_latest_interval() -> None:
    # 2025-10-01..2026-10-30 is 395 days; the cutoff is 2026-09-30, a Wednesday.
    span = resolve_span((DateRange(date(2025, 10, 1), date(2026, 10, 30)),), POLICY, 30)
    assert span == SpendResponseSpan(date(2025, 10, 6), date(2026, 9, 27))
    assert span is not None and span.weeks == 51 and span.readable(POLICY)


def test_the_span_keeps_only_the_latest_52_weeks_of_a_long_interval() -> None:
    span = resolve_span((DateRange(date(2024, 1, 1), date(2026, 10, 30)),), POLICY, 30)
    assert span == SpendResponseSpan(date(2025, 9, 29), date(2026, 9, 27))
    assert span is not None and span.weeks == 52


def test_a_150_day_interval_gives_a_span_too_short_to_read() -> None:
    span = resolve_span((DateRange(date(2026, 6, 2), date(2026, 10, 29)),), POLICY, 30)
    assert span == SpendResponseSpan(date(2026, 6, 8), date(2026, 9, 27))
    assert span is not None and span.weeks == 16 and not span.readable(POLICY)


def test_a_gap_starts_the_span_after_it() -> None:
    before = DateRange(date(2025, 6, 1), date(2026, 3, 10))
    after = DateRange(date(2026, 3, 12), date(2026, 10, 30))
    span = resolve_span((before, after), POLICY, 30)
    assert span == SpendResponseSpan(date(2026, 3, 16), date(2026, 9, 27))


def test_no_complete_settled_week_gives_no_span() -> None:
    assert resolve_span((DateRange(date(2026, 9, 1), date(2026, 10, 12)),), POLICY, 30) is None
    assert resolve_span((), POLICY, 30) is None


def _figure(day: date, value: str, key: tuple[str, str] = KEY) -> Figure:
    return Figure(
        (("date", day.isoformat()), ("campaign", key[0]), ("marketplace", key[1])), Decimal(value)
    )


def _fold(*figures: Figure) -> WeeklySums:
    fold = WeeklySums(
        SPAN,
        frozenset({KEY, ("campaign:b", "US")}),
        key_columns=COLUMNS,
        day_column="date",
        per_key_slots=POLICY.weeks.max_weeks,
    )
    for figure in figures:
        fold.add(figure)
    return fold


def test_daily_figures_sum_into_their_iso_week_and_unasked_campaigns_are_dropped() -> None:
    fold = _fold(
        _figure(date(2026, 9, 7), "10.5"),
        _figure(date(2026, 9, 13), "1.5"),
        _figure(date(2026, 10, 4), "3"),
        _figure(date(2026, 9, 8), "99", ("campaign:hidden", "US")),
    )
    value = fold.value()
    assert list(value.sums[KEY]) == [12.0, 0.0, 0.0, 3.0]
    assert list(value.sums[("campaign:b", "US")]) == [0.0, 0.0, 0.0, 0.0]
    assert ("campaign:hidden", "US") not in value.sums
    assert value.grain_matched and fold.per_key_slots == 52 and fold.max_kept == 2


def test_a_day_outside_the_span_is_a_defect() -> None:
    with pytest.raises(InvariantError) as raised:
        _fold(_figure(date(2026, 10, 5), "1"))
    assert raised.value.code == FOLD_UNDECLARED_CELL


def test_a_row_off_the_declared_grain_marks_the_read_off_grain() -> None:
    extra = Figure((*_figure(SPAN.start, "1").dimensions, ("product", "B0X")), Decimal(1))
    assert not _fold(extra).value().grain_matched


_COVERAGE = datetime(2026, 9, 7, tzinfo=UTC), datetime(2026, 10, 4, tzinfo=UTC)
_METADATA = Metadata(
    facts_read=("fct_campaign_delivery",),
    measurement_basis=(MeasurementBasis.AD_ATTRIBUTED,),
    coverage_start=_COVERAGE[0],
    coverage_end=_COVERAGE[1],
    freshness_status=FreshnessStatus.FRESH,
    suppression=Suppression(rows_suppressed=False),
    row_count=3,
    computed_at=_COVERAGE[1],
    correlation_id="corr",
    actual_coverage_intervals=(SPAN.window,),
)
_USD = Units(UnitKind.CURRENCY, "USD")


def _read(
    value: WeeklySumsValue, metadata: Metadata = _METADATA, **changes: object
) -> FoldResult[WeeklySumsValue]:
    base = FoldResult(value, 3, False, _USD, 0, metadata)
    return replace(base, **changes)  # type: ignore[arg-type]


def _reads(
    spend: FoldResult[WeeklySumsValue], sales: FoldResult[WeeklySumsValue] | None = None
) -> WeeklyReads:
    default = _read(_fold(_figure(date(2026, 9, 7), "30"), _figure(date(2026, 10, 1), "6")).value())
    return WeeklyReads(SPAN, (KEY, ("campaign:b", "US")), spend, sales or default)


_SPEND = _fold(_figure(date(2026, 9, 7), "10"), _figure(date(2026, 10, 1), "2")).value()


def test_an_accepted_join_carries_both_series_in_population_order_and_its_currency() -> None:
    joined = join_weekly(_reads(_read(_SPEND)), POLICY)
    assert joined.accepted and joined.currency == "USD"
    assert joined.freshness is FreshnessStatus.FRESH
    first, second = joined.series
    assert (first.campaign, first.spend, first.sales) == (
        "campaign:a",
        (10.0, 0.0, 0.0, 2.0),
        (30.0, 0.0, 0.0, 6.0),
    )
    assert first.currency == "USD" and first.history_available
    assert second.spend == (0.0, 0.0, 0.0, 0.0) and second.history_available


def test_a_stale_read_is_accepted_and_the_join_says_stale() -> None:
    stale = replace(_METADATA, freshness_status=FreshnessStatus.STALE)
    joined = join_weekly(_reads(_read(_SPEND, stale)), POLICY)
    assert joined.accepted and joined.freshness is FreshnessStatus.STALE


_HOLE = DateRange(date(2026, 9, 20), date(2026, 9, 21))


@pytest.mark.parametrize(
    "spend",
    [
        pytest.param(_read(_SPEND, truncated=True), id="truncated"),
        pytest.param(
            _read(_SPEND, replace(_METADATA, suppression=Suppression(True, "privacy"))),
            id="suppressed",
        ),
        pytest.param(
            _read(_SPEND, replace(_METADATA, measurement_basis=(MeasurementBasis.RETAIL_ACTUAL,))),
            id="wrong_basis",
        ),
        pytest.param(
            _read(_SPEND, replace(_METADATA, freshness_status=FreshnessStatus.QUARANTINED)),
            id="quarantined",
        ),
        pytest.param(
            _read(_SPEND, replace(_METADATA, freshness_status=FreshnessStatus.NEVER_LOADED)),
            id="never_loaded",
        ),
        pytest.param(_read(WeeklySumsValue(_SPEND.sums, grain_matched=False)), id="wrong_grain"),
        pytest.param(_read(_SPEND, units=Units(UnitKind.CURRENCY, "EUR")), id="two_currencies"),
        pytest.param(
            _read(
                _SPEND,
                replace(
                    _METADATA,
                    actual_coverage_intervals=(DateRange(date(2026, 9, 8), SPAN.end),),
                ),
            ),
            id="partial_coverage",
        ),
        pytest.param(_read(_SPEND, replace(_METADATA, coverage_holes=(_HOLE,))), id="hole"),
    ],
)
def test_a_read_failing_acceptance_makes_every_campaign_history_unavailable(
    spend: FoldResult[WeeklySumsValue],
) -> None:
    joined = join_weekly(_reads(spend), POLICY)
    assert not joined.accepted and joined.currency is None and joined.freshness is None
    assert [item.history_available for item in joined.series] == [False, False]
    assert all(item.spend == () and item.sales == () for item in joined.series)


def test_a_negative_week_makes_only_its_campaign_history_unavailable() -> None:
    negative = _fold(_figure(date(2026, 9, 7), "-5")).value()
    joined = join_weekly(_reads(_read(negative)), POLICY)
    assert joined.accepted
    assert [item.history_available for item in joined.series] == [False, True]
