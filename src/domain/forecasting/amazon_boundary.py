# SPDX-License-Identifier: MIT-0
"""The stored Amazon forecast generation and the figures it serves (ADR-165).

The publisher builds these once from `amazon_generation` and stores them; the read API and the
tools return them as stored. Every figure carries its value, its server display (ADR-084) and the
stream it measures (D5), so no reader formats, sums or labels a number.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from domain.forecasting.amazon_generation import AmazonForecastPolicy as Policy
from domain.forecasting.amazon_generation import (
    AmazonGeneration,
    AmazonProductForecast,
    Band,
    ForecastStream,
    ServedFigure,
    SnapshotIdentity,
)

__all__ = [
    "AMAZON_ASIN_PATTERN",
    "AmazonFigureV1",
    "AmazonGenerationMetaV1",
    "AmazonListRowV1",
    "AmazonPageV1",
    "AmazonProductV1",
    "AmazonSellInV1",
    "AmazonSnapshotV1",
    "build_list_row",
    "build_meta",
    "build_product",
    "snapshot_v1",
]

AMAZON_ASIN_PATTERN: Final = r"^[A-Z0-9]{10}$"
"""The ASIN form every Amazon forecast key and tool argument uses, as the Chronos tools do."""

StreamName = Literal["1p_sell_through", "1p_sell_in", "amazon_inventory"]
BandName = Literal["mean", "p70", "p80", "p90"]
SellInBandName = Literal["p70", "p80", "p90"]
ProductWithheldName = Literal["AMAZON_WEEKS_INVALID", "AMAZON_BAND_INVALID"]
SellInWithheldName = Literal[
    "SOURCING_SNAPSHOT_MISALIGNED",
    "SOURCING_ROW_ABSENT",
    "LEAD_TIME_UNAVAILABLE",
    "LEAD_TIME_BEYOND_HORIZON",
    "ON_HAND_UNAVAILABLE",
    "OPEN_PO_UNAVAILABLE",
]
Instant = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")]
Asin = Annotated[str, StringConstraints(pattern=AMAZON_ASIN_PATTERN)]
Display = Annotated[str, StringConstraints(pattern=r"^-?[0-9]+(\.[0-9])?$")]
Value = Annotated[str, StringConstraints(pattern=r"^-?[0-9]+(\.[0-9]+)?$")]


class _Api(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AmazonFigureV1(_Api):
    """One stored figure: its exact value, its server display and its stream."""

    value: Value
    display: Display
    stream: StreamName


class AmazonSnapshotV1(_Api):
    """Which Data Kiosk retrieval a generation read."""

    marketplace_key: str
    query_period_start: date
    query_period_end: date
    observed_day: date


class AmazonWeekV1(_Api):
    """One forecast week in every band."""

    week_number: Annotated[int, Field(ge=0)]
    week_start: date
    week_end: date
    mean: AmazonFigureV1
    p70: AmazonFigureV1
    p80: AmazonFigureV1
    p90: AmazonFigureV1


class AmazonTotalV1(_Api):
    """Every band summed over the first `window_weeks` weeks."""

    window_weeks: int
    mean: AmazonFigureV1
    p70: AmazonFigureV1
    p80: AmazonFigureV1
    p90: AmazonFigureV1


class AmazonSellInV1(_Api):
    """One band's sell-in estimate with its band sum and lead time, or why it is withheld."""

    band: SellInBandName
    estimate: AmazonFigureV1 | None
    band_sum: AmazonFigureV1 | None
    lead_time_weeks: Annotated[int, Field(ge=1)] | None
    withheld: SellInWithheldName | None

    @model_validator(mode="after")
    def _one_of(self) -> AmazonSellInV1:
        if (self.estimate is None) == (self.withheld is None):
            raise ValueError("a sell-in estimate has a value or a withheld reason, never both")
        return self


class AmazonSellInInputsV1(_Api):
    """The sourcing figures as stored; None is unavailable, never zero."""

    open_purchase_order_units: AmazonFigureV1 | None
    vendor_lead_time_days: AmazonFigureV1 | None
    sellable_on_hand_units: AmazonFigureV1 | None
    sellable_in_transit_units: AmazonFigureV1 | None
    confirmed_units: AmazonFigureV1 | None
    most_recent_submitted_units: AmazonFigureV1 | None
    net_received_units: AmazonFigureV1 | None


class AmazonListRowV1(_Api):
    """One ranked roster row: the product and its totals per view."""

    rank: Annotated[int, Field(ge=1)]
    asin: Asin
    title: str | None
    release_date: date | None
    totals: tuple[AmazonTotalV1, ...]


class AmazonProductV1(_Api):
    """One product's stored item: weeks, totals, sell-in estimates and their inputs."""

    rank: Annotated[int, Field(ge=1)]
    asin: Asin
    title: str | None
    release_date: date | None
    weeks: tuple[AmazonWeekV1, ...]
    totals: tuple[AmazonTotalV1, ...]
    sell_in: tuple[AmazonSellInV1, ...]
    sell_in_inputs: AmazonSellInInputsV1 | None


class AmazonWithheldV1(_Api):
    """A product with forecast rows that isn't served, and why."""

    asin: Asin
    reason: ProductWithheldName


class AmazonPageV1(_Api):
    """One `PAGE#` item: page `page` (from 1) of the ranked roster."""

    page: Annotated[int, Field(ge=1)]
    rows: tuple[AmazonListRowV1, ...]


class AmazonGenerationMetaV1(_Api):
    """One generation's `META` item: what it read, how it serves, and its first page."""

    schema_version: Literal[1]
    generation_id: str
    set_id: str
    published_at: Instant
    input_digest: str
    policy_sha256: str
    forecast_snapshot: AmazonSnapshotV1
    sourcing_snapshot: AmazonSnapshotV1 | None
    aligned: bool
    accuracy: Literal["not_yet_measured"]
    views: tuple[int, ...]
    default_view_weeks: int
    sell_in_bands: tuple[SellInBandName, ...]
    default_band: SellInBandName
    product_count: Annotated[int, Field(ge=0)]
    page_count: Annotated[int, Field(ge=1)]
    withheld: tuple[AmazonWithheldV1, ...]
    first_page: tuple[AmazonListRowV1, ...]


# --- Built once by the publisher -------------------------------------------------------------


def _units(value: int, stream: ForecastStream) -> AmazonFigureV1:
    return AmazonFigureV1(value=str(value), display=str(value), stream=stream.value)


def _days(value: Decimal, stream: ForecastStream) -> AmazonFigureV1:
    """Return a lead time: its exact stored days, shown to one place (half away from zero)."""
    shown = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return AmazonFigureV1(
        value=format(value.normalize(), "f"), display=format(shown, "f"), stream=stream.value
    )


def snapshot_v1(snapshot: SnapshotIdentity) -> AmazonSnapshotV1:
    """Return a snapshot identity in its stored form."""
    return AmazonSnapshotV1(
        marketplace_key=snapshot.marketplace_key,
        query_period_start=snapshot.query_period_start,
        query_period_end=snapshot.query_period_end,
        observed_day=snapshot.observed_day,
    )


def _totals(product: AmazonProductForecast, policy: Policy) -> tuple[AmazonTotalV1, ...]:
    stream = policy.stream(ServedFigure.FORECAST)
    return tuple(
        AmazonTotalV1(
            window_weeks=view,
            mean=_units(product.total(Band.MEAN, view), stream),
            p70=_units(product.total(Band.P70, view), stream),
            p80=_units(product.total(Band.P80, view), stream),
            p90=_units(product.total(Band.P90, view), stream),
        )
        for view in policy.views
    )


def build_list_row(
    product: AmazonProductForecast, policy: Policy, title: str | None
) -> AmazonListRowV1:
    """Return a served product's roster row."""
    return AmazonListRowV1(
        rank=product.rank,
        asin=product.asin,
        title=title,
        release_date=product.release_date,
        totals=_totals(product, policy),
    )


def _optional_units(value: int | None, stream: ForecastStream) -> AmazonFigureV1 | None:
    return None if value is None else _units(value, stream)


def _inputs(product: AmazonProductForecast, policy: Policy) -> AmazonSellInInputsV1 | None:
    inputs = product.sell_in_inputs
    if inputs is None:
        return None
    lead = inputs.vendor_lead_time_days
    return AmazonSellInInputsV1(
        open_purchase_order_units=_optional_units(
            inputs.open_purchase_order_units, policy.stream(ServedFigure.OPEN_PURCHASE_ORDER_UNITS)
        ),
        vendor_lead_time_days=(
            None if lead is None else _days(lead, policy.stream(ServedFigure.VENDOR_LEAD_TIME_DAYS))
        ),
        sellable_on_hand_units=_optional_units(
            inputs.sellable_on_hand_units, policy.stream(ServedFigure.SELLABLE_ON_HAND_UNITS)
        ),
        sellable_in_transit_units=_optional_units(
            inputs.sellable_in_transit_units, policy.stream(ServedFigure.SELLABLE_IN_TRANSIT_UNITS)
        ),
        confirmed_units=_optional_units(
            inputs.confirmed_units, policy.stream(ServedFigure.CONFIRMED_UNITS)
        ),
        most_recent_submitted_units=_optional_units(
            inputs.most_recent_submitted_units,
            policy.stream(ServedFigure.MOST_RECENT_SUBMITTED_UNITS),
        ),
        net_received_units=_optional_units(
            inputs.net_received_units, policy.stream(ServedFigure.NET_RECEIVED_UNITS)
        ),
    )


def build_product(
    product: AmazonProductForecast, policy: Policy, title: str | None
) -> AmazonProductV1:
    """Return a served product's stored item, every figure labelled with its stream."""
    forecast = policy.stream(ServedFigure.FORECAST)
    sell_in = policy.stream(ServedFigure.SELL_IN_ESTIMATE)
    return AmazonProductV1(
        rank=product.rank,
        asin=product.asin,
        title=title,
        release_date=product.release_date,
        weeks=tuple(
            AmazonWeekV1(
                week_number=week.week_number,
                week_start=week.week_start,
                week_end=week.week_end,
                mean=_units(week.mean, forecast),
                p70=_units(week.p70, forecast),
                p80=_units(week.p80, forecast),
                p90=_units(week.p90, forecast),
            )
            for week in product.weeks
        ),
        totals=_totals(product, policy),
        sell_in=tuple(
            AmazonSellInV1(
                band=estimate.band.value,  # pyright: ignore[reportArgumentType]
                estimate=_optional_units(estimate.units, sell_in),
                band_sum=_optional_units(estimate.band_sum_units, forecast),
                lead_time_weeks=estimate.lead_time_weeks,
                withheld=None if estimate.withheld is None else estimate.withheld.value,
            )
            for estimate in product.sell_in
        ),
        sell_in_inputs=_inputs(product, policy),
    )


class MetaParts(BaseModel):
    """What `build_meta` needs beyond the generation and its policy."""

    model_config = ConfigDict(frozen=True)

    generation_id: str
    set_id: str
    published_at: Instant
    input_digest: str
    policy_sha256: str
    first_page: tuple[AmazonListRowV1, ...]
    page_count: int


def build_meta(
    generation: AmazonGeneration, policy: Policy, parts: MetaParts
) -> AmazonGenerationMetaV1:
    """Return the generation's `META` item."""
    return AmazonGenerationMetaV1(
        schema_version=1,
        generation_id=parts.generation_id,
        set_id=parts.set_id,
        published_at=parts.published_at,
        input_digest=parts.input_digest,
        policy_sha256=parts.policy_sha256,
        forecast_snapshot=snapshot_v1(generation.forecast),
        sourcing_snapshot=None if generation.sourcing is None else snapshot_v1(generation.sourcing),
        aligned=generation.aligned,
        accuracy=policy.accuracy.value,
        views=policy.views,
        default_view_weeks=policy.default_view_weeks,
        sell_in_bands=tuple(band.value for band in policy.sell_in_bands),  # pyright: ignore[reportArgumentType]
        default_band=policy.default_band.value,  # pyright: ignore[reportArgumentType]
        product_count=len(generation.products),
        page_count=parts.page_count,
        withheld=tuple(
            AmazonWithheldV1(asin=item.asin, reason=item.reason.value)
            for item in generation.withheld
        ),
        first_page=parts.first_page,
    )
