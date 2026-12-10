# SPDX-License-Identifier: MIT-0
"""Amazon's Data Kiosk forecast, its totals and the 1P sell-in estimate (ADR-165).

Every figure the Amazon forecast page and tools show is computed here, once, by the publisher,
from the governed lake snapshots. The read API and the tools only return what this stored.

- **Weeks.** A product's forecast weeks must be unique and contiguous from week 0, and weeks 0 to
  `served_weeks - 1` must be present, else it is withheld `AMAZON_WEEKS_INVALID`. A null or
  negative value, or `p70 > p80` or `p80 > p90` in any week, withholds it `AMAZON_BAND_INVALID`.
  The mean is not ordered against the percentiles: it is an expectation, not a quantile.
- **Totals.** Per band, the sum of the first 4, 8 and 13 weeks. A mean total is a sum of weekly
  means; a percentile total is a sum of weekly percentiles, an upper sum and not the percentile of
  the total (`BAND_SUM`), because percentiles don't add.
- **Sell-in estimate.** Per band in {P70, P80, P90}: the band summed over the lead time in whole
  weeks, `L = ceil(lead time days / 7)`, minus sellable on-hand, minus open purchase-order units.
  In-transit is never subtracted: open POs may already include it [unverified]. A negative result
  is kept as computed. The first matching withheld reason in `SellInWithheld` order wins.
- **Alignment.** Sell-in is computed only when the sourcing snapshot has the forecast snapshot's
  marketplace, query period and observed day; otherwise every estimate is withheld
  `SOURCING_SNAPSHOT_MISALIGNED` and the forecast still publishes.

Integer units throughout; the lead time is a `Decimal` and rounds up with `math.ceil`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Final

__all__ = [
    "SELL_IN_BANDS",
    "AccuracyState",
    "AmazonForecastPolicy",
    "AmazonGeneration",
    "AmazonProductForecast",
    "AmazonServingLimits",
    "AmazonWeekRow",
    "Band",
    "BandTotal",
    "BuildAmazonGenerationRequest",
    "ForecastStream",
    "ProductWithheld",
    "SellInEstimate",
    "SellInInputs",
    "SellInWithheld",
    "ServedFigure",
    "ServedWeek",
    "SnapshotIdentity",
    "SourcingRow",
    "WithheldProduct",
    "build_amazon_generation",
    "lead_time_weeks",
]


class ForecastStream(StrEnum):
    """Which flow or stock a figure measures (D5, P4). 3P is out of scope."""

    SELL_THROUGH = "1p_sell_through"
    """Customer demand on Amazon: Amazon's forecast, and every Chronos target."""
    SELL_IN = "1p_sell_in"
    """Units Amazon buys from the vendor: open POs, lead time, the sell-in estimate."""
    AMAZON_INVENTORY = "amazon_inventory"
    """Amazon's stock position: sellable on-hand and in-transit. A stock, not a flow."""


class Band(StrEnum):
    """Amazon's forecast measures: the mean and three upper percentiles."""

    MEAN = "mean"
    P70 = "p70"
    P80 = "p80"
    P90 = "p90"


SELL_IN_BANDS: Final = (Band.P70, Band.P80, Band.P90)
"""The bands a sell-in estimate can use (P2); the mean isn't one."""

DAYS_PER_WEEK: Final = 7


class ProductWithheld(StrEnum):
    """Why a product with forecast rows is not served."""

    AMAZON_WEEKS_INVALID = "AMAZON_WEEKS_INVALID"
    AMAZON_BAND_INVALID = "AMAZON_BAND_INVALID"


class SellInWithheld(StrEnum):
    """Why a sell-in estimate is withheld, in precedence order: the first match wins."""

    SOURCING_SNAPSHOT_MISALIGNED = "SOURCING_SNAPSHOT_MISALIGNED"
    SOURCING_ROW_ABSENT = "SOURCING_ROW_ABSENT"
    LEAD_TIME_UNAVAILABLE = "LEAD_TIME_UNAVAILABLE"
    LEAD_TIME_BEYOND_HORIZON = "LEAD_TIME_BEYOND_HORIZON"
    ON_HAND_UNAVAILABLE = "ON_HAND_UNAVAILABLE"
    OPEN_PO_UNAVAILABLE = "OPEN_PO_UNAVAILABLE"


class ServedFigure(StrEnum):
    """Every kind of figure the Amazon forecast serves, each with one declared stream."""

    FORECAST = "forecast"
    OPEN_PURCHASE_ORDER_UNITS = "open_purchase_order_units"
    VENDOR_LEAD_TIME_DAYS = "vendor_lead_time_days"
    CONFIRMED_UNITS = "confirmed_units"
    MOST_RECENT_SUBMITTED_UNITS = "most_recent_submitted_units"
    NET_RECEIVED_UNITS = "net_received_units"
    SELL_IN_ESTIMATE = "sell_in_estimate"
    SELLABLE_ON_HAND_UNITS = "sellable_on_hand_units"
    SELLABLE_IN_TRANSIT_UNITS = "sellable_in_transit_units"


class AccuracyState(StrEnum):
    """Whether Amazon's forecast has a measured accuracy yet (P3, ADR-157)."""

    NOT_YET_MEASURED = "not_yet_measured"


@dataclass(frozen=True, slots=True)
class AmazonServingLimits:
    """How much one read or tool call may return, and when a generation is stale."""

    stale_after_days: int
    page_rows: int
    tool_list_max: int
    compare_max_asins: int
    title_max_bytes: int
    item_max_bytes: int
    max_asins: int

    def __post_init__(self) -> None:
        values = (
            self.stale_after_days,
            self.page_rows,
            self.tool_list_max,
            self.compare_max_asins,
            self.title_max_bytes,
            self.item_max_bytes,
            self.max_asins,
        )
        if min(values) < 1:
            raise ValueError("every serving limit is a positive count.")


@dataclass(frozen=True, slots=True)
class AmazonForecastPolicy:
    """The rules `contracts/forecasting/amazon-demand-forecast.yaml` declares."""

    served_weeks: int
    views: tuple[int, ...]
    default_view_weeks: int
    sell_in_bands: tuple[Band, ...]
    default_band: Band
    limits: AmazonServingLimits
    streams: dict[ServedFigure, ForecastStream]
    accuracy: AccuracyState = AccuracyState.NOT_YET_MEASURED
    score_after_weekly_snapshots: int = 13

    def __post_init__(self) -> None:
        if self.served_weeks < 1 or not self.views or max(self.views) > self.served_weeks:
            raise ValueError("every view must fit inside the served weeks.")
        if tuple(sorted(set(self.views))) != self.views or min(self.views) < 1:
            raise ValueError("views must be distinct positive week counts, ascending.")
        if self.default_view_weeks not in self.views:
            raise ValueError("the default view must be one of the views.")
        if not self.sell_in_bands or set(self.sell_in_bands) - set(SELL_IN_BANDS):
            raise ValueError("sell-in bands are drawn from P70, P80 and P90.")
        if self.default_band not in self.sell_in_bands:
            raise ValueError("the default sell-in band must be one of the sell-in bands.")
        if set(self.streams) != set(ServedFigure):
            raise ValueError("every served figure declares exactly one stream.")
        if self.streams[ServedFigure.FORECAST] is not ForecastStream.SELL_THROUGH:
            raise ValueError("Amazon's demand forecast measures 1P sell-through.")
        if self.score_after_weekly_snapshots < 1:
            raise ValueError("scoring needs at least one weekly snapshot.")

    def stream(self, figure: ServedFigure) -> ForecastStream:
        """Return the stream one served figure measures."""
        return self.streams[figure]


@dataclass(frozen=True, slots=True)
class SnapshotIdentity:
    """Which Data Kiosk retrieval a snapshot is: store, query period and observed day."""

    marketplace_key: str
    query_period_start: date
    query_period_end: date
    observed_day: date


@dataclass(frozen=True, slots=True)
class AmazonWeekRow:
    """One `fct_vendor_demand_forecast` row: one product's forecast for one week."""

    asin: str
    week_number: int
    week_start: date
    week_end: date
    mean: int | None
    p70: int | None
    p80: int | None
    p90: int | None
    release_date: date | None = None

    def band(self, band: Band) -> int | None:
        """Return this week's value for one band."""
        return {Band.MEAN: self.mean, Band.P70: self.p70, Band.P80: self.p80, Band.P90: self.p90}[
            band
        ]


@dataclass(frozen=True, slots=True)
class SourcingRow:
    """One `fct_vendor_sourcing_inventory` row: one product's sourcing and stock position.

    A null is unavailable, never zero: Data Kiosk returns null for a delayed day and cannot say
    whether a null lead time means no PO history [unverified]. A zero is a measured zero.
    """

    asin: str
    open_purchase_order_units: int | None
    vendor_lead_time_days: Decimal | None
    sellable_on_hand_units: int | None
    sellable_in_transit_units: int | None = None
    confirmed_units: int | None = None
    most_recent_submitted_units: int | None = None
    net_received_units: int | None = None


@dataclass(frozen=True, slots=True)
class ServedWeek:
    """One served forecast week, every band present."""

    week_number: int
    week_start: date
    week_end: date
    mean: int
    p70: int
    p80: int
    p90: int


@dataclass(frozen=True, slots=True)
class BandTotal:
    """One band's sum over the first `window_weeks` served weeks."""

    band: Band
    window_weeks: int
    units: int


@dataclass(frozen=True, slots=True)
class SellInInputs:
    """The sourcing figures a product's sell-in estimates read, as stored."""

    open_purchase_order_units: int | None
    vendor_lead_time_days: Decimal | None
    sellable_on_hand_units: int | None
    sellable_in_transit_units: int | None
    confirmed_units: int | None
    most_recent_submitted_units: int | None
    net_received_units: int | None


@dataclass(frozen=True, slots=True)
class SellInEstimate:
    """One band's sell-in estimate, or why it is withheld."""

    band: Band
    units: int | None
    band_sum_units: int | None
    lead_time_weeks: int | None
    withheld: SellInWithheld | None

    def __post_init__(self) -> None:
        if (self.units is None) == (self.withheld is None):
            raise ValueError("a sell-in estimate has a value or a withheld reason, never both.")


@dataclass(frozen=True, slots=True)
class AmazonProductForecast:
    """One served product: its weeks, its totals per band and view, and its sell-in estimates."""

    asin: str
    release_date: date | None
    weeks: tuple[ServedWeek, ...]
    totals: tuple[BandTotal, ...]
    sell_in: tuple[SellInEstimate, ...]
    sell_in_inputs: SellInInputs | None
    rank: int = 0

    def total(self, band: Band, window_weeks: int) -> int:
        """Return one stored total."""
        return next(
            item.units
            for item in self.totals
            if item.band is band and item.window_weeks == window_weeks
        )


@dataclass(frozen=True, slots=True)
class WithheldProduct:
    """A product with forecast rows that is not served, and why."""

    asin: str
    reason: ProductWithheld


@dataclass(frozen=True, slots=True)
class BuildAmazonGenerationRequest:
    """Both snapshots, as read from the lake, and the policy that serves them."""

    policy: AmazonForecastPolicy
    forecast: SnapshotIdentity
    forecast_rows: tuple[AmazonWeekRow, ...]
    sourcing: SnapshotIdentity | None
    sourcing_rows: tuple[SourcingRow, ...] = ()

    def __post_init__(self) -> None:
        asins = [row.asin for row in self.sourcing_rows]
        if len(set(asins)) != len(asins):
            raise ValueError("a sourcing snapshot holds one row per product.")
        if self.sourcing is None and self.sourcing_rows:
            raise ValueError("sourcing rows need the snapshot they came from.")


@dataclass(frozen=True, slots=True)
class AmazonGeneration:
    """Every served product in rank order, every withheld product, and both snapshots."""

    forecast: SnapshotIdentity
    sourcing: SnapshotIdentity | None
    aligned: bool
    products: tuple[AmazonProductForecast, ...]
    withheld: tuple[WithheldProduct, ...] = field(default=())


def snapshots_aligned(forecast: SnapshotIdentity, sourcing: SnapshotIdentity | None) -> bool:
    """Whether sell-in may combine the two snapshots: same store, query period and observed day."""
    return sourcing is not None and sourcing == forecast


def lead_time_weeks(days: Decimal) -> int:
    """Round a lead time in days up to whole weeks (P5): 7.0 is 1, 10.5 is 2, 21.2 is 4."""
    return math.ceil(days / DAYS_PER_WEEK)


def _validated_weeks(
    rows: list[AmazonWeekRow], served_weeks: int
) -> tuple[ServedWeek, ...] | ProductWithheld:
    """Return every week in order with every band present, or why the product is withheld."""
    ordered = sorted(rows, key=lambda row: row.week_number)
    numbers = [row.week_number for row in ordered]
    if numbers != list(range(len(numbers))) or len(numbers) < served_weeks:
        return ProductWithheld.AMAZON_WEEKS_INVALID
    weeks: list[ServedWeek] = []
    for row in ordered:
        mean, p70, p80, p90 = row.mean, row.p70, row.p80, row.p90
        if mean is None or p70 is None or p80 is None or p90 is None:
            return ProductWithheld.AMAZON_BAND_INVALID
        if min(mean, p70, p80, p90) < 0 or p70 > p80 or p80 > p90:
            return ProductWithheld.AMAZON_BAND_INVALID
        weeks.append(ServedWeek(row.week_number, row.week_start, row.week_end, mean, p70, p80, p90))
    return tuple(weeks)


def _band_value(week: ServedWeek, band: Band) -> int:
    return {Band.MEAN: week.mean, Band.P70: week.p70, Band.P80: week.p80, Band.P90: week.p90}[band]


def _totals(weeks: tuple[ServedWeek, ...], views: tuple[int, ...]) -> tuple[BandTotal, ...]:
    return tuple(
        BandTotal(band, view, sum(_band_value(week, band) for week in weeks[:view]))
        for band in Band
        for view in views
    )


@dataclass(frozen=True, slots=True)
class _SellInRequest:
    weeks: tuple[ServedWeek, ...]
    sourcing: SourcingRow | None
    aligned: bool
    band: Band


def _withheld_reason(request: _SellInRequest) -> SellInWithheld | None:
    """Return the first withheld reason that applies, in `SellInWithheld` order."""
    if not request.aligned:
        return SellInWithheld.SOURCING_SNAPSHOT_MISALIGNED
    sourcing = request.sourcing
    if sourcing is None:
        return SellInWithheld.SOURCING_ROW_ABSENT
    days = sourcing.vendor_lead_time_days
    failures = (
        (days is None or days <= 0, SellInWithheld.LEAD_TIME_UNAVAILABLE),
        (
            days is not None and days > 0 and lead_time_weeks(days) > len(request.weeks),
            SellInWithheld.LEAD_TIME_BEYOND_HORIZON,
        ),
        (sourcing.sellable_on_hand_units is None, SellInWithheld.ON_HAND_UNAVAILABLE),
        (sourcing.open_purchase_order_units is None, SellInWithheld.OPEN_PO_UNAVAILABLE),
    )
    return next((reason for failed, reason in failures if failed), None)


def _sell_in(request: _SellInRequest) -> SellInEstimate:
    reason = _withheld_reason(request)
    sourcing = request.sourcing
    if reason is not None or sourcing is None:
        return SellInEstimate(request.band, None, None, None, reason)
    days = sourcing.vendor_lead_time_days
    on_hand = sourcing.sellable_on_hand_units
    open_po = sourcing.open_purchase_order_units
    if days is None or on_hand is None or open_po is None:  # pragma: no cover - reason covers it
        raise ValueError("a computable sell-in estimate lost an input.")
    weeks = lead_time_weeks(days)
    band_sum = sum(_band_value(week, request.band) for week in request.weeks[:weeks])
    return SellInEstimate(request.band, band_sum - on_hand - open_po, band_sum, weeks, None)


def _inputs(row: SourcingRow | None) -> SellInInputs | None:
    if row is None:
        return None
    return SellInInputs(
        open_purchase_order_units=row.open_purchase_order_units,
        vendor_lead_time_days=row.vendor_lead_time_days,
        sellable_on_hand_units=row.sellable_on_hand_units,
        sellable_in_transit_units=row.sellable_in_transit_units,
        confirmed_units=row.confirmed_units,
        most_recent_submitted_units=row.most_recent_submitted_units,
        net_received_units=row.net_received_units,
    )


def build_amazon_generation(request: BuildAmazonGenerationRequest) -> AmazonGeneration:
    """Validate every product's weeks, compute its totals and sell-in, and rank the roster.

    Ranked by the 13-week mean total, descending, then ASIN. A product whose `forecasting` came
    back null or empty has no rows, so it is in neither list: it is not in Amazon's forecast.
    """
    policy = request.policy
    aligned = snapshots_aligned(request.forecast, request.sourcing)
    sourcing = {row.asin: row for row in request.sourcing_rows}
    by_asin: dict[str, list[AmazonWeekRow]] = {}
    for row in request.forecast_rows:
        by_asin.setdefault(row.asin, []).append(row)
    products: list[AmazonProductForecast] = []
    withheld: list[WithheldProduct] = []
    for asin in sorted(by_asin):
        rows = by_asin[asin]
        weeks = _validated_weeks(rows, policy.served_weeks)
        if isinstance(weeks, ProductWithheld):
            withheld.append(WithheldProduct(asin, weeks))
            continue
        row = sourcing.get(asin)
        releases = {item.release_date for item in rows}
        products.append(
            AmazonProductForecast(
                asin=asin,
                release_date=next(iter(releases)) if len(releases) == 1 else None,
                weeks=weeks[: policy.served_weeks],
                totals=_totals(weeks[: policy.served_weeks], policy.views),
                sell_in=tuple(
                    _sell_in(_SellInRequest(weeks, row, aligned, band))
                    for band in policy.sell_in_bands
                ),
                sell_in_inputs=_inputs(row) if aligned else None,
            )
        )
    rank_view = policy.served_weeks if policy.served_weeks in policy.views else max(policy.views)
    ranked = sorted(products, key=lambda item: (-item.total(Band.MEAN, rank_view), item.asin))
    return AmazonGeneration(
        forecast=request.forecast,
        sourcing=request.sourcing,
        aligned=aligned,
        products=tuple(
            AmazonProductForecast(
                asin=item.asin,
                release_date=item.release_date,
                weeks=item.weeks,
                totals=item.totals,
                sell_in=item.sell_in,
                sell_in_inputs=item.sell_in_inputs,
                rank=rank,
            )
            for rank, item in enumerate(ranked, start=1)
        ),
        withheld=tuple(withheld),
    )
