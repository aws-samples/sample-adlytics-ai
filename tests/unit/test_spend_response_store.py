# SPDX-License-Identifier: MIT-0
"""Stored spend-response reads from the Campaigns bake's curve shards (ADR-164).

If the store accepted bytes that don't attest, or a revision other than the page's, the page and
chat would show a curve the bake never published for that campaign; if it skipped the serving
gate, chat would answer from a generation the page refuses.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime

import pytest
from spend_response_support import PublishedStores, spend_response_store
from test_campaign_preset_source import (
    VARIANT,
    _source,  # pyright: ignore[reportPrivateUsage]
)
from test_campaign_spend_response_bake import (
    POLICY,
    _FittingCompiler,  # pyright: ignore[reportPrivateUsage]
    _publication,  # pyright: ignore[reportPrivateUsage]
)
from test_presentation_handler import (
    G1_WRITTEN_AT,
    GRANT_G1,
    RecordingGraphServing,
    _granted,  # pyright: ignore[reportPrivateUsage]
)

from adapters.campaign_artifact_renderer import (
    CampaignArtifactRenderInput,
    CampaignPortfolioRenderResult,
)
from adapters.outbound import preset_artifact_reads
from adapters.outbound.spend_response_store import SpendResponseStore
from domain.presentation.campaign_custody import campaign_custody_manifest_from_payload
from domain.presentation.campaign_portfolio import curve_shard_identity
from domain.presentation.preset_artifacts import (
    PresetArtifactPublicationRequest,
    PresetArtifactSiblingBody,
    canonical_preset_artifact_json,
)
from domain.saturation.policy import Unavailable
from domain.saturation.store import (
    CurveShardRequest,
    StoredCurve,
    curve_shard_from_payload,
    shard_of,
)
from domain.shared_kernel.errors import DomainError, ErrorCode
from domain.shared_kernel.provenance import FreshnessStatus
from ports.outbound.spend_response import (
    StoredCurveRequest,
    StoredCurveResult,
    StoredCurveUnavailable,
)

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

KEY = ("campaign:002", "amazon_us")
PRESENTATION_UNAVAILABLE = ErrorCode("PRESENTATION", 2)


def _store(
    request: PresetArtifactPublicationRequest,
    stores: PublishedStores | None = None,
    graph: RecordingGraphServing | None = None,
) -> SpendResponseStore:
    return spend_response_store(
        stores or PublishedStores(request),
        POLICY,
        lambda: datetime(2026, 8, 22, 12, tzinfo=UTC),
        graph=graph,
    )


def _read(
    store: SpendResponseStore, key: tuple[str, str] = KEY, revision: str | None = None
) -> StoredCurveResult | StoredCurveUnavailable:
    return store.curve(StoredCurveRequest(key[0], key[1], VARIANT.value, revision))


def _shard_record(request: PresetArtifactPublicationRequest, revision: str) -> StoredCurve:
    """Decode the key's shard the way the bake test does, independently of the store."""
    identity = curve_shard_identity(shard_of(KEY, 1))
    body, custody = next(pair for pair in request.siblings if pair[0].identity == identity)
    rows = campaign_custody_manifest_from_payload(json.loads(custody.payload_json)).rows
    keys = tuple((row.campaign.value, row.marketplace.value) for row in rows)
    records = curve_shard_from_payload(
        json.loads(body.payload_json),
        CurveShardRequest(0, revision, POLICY.fit.significant_digits, keys),
    )
    record = records[keys.index(KEY)]
    assert isinstance(record, StoredCurve)
    return record


@dataclass
class _StaleCompiler(_FittingCompiler):
    """A bake whose reads were STALE: the stored records keep and disclose it (F13)."""

    def render_portfolio(
        self, request: CampaignArtifactRenderInput
    ) -> CampaignPortfolioRenderResult:
        rendered = super().render_portfolio(request)
        fit = rendered.spend_response
        assert fit is not None
        return replace(rendered, spend_response=replace(fit, freshness=FreshnessStatus.STALE))


def test_a_campaign_reads_its_own_stored_record_from_the_current_revision() -> None:
    request = _publication(_StaleCompiler())
    stores = PublishedStores(request)
    revision = stores.pointer.revision.value
    read = _read(_store(request, stores), revision=revision)
    assert isinstance(read, StoredCurveResult)
    assert read.record == _shard_record(request, revision)
    assert read.record.evidence.key == KEY and read.record.evidence.currency == "USD"
    assert (read.revision, read.freshness) == (revision, FreshnessStatus.STALE)
    # Chat reads the current revision with no expectation.
    assert _read(_store(request)) == read


def test_a_revision_the_page_no_longer_holds_is_revision_changed_before_any_body_read() -> None:
    request = _publication(_FittingCompiler())
    stores = PublishedStores(request)
    assert _read(_store(request, stores), revision="0" * 64) == StoredCurveUnavailable(
        Unavailable.REVISION_CHANGED
    )
    assert stores.body_reads == []


def test_a_campaign_the_bake_never_fitted_is_not_in_bake() -> None:
    request = _publication(_FittingCompiler())
    assert _read(_store(request), ("campaign:999", "amazon_us")) == StoredCurveUnavailable(
        Unavailable.NOT_IN_BAKE
    )


def _tampered(body: PresetArtifactSiblingBody) -> PresetArtifactSiblingBody:
    payload = json.loads(body.payload_json)
    payload["entries"][0]["b"] = 0.5
    return replace(body, payload_json=canonical_preset_artifact_json(payload))


def _rerevisioned(body: PresetArtifactSiblingBody) -> PresetArtifactSiblingBody:
    payload = json.loads(body.payload_json)
    payload["parent_revision"] = "0" * 64
    return replace(body, payload_json=canonical_preset_artifact_json(payload))


@pytest.mark.parametrize("tamper", [_tampered, _rerevisioned], ids=["figure", "parent-revision"])
def test_a_curve_shard_that_does_not_attest_is_malformed_never_served(tamper: object) -> None:
    request = _publication(_FittingCompiler())
    stores = PublishedStores(
        request,
        tamper=tamper,  # pyright: ignore[reportArgumentType]
        tamper_identity=curve_shard_identity(shard_of(KEY, 1)),
    )
    assert _read(_store(request, stores)) == StoredCurveUnavailable(Unavailable.MALFORMED)


def test_a_body_with_no_block_is_not_baked_and_an_unavailable_block_states_its_reason() -> None:
    source, _, _, _ = _source(population=3)
    plain = source.publication_for(VARIANT)
    assert isinstance(plain, PresetArtifactPublicationRequest)
    assert _read(_store(plain)) == StoredCurveUnavailable(Unavailable.NOT_BAKED)
    refused = _publication(_FittingCompiler(unavailable_fit=Unavailable.READ_REFUSED))
    assert _read(_store(refused)) == StoredCurveUnavailable(Unavailable.READ_REFUSED)


def test_a_grant_bearing_pointer_the_page_refuses_is_refused_the_same_way(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The store shares the page's serving gate (review finding 2): no body is read."""
    counted: list[tuple[str, bool]] = []

    def count(reason: str, *, past_settle: bool) -> None:
        counted.append((reason, past_settle))

    monkeypatch.setattr(preset_artifact_reads, "report_serving_refusal", count)
    request = _publication(_FittingCompiler())
    stores = PublishedStores(request)
    stores.pointer_override = _granted(stores.pointer, GRANT_G1, G1_WRITTEN_AT)
    with pytest.raises(DomainError) as refused:
        _read(_store(request, stores, RecordingGraphServing()))
    assert refused.value.code == PRESENTATION_UNAVAILABLE
    assert refused.value.context["reason"] == "serving_refresh_pending"
    assert [reason for reason, _ in counted] == ["serving_refresh_pending"]
    assert stores.body_reads == []
