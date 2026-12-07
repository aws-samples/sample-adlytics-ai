# SPDX-License-Identifier: MIT-0
"""The Campaigns bake's spend-response fit, blocks and curve shards (ADR-164).

If the bake read outside the span, it would fit weeks that can still restate. If a failed read
refused the portfolio, Campaigns would lose its page for a secondary readout. A curve shard
whose custody rows didn't name its entries in order would serve one campaign's curve as
another's. If a failed products read still stored overlap groups, a move would run between
campaigns with no evidence their attributed products are disjoint.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date

import pytest
from campaign_estate_support import EstateQueries, estate, render_input, renderer
from publication_support import StubPublications
from saturation_support import POLICY_FILE, policy, stepped_series
from test_campaign_preset_source import (
    VARIANT,
    Compiler,
    _source,  # pyright: ignore[reportPrivateUsage]
)

from adapters.campaign_artifact_renderer import (
    CampaignArtifactRenderInput,
    CampaignPortfolioRenderResult,
    SpendResponseFit,
)
from adapters.jobs.preset_artifact_publisher.campaign_source import CAMPAIGN_PRESET_RENDER_FORMAT
from adapters.outbound.publication_selection import SELECTION_TOO_LARGE
from domain.presentation.campaign_custody import campaign_custody_manifest_from_payload
from domain.presentation.campaign_portfolio import (
    campaign_portfolio_artifact_from_payload,
    curve_shard_identity,
)
from domain.presentation.preset_artifacts import (
    PresetArtifactPublicationRequest,
    PresetArtifactSiblingIdentity,
)
from domain.saturation.fit import fit_estate
from domain.saturation.policy import SpendResponsePolicy, Unavailable, WithheldReason
from domain.saturation.readout import BlockStatus
from domain.saturation.store import (
    CurveShardRequest,
    SpendResponseRecord,
    StoredCurve,
    curve_shard_from_payload,
)
from domain.saturation.weekly import CampaignWeeklySeries, SpendResponseSpan
from domain.shared_kernel.errors import ValidationError
from domain.shared_kernel.values import DateRange
from ports.outbound.publication_selection import (
    PresentationEvidenceInspectionRequest,
    PresentationEvidenceInspectionResult,
)

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

POLICY = policy()
COVERAGE = (DateRange(date(2025, 7, 1), date(2026, 8, 21)),)
"""Ends with the estate's window: cutoff 2026-07-22, so the span is the 52 weeks to Jul 19."""
SPAN = SpendResponseSpan(date(2025, 7, 21), date(2026, 7, 19))
SELECTIONS = estate(5)


def _shaped(index: int, b: float = 0.6) -> CampaignWeeklySeries:
    selection = SELECTIONS[index]
    series = stepped_series(b=b, campaign=selection.campaign.value, seed=index, span=SPAN)
    return replace(series, marketplace=selection.marketplace.value)


def _render(
    queries: EstateQueries,
    publications: StubPublications | None = None,
    coverage: tuple[DateRange, ...] = COVERAGE,
) -> CampaignPortfolioRenderResult:
    request = replace(render_input(SELECTIONS), spend_response=POLICY, coverage_intervals=coverage)
    return renderer(queries, publications).render_portfolio(request)


def _long_folds(queries: EstateQueries) -> list[str]:
    return sorted(queries.spend_reads)


def _keys(*indices: int) -> tuple[tuple[str, str], ...]:
    return tuple(
        (SELECTIONS[index].campaign.value, SELECTIONS[index].marketplace.value) for index in indices
    )


PRODUCTS = dict(
    zip(_keys(0, 1, 2), (("B0SHARED",), ("B0SHARED", "B0OTHER"), ("B0ALONE",)), strict=True)
)
"""Campaigns 0 and 1 share a product; campaign 2's is its own; 3 and 4 attribute none."""


def test_the_bake_fits_every_campaign_once_over_the_span_read_from_coverage() -> None:
    shaped = _shaped(0)
    queries = EstateQueries(
        SELECTIONS, weekly={(shaped.campaign, shaped.marketplace): shaped}, products=PRODUCTS
    )
    rendered = _render(queries)
    fit = rendered.spend_response
    assert fit is not None and fit.span == SPAN and fit.unavailable is None
    assert [record.evidence.key for record in fit.records] == [
        (item.campaign.value, item.marketplace.value) for item in SELECTIONS
    ]
    published, *others = fit.records
    assert isinstance(published, StoredCurve) and published.evidence.currency == "USD"
    assert abs(published.b - 0.6) < 0.05
    assert published.evidence.settled_weeks == 52
    # Campaigns with no spend in the span have no settled week to fit.
    assert {record.reason for record in others if not isinstance(record, StoredCurve)} == {
        WithheldReason.TOO_FEW_SETTLED_WEEKS
    }
    assert _long_folds(queries) == [
        "fold:ad_spend",
        "fold:attributed_revenue_14d",
        "fold:attributed_revenue_14d",
    ]
    groups = [record.evidence.overlap_group for record in fit.records]
    assert groups[0] == groups[1]
    assert len({groups[0], *groups[2:]}) == 4 and None not in groups
    assert rendered.portfolio is not None
    # The reads' publications join the revision's identities.
    without = renderer(EstateQueries(SELECTIONS)).render_portfolio(render_input(SELECTIONS))
    assert set(without.publication_identities) < set(rendered.publication_identities)
    assert without.spend_response is None


def test_a_span_too_short_to_fit_reads_nothing_and_every_campaign_has_too_few_weeks() -> None:
    queries = EstateQueries(SELECTIONS)
    short = (DateRange(date(2026, 3, 1), date(2026, 8, 21)),)
    fit = _render(queries, coverage=short).spend_response
    assert fit is not None and fit.span is not None and fit.span.weeks < 24
    portfolio_only = EstateQueries(SELECTIONS)
    renderer(portfolio_only).render_portfolio(render_input(SELECTIONS))
    assert sorted(queries.statements) == sorted(portfolio_only.statements)
    assert {getattr(record, "reason", None) for record in fit.records} == {
        WithheldReason.TOO_FEW_SETTLED_WEEKS
    }


def test_no_settled_week_at_all_is_read_refused() -> None:
    fit = _render(EstateQueries(SELECTIONS), coverage=()).spend_response
    assert fit == SpendResponseFit(None, (), unavailable=Unavailable.READ_REFUSED)


@dataclass
class _SpendReadsAbsent(StubPublications):
    """Bind the portfolio's reads and none of the spend-response reads."""

    def inspect(
        self, request: PresentationEvidenceInspectionRequest
    ) -> PresentationEvidenceInspectionResult:
        long = any(item.plan.window.days > 31 for item in request.plans)
        absent = frozenset(range(len(request.plans))) if long else frozenset[int]()
        return StubPublications.inspect(replace(self, inspection_absent_indices=absent), request)


@dataclass
class _SpendReadsRefused(StubPublications):
    """Refuse the spend-response reads before any read, as an over-bound selection does."""

    def inspect(
        self, request: PresentationEvidenceInspectionRequest
    ) -> PresentationEvidenceInspectionResult:
        if any(item.plan.window.days > 31 for item in request.plans):
            raise ValidationError(SELECTION_TOO_LARGE, "Too many exact publication partitions.")
        return StubPublications.inspect(self, request)


def test_spend_reads_with_no_publication_withhold_every_campaign_and_keep_the_portfolio() -> None:
    shaped = _shaped(0)
    queries = EstateQueries(SELECTIONS, weekly={(shaped.campaign, shaped.marketplace): shaped})
    rendered = _render(queries, _SpendReadsAbsent())
    assert rendered.portfolio is not None and rendered.spend_response is not None
    assert {getattr(record, "reason", None) for record in rendered.spend_response.records} == {
        WithheldReason.HISTORY_UNAVAILABLE
    }


@dataclass
class _ProductsReadAbsent(StubPublications):
    """Bind every read except the spend-response products read."""

    def inspect(
        self, request: PresentationEvidenceInspectionRequest
    ) -> PresentationEvidenceInspectionResult:
        absent = frozenset(
            index for index, item in enumerate(request.plans) if "amazon_asin" in item.plan.group_by
        )
        return StubPublications.inspect(replace(self, inspection_absent_indices=absent), request)


def test_a_products_read_with_no_publication_stores_no_group_and_keeps_the_curves() -> None:
    shaped = _shaped(0)
    queries = EstateQueries(
        SELECTIONS, weekly={(shaped.campaign, shaped.marketplace): shaped}, products=PRODUCTS
    )
    fit = _render(queries, _ProductsReadAbsent()).spend_response
    assert fit is not None
    published = fit.records[0]
    assert isinstance(published, StoredCurve) and abs(published.b - 0.6) < 0.05
    assert {record.evidence.overlap_group for record in fit.records} == {None}


def test_spend_reads_that_cannot_run_are_read_refused_and_keep_the_portfolio() -> None:
    rendered = _render(EstateQueries(SELECTIONS), _SpendReadsRefused())
    assert rendered.portfolio is not None
    assert rendered.spend_response == SpendResponseFit(
        SPAN, (), unavailable=Unavailable.READ_REFUSED
    )


@dataclass
class _FittingCompiler(Compiler):
    """The preset-source fake, returning a fit over the request's own campaigns."""

    unavailable_fit: Unavailable | None = None

    def render_portfolio(
        self, request: CampaignArtifactRenderInput
    ) -> CampaignPortfolioRenderResult:
        rendered = super().render_portfolio(request)
        if self.unavailable_fit is not None:
            fit = SpendResponseFit(SPAN, (), unavailable=self.unavailable_fit)
        else:
            series = tuple(
                replace(
                    stepped_series(campaign=item.campaign.value, seed=index, span=SPAN),
                    marketplace=item.marketplace.value,
                )
                for index, item in enumerate(request.selections)
            )
            fit = SpendResponseFit(SPAN, fit_estate(series, POLICY), None, "USD")
        return replace(rendered, spend_response=fit)


def _is_curve_shard(identity: object) -> bool:
    return isinstance(identity, PresetArtifactSiblingIdentity) and (
        identity.ordering == "spend-response"
    )


def _publication(
    compiler: _FittingCompiler, spend_policy: SpendResponsePolicy = POLICY
) -> PresetArtifactPublicationRequest:
    source, _, _, _ = _source(population=3, compiler=compiler)
    request = replace(source, spend_response=spend_policy).publication_for(VARIANT)
    assert isinstance(request, PresetArtifactPublicationRequest)
    return request


def test_the_body_carries_the_block_and_each_curve_shard_names_its_entries_in_custody() -> None:
    compiler = _FittingCompiler()
    request = _publication(compiler)
    (received,) = compiler.received
    assert received.spend_response is POLICY and received.coverage_intervals
    artifact = campaign_portfolio_artifact_from_payload(json.loads(request.body.payload_json))
    block = artifact.spend_response
    revision = request.pointer_template.complete(None).pointer.revision.value
    assert block is not None and block.status is BlockStatus.AVAILABLE
    assert (block.revision, block.published_count, block.variant) == (revision, 3, VARIANT.value)
    assert "campaign:0" not in request.body.payload_json
    shards = [pair for pair in request.siblings if _is_curve_shard(pair[0].identity)]
    assert [pair[0].identity for pair in shards] == [
        curve_shard_identity(index) for index in range(block.shards)
    ]
    assert request.siblings.count == len(tuple(request.siblings))
    decoded: list[SpendResponseRecord] = []
    for index, (body, custody) in enumerate(shards):
        assert "campaign:0" not in body.payload_json
        rows = campaign_custody_manifest_from_payload(json.loads(custody.payload_json)).rows
        keys = tuple((row.campaign.value, row.marketplace.value) for row in rows)
        decoded.extend(
            curve_shard_from_payload(
                json.loads(body.payload_json),
                CurveShardRequest(index, revision, POLICY.fit.significant_digits, keys),
            )
        )
    assert sorted(record.evidence.key for record in decoded) == [
        (f"campaign:{index:03d}", "amazon_us") for index in (1, 2, 3)
    ]


def test_a_fit_with_no_record_bakes_an_unavailable_block_and_no_curve_shard() -> None:
    request = _publication(_FittingCompiler(unavailable_fit=Unavailable.READ_REFUSED))
    artifact = campaign_portfolio_artifact_from_payload(json.loads(request.body.payload_json))
    block = artifact.spend_response
    assert block is not None and block.status is BlockStatus.UNAVAILABLE
    assert (block.unavailable_reason, block.shards, block.span) == (
        Unavailable.READ_REFUSED,
        0,
        None,
    )
    assert not any(_is_curve_shard(pair[0].identity) for pair in request.siblings)


def test_a_population_whose_shard_counts_leave_a_shard_empty_still_bakes_the_page() -> None:
    """An empty curve shard must never fail the Campaigns bake (review finding F1).

    Three shards would hold these campaigns 2, 1 and 0: the old search wrote the empty shard and
    failed the whole bake. Now no count fits, the block says the store is unavailable and the
    page still publishes.
    """
    sparse = replace(POLICY, store=replace(POLICY.store, entries_target=1, entries_max=2))
    request = _publication(_FittingCompiler(), sparse)
    artifact = campaign_portfolio_artifact_from_payload(json.loads(request.body.payload_json))
    block = artifact.spend_response
    assert block is not None and block.status is BlockStatus.UNAVAILABLE
    assert (block.unavailable_reason, block.shards) == (Unavailable.STORE_UNAVAILABLE, 0)
    assert not any(_is_curve_shard(pair[0].identity) for pair in request.siblings)
    assert request.siblings.count == len(tuple(request.siblings))


_POLICY_AT_FORMAT = (
    16,
    # pragma: allowlist nextline secret (A-ENTROPY-IDENTIFIER-001)
    "d19e29ac8cbec9f3b3fc64b877f794e8648cf00a6225f293b8726d384e82c370",
)
"""The render format and the policy file's SHA-256 it bakes curves with (review finding 15)."""


def test_the_render_format_pins_the_spend_response_policy() -> None:
    """A policy change alone never re-bakes (`SourceUnchanged`), so it must bump the format."""
    digest = hashlib.sha256(POLICY_FILE.read_bytes()).hexdigest()
    assert (CAMPAIGN_PRESET_RENDER_FORMAT, digest) == _POLICY_AT_FORMAT, (
        "contracts/saturation/campaign-spend-response.yaml changed: bump "
        "CAMPAIGN_PRESET_RENDER_FORMAT and update _POLICY_AT_FORMAT."
    )
