# SPDX-License-Identifier: MIT-0
"""The four Amazon forecast tools over the shared Amazon read service (ADR-165).

Callers may rely on:
- every figure is one the publisher stored, as its stored `display`; nothing is summed, averaged
  or extended here, so a total or an estimate is only ever the publisher's;
- every response carries its grain, units, basis, coverage, freshness and a non-additivity rule,
  and a qualifier for each stream it states (`STREAM`). Amazon's forecast bands and totals carry
  `ACCURACY_NOT_MEASURED`; a P70/P80/P90 total or a sell-in estimate carries `BAND_SUM`; a sell-in
  estimate carries `ESTIMATE` and never reads as an order. Sourcing and stock figures carry their
  stream and freshness only;
- arguments are validated here, each failure refused `FORECAST_ARGUMENT_INVALID` with
  `context.rule`: ASINs trimmed and upper-cased, each once, `view_weeks` in {4, 8, 13} and
  `band` in {p70, p80, p90}.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Final

from adapters.inbound.forecast_read.amazon_service import AmazonForecastReadService, AmazonProducts
from adapters.inbound.forecast_read.service import ReadContext, ReadResult
from domain.forecasting import read_api
from domain.forecasting.amazon_boundary import (
    AmazonFigureV1,
    AmazonListRowV1,
    AmazonProductV1,
    AmazonSellInV1,
    AmazonTotalV1,
)
from domain.forecasting.amazon_read_api import AmazonPointer, amazon_freshness
from domain.forecasting.read_api import FreshnessV1
from domain.narrative.publication import AnswerQualifier, QualifierKind
from domain.narrative.shaped_response import (
    ClaimField,
    DescriptorField,
    Metadata,
    ResponseData,
    ShapedResponse,
    UnitKind,
    Units,
    non_additivity,
)
from domain.shared_kernel.errors import ValidationError
from domain.shared_kernel.provenance import FreshnessStatus, MeasurementBasis, Suppression
from domain.shared_kernel.values import Grain

__all__ = [
    "BAND_SUM_TOTAL",
    "ESTIMATE_RENDERING",
    "AmazonForecastTool",
    "AmazonToolRequest",
    "band_sum_sell_in",
    "handle_amazon",
]


class AmazonForecastTool(StrEnum):
    """The four Amazon forecast tools, by their declared names."""

    LIST = "forecast_amazon_list_asins"
    QUERY = "forecast_amazon_query_asins"
    COMPARE = "forecast_amazon_compare_asins"
    SELL_IN = "forecast_sell_in_estimate"


_ARGUMENTS: Final[Mapping[AmazonForecastTool, frozenset[str]]] = {
    AmazonForecastTool.LIST: frozenset({"asin", "view_weeks"}),
    AmazonForecastTool.QUERY: frozenset({"asins", "view_weeks"}),
    AmazonForecastTool.COMPARE: frozenset({"asins", "view_weeks"}),
    AmazonForecastTool.SELL_IN: frozenset({"asins", "band"}),
}
_MIN_ASINS: Final = {
    AmazonForecastTool.QUERY: 1,
    AmazonForecastTool.COMPARE: 2,
    AmazonForecastTool.SELL_IN: 1,
}
_NO_SUPPRESSION: Final = Suppression(rows_suppressed=False)
_COUNT: Final = Units(UnitKind.COUNT)
_FACT: Final = "amazon_demand_forecast"

STREAM_RENDERINGS: Final[Mapping[str, str]] = {
    "1p_sell_through": (
        "Stream: 1P sell-through. Amazon's forecast is of customer demand on Amazon, in units."
    ),
    "1p_sell_in": (
        "Stream: 1P sell-in. Open purchase orders, lead time and the sell-in estimate are about "
        "what Amazon buys from the vendor."
    ),
    "amazon_inventory": (
        "Stream: Amazon inventory. On-hand and in-transit units are Amazon's stock position on "
        "the retrieval day, not a flow."
    ),
}
ACCURACY_RENDERING: Final = (
    "This is Amazon's forecast from Vendor Central; its accuracy is not yet measured."
)
BAND_SUM_TOTAL: Final = (
    "A P70, P80 or P90 total is the sum of that weekly percentile: an upper sum, not the "
    "percentile of the total. Only the mean adds across weeks."
)
ESTIMATE_RENDERING: Final = (
    "The sell-in estimate is an estimate, not what Amazon will order. It is based on an Amazon "
    "forecast whose accuracy is not yet measured, and in-transit units are shown, not subtracted."
)
BACKORDER_RENDERING: Final = (
    "Amazon's sellable on-hand counts the units in its fulfillment centers in sellable "
    "condition, with backorders counted as negative units, so a negative on-hand means Amazon's "
    "backorders exceed its sellable units. The figure is shown as Amazon reports it."
)
_CAUSE_WORDS: Final = {
    "age_over_limit": "Amazon's newest weekly forecast is older than the freshness limit",
    "last_run_failed": "the last publish of Amazon's forecast failed",
}
_WITHHELD_WORDS: Final = {
    "SOURCING_SNAPSHOT_MISALIGNED": (
        "the sourcing and forecast snapshots are from different retrievals"
    ),
    "SOURCING_ROW_ABSENT": "the product is not in this vendor's sourcing data",
    "LEAD_TIME_UNAVAILABLE": "its vendor lead time is unavailable",
    "LEAD_TIME_BEYOND_HORIZON": "its lead time is longer than Amazon's forecast horizon",
    "ON_HAND_UNAVAILABLE": "its on-hand inventory is unavailable",
    "OPEN_PO_UNAVAILABLE": "its open purchase-order units are unavailable",
}
_PRODUCT_WITHHELD_WORDS: Final = {
    "AMAZON_WEEKS_INVALID": "Amazon's forecast weeks for it are incomplete",
    "AMAZON_BAND_INVALID": "Amazon's forecast values for it are invalid",
}


def band_sum_sell_in(band: str) -> str:
    """State what a sell-in estimate at one band sums (R6)."""
    name = band.upper()
    return (
        f"The sell-in estimate uses the sum of weekly {name} forecasts over the lead time: an "
        f"upper sum, not the {name} of lead-time demand."
    )


@dataclass(frozen=True)
class AmazonToolRequest:
    """One tool call: the tool, the wire arguments, the adapter clock and the correlation id."""

    tool: AmazonForecastTool
    arguments: Mapping[str, object]
    computed_at: datetime
    correlation_id: str

    def __post_init__(self) -> None:
        if self.computed_at.tzinfo is None:
            raise ValueError("computed_at is timezone-aware")


@dataclass(frozen=True)
class _Arguments:
    asins: tuple[str, ...]
    view_weeks: int
    band: str


def _refuse(rule: str, description: str) -> ValidationError:
    return ValidationError(read_api.FORECAST_ARGUMENT_INVALID, description, context={"rule": rule})


def _asin(value: object) -> str:
    if not isinstance(value, str):
        raise _refuse("asin_format", "An ASIN is 10 letters or digits.")
    try:
        return read_api.parse_asin(value.strip())
    except ValidationError:
        raise _refuse("asin_format", "An ASIN is 10 letters or digits.") from None


def _parse(
    tool: AmazonForecastTool, raw: Mapping[str, object], service: AmazonForecastReadService
) -> _Arguments:
    policy = service.policy
    if set(raw) - _ARGUMENTS[tool]:
        raise _refuse("unknown_argument", f"{tool.value} takes only {sorted(_ARGUMENTS[tool])}.")
    view = raw.get("view_weeks", policy.default_view_weeks)
    if isinstance(view, bool) or not isinstance(view, int) or view not in policy.views:
        raise _refuse("view_unknown", f"view_weeks is one of {list(policy.views)}.")
    bands = [band.value for band in policy.sell_in_bands]
    band = raw.get("band", policy.default_band.value)
    if band not in bands:
        raise _refuse("band_unknown", f"band is one of {bands}.")
    if tool in _MIN_ASINS:
        listed = raw.get("asins")
        if not isinstance(listed, list):
            raise _refuse("asins_count", "asins is a list of ASINs.")
        values: list[object] = list(listed)  # pyright: ignore[reportUnknownArgumentType]
        limit = policy.limits.compare_max_asins
        if not _MIN_ASINS[tool] <= len(values) <= limit:
            raise _refuse("asins_count", f"Give {_MIN_ASINS[tool]} to {limit} ASINs.")
        asins = tuple(_asin(value) for value in values)
        if len(set(asins)) != len(asins):
            raise _refuse("asins_unique", "Each ASIN may appear once.")
    elif "asin" in raw:
        asins = (_asin(raw["asin"]),)
    else:
        asins = ()
    return _Arguments(asins, view, str(band))


@dataclass
class _Draft:
    """The response being built: rows, narrative lines, claim lines and qualifiers needed."""

    narrative: list[str] = field(default_factory=list[str])
    claims: list[int] = field(default_factory=list[int])
    values: list[dict[str, str | int | Decimal | None]] = field(
        default_factory=list[dict[str, str | int | Decimal | None]]
    )
    streams: list[str] = field(default_factory=list[str])
    kinds: list[QualifierKind] = field(default_factory=list[QualifierKind])
    sell_in_bands: list[str] = field(default_factory=list[str])

    def claim(self, line: str) -> None:
        self.claims.append(len(self.narrative))
        self.narrative.append(line)

    def stream(self, figure: AmazonFigureV1 | None) -> None:
        if figure is not None and figure.stream not in self.streams:
            self.streams.append(figure.stream)

    def needs(self, kind: QualifierKind) -> None:
        if kind not in self.kinds:
            self.kinds.append(kind)


def _shown(figure: AmazonFigureV1 | None) -> str | None:
    return None if figure is None else figure.display


@dataclass(frozen=True)
class _Frame:
    """What every response shares: the request, the read, its freshness and the arguments."""

    request: AmazonToolRequest
    read: AmazonProducts
    freshness: FreshnessV1
    arguments: _Arguments

    @property
    def pointer(self) -> AmazonPointer:
        return self.read.pointer

    def provenance(self) -> str:
        meta = self.read.meta
        if meta is None:
            return "Amazon hasn't published a demand forecast for this vendor yet."
        sourcing = meta.sourcing_snapshot
        sourced = (
            ""
            if sourcing is None
            else f"; sourcing and inventory retrieved {sourcing.observed_day}"
        )
        return (
            f"Amazon's forecast retrieved {meta.forecast_snapshot.observed_day}{sourced}, "
            f"published {meta.published_at}."
        )


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


def _end_of(day: date) -> datetime:
    return datetime.combine(day, time.max, tzinfo=UTC)


def _qualifiers(frame: _Frame, draft: _Draft) -> list[AnswerQualifier]:
    qualifiers = [
        AnswerQualifier(QualifierKind.STREAM, STREAM_RENDERINGS[stream], ("metadata.facts_read",))
        for stream in draft.streams
    ]
    if QualifierKind.ACCURACY_NOT_MEASURED in draft.kinds:
        qualifiers.append(
            AnswerQualifier(
                QualifierKind.ACCURACY_NOT_MEASURED,
                ACCURACY_RENDERING,
                ("metadata.measurement_basis",),
            )
        )
    if QualifierKind.BAND_SUM in draft.kinds:
        qualifiers.append(
            AnswerQualifier(QualifierKind.BAND_SUM, BAND_SUM_TOTAL, ("metadata.measurement_basis",))
        )
    for band in draft.sell_in_bands:
        qualifiers.append(
            AnswerQualifier(
                QualifierKind.BAND_SUM, band_sum_sell_in(band), ("metadata.measurement_basis",)
            )
        )
    if QualifierKind.ESTIMATE in draft.kinds:
        qualifiers.append(
            AnswerQualifier(
                QualifierKind.ESTIMATE, ESTIMATE_RENDERING, ("metadata.measurement_basis",)
            )
        )
    if QualifierKind.BACKORDER in draft.kinds:
        qualifiers.append(
            AnswerQualifier(QualifierKind.BACKORDER, BACKORDER_RENDERING, ("metadata.facts_read",))
        )
    if frame.freshness.state == "stale":
        reason = "; ".join(_CAUSE_WORDS[cause] for cause in frame.freshness.causes)
        qualifiers.append(
            AnswerQualifier(
                QualifierKind.STALE,
                f"This forecast is stale: {reason}.",
                ("metadata.freshness_status", "metadata.freshness_reason"),
            )
        )
    return qualifiers


@dataclass(frozen=True)
class _Shape:
    grain: Grain
    claim_fields: tuple[ClaimField, ...]
    descriptors: tuple[str, ...]
    coverage: tuple[date, date]
    basis: tuple[MeasurementBasis, ...] = (MeasurementBasis.AMAZON_FORECAST,)
    truncated_line: str | None = None


def _respond(frame: _Frame, draft: _Draft, shape: _Shape) -> ShapedResponse:
    qualifiers = _qualifiers(frame, draft)
    if shape.truncated_line is not None:
        qualifiers.append(
            AnswerQualifier(QualifierKind.TRUNCATED, shape.truncated_line, ("metadata.truncated",))
        )
    stale = frame.freshness.state == "stale"
    meta = frame.read.meta
    loaded = (
        None if meta is None else datetime.fromisoformat(meta.published_at.replace("Z", "+00:00"))
    )
    return ShapedResponse(
        data=ResponseData(
            values=tuple(draft.values),
            units=_COUNT if draft.values else None,
            grain=shape.grain,
            claim_fields=shape.claim_fields if draft.values else (),
            descriptor_fields=tuple(DescriptorField(name) for name in shape.descriptors)
            if draft.values
            else (),
            claim_narrative_indices=tuple(draft.claims),
            additivity=non_additivity(shape.grain.dimensions, "products or forecast weeks"),
        ),
        narrative=(*draft.narrative, *(qualifier.rendering for qualifier in qualifiers)),
        metadata=Metadata(
            facts_read=(_FACT,),
            measurement_basis=shape.basis,
            coverage_start=_midnight(shape.coverage[0]),
            coverage_end=_end_of(shape.coverage[1]),
            freshness_status=FreshnessStatus.STALE if stale else FreshnessStatus.FRESH,
            freshness_reason=None
            if not stale
            else "; ".join(_CAUSE_WORDS[cause] for cause in frame.freshness.causes),
            suppression=_NO_SUPPRESSION,
            row_count=len(draft.values),
            computed_at=frame.request.computed_at,
            correlation_id=frame.request.correlation_id,
            loaded_at=loaded,
            qualifiers=tuple(qualifiers),
            truncated=shape.truncated_line is not None,
        ),
    )


_BAND_FIELDS: Final = (
    ClaimField("mean", _COUNT, "Amazon forecast, mean (units)"),
    ClaimField("p70", _COUNT, "Amazon forecast, P70 (units)"),
    ClaimField("p80", _COUNT, "Amazon forecast, P80 (units)"),
    ClaimField("p90", _COUNT, "Amazon forecast, P90 (units)"),
)


def _total(totals: Sequence[AmazonTotalV1], view: int) -> AmazonTotalV1:
    return next(total for total in totals if total.window_weeks == view)


def _total_row(
    row: AmazonListRowV1 | AmazonProductV1, view: int
) -> dict[str, str | int | Decimal | None]:
    total = _total(row.totals, view)
    return {
        "asin": row.asin,
        "title": row.title,
        "window_weeks": view,
        "mean": total.mean.display,
        "p70": total.p70.display,
        "p80": total.p80.display,
        "p90": total.p90.display,
    }


def _no_generation(frame: _Frame, draft: _Draft) -> bool:
    if frame.read.meta is not None:
        return False
    draft.claim(
        "Amazon hasn't published a demand forecast for this vendor. Amazon forecasts only "
        "products a vendor manufactures (NO_AMAZON_FORECAST)."
    )
    return True


def _absent(frame: _Frame, draft: _Draft, pair: tuple[str, AmazonProductV1 | None]) -> bool:
    asin, product = pair
    if product is not None:
        return False
    meta = frame.read.meta
    reason = (
        None
        if meta is None
        else next((item.reason for item in meta.withheld if item.asin == asin), None)
    )
    if reason is None:
        draft.claim(f"{asin} is not in Amazon's forecast.")
    else:
        draft.claim(
            f"{asin} isn't served: {_PRODUCT_WITHHELD_WORDS[reason]} (withheld as {reason})."
        )
    return True


def _coverage(frame: _Frame, products: Sequence[AmazonProductV1], view: int) -> tuple[date, date]:
    starts = [product.weeks[0].week_start for product in products if product.weeks]
    if starts:
        first = min(starts)
        return first, first + timedelta(weeks=view, days=-1)
    meta = frame.read.meta
    day = (
        frame.request.computed_at.astimezone(UTC).date()
        if meta is None
        else meta.forecast_snapshot.observed_day
    )
    return day, day


def _forecast_kinds(draft: _Draft, figure: AmazonFigureV1) -> None:
    draft.stream(figure)
    draft.needs(QualifierKind.ACCURACY_NOT_MEASURED)


def _list(frame: _Frame, rows: Sequence[AmazonListRowV1], truncated: str | None) -> ShapedResponse:
    view = frame.arguments.view_weeks
    draft = _Draft()
    draft.claim(frame.provenance())
    if not _no_generation(frame, draft):
        for row in rows:
            draft.values.append(_total_row(row, view))
            _forecast_kinds(draft, _total(row.totals, view).mean)
        if rows:
            draft.needs(QualifierKind.BAND_SUM)
    meta = frame.read.meta
    day = (
        frame.request.computed_at.astimezone(UTC).date()
        if meta is None
        else meta.forecast_snapshot.observed_day
    )
    return _respond(
        frame,
        draft,
        _Shape(
            grain=Grain(("asin",)),
            claim_fields=_BAND_FIELDS,
            descriptors=("asin", "title", "window_weeks"),
            coverage=(day, day),
            truncated_line=truncated,
        ),
    )


def _query(frame: _Frame, products: Sequence[tuple[str, AmazonProductV1 | None]]) -> ShapedResponse:
    view = frame.arguments.view_weeks
    draft = _Draft()
    draft.claim(frame.provenance())
    found: list[AmazonProductV1] = []
    if not _no_generation(frame, draft):
        for asin, product in products:
            if _absent(frame, draft, (asin, product)) or product is None:
                continue
            found.append(product)
            for week in product.weeks[:view]:
                draft.values.append(
                    {
                        "asin": asin,
                        "week_number": week.week_number,
                        "week_start": week.week_start.isoformat(),
                        "mean": week.mean.display,
                        "p70": week.p70.display,
                        "p80": week.p80.display,
                        "p90": week.p90.display,
                    }
                )
                _forecast_kinds(draft, week.mean)
            total = _total(product.totals, view)
            draft.claim(
                f"Amazon's stored {view}-week forecast total for {asin}: mean "
                f"{total.mean.display} units, P80 {total.p80.display} units."
            )
            draft.needs(QualifierKind.BAND_SUM)
    return _respond(
        frame,
        draft,
        _Shape(
            grain=Grain(("asin", "week_start")),
            claim_fields=_BAND_FIELDS,
            descriptors=("asin", "week_number", "week_start"),
            coverage=_coverage(frame, found, view),
        ),
    )


def _compare(
    frame: _Frame, products: Sequence[tuple[str, AmazonProductV1 | None]]
) -> ShapedResponse:
    view = frame.arguments.view_weeks
    draft = _Draft()
    draft.claim(frame.provenance())
    found: list[AmazonProductV1] = []
    if not _no_generation(frame, draft):
        for asin, product in products:
            if _absent(frame, draft, (asin, product)) or product is None:
                continue
            found.append(product)
            draft.values.append(_total_row(product, view))
            _forecast_kinds(draft, _total(product.totals, view).mean)
            draft.needs(QualifierKind.BAND_SUM)
    return _respond(
        frame,
        draft,
        _Shape(
            grain=Grain(("asin",)),
            claim_fields=_BAND_FIELDS,
            descriptors=("asin", "title", "window_weeks"),
            coverage=_coverage(frame, found, view),
        ),
    )


_SELL_IN_FIELDS: Final = (
    ClaimField("sell_in_estimate", _COUNT, "1P sell-in estimate (units)"),
    ClaimField("band_sum_over_lead_time", _COUNT, "Weekly forecasts summed over the lead time"),
    ClaimField("lead_time_weeks", _COUNT, "Lead time, whole weeks (rounded up)"),
    ClaimField("sellable_on_hand_units", _COUNT, "Amazon sellable on-hand (units)"),
    ClaimField("open_purchase_order_units", _COUNT, "Open purchase-order units"),
    ClaimField(
        "sellable_in_transit_units", _COUNT, "Amazon sellable in-transit (units, not subtracted)"
    ),
)


def _sell_in_row(
    estimate: AmazonSellInV1, product: AmazonProductV1
) -> dict[str, str | int | Decimal | None]:
    inputs = product.sell_in_inputs
    return {
        "asin": product.asin,
        "band": estimate.band,
        "withheld_reason": estimate.withheld,
        "sell_in_estimate": _shown(estimate.estimate),
        "band_sum_over_lead_time": _shown(estimate.band_sum),
        "lead_time_weeks": estimate.lead_time_weeks,
        "vendor_lead_time_days": None if inputs is None else _shown(inputs.vendor_lead_time_days),
        "sellable_on_hand_units": None if inputs is None else _shown(inputs.sellable_on_hand_units),
        "open_purchase_order_units": None
        if inputs is None
        else _shown(inputs.open_purchase_order_units),
        "sellable_in_transit_units": None
        if inputs is None
        else _shown(inputs.sellable_in_transit_units),
    }


def _sell_in(
    frame: _Frame, products: Sequence[tuple[str, AmazonProductV1 | None]]
) -> ShapedResponse:
    band = frame.arguments.band
    draft = _Draft()
    draft.claim(frame.provenance())
    found: list[AmazonProductV1] = []
    if not _no_generation(frame, draft):
        for asin, product in products:
            if _absent(frame, draft, (asin, product)) or product is None:
                continue
            found.append(product)
            estimate = next(item for item in product.sell_in if item.band == band)
            draft.values.append(_sell_in_row(estimate, product))
            inputs = product.sell_in_inputs
            if inputs is not None:
                for figure in (
                    inputs.open_purchase_order_units,
                    inputs.vendor_lead_time_days,
                    inputs.sellable_on_hand_units,
                    inputs.sellable_in_transit_units,
                ):
                    draft.stream(figure)
                on_hand = inputs.sellable_on_hand_units
                if on_hand is not None and Decimal(on_hand.value) < 0:
                    draft.needs(QualifierKind.BACKORDER)
            if estimate.estimate is None:
                reason = str(estimate.withheld)
                draft.claim(
                    f"No sell-in estimate for {asin}: {_WITHHELD_WORDS[reason]} "
                    f"(withheld as {reason})."
                )
                continue
            draft.stream(estimate.estimate)
            draft.needs(QualifierKind.ESTIMATE)
            if band not in draft.sell_in_bands:
                draft.sell_in_bands.append(band)
            summed = "" if estimate.band_sum is None else estimate.band_sum.display
            draft.claim(
                f"Estimated 1P sell-in for {asin} at {band.upper()}: {estimate.estimate.display} "
                f"units ({summed} units of {band.upper()} forecast over "
                f"{estimate.lead_time_weeks} weeks of lead time, minus on-hand and open purchase "
                "orders)."
            )
    basis = (
        MeasurementBasis.MODELLED,
        MeasurementBasis.AMAZON_FORECAST,
        MeasurementBasis.RETAIL_ACTUAL,
    )
    return _respond(
        frame,
        draft,
        _Shape(
            grain=Grain(("asin",)),
            claim_fields=_SELL_IN_FIELDS,
            descriptors=("asin", "band", "withheld_reason", "vendor_lead_time_days"),
            coverage=_coverage(frame, found, 1),
            basis=basis,
        ),
    )


def handle_amazon(
    request: AmazonToolRequest, service: AmazonForecastReadService, context: ReadContext
) -> ReadResult[ShapedResponse]:
    """Answer one Amazon forecast tool call from stored figures only, with its `items_read`."""
    arguments = _parse(request.tool, request.arguments, service)
    if request.tool is AmazonForecastTool.LIST and not arguments.asins:
        lookup = service.list_lookup(1, context)
        page, meta = lookup.response, lookup.read.meta
        frame = _Frame(request, lookup.read, page.freshness, arguments)
        truncated = (
            None
            if meta is None or page.product_count <= len(page.rows)
            else (
                f"This list is truncated: it covers the top {len(page.rows)} of "
                f"{page.product_count:,} products (page 1 of {page.page_count:,}); ask about any "
                "other product by its ASIN."
            )
        )
        return ReadResult(_list(frame, page.rows, truncated), 2)
    asins = arguments.asins
    read = service.products(asins)
    frame = _Frame(
        request,
        read,
        amazon_freshness(read.pointer, context.now, service.policy.limits.stale_after_days),
        arguments,
    )
    pairs = tuple(zip(asins, read.products, strict=True))
    if request.tool is AmazonForecastTool.LIST:
        rows = tuple(
            AmazonListRowV1(
                rank=product.rank,
                asin=product.asin,
                title=product.title,
                release_date=product.release_date,
                totals=product.totals,
            )
            for _, product in pairs
            if product is not None
        )
        response = _list(frame, rows, None)
        if not rows and read.meta is not None:
            response = _query(frame, pairs)
        return ReadResult(response, 2 + len(asins))
    builders = {
        AmazonForecastTool.QUERY: _query,
        AmazonForecastTool.COMPARE: _compare,
        AmazonForecastTool.SELL_IN: _sell_in,
    }
    return ReadResult(builders[request.tool](frame, pairs), 2 + len(asins))
