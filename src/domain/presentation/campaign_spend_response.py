# SPDX-License-Identifier: MIT-0
"""The Campaigns body's served spend response block and its exact codec (ADR-164).

The bake builds one block per channel filter from the stored records of its revision. The block
is display data: every readout names its campaign by its safe display signature, never a
canonical selector, and every figure is the stored record's own, written beside its display
string. Reason text, next steps and labels are the policy's server text, carried verbatim.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Final, cast

from domain.presentation.campaign_attribution import (
    SafeCampaignDisplaySignature,
    safe_campaign_display_signature_from_payload,
    safe_campaign_display_signature_payload,
)
from domain.presentation.currency_display import currency_display_text, currency_display_value
from domain.saturation.policy import Unavailable, WithheldReason
from domain.saturation.readout import BlockStatus
from domain.saturation.store import CurveState
from domain.saturation.weekly import SpendResponseSpan
from domain.semantics.calendar_periods import day_label
from domain.shared_kernel.provenance import FreshnessStatus

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Mapping

    from domain.saturation.policy import SpendResponsePolicy
    from domain.saturation.readout import CampaignSpendReadout, EstateSpendResponse
    from domain.saturation.weekly import CampaignKey

SPEND_RESPONSE_KEY: Final = "spend_response"
BLOCK_LABELS: Final = ("attributed", "projection", "readout_range")
"""The labels every block states: attributed, a projection, and what its ranges mean."""


def decimal_text(value: float) -> str:
    """Write a stored float as plain decimal text, exactly: `1.2345e-05` is `0.000012345`."""
    if not math.isfinite(value):
        raise ValueError("a spend response figure is finite.")
    return format(Decimal(repr(value)), "f")


@dataclass(frozen=True, slots=True)
class SpendResponseValue:
    """One figure: its stored value, and for money its two-place display (ADR-084)."""

    value: float
    display: str | None


def money(value: float) -> SpendResponseValue:
    """Return a currency figure with its served display value."""
    return SpendResponseValue(value, currency_display_value(decimal_text(value)))


def ratio(value: float) -> SpendResponseValue:
    """Return a ratio figure, which has no display value."""
    return SpendResponseValue(value, None)


@dataclass(frozen=True, slots=True)
class SpendResponseBand:
    """A ratio's 10th, 50th and 90th percentiles over the stored draws."""

    p10: SpendResponseValue
    p50: SpendResponseValue
    p90: SpendResponseValue


@dataclass(frozen=True, slots=True)
class SpendResponseReadoutView:
    """One published curve as the block shows it."""

    signature: SafeCampaignDisplaySignature
    state: CurveState
    usable_weeks: int
    settled_weeks: int
    first_usable_start: date
    last_usable_end: date
    fitted_spend_min: SpendResponseValue
    fitted_spend_max: SpendResponseValue
    reference_spend: SpendResponseValue
    average_roas: SpendResponseValue
    next_dollar_roas: SpendResponseBand
    fitted_range_label: str


@dataclass(frozen=True, slots=True)
class SpendResponseReasonCount:
    """How many campaigns of the filter one withheld reason covers, and its server text."""

    reason: WithheldReason
    count: int
    text: str
    next_step: str


@dataclass(frozen=True, slots=True)
class CampaignSpendResponseBlock:
    """One channel filter's served spend response block.

    `available`: the span, the counts over the whole filter population and up to
    `serving.list_max` published readouts. `unavailable`: only the reason, its text and next
    step. `revision` and `shards` name the bake's curve shards; the route reads a campaign's
    stored record from them.
    """

    status: BlockStatus
    variant: str
    revision: str
    shards: int
    labels: tuple[tuple[str, str], ...]
    unavailable_reason: Unavailable | None = None
    unavailable_text: str | None = None
    unavailable_next_step: str | None = None
    span: SpendResponseSpan | None = None
    freshness: FreshnessStatus | None = None
    currency: str | None = None
    published_count: int = 0
    shown_count: int = 0
    omitted_published_count: int = 0
    reasons: tuple[SpendResponseReasonCount, ...] = ()
    spend_share_with_curve: SpendResponseValue | None = None
    readouts: tuple[SpendResponseReadoutView, ...] = ()

    def __post_init__(self) -> None:
        unavailable = self.status is BlockStatus.UNAVAILABLE
        if unavailable != (self.unavailable_reason is not None) or unavailable != (
            self.unavailable_text is not None and self.unavailable_next_step is not None
        ):
            raise ValueError("an unavailable block, and only one, states its reason and text.")
        if unavailable and (self.span is not None or self.readouts or self.reasons or self.shards):
            raise ValueError("an unavailable block holds no figure and no curve shard.")
        if not unavailable and (self.span is None or self.shards < 1):
            raise ValueError("an available block states its span and its curve shards.")
        if self.shown_count != len(self.readouts) or (
            self.published_count != self.shown_count + self.omitted_published_count
        ):
            raise ValueError("a block's published counts are its shown and omitted readouts.")
        if not self.revision.strip() or not self.variant.strip():
            raise ValueError("a block names its variant and bake revision.")

    @property
    def fitted_through(self) -> date | None:
        """The last day of the fitted span."""
        return None if self.span is None else self.span.end


@dataclass(frozen=True, slots=True)
class ServedSpendResponseRequest:
    """A filter's domain block, the bake revision and shard count, and display names."""

    estate: EstateSpendResponse
    revision: str
    shards: int
    signatures: Mapping[CampaignKey, SafeCampaignDisplaySignature]
    policy: SpendResponsePolicy


def fitted_range_label(readout: CampaignSpendReadout, policy: SpendResponsePolicy) -> str:
    """Return the fitted-range label with this campaign's own spend range, weeks and dates."""
    low, high = readout.fitted_spend_min, readout.fitted_spend_max
    start, end = readout.first_usable_start, readout.last_usable_end
    if low is None or high is None or start is None or end is None or readout.currency is None:
        raise ValueError("a fitted range label needs the campaign's usable weeks.")
    return (
        policy.label("fitted_range")
        .replace("{min}", currency_display_text(decimal_text(low), readout.currency))
        .replace("{max}", currency_display_text(decimal_text(high), readout.currency))
        .replace("{n}", str(readout.usable_weeks))
        .replace("{m}", str(readout.settled_weeks))
        .replace("{start}", day_label(start))
        .replace("{end}", day_label(end))
    )


def _readout_view(
    readout: CampaignSpendReadout,
    signature: SafeCampaignDisplaySignature,
    policy: SpendResponsePolicy,
) -> SpendResponseReadoutView:
    band = readout.next_dollar_roas
    values = (
        readout.state,
        readout.first_usable_start,
        readout.last_usable_end,
        readout.fitted_spend_min,
        readout.fitted_spend_max,
        readout.reference_spend,
        readout.average_roas,
    )
    if band is None or any(value is None for value in values):
        raise ValueError("a block lists published curves only.")
    return SpendResponseReadoutView(
        signature,
        cast("CurveState", readout.state),
        readout.usable_weeks,
        readout.settled_weeks,
        cast("date", readout.first_usable_start),
        cast("date", readout.last_usable_end),
        money(cast("float", readout.fitted_spend_min)),
        money(cast("float", readout.fitted_spend_max)),
        money(cast("float", readout.reference_spend)),
        ratio(cast("float", readout.average_roas)),
        SpendResponseBand(ratio(band.p10), ratio(band.p50), ratio(band.p90)),
        fitted_range_label(readout, policy),
    )


def _reason_count(
    reason: WithheldReason, count: int, policy: SpendResponsePolicy
) -> SpendResponseReasonCount:
    text = policy.reason(reason)
    if text.next_step is None:  # pragma: no cover -- the policy loader requires every next step
        raise ValueError("every withheld reason states its next step.")
    return SpendResponseReasonCount(reason, count, text.text, text.next_step)


def served_spend_response(request: ServedSpendResponseRequest) -> CampaignSpendResponseBlock:
    """Return the filter's served block from its domain block and display names."""
    estate, policy = request.estate, request.policy
    labels = tuple((name, policy.label(name)) for name in BLOCK_LABELS)
    if estate.status is BlockStatus.UNAVAILABLE:
        reason = cast("Unavailable", estate.unavailable_reason)
        text = policy.unavailable_text(reason)
        return CampaignSpendResponseBlock(
            BlockStatus.UNAVAILABLE,
            estate.variant,
            request.revision,
            0,
            labels,
            reason,
            text.text,
            text.next_step,
        )
    share = estate.spend_share_with_curve
    return CampaignSpendResponseBlock(
        BlockStatus.AVAILABLE,
        estate.variant,
        request.revision,
        request.shards,
        labels,
        span=estate.span,
        freshness=estate.freshness,
        currency=estate.currency,
        published_count=estate.published_count,
        shown_count=estate.shown_count,
        omitted_published_count=estate.omitted_published_count,
        reasons=tuple(
            _reason_count(reason, count, policy) for reason, count in estate.reason_counts
        ),
        spend_share_with_curve=None if share is None else ratio(share),
        readouts=tuple(
            _readout_view(
                readout, request.signatures[(readout.campaign, readout.marketplace)], policy
            )
            for readout in estate.readouts
        ),
    )


def _value_payload(value: SpendResponseValue) -> dict[str, object]:
    return {"display": value.display, "value": decimal_text(value.value)}


def _band_payload(band: SpendResponseBand) -> dict[str, object]:
    return {
        "p10": _value_payload(band.p10),
        "p50": _value_payload(band.p50),
        "p90": _value_payload(band.p90),
    }


def _readout_payload(readout: SpendResponseReadoutView) -> dict[str, object]:
    return {
        "average_roas": _value_payload(readout.average_roas),
        "first_usable_start": readout.first_usable_start.isoformat(),
        "fitted_range_label": readout.fitted_range_label,
        "fitted_spend_max": _value_payload(readout.fitted_spend_max),
        "fitted_spend_min": _value_payload(readout.fitted_spend_min),
        "last_usable_end": readout.last_usable_end.isoformat(),
        "next_dollar_roas": _band_payload(readout.next_dollar_roas),
        "reference_spend": _value_payload(readout.reference_spend),
        "settled_weeks": readout.settled_weeks,
        "signature": safe_campaign_display_signature_payload(readout.signature),
        "state": readout.state.value,
        "usable_weeks": readout.usable_weeks,
    }


def spend_response_block_payload(block: CampaignSpendResponseBlock | None) -> object:
    """Encode the block exactly as the body decoder reads it; null when the bake made none."""
    if block is None:
        return None
    unavailable = (
        None
        if block.unavailable_reason is None
        else {
            "code": block.unavailable_reason.value,
            "next_step": block.unavailable_next_step,
            "text": block.unavailable_text,
        }
    )
    return {
        "currency": block.currency,
        "freshness": None if block.freshness is None else block.freshness.value,
        "labels": [{"name": name, "text": text} for name, text in block.labels],
        "omitted_published_count": block.omitted_published_count,
        "published_count": block.published_count,
        "readouts": [_readout_payload(readout) for readout in block.readouts],
        "reasons": [
            {
                "code": item.reason.value,
                "count": item.count,
                "next_step": item.next_step,
                "text": item.text,
            }
            for item in block.reasons
        ],
        "revision": block.revision,
        "shards": block.shards,
        "shown_count": block.shown_count,
        "span": (
            None
            if block.span is None
            else {"end": block.span.end.isoformat(), "start": block.span.start.isoformat()}
        ),
        "spend_share_with_curve": (
            None
            if block.spend_share_with_curve is None
            else _value_payload(block.spend_share_with_curve)
        ),
        "status": block.status.value,
        "unavailable": unavailable,
        "variant": block.variant,
    }


_BLOCK_FIELDS: Final = frozenset(
    {
        "currency",
        "freshness",
        "labels",
        "omitted_published_count",
        "published_count",
        "readouts",
        "reasons",
        "revision",
        "shards",
        "shown_count",
        "span",
        "spend_share_with_curve",
        "status",
        "unavailable",
        "variant",
    }
)
_READOUT_FIELDS: Final = frozenset(
    {
        "average_roas",
        "first_usable_start",
        "fitted_range_label",
        "fitted_spend_max",
        "fitted_spend_min",
        "last_usable_end",
        "next_dollar_roas",
        "reference_spend",
        "settled_weeks",
        "signature",
        "state",
        "usable_weeks",
    }
)


def _object(value: object, fields: frozenset[str], label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} is not an object.")
    item = cast("dict[str, object]", value)
    if frozenset(item) != fields:
        raise ValueError(f"{label} fields are not exact.")
    return item


def _list(value: object, label: str) -> list[object]:
    if not isinstance(value, list):
        raise ValueError(f"{label} is not a list.")
    return cast("list[object]", value)


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} is not text.")
    return value


def _count(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} is not a count.")
    return value


def _value(value: object, label: str) -> SpendResponseValue:
    item = _object(value, frozenset({"display", "value"}), label)
    number = float(_text(item["value"], label))
    display = item["display"]
    return SpendResponseValue(number, None if display is None else _text(display, label))


def _band(value: object, label: str) -> SpendResponseBand:
    item = _object(value, frozenset({"p10", "p50", "p90"}), label)
    return SpendResponseBand(
        _value(item["p10"], label), _value(item["p50"], label), _value(item["p90"], label)
    )


def _readout(value: object) -> SpendResponseReadoutView:
    item = _object(value, _READOUT_FIELDS, "spend response readout")
    return SpendResponseReadoutView(
        safe_campaign_display_signature_from_payload(item["signature"]),
        CurveState(_text(item["state"], "curve state")),
        _count(item["usable_weeks"], "usable weeks"),
        _count(item["settled_weeks"], "settled weeks"),
        date.fromisoformat(_text(item["first_usable_start"], "first usable week")),
        date.fromisoformat(_text(item["last_usable_end"], "last usable week")),
        _value(item["fitted_spend_min"], "fitted spend min"),
        _value(item["fitted_spend_max"], "fitted spend max"),
        _value(item["reference_spend"], "reference spend"),
        _value(item["average_roas"], "average ROAS"),
        _band(item["next_dollar_roas"], "next-dollar ROAS"),
        _text(item["fitted_range_label"], "fitted range label"),
    )


def _reason(value: object) -> SpendResponseReasonCount:
    item = _object(value, frozenset({"code", "count", "next_step", "text"}), "withheld reason")
    return SpendResponseReasonCount(
        WithheldReason(_text(item["code"], "withheld reason")),
        _count(item["count"], "withheld count"),
        _text(item["text"], "withheld reason text"),
        _text(item["next_step"], "withheld next step"),
    )


def spend_response_block_from_payload(value: object) -> CampaignSpendResponseBlock | None:
    """Decode a block, refusing anything but the exact shape the bake writes."""
    if value is None:
        return None
    item = _object(value, _BLOCK_FIELDS, "spend response block")
    unavailable = item["unavailable"]
    reason = text = next_step = None
    if unavailable is not None:
        detail = _object(unavailable, frozenset({"code", "next_step", "text"}), "unavailable")
        reason = Unavailable(_text(detail["code"], "unavailable reason"))
        text = _text(detail["text"], "unavailable text")
        next_step = _text(detail["next_step"], "unavailable next step")
    span_value = item["span"]
    span = None
    if span_value is not None:
        span_item = _object(span_value, frozenset({"end", "start"}), "spend response span")
        span = SpendResponseSpan(
            date.fromisoformat(_text(span_item["start"], "span start")),
            date.fromisoformat(_text(span_item["end"], "span end")),
        )
    freshness, currency, share = item["freshness"], item["currency"], item["spend_share_with_curve"]
    labels: list[tuple[str, str]] = []
    for entry in _list(item["labels"], "spend response labels"):
        label = _object(entry, frozenset({"name", "text"}), "spend response label")
        labels.append((_text(label["name"], "label name"), _text(label["text"], "label text")))
    block = CampaignSpendResponseBlock(
        BlockStatus(_text(item["status"], "block status")),
        _text(item["variant"], "block variant"),
        _text(item["revision"], "block revision"),
        _count(item["shards"], "block shards"),
        tuple(labels),
        reason,
        text,
        next_step,
        span,
        None if freshness is None else FreshnessStatus(_text(freshness, "freshness")),
        None if currency is None else _text(currency, "currency"),
        _count(item["published_count"], "published count"),
        _count(item["shown_count"], "shown count"),
        _count(item["omitted_published_count"], "omitted count"),
        tuple(_reason(entry) for entry in _list(item["reasons"], "withheld reasons")),
        None if share is None else _value(share, "spend share with a curve"),
        tuple(_readout(entry) for entry in _list(item["readouts"], "spend response readouts")),
    )
    if spend_response_block_payload(block) != value:
        raise ValueError("spend response block payload is not canonical.")
    return block
