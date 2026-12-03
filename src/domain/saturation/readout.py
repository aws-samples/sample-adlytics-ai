# SPDX-License-Identifier: MIT-0
"""Readouts from stored records: one campaign's, and a filter population's block (ADR-164).

Every figure is computed from the rounded stored record, never refitted, so the block, the
page route and chat agree exactly. Readout ranges are the fitted curve's parameter
uncertainty over the stored publish draws.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from domain.saturation.fit import MEDIAN, quantile
from domain.saturation.store import StoredCurve, Withheld

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Sequence
    from datetime import date

    from domain.saturation.policy import SpendResponsePolicy, Unavailable, WithheldReason
    from domain.saturation.store import CurveState, SpendResponseRecord
    from domain.saturation.weekly import SpendResponseSpan
    from domain.shared_kernel.provenance import FreshnessStatus


@dataclass(frozen=True, slots=True)
class Band:
    """A figure's 10th, 50th and 90th percentiles over stored draws (nearest rank)."""

    p10: float
    p50: float
    p90: float

    def __post_init__(self) -> None:
        if not self.p10 <= self.p50 <= self.p90:
            raise ValueError("a band's percentiles are ordered.")


def band(values: Sequence[float], policy: SpendResponsePolicy) -> Band:
    """Return the policy's range quantiles and the median of `values`."""
    gate = policy.gate
    low, high = quantile(values, gate.range_low), quantile(values, gate.range_high)
    return Band(low, quantile(values, MEDIAN), high)


@dataclass(frozen=True, slots=True)
class CampaignSpendReadout:
    """One campaign's readout: its curve's state and next-dollar ROAS, or why it has none.

    Weeks, dates and the fitted spend range are present whenever the campaign has a usable
    week; `next_dollar_roas` and `state` only for a published curve; `reason`, `reason_text` and
    `next_step` only for a withheld one.
    """

    campaign: str
    marketplace: str
    currency: str | None
    published: bool
    state: CurveState | None
    reason: WithheldReason | None
    reason_text: str | None
    next_step: str | None
    usable_weeks: int
    settled_weeks: int
    first_usable_start: date | None
    last_usable_end: date | None
    fitted_spend_min: float | None
    fitted_spend_max: float | None
    reference_spend: float | None
    average_roas: float | None
    next_dollar_roas: Band | None
    span_spend: float


def next_dollar_roas(curve: StoredCurve, policy: SpendResponsePolicy) -> Band:
    """`b_d x a_d x s0^(b_d - 1)` at the reference spend, over the stored publish draws."""
    s0 = curve.evidence.reference_spend
    if s0 is None:  # pragma: no cover -- a published curve states its reference spend
        raise AssertionError("a published curve has a reference spend.")
    return band(
        [
            b * math.exp(ln_a) * s0 ** (b - 1)
            for ln_a, b in zip(curve.draws_ln_a, curve.draws_b, strict=True)
        ],
        policy,
    )


def campaign_readout(
    record: SpendResponseRecord, policy: SpendResponsePolicy
) -> CampaignSpendReadout:
    """Return one campaign's readout from its stored record."""
    evidence = record.evidence
    if isinstance(record, Withheld):
        text = policy.reason(record.reason)
        published = False
        state, reason, roas = None, record.reason, None
        reason_text, next_step = text.text, text.next_step
    else:
        published = True
        state, reason, roas = record.state, None, next_dollar_roas(record, policy)
        reason_text = next_step = None
    return CampaignSpendReadout(
        evidence.campaign,
        evidence.marketplace,
        evidence.currency,
        published,
        state,
        reason,
        reason_text,
        next_step,
        evidence.usable_weeks,
        evidence.settled_weeks,
        evidence.first_usable_start,
        evidence.last_usable_end,
        evidence.fitted_spend_min,
        evidence.fitted_spend_max,
        evidence.reference_spend,
        evidence.average_roas,
        roas,
        evidence.span_spend,
    )


class BlockStatus(StrEnum):
    """Whether a filter's block holds stored records."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class EstateRequest:
    """One filter population's records, the span they were fitted on and the reads' freshness."""

    variant: str
    span: SpendResponseSpan
    records: tuple[SpendResponseRecord, ...]
    freshness: FreshnessStatus | None
    currency: str | None

    def __post_init__(self) -> None:
        keys = [record.evidence.key for record in self.records]
        if len(set(keys)) != len(keys):
            raise ValueError("a block counts each campaign once.")
        if any(record.evidence.span != self.span for record in self.records):
            raise ValueError("a block's records share its span.")


@dataclass(frozen=True, slots=True)
class EstateSpendResponse:
    """A filter population's spend response block.

    Counts cover the whole population; `readouts` lists published curves only, ordered by span
    spend descending then campaign key, at most `serving.list_max`. `revision` and `shards` are
    set by the bake when it writes the curve shards of its revision. An unavailable block holds
    no figure, only its reason.
    """

    status: BlockStatus
    variant: str
    unavailable_reason: Unavailable | None = None
    revision: str | None = None
    shards: int | None = None
    span: SpendResponseSpan | None = None
    freshness: FreshnessStatus | None = None
    currency: str | None = None
    published_count: int = 0
    shown_count: int = 0
    omitted_published_count: int = 0
    reason_counts: tuple[tuple[WithheldReason, int], ...] = ()
    spend_share_with_curve: float | None = None
    readouts: tuple[CampaignSpendReadout, ...] = ()

    def __post_init__(self) -> None:
        if (self.status is BlockStatus.UNAVAILABLE) != (self.unavailable_reason is not None):
            raise ValueError("an unavailable block, and only one, states its reason.")
        if self.status is BlockStatus.UNAVAILABLE and (
            self.span is not None or self.readouts or self.reason_counts
        ):
            raise ValueError("an unavailable block holds no figure.")
        if self.shown_count != len(self.readouts) or (
            self.published_count != self.shown_count + self.omitted_published_count
        ):
            raise ValueError("a block's published counts are its shown and omitted readouts.")

    @property
    def fitted_through(self) -> date | None:
        """The last day of the fitted span."""
        return None if self.span is None else self.span.end


def unavailable_estate(variant: str, reason: Unavailable) -> EstateSpendResponse:
    """Return a block with no stored records: only its reason."""
    return EstateSpendResponse(BlockStatus.UNAVAILABLE, variant, unavailable_reason=reason)


def estate_spend_response(
    request: EstateRequest, policy: SpendResponsePolicy
) -> EstateSpendResponse:
    """Build a filter population's block from its stored records."""
    published = sorted(
        (record for record in request.records if isinstance(record, StoredCurve)),
        key=lambda record: (-record.evidence.span_spend, record.evidence.key),
    )
    shown = published[: policy.serving.list_max]
    counts = dict.fromkeys(policy.precedence, 0)
    for record in request.records:
        if isinstance(record, Withheld):
            counts[record.reason] += 1
    total = math.fsum(record.evidence.span_spend for record in request.records)
    with_curve = math.fsum(record.evidence.span_spend for record in published)
    return EstateSpendResponse(
        BlockStatus.AVAILABLE,
        request.variant,
        span=request.span,
        freshness=request.freshness,
        currency=request.currency,
        published_count=len(published),
        shown_count=len(shown),
        omitted_published_count=len(published) - len(shown),
        reason_counts=tuple((reason, count) for reason, count in counts.items() if count),
        spend_share_with_curve=with_curve / total if total > 0 else None,
        readouts=tuple(campaign_readout(record, policy) for record in shown),
    )
