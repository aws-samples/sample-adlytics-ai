# SPDX-License-Identifier: MIT-0
"""The Amazon forecast read API contract and its pure builders (ADR-165).

Two read-only routes, `GET /api/amazon-forecast` (a ranked page, or one product with `asin`)
and `GET /api/amazon-forecast/status`, and the four `forecast_amazon_*` tools serve one read
layer. Callers may rely on:

- every figure is the publisher's stored `{value, display, stream}`; nothing is computed here;
- freshness ages from the forecast snapshot's observed day, so a weekly retrieval that stops
  arriving goes stale even while the publisher keeps running; a failed last run is a cause too;
- `accuracy` is `not_yet_measured` until ADR-157's scoring for Amazon's forecast exists;
- `contracts/generated/amazon-forecast-api.json` is generated from `API_MODELS`, `API_ROUTES`
  and `API_ENUMS` by `make generate-forecast-schemas`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from domain.forecasting.amazon_boundary import (
    AmazonGenerationMetaV1,
    AmazonListRowV1,
    AmazonProductV1,
    AmazonSnapshotV1,
    Instant,
    ProductWithheldName,
    SellInBandName,
)
from domain.forecasting.read_api import (
    FORECAST_STORE_INCOMPLETE,
    PAGE_INVALID,
    DailySchedule,
    FreshnessCause,
    FreshnessV1,
    api_instant,
    next_check_at,
)
from domain.shared_kernel.errors import DomainError, ValidationError

__all__ = [
    "AMAZON_LIST_ROUTE",
    "AMAZON_STATUS_ROUTE",
    "API_ENUMS",
    "API_MODELS",
    "API_ROUTES",
    "AmazonDetailSource",
    "AmazonForecastDetailV1",
    "AmazonForecastListV1",
    "AmazonForecastStatusV1",
    "AmazonListSource",
    "AmazonPointer",
    "AmazonServing",
    "AmazonStatusSource",
    "amazon_freshness",
    "build_detail",
    "build_list",
    "build_status",
    "store_incomplete",
]

API_ROUTES: Final = ("GET /api/amazon-forecast", "GET /api/amazon-forecast/status")
AMAZON_LIST_ROUTE, AMAZON_STATUS_ROUTE = API_ROUTES

LastAttemptOutcome = Literal[
    "published", "no_op_same_input", "no_forecast_input", "roster_too_large", "failed"
]
_FAILED_OUTCOMES: Final = frozenset({"failed", "roster_too_large"})


class _Api(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AmazonGenerationRefV1(_Api):
    """Which generation answered and what it read."""

    generation_id: str
    published_at: Instant
    forecast_snapshot: AmazonSnapshotV1
    sourcing_snapshot: AmazonSnapshotV1 | None
    aligned: bool


class AmazonLastAttemptV1(_Api):
    """The publisher's last run."""

    outcome: LastAttemptOutcome
    at: Instant
    code: str | None


class _Served(_Api):
    """What every Amazon response carries."""

    schema_version: Literal[1]
    source: Literal["amazon_data_kiosk"]
    generation: AmazonGenerationRefV1 | None
    freshness: FreshnessV1
    accuracy: Literal["not_yet_measured"]
    chronos_available: bool


class AmazonForecastListV1(_Served):
    """One page of the ranked roster, every row's totals per view."""

    outcome: Literal["complete", "no_generation"]
    page: Annotated[int, Field(ge=1)]
    page_count: Annotated[int, Field(ge=1)]
    product_count: Annotated[int, Field(ge=0)]
    withheld_count: Annotated[int, Field(ge=0)]
    views: tuple[int, ...]
    default_view_weeks: int
    sell_in_bands: tuple[SellInBandName, ...]
    default_band: SellInBandName
    rows: tuple[AmazonListRowV1, ...]


class AmazonForecastDetailV1(_Served):
    """One product: found with its stored item, withheld with why, or not in the forecast."""

    outcome: Literal["found", "withheld", "not_in_forecast", "no_generation"]
    asin: str
    product: AmazonProductV1 | None
    withheld_reason: ProductWithheldName | None
    views: tuple[int, ...]
    default_view_weeks: int
    sell_in_bands: tuple[SellInBandName, ...]
    default_band: SellInBandName


class AmazonForecastStatusV1(_Served):
    """The served generation, its freshness, the last run and the next check."""

    outcome: Literal["published", "no_generation"]
    last_attempt: AmazonLastAttemptV1 | None
    next_check_at: Instant | None


API_MODELS: tuple[type[BaseModel], ...] = (
    AmazonForecastListV1,
    AmazonForecastDetailV1,
    AmazonForecastStatusV1,
)
API_ENUMS: Mapping[str, tuple[str, ...]] = {
    "stream": ("1p_sell_through", "1p_sell_in", "amazon_inventory"),
    "band": ("mean", "p70", "p80", "p90"),
    "sell_in_band": ("p70", "p80", "p90"),
    "sell_in_withheld": (
        "SOURCING_SNAPSHOT_MISALIGNED",
        "SOURCING_ROW_ABSENT",
        "LEAD_TIME_UNAVAILABLE",
        "LEAD_TIME_BEYOND_HORIZON",
        "ON_HAND_UNAVAILABLE",
        "OPEN_PO_UNAVAILABLE",
    ),
    "product_withheld": ("AMAZON_WEEKS_INVALID", "AMAZON_BAND_INVALID"),
    "last_attempt": (
        "published",
        "no_op_same_input",
        "no_forecast_input",
        "roster_too_large",
        "failed",
    ),
}


@dataclass(frozen=True, slots=True)
class AmazonPointer:
    """CURRENT as the read path needs it: the generation, its observed day and the last run."""

    generation_id: str | None
    forecast_observed_day: date | None
    last_attempt: AmazonLastAttemptV1 | None


def amazon_freshness(pointer: AmazonPointer, now: datetime, stale_after_days: int) -> FreshnessV1:
    """Fresh, stale with every cause, or unavailable with no generation."""
    observed = pointer.forecast_observed_day
    if pointer.generation_id is None or observed is None:
        return FreshnessV1(
            state="unavailable", age_days=None, stale_after_days=stale_after_days, causes=()
        )
    age = max(0, (now.astimezone(UTC).date() - observed).days)
    causes: list[FreshnessCause] = []
    if age > stale_after_days:
        causes.append("age_over_limit")
    attempt = pointer.last_attempt
    if attempt is not None and attempt.outcome in _FAILED_OUTCOMES:
        causes.append("last_run_failed")
    return FreshnessV1(
        state="stale" if causes else "fresh",
        age_days=age,
        stale_after_days=stale_after_days,
        causes=tuple(sorted(causes)),
    )


def _generation(meta: AmazonGenerationMetaV1 | None) -> AmazonGenerationRefV1 | None:
    if meta is None:
        return None
    return AmazonGenerationRefV1(
        generation_id=meta.generation_id,
        published_at=meta.published_at,
        forecast_snapshot=meta.forecast_snapshot,
        sourcing_snapshot=meta.sourcing_snapshot,
        aligned=meta.aligned,
    )


@dataclass(frozen=True, slots=True)
class AmazonServing:
    """The policy's views and sell-in bands, as every response states them."""

    views: tuple[int, ...]
    default_view_weeks: int
    sell_in_bands: tuple[SellInBandName, ...]
    default_band: SellInBandName


@dataclass(frozen=True, slots=True)
class AmazonListSource:
    """What one list response is built from: the pointer, META and the requested page's rows."""

    pointer: AmazonPointer
    meta: AmazonGenerationMetaV1 | None
    page: int
    rows: tuple[AmazonListRowV1, ...]
    freshness: FreshnessV1
    chronos_available: bool
    serving: AmazonServing


def build_list(source: AmazonListSource) -> AmazonForecastListV1:
    """Return one stored page; a page past the generation's last is refused `PAGE_INVALID`."""
    meta = source.meta
    serving = source.serving
    if meta is not None and source.page > meta.page_count:
        raise ValidationError(PAGE_INVALID, f"page {source.page} is past the last page.")
    return AmazonForecastListV1(
        schema_version=1,
        source="amazon_data_kiosk",
        generation=_generation(meta),
        freshness=source.freshness,
        accuracy="not_yet_measured",
        chronos_available=source.chronos_available,
        outcome="no_generation" if meta is None else "complete",
        page=source.page,
        page_count=1 if meta is None else meta.page_count,
        product_count=0 if meta is None else meta.product_count,
        withheld_count=0 if meta is None else len(meta.withheld),
        views=serving.views,
        default_view_weeks=serving.default_view_weeks,
        sell_in_bands=serving.sell_in_bands,
        default_band=serving.default_band,
        rows=source.rows,
    )


@dataclass(frozen=True, slots=True)
class AmazonDetailSource:
    """What one product response is built from."""

    asin: str
    meta: AmazonGenerationMetaV1 | None
    product: AmazonProductV1 | None
    freshness: FreshnessV1
    chronos_available: bool
    serving: AmazonServing


def build_detail(source: AmazonDetailSource) -> AmazonForecastDetailV1:
    """Return the stored product, or say it is withheld or not in Amazon's forecast."""
    meta = source.meta
    serving = source.serving
    withheld: ProductWithheldName | None = (
        None
        if meta is None
        else next((item.reason for item in meta.withheld if item.asin == source.asin), None)
    )
    if meta is None:
        outcome: Literal["found", "withheld", "not_in_forecast", "no_generation"] = "no_generation"
    elif source.product is not None:
        outcome = "found"
    elif withheld is not None:
        outcome = "withheld"
    else:
        outcome = "not_in_forecast"
    return AmazonForecastDetailV1(
        schema_version=1,
        source="amazon_data_kiosk",
        generation=_generation(meta),
        freshness=source.freshness,
        accuracy="not_yet_measured",
        chronos_available=source.chronos_available,
        outcome=outcome,
        asin=source.asin,
        product=source.product,
        withheld_reason=withheld,
        views=serving.views,
        default_view_weeks=serving.default_view_weeks,
        sell_in_bands=serving.sell_in_bands,
        default_band=serving.default_band,
    )


@dataclass(frozen=True, slots=True)
class AmazonStatusSource:
    """What the status response is built from."""

    pointer: AmazonPointer
    meta: AmazonGenerationMetaV1 | None
    freshness: FreshnessV1
    chronos_available: bool
    now: datetime
    schedule: DailySchedule | None


def build_status(source: AmazonStatusSource) -> AmazonForecastStatusV1:
    """Return the generation, freshness, last run and the next scheduled check."""
    return AmazonForecastStatusV1(
        schema_version=1,
        source="amazon_data_kiosk",
        generation=_generation(source.meta),
        freshness=source.freshness,
        accuracy="not_yet_measured",
        chronos_available=source.chronos_available,
        outcome="no_generation" if source.meta is None else "published",
        last_attempt=source.pointer.last_attempt,
        next_check_at=None
        if source.schedule is None
        else api_instant(next_check_at(source.now, source.schedule)),
    )


def store_incomplete(detail: str) -> DomainError:
    """Refuse a read whose CURRENT names a generation the table lacks a META for."""
    return DomainError(FORECAST_STORE_INCOMPLETE, detail)
