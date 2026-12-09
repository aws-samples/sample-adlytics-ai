# SPDX-License-Identifier: MIT-0
"""Retail health product detail (ADR-125): baked children, closed custody and the one route."""

from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
from change_support import SEMANTICS
from preset_artifact_support import indexed_parent_custody
from test_presentation_handler import (
    CAMPAIGN_PLATFORM_LABELS,
    DIMENSION_LABELS,
    MARKETPLACE,
    METRIC_CATALOG,
    RETAIL_HEALTH_PERIOD,
    RETAIL_HEALTH_PRIOR,
    SCHEMAS,
    SCOPE,
    SESSION,
    RecordingCatalog,
    RecordingPages,
    _body,  # pyright: ignore[reportPrivateUsage]
    _event,  # pyright: ignore[reportPrivateUsage]
    _PresentationModule,  # pyright: ignore[reportPrivateUsage]
    _retail_health_artifact,  # pyright: ignore[reportPrivateUsage]
    _retail_health_event,  # pyright: ignore[reportPrivateUsage]
    _retail_units,  # pyright: ignore[reportPrivateUsage]
    presentation_module,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)

from adapters.jobs.preset_artifact_publisher.retail_source import retail_channel_labels
from adapters.outbound.dynamodb import page_context
from adapters.outbound.media_taxonomy import load_media_taxonomy
from adapters.outbound.s3.preset_artifacts import PRESET_ARTIFACT_BODY_CONFLICT
from domain.narrative.shaped_response import UnitKind, Units
from domain.presentation.artifacts import (
    MAX_ARTIFACT_BYTES,
    PageArtifactReadRequest,
    ParentCapabilityIssuanceRequest,
    ParentCapabilityIssuanceResult,
    ProductSelectionCapabilityReadRequest,
    ProductSelectionCapabilityRecord,
    ProductSelectionCapabilityValidationResult,
    canonical_artifact_json,
    validate_page_artifact,
    validate_product_selection_capability,
)
from domain.presentation.compared_metrics import presentation_labels
from domain.presentation.insights import (
    MAX_INSIGHT_EVIDENCE_BYTES,
    MAX_INSIGHT_SLOT_TEXT_BYTES,
    InsightNextStep,
    InsightNextStepKind,
    InsightOutputClass,
    InsightSlot,
    InsightSlotId,
    InsightSlotState,
    insight_slots_payload,
    next_step_from_payload,
)
from domain.presentation.next_steps import ProductRefTarget, next_step_target_payload
from domain.presentation.preset_artifacts import (
    MAX_PRESET_ARTIFACT_BYTES,
    RETAIL_BODY_CEILING,
    PresetArtifactBody,
    PresetArtifactBodyCeilingError,
    PresetArtifactCustodyManifest,
    PresetArtifactIndexShardIdentity,
    PresetArtifactPage,
    PresetArtifactPointer,
    PresetArtifactPointerRosterRequest,
    PresetArtifactPointerRosterResult,
    PresetArtifactProductAdsIdentity,
    PresetArtifactProductChildIdentity,
    PresetArtifactRevision,
    PresetArtifactSiblingBody,
    PresetArtifactSiblingCustody,
    PresetArtifactSiblingReadRequest,
    PresetArtifactVariant,
    canonical_preset_artifact_json,
    index_shard_descriptors,
    split_parent_custody,
)
from domain.presentation.retail_health import (
    RETAIL_HEALTH_MAX_ROWS,
    RETAIL_HEALTH_ROW_GRAIN,
    RETAIL_HEALTH_TOTAL_METRICS,
    RetailDistributorView,
    RetailHealthArtifact,
    RetailHealthOutcome,
    RetailMetricValue,
    retail_comparison,
    retail_health_artifact_payload,
    retail_health_evidence_status,
)
from domain.presentation.retail_health_custody import (
    RetailHealthCustodyManifest,
    RetailHealthCustodyProduct,
    RetailProductAdsCustody,
    RetailProductChildCustody,
    product_ref_for,
    retail_health_custody_manifest_from_payload,
    retail_health_custody_manifest_payload,
    retail_product_ads_custody_payload,
    retail_product_child_custody_payload,
)
from domain.presentation.retail_product_detail import (
    RETAIL_PRODUCT_INSIGHT_PROVENANCE,
    RETAIL_PRODUCT_SERIES_GRAIN,
    RetailAdAttributed,
    RetailAdChannelRow,
    RetailAdComparison,
    RetailAdValue,
    RetailDetailReason,
    RetailProductAdCell,
    RetailProductAdsArtifact,
    RetailProductAdsRow,
    RetailProductDetailArtifact,
    RetailProductDetailOutcome,
    RetailProductIdentity,
    RetailProductInsight,
    RetailSalesPoint,
    RetailTrafficPoint,
    product_insight_stats,
    retail_ad_comparison,
    retail_product_ads,
    retail_product_ads_from_payload,
    retail_product_ads_payload,
    retail_product_detail_from_payload,
    retail_product_detail_payload,
)
from domain.semantics.analytical_resolution import AuthorizedAnalyticalScope
from domain.semantics.identity import ProductKey
from domain.shared_kernel.errors import DomainError, InvariantError, ValidationError
from domain.shared_kernel.values import DateRange

pytestmark = pytest.mark.unit

ROOT = pathlib.Path(__file__).resolve().parents[2]
PAGE = PresetArtifactPage("retail-health")
VARIANT = PresetArtifactVariant("7d")
LABELS = presentation_labels(METRIC_CATALOG)
_RATIOS = {
    "conversion_rate_retail",
    "return_rate",
    "fulfilment_rate",
}


def _served(response: dict[str, Any]) -> dict[str, Any]:
    """Read a served JSON body as the browser reads it."""
    return cast("dict[str, Any]", _body(response))


def _product(asin: str) -> ProductKey:
    return ProductKey(f"amazon_asin:{asin.lower()}", SCOPE, MARKETPLACE)


_AD_CHANNELS = (("amazon_dsp", "Amazon DSP"), ("amazon_sponsored_products", "Sponsored Products"))


def _ad_rows() -> RetailAdAttributed:
    """Two governed channels, each its own row with its prior; nothing is totalled."""

    def side(metric: str, current: int, prior: int) -> RetailAdComparison:
        units = Units(UnitKind.CURRENCY, "USD") if metric != "purchases" else Units(UnitKind.COUNT)
        return retail_ad_comparison(
            metric,
            RetailAdValue(current, units, RETAIL_HEALTH_PERIOD),
            RetailAdValue(prior, units, RETAIL_HEALTH_PRIOR),
            SEMANTICS,
        )

    return RetailAdAttributed(
        tuple(
            RetailAdChannelRow(
                channel,
                label,
                side("purchases", 4 + index, 3),
                side("attributed_revenue_14d", 40 + 10 * index, 30),
            )
            for index, (channel, label) in enumerate(_AD_CHANNELS)
        )
    )


def _child(  # noqa: PLR0913 -- one product and its two fixture switches
    row_title: str, asin: str, *, ads: bool = False, movers: InsightSlot | None = None
) -> RetailProductDetailArtifact:
    """One fictional product's child: every tile at product grain, its series and absences.

    `ads` gives it per-channel ad rows; `movers` names it in the parent's filled movers card.
    """
    totals = tuple(
        retail_comparison(
            metric,
            RetailMetricValue(
                Decimal("0.02") if metric in _RATIOS else 20,
                _retail_units(metric),
                RETAIL_HEALTH_PERIOD,
                RETAIL_HEALTH_ROW_GRAIN,
                signed=metric == "amazon_margin_proxy",
            ),
            RetailMetricValue(
                Decimal("0.01") if metric in _RATIOS else 10,
                _retail_units(metric),
                RETAIL_HEALTH_PRIOR,
                RETAIL_HEALTH_ROW_GRAIN,
                signed=metric == "amazon_margin_proxy",
            ),
            SEMANTICS,
        )
        for metric in RETAIL_HEALTH_TOTAL_METRICS
    )

    def series(
        metric: str, point: type[RetailSalesPoint] | type[RetailTrafficPoint]
    ) -> tuple[Any, ...]:
        return tuple(
            point(
                RETAIL_HEALTH_PERIOD.start + timedelta(days=offset),
                RetailMetricValue(
                    3,
                    _retail_units(metric),
                    DateRange(
                        RETAIL_HEALTH_PERIOD.start + timedelta(days=offset),
                        RETAIL_HEALTH_PERIOD.start + timedelta(days=offset),
                    ),
                    RETAIL_PRODUCT_SERIES_GRAIN,
                ),
                RetailMetricValue(
                    2,
                    _retail_units(metric),
                    DateRange(
                        RETAIL_HEALTH_PRIOR.start + timedelta(days=offset),
                        RETAIL_HEALTH_PRIOR.start + timedelta(days=offset),
                    ),
                    RETAIL_PRODUCT_SERIES_GRAIN,
                ),
            )
            for offset in range(RETAIL_HEALTH_PERIOD.days)
        )

    revenue = next(item for item in totals if item.metric == "retail_revenue_shipped")
    insights = (
        ()
        if movers is None
        else (
            RetailProductInsight(
                movers,
                product_insight_stats(row_title, revenue, "+10.00 USD", 1, 2),
                RETAIL_PRODUCT_INSIGHT_PROVENANCE,
            ),
        )
    )
    return RetailProductDetailArtifact(
        outcome=RetailProductDetailOutcome.SELECTED,
        period=RETAIL_HEALTH_PERIOD,
        prior_period=RETAIL_HEALTH_PRIOR,
        product=RetailProductIdentity(row_title, asin, f"PARENT-{asin}"),
        distributor_view=RetailDistributorView.MANUFACTURING,
        totals=totals,
        absences=(),
        sales_daily=series("retail_revenue_shipped", RetailSalesPoint),
        traffic_daily=series("glance_views", RetailTrafficPoint),
        ad_attributed=_ad_rows()
        if ads
        else RetailAdAttributed(
            (),
            RetailDetailReason.MISSING_CURRENT_PUBLICATION,
            "Amazon Marketing Cloud hasn't sent purchases for this product for "
            "Aug 13\u201319, 2026.",
        ),
        insights=insights,
        no_insight_line=None
        if insights
        else "No Retail health insight names this product for Aug 13\u201319, 2026.",
        evidence_status=retail_health_evidence_status(
            RETAIL_HEALTH_PERIOD, tuple(item.metric for item in totals), LABELS
        ),
    )


@dataclass
class _Publication:
    """One bake: parent body, custody, one child per displayed row and the children's index.

    `child_custody` holds each child's custody and each index shard, by key.
    """

    pointer: PresetArtifactPointer
    body: PresetArtifactBody
    custody: PresetArtifactCustodyManifest
    child_bodies: dict[str, PresetArtifactSiblingBody]
    child_custody: dict[str, PresetArtifactSiblingCustody]


_MOVERS_TEXT = "Fictional Product FICTA changed by 10.00 USD."


def _filled_movers(parent: RetailHealthArtifact) -> RetailHealthArtifact:
    """Fill the baked deterministic movers card, naming the first row first."""
    movers = InsightSlot(
        InsightSlotId.RETAIL_MOVERS,
        InsightOutputClass.OBSERVED,
        InsightSlotState.FILLED,
        _MOVERS_TEXT,
        "Server-ranked absolute shipped-revenue changes.",
        "publication-1",
        "deterministic-v1",
    )
    return replace(parent, insights=(*parent.insights[:-1], movers))


def _parent(rows: int | None, title_fill: str) -> RetailHealthArtifact:
    """Return the fixture parent, or `rows` copies of its first row with fictional ASINs."""
    parent: RetailHealthArtifact = _retail_health_artifact()
    if rows is None:
        return parent
    base = parent.rows[0]
    return replace(
        parent,
        rows=tuple(
            replace(
                base,
                child_asin=f"B0FIXT{index:04d}",
                title=f"Fictional Product {index:04d}{title_fill}",
            )
            for index in range(rows)
        ),
        total_count=rows,
    )


def _publication(  # noqa: PLR0913 -- one bake and its six fixture switches
    identity: str = "publication-1",
    *,
    movers: bool = False,
    ads: bool = False,
    first_title: str | None = None,
    product_ads: bool = True,
    rows: int | None = None,
    title_fill: str = "",
) -> _Publication:
    """Bake one fictional publication at the current render format.

    `movers` fills the movers card naming the first row; `ads` gives that row's child ads;
    `first_title` is the first child's catalog title, as a long Vendor Central title would be;
    `product_ads=False` bakes it as render format 11 did, with no Products and ads part;
    `rows` bakes that many copies of the first row, each title padded with `title_fill`.
    """
    parent = _parent(rows, title_fill)
    if first_title is not None:
        parent = replace(
            parent, rows=(replace(parent.rows[0], title=first_title), *parent.rows[1:])
        )
    if movers:
        parent = _filled_movers(parent)
    movers_slot = parent.insights[-1] if movers else None
    revision = PresetArtifactRevision.from_publication_identities((identity,))
    body = PresetArtifactBody(
        PAGE,
        VARIANT,
        revision,
        canonical_preset_artifact_json(retail_health_artifact_payload(parent)),
    )
    child_bodies: dict[str, PresetArtifactSiblingBody] = {}
    child_custody: dict[str, PresetArtifactSiblingCustody] = {}
    products: list[RetailHealthCustodyProduct] = []
    pairs: list[tuple[PresetArtifactSiblingBody, PresetArtifactSiblingCustody]] = []
    details: list[RetailProductDetailArtifact] = []
    for index, row in enumerate(parent.rows):
        first = index == 0
        product = _product(row.child_asin)
        ref = product_ref_for(product)
        identity_ = PresetArtifactProductChildIdentity(ref)
        details.append(
            _child(
                row.title, row.child_asin, ads=ads and first, movers=movers_slot if first else None
            )
        )
        public = PresetArtifactSiblingBody(
            PAGE,
            VARIANT,
            revision,
            identity_,
            canonical_preset_artifact_json(retail_product_detail_payload(details[-1])),
        )
        private = PresetArtifactSiblingCustody(
            PAGE,
            VARIANT,
            revision,
            identity_,
            canonical_preset_artifact_json(
                retail_product_child_custody_payload(
                    RetailProductChildCustody(ref, product, public.digest)
                )
            ),
        )
        child_bodies[public.key] = public
        child_custody[private.key] = private
        products.append(RetailHealthCustodyProduct(ref, product))
        pairs.append((public, private))
    if product_ads:
        part = PresetArtifactSiblingBody(
            PAGE,
            VARIANT,
            revision,
            PresetArtifactProductAdsIdentity(),
            canonical_preset_artifact_json(
                retail_product_ads_payload(retail_product_ads(tuple(details)))
            ),
        )
        part_custody = PresetArtifactSiblingCustody(
            PAGE,
            VARIANT,
            revision,
            PresetArtifactProductAdsIdentity(),
            canonical_preset_artifact_json(
                retail_product_ads_custody_payload(RetailProductAdsCustody(part.digest))
            ),
        )
        child_bodies[part.key] = part
        child_custody[part_custody.key] = part_custody
        pairs.append((part, part_custody))
    # ADR-145: the manifest is the header; the stage's index is the children's one digest home.
    custody, shards = indexed_parent_custody(
        body,
        retail_health_custody_manifest_payload(
            RetailHealthCustodyManifest(
                body.digest, tuple(products), products[0].product_ref if movers else None
            )
        ),
        tuple(pairs),
    )
    child_custody.update({shard.key: shard for shard in shards})
    pointer = PresetArtifactPointer(PAGE, VARIANT, revision, body.digest, 1, None, custody.digest)
    return _Publication(pointer, body, custody, child_bodies, child_custody)


def _key(request: PresetArtifactSiblingReadRequest, root: str) -> str:
    return (
        f"{root}/{request.page.value}/{request.variant.value}/{request.revision.value}/"
        f"{request.descriptor.identity.path}.json"
    )


@dataclass
class _Bodies:
    """Pointers, parent bodies and child bodies; a read attests bytes as the S3 adapter does."""

    publication: _Publication
    attest: bool = True

    def current(self, page: PresetArtifactPage, variant: PresetArtifactVariant):
        pointer = self.publication.pointer
        return pointer if (pointer.page, pointer.variant) == (page, variant) else None

    def roster(self, request: PresetArtifactPointerRosterRequest):
        return PresetArtifactPointerRosterResult(
            request, tuple(self.current(request.page, variant) for variant in request.variants)
        )

    def read(self, pointer: PresetArtifactPointer) -> PresetArtifactBody:
        del pointer
        return self.publication.body

    def read_sibling(self, request: PresetArtifactSiblingReadRequest) -> PresetArtifactSiblingBody:
        body = self.publication.child_bodies[_key(request, "pages")]
        if self.attest and body.digest != request.descriptor.body_digest:
            raise InvariantError(PRESET_ARTIFACT_BODY_CONFLICT, "digest mismatch")
        return body


@dataclass
class _Custody:
    publication: _Publication

    def read(self, pointer: PresetArtifactPointer) -> PresetArtifactCustodyManifest:
        del pointer
        return self.publication.custody

    def read_sibling(
        self, request: PresetArtifactSiblingReadRequest
    ) -> PresetArtifactSiblingCustody:
        return self.publication.child_custody[_key(request, "custody")]


@dataclass
class _ProductPages(RecordingPages):
    """Page store that also keeps and redeems product capabilities, as DynamoDB does."""

    product_records: list[ProductSelectionCapabilityRecord] = field(
        default_factory=list[ProductSelectionCapabilityRecord]
    )
    minted: int = 0

    def mint(self) -> str:
        """One fresh opaque reference per mint across every request in a test."""
        self.minted += 1
        return self.tokens[self.minted - 1]

    def issue_parent_capabilities(
        self, request: ParentCapabilityIssuanceRequest
    ) -> ParentCapabilityIssuanceResult:
        result = super().issue_parent_capabilities(request)
        self.product_records.extend(
            record
            for record in request.capabilities
            if isinstance(record, ProductSelectionCapabilityRecord)
        )
        return result

    def read_product_capability(
        self, request: ProductSelectionCapabilityReadRequest
    ) -> ProductSelectionCapabilityValidationResult:
        record = next(
            (item for item in self.product_records if item.reference == request.reference), None
        )
        parent_record = (
            None
            if record is None
            else next(
                (
                    item
                    for item in self.artifact_records
                    if item.reference == record.parent_artifact_reference
                ),
                None,
            )
        )
        parent = (
            None
            if parent_record is None
            else validate_page_artifact(
                parent_record,
                PageArtifactReadRequest(
                    parent_record.reference,
                    request.verified_owner_id,
                    request.conversation_session_id,
                    request.at,
                ),
            ).artifact
        )
        return validate_product_selection_capability(record, request, parent)


_TOKENS = tuple(f"{letter * 43}" for letter in "ABCDEFGHIJKLMN")
_MANY_TOKENS = tuple(f"{'T' * 41}{index:02d}" for index in range(60))
"""60 distinct 43-character tokens: a 50-row serve mints 51 (50 rows and the page record)."""


def _runtime(  # noqa: PLR0913 -- the stores and one attest switch
    module: _PresentationModule,
    pages: _ProductPages,
    publication: _Publication,
    *,
    attest: bool = True,
) -> object:
    stores = _Bodies(publication, attest)
    return module.runtime_factory(
        catalog=RecordingCatalog(),
        page_context=pages,
        page_artifacts=pages,
        parent_capability_issuance=pages,
        product_capabilities=pages,
        scope=AuthorizedAnalyticalScope(frozenset({SCOPE})),
        clock=pages.clock,
        token_minter=pages.mint,
        schemas=SCHEMAS,
        metric_catalog=METRIC_CATALOG,
        preset_artifact_bodies=stores,
        preset_artifact_pointers=stores,
        preset_artifact_custody=_Custody(publication),
        dimension_labels=DIMENSION_LABELS,
        campaign_platform_labels=CAMPAIGN_PLATFORM_LABELS,
    )


def _serve_parent(
    module: _PresentationModule, pages: _ProductPages, publication: _Publication
) -> dict[str, Any]:
    response = module.handle(
        _retail_health_event({"session_id": SESSION}), _runtime(module, pages, publication)
    )
    assert response["statusCode"] == 200
    return _served(response)


def _product_event(reference: str, preset: str = "7d", **extra: object) -> dict[str, Any]:
    event = _event(
        "/api/presentation/retail-health-product",
        {
            "session_id": SESSION,
            "selection_reference": reference,
            "temporal_selection": {"kind": "preset", "preset_id": preset},
            **extra,
        },
    )
    event["headers"] = {"Accept": "application/vnd.adlytics.presentation-v2+json"}
    return event


# --- Custody: the closed child set ---------------------------------------------------------


def _header(publication: _Publication) -> dict[str, object]:
    header, _ = split_parent_custody(publication.custody)
    return header


@pytest.mark.covers("ADR-125", "ADR-145")
def test_the_parent_custody_names_the_rows_and_its_index_is_the_childrens_one_digest_home() -> None:
    """The manifest carries no child digests; the stage's index lists each child once."""
    publication = _publication()
    header = _header(publication)
    assert set(header) == {"kind", "body_digest", "products", "movers_product_ref"}
    manifest = retail_health_custody_manifest_from_payload(header)
    refs = tuple(item.product_ref for item in manifest.products)
    _, index = split_parent_custody(publication.custody)
    indexed = {
        item.identity: item
        for position, entry in enumerate(index)
        for item in index_shard_descriptors(
            publication.child_custody[
                f"custody/retail-health/7d/{publication.pointer.revision.value}/"
                f"{PresetArtifactIndexShardIdentity(position).path}.json"
            ],
            entry,
        )
    }
    # Render format 12: the same closed set holds the one Products and ads part.
    assert set(indexed) == {
        *(PresetArtifactProductChildIdentity(ref) for ref in refs),
        PresetArtifactProductAdsIdentity(),
    }
    for key, body in publication.child_bodies.items():
        descriptor = indexed[body.identity]
        assert descriptor.body_digest == body.digest
        private = publication.child_custody[key.replace("pages/", "custody/", 1)]
        assert descriptor.custody_digest == private.digest
    # The manifest's own codec and its refusals are held in test_retail_health_custody.py.


@pytest.mark.covers("ADR-125")
def test_a_child_body_round_trips_canonically_and_names_no_product_key() -> None:
    child = _child("Fictional Product FICTA", "FICTA")
    payload = retail_product_detail_payload(child)
    assert retail_product_detail_payload(retail_product_detail_from_payload(payload)) == payload
    totals = cast("list[dict[str, object]]", payload["totals"])
    assert tuple(item["metric"] for item in totals) == RETAIL_HEALTH_TOTAL_METRICS
    assert "amazon_asin:" not in json.dumps(payload)
    tampered = json.loads(json.dumps(payload))
    tampered["ad_attributed"]["rows"] = []
    tampered["totals"] = tampered["totals"][:-1]
    with pytest.raises(ValueError):
        retail_product_detail_from_payload(tampered)


# --- The parent mints one capability per row -----------------------------------------------


@pytest.mark.covers("ADR-125")
def test_each_row_gets_an_opaque_product_capability_bound_to_its_bake(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    publication = _publication()
    pages = _ProductPages(tokens=_TOKENS)
    payload = _serve_parent(presentation_module, pages, publication)

    rows = payload["page"]["artifact"]["rows"]
    references = [row["selection_reference"] for row in rows]
    assert len(set(references)) == len(rows) == 2
    assert [record.reference.value for record in pages.product_records] == references
    for row, record in zip(rows, pages.product_records, strict=True):
        assert record.product == _product(row["child_asin"])
        assert record.catalog_identity == "/".join(
            (
                "retail-health",
                "7d",
                publication.pointer.revision.value,
                product_ref_for(record.product),
            )
        )
    # Neither the canonical key nor the server-only reference reaches the browser.
    text = json.dumps(payload)
    assert "amazon_asin:" not in text
    assert all(product_ref_for(record.product) not in text for record in pages.product_records)


# --- The detail route ----------------------------------------------------------------------


@pytest.mark.covers("ADR-125")
def test_a_product_row_opens_its_baked_child_on_the_parents_window(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    publication = _publication()
    pages = _ProductPages(tokens=_TOKENS)
    parent = _serve_parent(presentation_module, pages, publication)
    reference = parent["page"]["artifact"]["rows"][0]["selection_reference"]

    response = presentation_module.handle(
        _product_event(reference), _runtime(presentation_module, pages, publication)
    )
    page = _served(response)["page"]

    assert response["statusCode"] == 200
    assert page["artifact_type"] == "RetailProductDetail"
    assert page["artifact_id"] == "retail_product_detail"
    assert page["parent_revision"] == parent["page"]["artifact_revision"]
    assert page["artifact"]["product"]["child_asin"] == "FICTA"
    assert page["artifact"]["period"] == {"start": "2026-08-13", "end": "2026-08-19"}
    assert page["page_context_label"] == (
        "Retail health · Fictional Product FICTA · Aug 13\u201319, 2026"
    )
    assert page["starter_questions"]
    assert all("Fictional Product FICTA" in question for question in page["starter_questions"])


@pytest.mark.covers("ADR-125")
def test_a_window_that_differs_from_the_parents_is_refused(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    publication = _publication()
    pages = _ProductPages(tokens=_TOKENS)
    parent = _serve_parent(presentation_module, pages, publication)
    reference = parent["page"]["artifact"]["rows"][0]["selection_reference"]

    for preset in ("1d", "14d"):
        with pytest.raises(ValidationError, match="Retail health window"):
            presentation_module.handle(
                _product_event(reference, preset), _runtime(presentation_module, pages, publication)
            )
    event = _product_event(reference)
    event["body"] = json.dumps(
        {
            "session_id": SESSION,
            "selection_reference": reference,
            "temporal_selection": {"kind": "custom", "start": "2026-08-13", "end": "2026-08-19"},
        }
    )
    with pytest.raises(ValidationError, match="Retail health window"):
        presentation_module.handle(event, _runtime(presentation_module, pages, publication))


@pytest.mark.covers("ADR-125")
def test_a_digest_mismatch_refuses_and_never_falls_back(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """Changed child bytes are the malformed refusal, whether the store or the handler sees it."""
    publication = _publication()
    pages = _ProductPages(tokens=_TOKENS)
    parent = _serve_parent(presentation_module, pages, publication)
    reference = parent["page"]["artifact"]["rows"][0]["selection_reference"]
    key = next(iter(publication.child_bodies))
    original = publication.child_bodies[key]
    other = retail_product_detail_payload(_child("Fictional Product FICTA", "FICTA"))
    other["no_insight_line"] = "A different, tampered line."
    publication.child_bodies[key] = PresetArtifactSiblingBody(
        original.page,
        original.variant,
        original.revision,
        original.identity,
        canonical_preset_artifact_json(other),
    )
    for attest in (True, False):
        with pytest.raises(InvariantError, match="malformed"):
            presentation_module.handle(
                _product_event(reference),
                _runtime(presentation_module, pages, publication, attest=attest),
            )
    assert pages.artifact_records[-1].artifact.artifact_type == "RetailHealthArtifact"


@pytest.mark.covers("ADR-125")
def test_a_child_missing_from_the_custody_refuses(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """Custody for the same revision that no longer names the row's child is malformed."""
    publication = _publication()
    pages = _ProductPages(tokens=_TOKENS)
    parent = _serve_parent(presentation_module, pages, publication)
    rows = parent["page"]["artifact"]["rows"]
    manifest = retail_health_custody_manifest_from_payload(_header(publication))
    # A manifest naming only the second product: the first row's product is not in it.
    kept = replace(manifest, products=manifest.products[1:])
    publication.custody, _ = indexed_parent_custody(
        publication.body,
        retail_health_custody_manifest_payload(kept),
        tuple(
            (body, publication.child_custody[key.replace("pages/", "custody/", 1)])
            for key, body in publication.child_bodies.items()
        ),
    )
    publication.pointer = replace(publication.pointer, custody_digest=publication.custody.digest)

    with pytest.raises(InvariantError, match="malformed"):
        presentation_module.handle(
            _product_event(rows[0]["selection_reference"]),
            _runtime(presentation_module, pages, publication),
        )


@pytest.mark.covers("ADR-125", "ADR-145")
def test_a_child_the_index_does_not_list_refuses_and_a_listed_one_opens(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """A served row whose child has no descriptor in the index is malformed, never a fallback."""
    publication = _publication()
    pages = _ProductPages(tokens=_TOKENS)
    rows = _serve_parent(presentation_module, pages, publication)["page"]["artifact"]["rows"]
    first, second = (
        (key, body)
        for key, body in publication.child_bodies.items()
        if isinstance(body.identity, PresetArtifactProductChildIdentity)
    )
    # The manifest still names both rows; the index lists only the second child.
    publication.custody, shards = indexed_parent_custody(
        publication.body,
        _header(publication),
        ((second[1], publication.child_custody[second[0].replace("pages/", "custody/", 1)]),),
    )
    publication.child_custody.update({shard.key: shard for shard in shards})
    publication.pointer = replace(publication.pointer, custody_digest=publication.custody.digest)
    assert first[1].identity == PresetArtifactProductChildIdentity(
        product_ref_for(_product(rows[0]["child_asin"]))
    )

    with pytest.raises(InvariantError, match="malformed"):
        presentation_module.handle(
            _product_event(rows[0]["selection_reference"]),
            _runtime(presentation_module, pages, publication),
        )
    # Paired: the row the index lists opens its child through it.
    response = presentation_module.handle(
        _product_event(rows[1]["selection_reference"]),
        _runtime(presentation_module, pages, publication),
    )
    assert response["statusCode"] == 200


@pytest.mark.covers("ADR-125", "ADR-145")
def test_a_tampered_index_shard_refuses_and_never_falls_back(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """Shard bytes that differ from the parent custody's entry are the malformed refusal."""
    publication = _publication()
    pages = _ProductPages(tokens=_TOKENS)
    rows = _serve_parent(presentation_module, pages, publication)["page"]["artifact"]["rows"]
    _, index = split_parent_custody(publication.custody)
    assert len(index) == 1
    key = (
        f"custody/retail-health/7d/{publication.pointer.revision.value}/"
        f"{PresetArtifactIndexShardIdentity(0).path}.json"
    )
    shard = publication.child_custody[key]
    payload = json.loads(shard.payload_json)
    # Swap the two children's descriptors' custody digests: well-formed, but not the bytes bound.
    first, second = (
        item for item in payload["descriptors"] if item["identity"].startswith("products/")
    )
    first["custody_digest"], second["custody_digest"] = (
        second["custody_digest"],
        first["custody_digest"],
    )
    publication.child_custody[key] = replace(
        shard, payload_json=canonical_preset_artifact_json(payload)
    )

    with pytest.raises(InvariantError, match="malformed"):
        presentation_module.handle(
            _product_event(rows[0]["selection_reference"]),
            _runtime(presentation_module, pages, publication),
        )
    # Paired: the shard as written opens the same row.
    publication.child_custody[key] = shard
    response = presentation_module.handle(
        _product_event(rows[0]["selection_reference"]),
        _runtime(presentation_module, pages, publication),
    )
    assert response["statusCode"] == 200


@pytest.mark.covers("ADR-125")
def test_a_bake_that_moved_on_asks_the_page_to_refresh(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    publication = _publication()
    pages = _ProductPages(tokens=_TOKENS)
    parent = _serve_parent(presentation_module, pages, publication)
    reference = parent["page"]["artifact"]["rows"][0]["selection_reference"]
    publication.pointer = _publication("publication-2").pointer

    with pytest.raises(DomainError, match="Refresh the parent page"):
        presentation_module.handle(
            _product_event(reference), _runtime(presentation_module, pages, publication)
        )


@pytest.mark.covers("ADR-125")
def test_a_format_8_body_with_rows_and_no_custody_refuses_and_never_falls_back(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """The bake always writes custody for rows, so a pointer without it is malformed."""
    publication = _publication()
    publication.pointer = replace(publication.pointer, custody_digest=None)
    pages = _ProductPages(tokens=_TOKENS)

    with pytest.raises(InvariantError, match="malformed"):
        presentation_module.handle(
            _retail_health_event({"session_id": SESSION}),
            _runtime(presentation_module, pages, publication),
        )
    assert pages.product_records == []
    assert pages.artifact_records == []


@pytest.mark.covers("ADR-125", "ADR-122")
def test_a_filled_movers_card_is_served_with_its_rows_open_product_detail_step(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """The step targets the capability minted for the row the movers card names first."""
    publication = _publication(movers=True)
    pages = _ProductPages(tokens=_TOKENS)
    payload = _serve_parent(presentation_module, pages, publication)

    artifact = payload["page"]["artifact"]
    by_asin = {row["child_asin"]: row["selection_reference"] for row in artifact["rows"]}
    movers = next(slot for slot in artifact["insights"] if slot["id"] == "retail-movers")
    assert movers["state"] == "filled"
    assert movers["next_step"] == {
        "kind": "open_product_detail",
        "label": "Open product detail",
        "reason": "It changed shipped revenue more than any other product.",
        "target": {"selection_reference": by_asin["FICTA"]},
    }
    # The step's reference is one of this serve's row capabilities, never a new one.
    assert by_asin["FICTA"] in {record.reference.value for record in pages.product_records}
    # No other card carries the step, and a parent with no movers product carries none.
    assert all(slot.get("next_step") is None for slot in artifact["insights"] if slot is not movers)
    plain = _serve_parent(presentation_module, _ProductPages(tokens=_TOKENS), _publication())
    assert all(slot.get("next_step") is None for slot in plain["page"]["artifact"]["insights"])


@pytest.mark.covers("ADR-125")
def test_a_product_tile_opens_its_focus_through_the_same_capability(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    publication = _publication()
    pages = _ProductPages(tokens=_TOKENS)
    parent = _serve_parent(presentation_module, pages, publication)
    reference = parent["page"]["artifact"]["rows"][0]["selection_reference"]
    event = _event(
        "/api/presentation/retail-metric-focus",
        {
            "session_id": SESSION,
            "selection_reference": reference,
            "metric": "retail_revenue_shipped",
            "temporal_selection": {"kind": "preset", "preset_id": "7d"},
        },
    )

    response = presentation_module.handle(event, _runtime(presentation_module, pages, publication))

    assert response["statusCode"] == 200
    focus = _served(response)
    assert focus["metric"]["id"] == "retail_revenue_shipped"
    assert focus["period"] == {"start": "2026-08-13", "end": "2026-08-19"}


# --- The next step -------------------------------------------------------------------------


@pytest.mark.covers("ADR-125", "ADR-122")
def test_open_product_detail_is_a_served_step_never_a_cached_one() -> None:
    target = ProductRefTarget("v2_" + "A" * 40)
    assert next_step_target_payload(target, cached=False) == {
        "selection_reference": target.selection_reference
    }
    with pytest.raises(ValueError, match="never cached"):
        next_step_target_payload(target, cached=True)
    step = next_step_from_payload(
        {
            "kind": "open_product_detail",
            "label": "Open Fictional Product",
            "reason": "It changed shipped revenue more than any other product.",
            "target": {"selection_reference": target.selection_reference},
        }
    )
    assert step.kind is InsightNextStepKind.OPEN_PRODUCT_DETAIL
    with pytest.raises(ValueError, match="never cached"):
        next_step_from_payload(
            {
                "kind": "open_product_detail",
                "label": "Open",
                "reason": "Reason.",
                "target": {"selection_reference": target.selection_reference},
            },
            cached=True,
        )


# --- OQ-29: a body under the bake cap always serves --------------------------------------------

_RETAIL_PROMPTED_SLOTS = (
    InsightSlotId.DEMAND_SHAPE,
    InsightSlotId.RETURNS_PRESSURE,
    InsightSlotId.ORDERED_VS_SHIPPED,
)
_SERVED_REFERENCE = "v2_" + "R" * 40
"""A served row capability: `v2_` and 40 of a `secrets.token_urlsafe(32)` token's 43 characters."""


def _encoded(artifact: RetailHealthArtifact) -> int:
    return len(canonical_artifact_json(retail_health_artifact_payload(artifact)).encode())


def _slot_bytes(slot: InsightSlot) -> int:
    """One slot's canonical bytes inside the insights list, with its separating comma."""
    return len(canonical_artifact_json(insight_slots_payload((slot,))[0]).encode()) + 1


@pytest.mark.covers("ADR-125")
def test_the_served_retail_health_growth_is_bounded_by_enforced_constants_only(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """G is what the serve path can add to a baked body; `MAX_ARTIFACT_BYTES` covers 256,000 + G.

    Each term is fixed framing or an enforced bound: 50 rows, a fixed-length reference, three
    prompted slots at their text and evidence byte bounds with provenance stamps at their
    widest stored form, and the movers step's static label and reason. The retail prompted
    contracts declare no next-step kinds, so a served prompted slot never carries a step.
    """
    module = presentation_module.module
    contracts = module.INSIGHT_CONTRACTS
    assert all(not contracts[slot].next_step_kinds for slot in _RETAIL_PROMPTED_SLOTS)
    assert RETAIL_HEALTH_MAX_ROWS == 50
    baked = _filled_movers(_parent(50, ""))
    with_refs = replace(
        baked,
        rows=tuple(replace(row, selection_reference=_SERVED_REFERENCE) for row in baked.rows),
    )
    references = _encoded(with_refs) - _encoded(baked)
    classes = {slot.id: slot.output_class for slot in baked.insights}
    widest = tuple(
        InsightSlot(
            slot,
            classes[slot],
            InsightSlotState.FILLED,
            "\u00e9" * 2_047,
            "\u00e9" * 1_023,
            "sha256:" + "f" * 64,
            "v" + "9" * 38,
        )
        for slot in _RETAIL_PROMPTED_SLOTS
    )
    assert all(
        len(json.dumps(slot.text, ensure_ascii=False).encode()) == MAX_INSIGHT_SLOT_TEXT_BYTES
        and len(json.dumps(slot.evidence_line, ensure_ascii=False).encode())
        == MAX_INSIGHT_EVIDENCE_BYTES
        for slot in widest
    )
    movers = baked.insights[-1]
    step = InsightNextStep(
        InsightNextStepKind.OPEN_PRODUCT_DETAIL,
        ProductRefTarget(_SERVED_REFERENCE),
        module.RETAIL_PRODUCT_STEP_LABEL,
        module.RETAIL_PRODUCT_STEP_REASON,
    )
    step_bytes = _slot_bytes(replace(movers, next_step=step)) - _slot_bytes(movers)
    growth = references + sum(_slot_bytes(slot) for slot in widest) + step_bytes
    served = replace(with_refs, insights=(*widest, replace(movers, next_step=step)))

    assert (references, step_bytes, growth) == (3_400, 219, 22_799)
    # The baked prompted slots the serve replaces are not subtracted, so G is an upper bound.
    assert _encoded(served) - _encoded(baked) == 21_994
    assert MAX_PRESET_ARTIFACT_BYTES == 256_000
    assert MAX_ARTIFACT_BYTES == 279_000
    assert 256_000 + growth <= MAX_ARTIFACT_BYTES


def _padded_publication(body_bytes: int) -> _Publication:
    """Bake 50 `é`-padded movers rows to exactly `body_bytes`; the mover title takes the rest."""
    fill = "\u00e9" * 100
    trial = _publication(movers=True, rows=50, title_fill=fill)
    missing = body_bytes - len(trial.body.payload_json.encode())
    pad = "\u00e9" * (missing // 2) + "x" * (missing % 2)
    first = f"Fictional Product 0000{fill}{pad}"
    return _publication(movers=True, rows=50, title_fill=fill, first_title=first)


@pytest.mark.covers("ADR-125")
def test_a_255000_byte_body_with_a_long_mover_title_serves_and_fits_one_dynamodb_item(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """Before OQ-29 this body failed at serve: over 256,000 B served, and 6 bytes per `é`."""
    publication = _padded_publication(255_000)
    assert len(publication.body.payload_json.encode()) == 255_000
    pages = _ProductPages(tokens=_MANY_TOKENS)

    payload = _serve_parent(presentation_module, pages, publication)

    artifact = payload["page"]["artifact"]
    movers = next(slot for slot in artifact["insights"] if slot["id"] == "retail-movers")
    assert movers["next_step"]["label"] == "Open product detail"
    assert len(artifact["rows"]) == 50
    (request,) = pages.parent_capability_requests
    assert request.parent in pages.artifact_records
    items = (
        page_context._artifact_item(request.parent),  # pyright: ignore[reportPrivateUsage]
        *(
            page_context._issuance_capability_item(record)  # pyright: ignore[reportPrivateUsage]
            for record in request.capabilities
        ),
    )
    served_bytes = len(request.parent.artifact.payload_json.encode())
    item_bytes = len(
        json.dumps(items[0], ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    )
    # The parent item adds 37,011 B of record framing and escapes over the served bytes, so a
    # 50-row item reaches 400,000 B only at a served artifact of 362,989 B (a body of 340,190 B).
    # Format 14 dropped 49 rows' `"freshness_qualifiers"` key, 2 escaped quotes each (-98 B).
    assert (served_bytes, item_bytes) == (258_891, 295_902)
    assert page_context.parent_capability_transaction_fits(items)


def test_a_256001_byte_retail_health_body_is_refused_at_bake() -> None:
    with pytest.raises(PresetArtifactBodyCeilingError) as refused:
        _padded_publication(256_001)
    assert refused.value.reason == RETAIL_BODY_CEILING
    assert refused.value.observed_bytes == 256_001


# --- Products and ads: one baked part for every served row (render format 12) ----------------


def _products_and_ads_event(**extra: object) -> dict[str, Any]:
    return _retail_health_event({"session_id": SESSION, "product_ads": True, **extra})


@pytest.mark.covers("ADR-125", "ADR-151")
def test_products_and_ads_reads_every_rows_ad_credit_beside_the_parent_in_one_request(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """One request serves the page and the part; the part is the children's own figures."""
    publication = _publication(ads=True)
    pages = _ProductPages(tokens=_TOKENS)
    response = presentation_module.handle(
        _products_and_ads_event(), _runtime(presentation_module, pages, publication)
    )
    assert response["statusCode"] == 200
    page = _served(response)["page"]
    part = page["product_ads"]
    rows = page["artifact"]["rows"]
    assert [row["child_asin"] for row in part["rows"]] == [row["child_asin"] for row in rows]
    assert part["period"] == page["artifact"]["period"]
    # The first row's child credits two channels, each with its own figures and change; the
    # second's states its absence with the child's own reason. Nothing is totalled.
    first, second = part["rows"]
    assert [cell["label"] for cell in first["channels"]] == [label for _, label in _AD_CHANNELS]
    dsp = first["channels"][0]
    assert (dsp["revenue"]["value"], dsp["revenue"]["display_value"]) == (40, "40.00")
    assert dsp["revenue"]["units"] == {"kind": "currency", "currency_code": "USD"}
    assert (dsp["purchases"]["value"], dsp["purchases"]["units"]["kind"]) == (4, "count")
    assert dsp["revenue_change"]["display_text"] == "+33.3%"
    assert (second["channels"], second["reason_code"]) == ([], "missing_current_publication")
    assert first["conversion"]["value"] == "0.02"
    assert first["conversion"]["grain"] == ["period", "product", "marketplace"]
    # The page is Retail health's own: the same body and capabilities as without the part.
    plain = _serve_parent(presentation_module, _ProductPages(tokens=_TOKENS), publication)
    assert "product_ads" not in plain["page"]
    assert {key: value for key, value in page.items() if key != "product_ads"}.keys() == (
        plain["page"].keys()
    )
    assert page["artifact"]["boundary"] == plain["page"]["artifact"]["boundary"]
    # No product key and no server-only reference reaches the browser.
    text = json.dumps(part)
    assert "amazon_asin:" not in text
    assert all(product_ref_for(_product(row["child_asin"])) not in text for row in rows)


@pytest.mark.covers("ADR-125", "ADR-151")
def test_a_publication_baked_before_render_format_12_is_the_tabs_window_absence_never_a_500(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """Products and ads serves the preset as unpublished; Retail health still serves its body."""
    publication = _publication(product_ads=False)
    pages = _ProductPages(tokens=_TOKENS)
    response = presentation_module.handle(
        _products_and_ads_event(), _runtime(presentation_module, pages, publication)
    )
    assert response["statusCode"] == 200
    absent = _served(response)
    assert absent["kind"] == "window_unavailable"
    assert absent["reason_code"] == "preset_unavailable"
    preset = next(item for item in absent["temporal"]["presets"] if item["id"] == VARIANT.value)
    assert preset["availability"] == "unavailable"
    # Nothing was minted or recorded for the absent tab.
    assert pages.product_records == []
    assert pages.artifact_records == []
    # Paired: the same publication serves Retail health as before.
    assert _serve_parent(presentation_module, pages, publication)["kind"] == "page"


def _format_13_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return the body as render format 13 baked it: each row states the page's qualifiers."""
    qualifiers = payload["freshness_qualifiers"]
    return {
        **{key: value for key, value in payload.items() if key != "freshness_qualifiers"},
        "rows": [{**row, "freshness_qualifiers": qualifiers} for row in payload["rows"]],
    }


def _format_12_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return the figures as render format 12 baked them: each plotted value a full point."""

    def points(series: dict[str, Any]) -> list[dict[str, Any]]:
        start = date.fromisoformat(series["period"]["start"])
        return [
            {
                "basis": series["basis"],
                "grain": series["grain"],
                "period": {"start": day, "end": day},
                "units": series["units"],
                "value": value,
            }
            for day, value in (
                ((start + timedelta(days=offset)).isoformat(), value)
                for offset, value in enumerate(series["values"])
            )
        ]

    current = [points(series) for series in payload["trend"]["current"]]
    prior = [points(series) for series in payload["trend"]["prior"]]
    return {
        **payload,
        "trend": [
            {
                "date": current[0][offset]["period"]["start"],
                "current": [series[offset] for series in current],
                "prior": [series[offset] for series in prior],
            }
            for offset in range(len(current[0]))
        ],
        "rows": [
            {**row, "shipped_revenue_spark": points(row["shipped_revenue_spark"])}
            for row in payload["rows"]
        ],
    }


@pytest.mark.covers("ADR-125", "ADR-070")
@pytest.mark.parametrize("retained_format", [12, 13])
def test_a_body_baked_before_render_format_14_is_every_retail_reads_absence_never_a_500(
    presentation_module: _PresentationModule,  # noqa: F811
    retained_format: int,
) -> None:
    """After the deploy, the serve path reads a retained format-12 or -13 body until the re-bake.

    Retail health, Products and ads and Overview (the same route) serve the preset's designed
    window absence; a tile focus or deep dive over it is the domain refusal. Any other drift
    stays the malformed-artifact refusal (ADLY-PAGE_CONTEXT-0004).
    """
    current = _publication()

    def retained(payload: dict[str, Any]) -> _Publication:
        body = replace(current.body, payload_json=canonical_preset_artifact_json(payload))
        return replace(
            current, body=body, pointer=replace(current.pointer, body_digest=body.digest)
        )

    def serve(publication: _Publication, event: dict[str, Any]) -> dict[str, Any]:
        return presentation_module.handle(
            event, _runtime(presentation_module, _ProductPages(tokens=_TOKENS), publication)
        )

    # Paired positive control: the format-14 body serves its page.
    assert _serve_parent(presentation_module, _ProductPages(tokens=_TOKENS), current)["kind"] == (
        "page"
    )
    earlier = _format_13_payload(json.loads(current.body.payload_json))
    if retained_format == 12:
        earlier = _format_12_payload(earlier)
    older = retained(earlier)
    for event in (_retail_health_event({"session_id": SESSION}), _products_and_ads_event()):
        response = serve(older, event)
        assert response["statusCode"] == 200
        absent = _served(response)
        assert (absent["kind"], absent["reason_code"]) == (
            "window_unavailable",
            "preset_unavailable",
        )
        preset = next(item for item in absent["temporal"]["presets"] if item["id"] == "7d")
        assert (preset["availability"], preset["reason_code"]) == (
            "unavailable",
            "preset_unavailable",
        )
    focus = _event(
        "/api/presentation/retail-metric-focus",
        {"session_id": SESSION, "metric": "retail_revenue_shipped"},
    )
    deep = _event(
        "/api/presentation/insight-deep-dive", {"session_id": SESSION, "slot_id": "demand-shape"}
    )
    for event in (focus, deep):
        with pytest.raises(DomainError) as refused:
            serve(older, event)
        assert str(refused.value.code) == "ADLY-PRESENTATION-0002"
        assert refused.value.description == "No retail results are published for this period."
    # Another drift is not an earlier format: it stays the malformed-artifact refusal.
    drifted = {key: value for key, value in earlier.items() if key != "boundary"}
    with pytest.raises(InvariantError) as malformed:
        serve(retained(drifted), _retail_health_event({"session_id": SESSION}))
    assert str(malformed.value.code) == "ADLY-PAGE_CONTEXT-0004"


@pytest.mark.covers("ADR-125", "ADR-151")
def test_a_body_with_no_rows_serves_a_null_part_beside_its_own_empty_state(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """A rowless body bakes no custody and no part; the tab must still get the key, as null.

    Without the key the browser refuses the page, so an empty window would show the failed
    state instead of Retail health's empty-body copy.
    """
    parent = replace(
        _retail_health_artifact(),
        outcome=RetailHealthOutcome.EMPTY,
        totals=(),
        absences=(),
        trend=(),
        rows=(),
        total_count=0,
        truncation=None,
        reconciliation=None,
        evidence_status=None,
    )
    revision = PresetArtifactRevision.from_publication_identities(("publication-empty",))
    body = PresetArtifactBody(
        PAGE,
        VARIANT,
        revision,
        canonical_preset_artifact_json(retail_health_artifact_payload(parent)),
    )
    pointer = PresetArtifactPointer(PAGE, VARIANT, revision, body.digest, 1, None, None)
    # No custody exists for a rowless body; the handler never reads it.
    publication = _Publication(pointer, body, cast("PresetArtifactCustodyManifest", None), {}, {})
    pages = _ProductPages(tokens=_TOKENS)
    response = presentation_module.handle(
        _products_and_ads_event(), _runtime(presentation_module, pages, publication)
    )
    assert response["statusCode"] == 200
    served = _served(response)
    assert served["kind"] == "page"
    assert served["page"]["artifact"]["outcome"] == "empty"
    assert served["page"]["artifact"]["rows"] == []
    assert "product_ads" in served["page"]
    assert served["page"]["product_ads"] is None
    # Paired: Retail health's own request for the same body carries no part key at all.
    assert (
        "product_ads"
        not in _serve_parent(presentation_module, _ProductPages(tokens=_TOKENS), publication)[
            "page"
        ]
    )


@pytest.mark.covers("ADR-125", "ADR-145")
def test_a_part_that_disagrees_with_its_bytes_or_its_parents_rows_refuses(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """A listed part with other bytes or rows is the malformed refusal, never a fallback."""
    identity = PresetArtifactProductAdsIdentity()

    def with_part(publication: _Publication, payload: dict[str, object]) -> None:
        key = next(k for k, body in publication.child_bodies.items() if body.identity == identity)
        publication.child_bodies[key] = replace(
            publication.child_bodies[key], payload_json=canonical_preset_artifact_json(payload)
        )

    tampered = _publication(ads=True)
    payload = json.loads(
        next(b for b in tampered.child_bodies.values() if b.identity == identity).payload_json
    )
    payload["rows"][0]["channels"][0]["revenue"]["display_value"] = "41.00"
    with_part(tampered, payload)
    reordered = _publication(ads=True)
    payload = json.loads(
        next(b for b in reordered.child_bodies.values() if b.identity == identity).payload_json
    )
    payload["rows"].reverse()
    with_part(reordered, payload)
    for publication in (tampered, reordered):
        for attest in (True, False):
            pages = _ProductPages(tokens=_TOKENS)
            with pytest.raises(InvariantError, match="malformed"):
                presentation_module.handle(
                    _products_and_ads_event(),
                    _runtime(presentation_module, pages, publication, attest=attest),
                )
            assert pages.artifact_records == []


@pytest.mark.covers("ADR-125")
def test_the_products_and_ads_selector_is_exactly_true_and_only_on_retail_health(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    publication = _publication()
    sorted_ = {"sort": {"field": "retail_revenue_shipped", "direction": "asc"}}
    for extra in ({"product_ads": False}, {"product_ads": "true"}, {"product_ads": 1}, sorted_):
        with pytest.raises(ValidationError, match="products and ads request is invalid"):
            presentation_module.handle(
                _products_and_ads_event(**extra),
                _runtime(presentation_module, _ProductPages(tokens=_TOKENS), publication),
            )
    # Paired: the same sort without the part serves Retail health.
    sorted_event = _retail_health_event({"session_id": SESSION, **sorted_})
    response = presentation_module.handle(
        sorted_event, _runtime(presentation_module, _ProductPages(tokens=_TOKENS), publication)
    )
    assert response["statusCode"] == 200
    event = _event("/api/presentation/scorecard", {"session_id": SESSION, "product_ads": True})
    event["headers"] = {"Accept": "application/vnd.adlytics.presentation-v2+json"}
    with pytest.raises(ValidationError, match="request fields are invalid"):
        presentation_module.handle(
            event, _runtime(presentation_module, _ProductPages(tokens=_TOKENS), publication)
        )


@pytest.mark.covers("ADR-125")
def test_the_part_round_trips_canonically_and_refuses_a_figure_outside_its_window() -> None:
    details = (
        _child("Fictional Product FICTA", "FICTA", ads=True),
        _child("Fictional Product FICTB", "FICTB"),
    )
    payload = retail_product_ads_payload(retail_product_ads(details))
    assert retail_product_ads_payload(retail_product_ads_from_payload(payload)) == payload
    moved = json.loads(json.dumps(payload))
    moved["rows"][0]["channels"][0]["revenue"]["period"] = {
        "start": "2026-08-06",
        "end": "2026-08-12",
    }
    totalled = json.loads(json.dumps(payload))
    totalled["rows"][0]["total"] = totalled["rows"][0]["channels"][0]["revenue"]
    both = json.loads(json.dumps(payload))
    both["rows"][1]["channels"] = both["rows"][0]["channels"]
    for refused in (moved, totalled, both):
        with pytest.raises(ValueError):
            retail_product_ads_from_payload(refused)
    # A part projects only selected details of one window.
    insufficient = replace(
        details[1],
        outcome=RetailProductDetailOutcome.INSUFFICIENT,
        totals=(),
        sales_daily=(),
        traffic_daily=(),
        ad_attributed=None,
        evidence_status=None,
    )
    with pytest.raises(ValueError, match="selected details of one window"):
        retail_product_ads((details[0], insufficient))


@pytest.mark.covers("ADR-125")
def test_the_part_fits_the_artifact_cap_at_fifty_rows_crediting_every_governed_channel() -> None:
    """The largest part a bake can write: 50 rows, each crediting all five taxonomy channels.

    Over the cap, the whole Retail health page would refuse at bake (`body_over_cap`), so this
    pins the measured worst case well inside it.
    """
    channels = retail_channel_labels(load_media_taxonomy(ROOT))
    assert len(channels) == 5  # the governed taxonomy's channel count
    large = Decimal("9999999999.99")
    cells = tuple(
        RetailProductAdCell(
            channel,
            label,
            RetailAdValue(999_999_999, Units(UnitKind.COUNT), RETAIL_HEALTH_PERIOD),
            RetailAdValue(large, Units(UnitKind.CURRENCY, "USD"), RETAIL_HEALTH_PERIOD),
            _ad_rows().rows[0].revenue.change,
        )
        for channel, label in channels.items()
    )
    conversion = RetailMetricValue(
        Decimal("0.123456"),
        _retail_units("conversion_rate_retail"),
        RETAIL_HEALTH_PERIOD,
        RETAIL_HEALTH_ROW_GRAIN,
    )
    part = RetailProductAdsArtifact(
        RETAIL_HEALTH_PERIOD,
        RETAIL_HEALTH_PRIOR,
        tuple(
            RetailProductAdsRow(f"B0{index:08d}", conversion, cells)
            for index in range(RETAIL_HEALTH_MAX_ROWS)
        ),
    )
    encoded = len(canonical_preset_artifact_json(retail_product_ads_payload(part)).encode())
    assert encoded == 153_652 <= MAX_PRESET_ARTIFACT_BYTES


# --- The browser decodes the server's own responses ----------------------------------------

BROWSER_FIXTURES = ROOT / "frontend/test/fixtures"
"""The served parent and its first row's child, as this handler writes them (fictional)."""


def browser_fixture_responses(module: _PresentationModule) -> dict[str, dict[str, Any]]:
    """Serve a format-8 parent with a filled movers card, then open its first row's child."""
    publication = _publication(movers=True, ads=True)
    pages = _ProductPages(tokens=_TOKENS)
    parent = _serve_parent(module, pages, publication)
    reference = parent["page"]["artifact"]["rows"][0]["selection_reference"]
    child = module.handle(_product_event(reference), _runtime(module, pages, publication))
    assert child["statusCode"] == 200
    # Products and ads: the same parent with its part, served to a fresh page store.
    tab = module.handle(
        _products_and_ads_event(),
        _runtime(module, _ProductPages(tokens=_TOKENS), publication),
    )
    assert tab["statusCode"] == 200
    return {
        "retail-health-v2.json": parent,
        "retail-product-v2.json": _served(child),
        "products-and-ads-v2.json": _served(tab),
    }


@pytest.mark.covers("ADR-125")
def test_the_browser_fixtures_are_the_servers_own_parent_and_child_responses(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """`frontend/test` decodes these bytes, so a server change that the browser can't read fails."""
    for name, served in browser_fixture_responses(presentation_module).items():
        committed = json.loads((BROWSER_FIXTURES / name).read_text())
        assert committed == served, f"regenerate frontend/test/fixtures/{name}"


# --- Starter questions on product detail ---------------------------------------------------


@pytest.mark.covers("ADR-125", "ADR-120")
def test_a_product_title_too_long_for_a_starter_is_named_by_its_asin_and_never_cut(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """Name the product by its title while the question fits, then by its ASIN, never cut.

    At this 7-day window the shipped-revenue question fits a 65-character title and the
    glance-views one 68. A title one longer is replaced by the row's ASIN, whole.
    """
    shipped = "How did shipped revenue for {} change in Aug 13\u201319, 2026?"
    glance = "How did glance views for {} change in Aug 13\u201319, 2026?"
    # Each question at 120 characters with the title, then at 121 where the ASIN takes over.
    cases = (
        (65, ("title", "title")),
        (66, ("FICTA", "title")),
        (68, ("FICTA", "title")),
        (69, ("FICTA", "FICTA")),
    )
    for size, names in cases:
        title = "T" * size
        publication = _publication(first_title=title)
        pages = _ProductPages(tokens=_TOKENS)
        parent = _serve_parent(presentation_module, pages, publication)
        reference = parent["page"]["artifact"]["rows"][0]["selection_reference"]

        page = _served(
            presentation_module.handle(
                _product_event(reference), _runtime(presentation_module, pages, publication)
            )
        )["page"]

        expected = [
            template.format(title if name == "title" else name)
            for template, name in zip((shipped, glance), names, strict=True)
        ]
        assert page["starter_questions"] == expected
        assert all(len(question) <= 120 for question in expected)
        at_bound = {65: 0, 68: 1}.get(size)
        if at_bound is not None:
            assert len(expected[at_bound]) == 120
        # A title one past a question's bound would write 121: it names the ASIN instead.
        for template, name in zip((shipped, glance), names, strict=True):
            assert (name == "FICTA") == (len(template.format(title)) > 120)
        # The page still names the product by its full title everywhere else.
        assert title in page["page_context_label"]


# --- No references to the retired surfaces remain ------------------------------------------

_RETIRED = (
    re.compile(r"RETAIL_PRODUCT_PATH"),
    re.compile(r"presentation/retail-product(?![\w-])"),
    re.compile(r"retail-product-detail"),
    re.compile(r"retail-detail"),
    re.compile(r"domain\.presentation\.retail_product(?!_detail)\b"),
    re.compile(r"RetailProductArtifact"),
    re.compile(r"RETAIL_PRODUCT_ARTIFACT"),
    re.compile(r"retail_product_artifact"),
)
_SCANNED = (
    "src",
    "presentation",
    "contracts",
    "infra/lib",
    "frontend/lib",
    "frontend/components",
    "frontend/app",
    "frontend/generated",
)


@pytest.mark.covers("ADR-125", "ADR-117")
def test_no_reference_to_the_retired_product_evidence_surfaces_remains() -> None:
    """Retired with this slice: the route, handler path, page entries, bindings and module."""
    assert not (ROOT / "src/domain/presentation/retail_product.py").exists()
    found: list[str] = []
    for top in _SCANNED:
        for path in (ROOT / top).rglob("*"):
            if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx", ".yaml", ".json"}:
                continue
            if "node_modules" in path.parts or "__pycache__" in path.parts:
                continue
            text = path.read_text(errors="ignore")
            found.extend(
                f"{path.relative_to(ROOT)}: {pattern.pattern}"
                for pattern in _RETIRED
                if pattern.search(text)
            )
    assert found == []
