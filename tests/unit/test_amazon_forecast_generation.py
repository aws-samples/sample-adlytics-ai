# SPDX-License-Identifier: MIT-0
"""Amazon forecast totals and the 1P sell-in estimate are computed once, exactly (ADR-165).

A wrong lead-time rounding, a subtracted in-transit, or a summed band labelled as a percentile
would show planners a purchase-order estimate Amazon's own figures don't support.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from domain.forecasting.amazon_generation import (
    AmazonForecastPolicy,
    AmazonServingLimits,
    AmazonWeekRow,
    Band,
    BuildAmazonGenerationRequest,
    ForecastStream,
    ProductWithheld,
    SellInWithheld,
    ServedFigure,
    SnapshotIdentity,
    SourcingRow,
    build_amazon_generation,
    lead_time_weeks,
)

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-165")]

POLICY = AmazonForecastPolicy(
    served_weeks=13,
    views=(4, 8, 13),
    default_view_weeks=13,
    sell_in_bands=(Band.P70, Band.P80, Band.P90),
    default_band=Band.P80,
    limits=AmazonServingLimits(16, 50, 50, 5, 400, 350_000, 50_000),
    streams=dict.fromkeys(ServedFigure, ForecastStream.SELL_IN)
    | {ServedFigure.FORECAST: ForecastStream.SELL_THROUGH},
)
SNAPSHOT = SnapshotIdentity("amazon_us", date(2026, 11, 29), date(2026, 12, 5), date(2026, 12, 7))
WEEK0 = date(2026, 12, 6)


def _weeks(asin: str, *, mean: int = 10, step: int = 0) -> tuple[AmazonWeekRow, ...]:
    """Weeks 0-47: mean + step·w units, P70 one above, P80 two above, P90 four above the mean."""
    return tuple(
        AmazonWeekRow(
            asin=asin,
            week_number=week,
            week_start=WEEK0 + timedelta(weeks=week),
            week_end=WEEK0 + timedelta(weeks=week, days=6),
            mean=mean + step * week,
            p70=mean + step * week + 1,
            p80=mean + step * week + 2,
            p90=mean + step * week + 4,
        )
        for week in range(48)
    )


def _sourcing(asin: str, **values: object) -> SourcingRow:
    base = SourcingRow(
        asin,
        open_purchase_order_units=5,
        vendor_lead_time_days=Decimal("7.0"),
        sellable_on_hand_units=3,
        sellable_in_transit_units=100,
    )
    return replace(base, **values)


def _generation(
    rows: tuple[AmazonWeekRow, ...],
    sourcing: tuple[SourcingRow, ...] = (),
    sourcing_snapshot: SnapshotIdentity | None = SNAPSHOT,
):
    return build_amazon_generation(
        BuildAmazonGenerationRequest(POLICY, SNAPSHOT, rows, sourcing_snapshot, sourcing)
    )


def _estimate(rows: tuple[AmazonWeekRow, ...], row: SourcingRow, band: Band = Band.P80):
    product = _generation(rows, (row,)).products[0]
    return next(item for item in product.sell_in if item.band is band)


@pytest.mark.parametrize(
    ("days", "weeks"),
    [(Decimal("7.0"), 1), (Decimal("10.5"), 2), (Decimal("21.2"), 4), (Decimal("0.1"), 1)],
)
def test_lead_time_rounds_up_to_whole_weeks(days: Decimal, weeks: int) -> None:
    assert lead_time_weeks(days) == weeks


@pytest.mark.parametrize(
    ("days", "weeks", "band_sum_units"),
    [
        # P80 of weeks 0.. with mean 10 + 2w: week 0 is 12, week 1 is 14, weeks 2-3 are 16, 18.
        (Decimal("7.0"), 1, 12),
        (Decimal("10.5"), 2, 26),
        (Decimal("21.2"), 4, 60),
    ],
)
def test_sell_in_sums_the_band_over_the_lead_time_minus_on_hand_and_open_po(
    days: Decimal, weeks: int, band_sum_units: int
) -> None:
    estimate = _estimate(
        _weeks("B0FIXTUR01", step=2), _sourcing("B0FIXTUR01", vendor_lead_time_days=days)
    )
    assert (estimate.band, estimate.lead_time_weeks) == (Band.P80, weeks)
    assert estimate.band_sum_units == band_sum_units
    # Units: band sum minus 3 on-hand minus 5 open-PO units; in-transit (100) is never subtracted.
    assert estimate.units == band_sum_units - 8
    assert estimate.withheld is None


def test_each_band_has_its_own_estimate() -> None:
    product = _generation(_weeks("B0FIXTUR01"), (_sourcing("B0FIXTUR01"),)).products[0]
    assert [(item.band, item.units) for item in product.sell_in] == [
        (Band.P70, 11 - 8),
        (Band.P80, 12 - 8),
        (Band.P90, 14 - 8),
    ]


def test_negative_on_hand_and_open_po_are_used_as_reported() -> None:
    estimate = _estimate(
        _weeks("B0FIXTUR11"),
        _sourcing("B0FIXTUR11", sellable_on_hand_units=-40, open_purchase_order_units=-2),
    )
    assert estimate.units == 12 + 40 + 2


def test_a_negative_estimate_is_kept_as_computed() -> None:
    estimate = _estimate(_weeks("B0FIXTUR01"), _sourcing("B0FIXTUR01", sellable_on_hand_units=500))
    assert estimate.units == 12 - 500 - 5


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"vendor_lead_time_days": None}, SellInWithheld.LEAD_TIME_UNAVAILABLE),
        ({"vendor_lead_time_days": Decimal(0)}, SellInWithheld.LEAD_TIME_UNAVAILABLE),
        ({"vendor_lead_time_days": Decimal("336.1")}, SellInWithheld.LEAD_TIME_BEYOND_HORIZON),
        ({"sellable_on_hand_units": None}, SellInWithheld.ON_HAND_UNAVAILABLE),
        ({"open_purchase_order_units": None}, SellInWithheld.OPEN_PO_UNAVAILABLE),
    ],
)
def test_an_unavailable_input_withholds_the_estimate(
    values: dict[str, object], reason: SellInWithheld
) -> None:
    estimate = _estimate(_weeks("B0FIXTUR07"), _sourcing("B0FIXTUR07", **values))
    assert (estimate.units, estimate.band_sum_units, estimate.withheld) == (None, None, reason)


def test_a_lead_time_of_the_whole_horizon_is_computable() -> None:
    estimate = _estimate(
        _weeks("B0FIXTUR01"), _sourcing("B0FIXTUR01", vendor_lead_time_days=Decimal(336))
    )
    assert (estimate.lead_time_weeks, estimate.band_sum_units) == (48, 12 * 48)


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        (
            {"vendor_lead_time_days": None, "sellable_on_hand_units": None},
            SellInWithheld.LEAD_TIME_UNAVAILABLE,
        ),
        (
            {"vendor_lead_time_days": Decimal(400), "sellable_on_hand_units": None},
            SellInWithheld.LEAD_TIME_BEYOND_HORIZON,
        ),
        (
            {"sellable_on_hand_units": None, "open_purchase_order_units": None},
            SellInWithheld.ON_HAND_UNAVAILABLE,
        ),
    ],
)
def test_the_first_withheld_reason_wins(values: dict[str, object], reason: SellInWithheld) -> None:
    assert _estimate(_weeks("B0FIXTUR07"), _sourcing("B0FIXTUR07", **values)).withheld is reason


def test_a_product_absent_from_sourcing_is_withheld_sourcing_row_absent() -> None:
    generation = _generation(_weeks("B0FIXTUR58"), (_sourcing("B0FIXTUR01"),))
    product = generation.products[0]
    assert {item.withheld for item in product.sell_in} == {SellInWithheld.SOURCING_ROW_ABSENT}
    assert product.sell_in_inputs is None


@pytest.mark.parametrize(
    "sourcing_snapshot",
    [
        None,
        SnapshotIdentity("amazon_us", date(2026, 11, 29), date(2026, 12, 5), date(2026, 12, 6)),
        SnapshotIdentity("amazon_us", date(2026, 11, 29), date(2026, 12, 5), date(2026, 12, 8)),
        SnapshotIdentity("amazon_us", date(2026, 11, 22), date(2026, 11, 28), date(2026, 12, 7)),
        SnapshotIdentity("amazon_ca", date(2026, 11, 29), date(2026, 12, 5), date(2026, 12, 7)),
    ],
    ids=["absent", "older-day", "future-day", "other-period", "other-marketplace"],
)
def test_a_misaligned_sourcing_snapshot_withholds_every_estimate_and_keeps_the_forecast(
    sourcing_snapshot: SnapshotIdentity | None,
) -> None:
    rows = () if sourcing_snapshot is None else (_sourcing("B0FIXTUR01"),)
    generation = _generation(_weeks("B0FIXTUR01"), rows, sourcing_snapshot)
    product = generation.products[0]
    assert not generation.aligned
    assert product.total(Band.MEAN, 13) == 130
    assert {item.withheld for item in product.sell_in} == {
        SellInWithheld.SOURCING_SNAPSHOT_MISALIGNED
    }
    assert product.sell_in_inputs is None


def test_an_aligned_snapshot_carries_the_sell_in_inputs_as_stored() -> None:
    product = _generation(_weeks("B0FIXTUR01"), (_sourcing("B0FIXTUR01"),)).products[0]
    assert product.sell_in_inputs is not None
    assert product.sell_in_inputs.sellable_in_transit_units == 100
    assert product.sell_in_inputs.vendor_lead_time_days == Decimal("7.0")


def test_totals_sum_the_first_weeks_of_each_band_per_view() -> None:
    product = _generation(_weeks("B0FIXTUR01", step=1)).products[0]
    # Mean of week w is 10 + w units: 4 weeks 46, 8 weeks 108, 13 weeks 208.
    assert [product.total(Band.MEAN, view) for view in (4, 8, 13)] == [46, 108, 208]
    assert [product.total(Band.P80, view) for view in (4, 8, 13)] == [54, 124, 234]
    assert [product.total(Band.P90, view) for view in (4, 8, 13)] == [62, 140, 260]
    assert len(product.weeks) == 13
    assert product.weeks[0].week_start == WEEK0


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        (_weeks("B0FIXTUR01")[:12], ProductWithheld.AMAZON_WEEKS_INVALID),
        (
            (*_weeks("B0FIXTUR01")[:5], *_weeks("B0FIXTUR01")[6:]),
            ProductWithheld.AMAZON_WEEKS_INVALID,
        ),
        ((*_weeks("B0FIXTUR01"), _weeks("B0FIXTUR01")[3]), ProductWithheld.AMAZON_WEEKS_INVALID),
        (_weeks("B0FIXTUR01")[1:], ProductWithheld.AMAZON_WEEKS_INVALID),
    ],
    ids=["short", "gap", "duplicate", "not-from-zero"],
)
def test_invalid_weeks_withhold_the_product(
    rows: tuple[AmazonWeekRow, ...], reason: ProductWithheld
) -> None:
    generation = _generation(rows)
    assert generation.products == ()
    assert [(item.asin, item.reason) for item in generation.withheld] == [("B0FIXTUR01", reason)]


def _with_week(value: dict[str, int | None]) -> tuple[AmazonWeekRow, ...]:
    rows = list(_weeks("B0FIXTUR01"))
    first = rows[20]
    rows[20] = AmazonWeekRow(
        first.asin,
        first.week_number,
        first.week_start,
        first.week_end,
        value.get("mean", first.mean),
        value.get("p70", first.p70),
        value.get("p80", first.p80),
        value.get("p90", first.p90),
    )
    return tuple(rows)


@pytest.mark.parametrize(
    "value",
    [{"p70": 13}, {"p80": 15}, {"mean": -1}, {"p90": None}],
    ids=["p70-above-p80", "p80-above-p90", "negative", "null"],
)
def test_an_invalid_band_in_any_week_withholds_the_product(value: dict[str, int | None]) -> None:
    generation = _generation(_with_week(value))
    assert [item.reason for item in generation.withheld] == [ProductWithheld.AMAZON_BAND_INVALID]


def test_the_mean_is_not_ordered_against_the_percentiles() -> None:
    generation = _generation(_with_week({"mean": 40}))
    assert generation.withheld == ()


def test_the_roster_ranks_by_the_13_week_mean_total_then_asin() -> None:
    rows = (
        *_weeks("B0FIXTUR03", mean=5),
        *_weeks("B0FIXTUR02", mean=9),
        *_weeks("B0FIXTUR01", mean=9),
    )
    generation = _generation(rows)
    assert [(item.asin, item.rank) for item in generation.products] == [
        ("B0FIXTUR01", 1),
        ("B0FIXTUR02", 2),
        ("B0FIXTUR03", 3),
    ]
