# SPDX-License-Identifier: MIT-0
"""The spend-response chat tools: validation, naming, envelopes and parity with the page."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from saturation_support import policy, stepped_series

from adapters.inbound.tool_handlers import gateway
from adapters.inbound.tool_handlers.measurement import MeasurementTool
from adapters.inbound.tool_handlers.measurement_dispatch import MeasurementDispatch
from adapters.inbound.tool_handlers.resolved_measurement import (
    SemanticMeasurementContext,
    request_from_semantic_intent,
)
from adapters.inbound.tool_handlers.schemas import TOOL_CONTRACTS
from adapters.inbound.tool_handlers.spend_response import (
    SPEND_RESPONSE_ARGUMENT_INVALID,
    SPEND_RESPONSE_UNAVAILABLE,
    SpendResponseTool,
    SpendResponseTooling,
    SpendResponseToolRequest,
    handle,
)
from adapters.jobs.contract_validation.loader import load_contracts
from adapters.outbound.metric_dictionary import load_catalog
from domain.catalog.answers import AnswerContext, ListMetricsRequest, list_metrics
from domain.catalog.capability import RefusalReason
from domain.narrative.publication import QualifierKind
from domain.narrative.shaped_response import ShapedResponse
from domain.presentation.campaign_attribution import (
    EffectiveNameStatus,
    SafeCampaignDisplaySignature,
)
from domain.presentation.campaign_spend_response import (
    StoredAnswerRequest,
    spend_response_answer_payload,
    stored_answer,
)
from domain.saturation.fit import fit_campaign
from domain.saturation.policy import Unavailable
from domain.saturation.simulate import ChangeDirection, SpendChangeRequest
from domain.saturation.store import StoredCurve, Withheld
from domain.semantics.analytical_resolution import (
    AuthorizedAnalyticalScope,
    EffectiveLabel,
    EntityAlias,
    EntityKind,
    MappingEvidence,
)
from domain.semantics.identity import (
    CampaignKey,
    ChannelKey,
    CommerceScopeKey,
    MarketplaceKey,
    PlatformKey,
)
from domain.shared_kernel.errors import AdlyticsError, DomainError, ValidationError
from domain.shared_kernel.provenance import FreshnessStatus
from ports.outbound.entity_catalog import (
    EntityCatalogBrowseRequest,
    EntityCatalogBrowseResult,
    EntityCatalogLookupRequest,
    EntityCatalogLookupResult,
    PublicEntityLabelRequest,
    PublicEntityLabelResult,
)
from ports.outbound.spend_response import (
    StoredCurveRequest,
    StoredCurveResult,
    StoredCurveUnavailable,
)

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

ROOT = Path(__file__).resolve().parents[2]
POLICY = policy()
SCOPE = CommerceScopeKey("amazon_retail_us")
PLATFORM = PlatformKey("amazon_ads")
MARKETPLACE = MarketplaceKey("amazon_us")
COMPUTED_AT = datetime(2026, 12, 3, 12, tzinfo=UTC)
CURVE = cast("StoredCurve", fit_campaign(stepped_series(campaign="campaign:fictional-a"), POLICY))
OTHER = cast(
    "StoredCurve", fit_campaign(stepped_series(campaign="campaign:fictional-c", seed=3), POLICY)
)
WITHHELD = fit_campaign(stepped_series(b=1.0, campaign="campaign:fictional-b"), POLICY)
NAMES = {
    "campaign:fictional-a": "Fictional Flight A",
    "campaign:fictional-b": "Fictional Flight B",
    "campaign:fictional-c": "Fictional Flight C",
}


def _alias(campaign: str, *, marketplace: MarketplaceKey | None = MARKETPLACE) -> EntityAlias:
    return EntityAlias(
        kind=EntityKind.CAMPAIGN,
        key=CampaignKey(campaign, SCOPE, PLATFORM),
        commerce_scope=SCOPE,
        labels=(EffectiveLabel(NAMES.get(campaign, campaign), date(2025, 1, 1)),),
        source_identifiers=(),
        evidence=MappingEvidence("fictional-campaign-mapping", 1),
        valid_from=date(2025, 1, 1),
        platform=PLATFORM,
        channel=ChannelKey("amazon_dsp"),
        marketplace=marketplace,
    )


@dataclass
class _Catalog:
    """Resolve each fictional name to its alias; record every lookup."""

    results: dict[str, EntityCatalogLookupResult] = field(
        default_factory=lambda: {
            name: EntityCatalogLookupResult((_alias(campaign),)) for campaign, name in NAMES.items()
        }
    )
    calls: list[EntityCatalogLookupRequest] = field(
        default_factory=list[EntityCatalogLookupRequest]
    )

    def browse(self, request: EntityCatalogBrowseRequest) -> EntityCatalogBrowseResult:
        del request
        return EntityCatalogBrowseResult(())

    def lookup(self, request: EntityCatalogLookupRequest) -> EntityCatalogLookupResult:
        self.calls.append(request)
        return self.results.get(cast("str", request.reference.text), EntityCatalogLookupResult(()))

    def public_labels(self, request: PublicEntityLabelRequest) -> PublicEntityLabelResult:
        raise AssertionError(f"not used: {request}")


@dataclass
class _Store:
    """Answer each campaign from its stored record; record every read."""

    records: dict[str, StoredCurveResult | StoredCurveUnavailable] = field(
        default_factory=lambda: {
            "campaign:fictional-a": StoredCurveResult(CURVE, "rev-1", FreshnessStatus.FRESH),
            "campaign:fictional-b": StoredCurveResult(WITHHELD, "rev-1", FreshnessStatus.FRESH),
            "campaign:fictional-c": StoredCurveResult(
                replace(OTHER, evidence=replace(OTHER.evidence, overlap_group=1)),
                "rev-1",
                FreshnessStatus.FRESH,
            ),
        }
    )
    calls: list[StoredCurveRequest] = field(default_factory=list[StoredCurveRequest])

    def curve(self, request: StoredCurveRequest) -> StoredCurveResult | StoredCurveUnavailable:
        self.calls.append(request)
        return self.records[request.campaign]


def _tooling(
    catalog: _Catalog | None = None, store: _Store | None = None, *, no_store: bool = False
) -> SpendResponseTooling:
    return SpendResponseTooling(
        entity_catalog=catalog or _Catalog(),
        scope=AuthorizedAnalyticalScope(frozenset({SCOPE})),
        store=None if no_store else (store or _Store()),
        policy=POLICY,
    )


def _call(
    tool: SpendResponseTool, tooling: SpendResponseTooling | None = None, **arguments: object
) -> ShapedResponse:
    return handle(
        SpendResponseToolRequest(tool, arguments, COMPUTED_AT, "fictional-correlation"),
        tooling or _tooling(),
    )


def _readout(
    name: str = "Fictional Flight A", tooling: SpendResponseTooling | None = None
) -> ShapedResponse:
    return _call(SpendResponseTool.READOUT, tooling, campaign=name)


def _simulate(**arguments: object) -> ShapedResponse:
    return _call(SpendResponseTool.SIMULATE, None, **arguments)


def _kinds(response: ShapedResponse) -> list[QualifierKind]:
    return [qualifier.kind for qualifier in response.metadata.qualifiers]


def _mandatory_qualifiers(response: ShapedResponse) -> list[QualifierKind | None]:
    grounding = response.metadata.grounding
    assert grounding is not None
    by_id = {rendering.rendering_id: rendering for rendering in grounding.renderings}
    return [by_id[rendering_id].qualifier for rendering_id in grounding.mandatory_rendering_ids]


@pytest.mark.parametrize(
    ("tool", "arguments", "rule"),
    [
        (
            SpendResponseTool.READOUT,
            {"campaign": "Fictional Flight A", "extra": 1},
            "unknown_argument",
        ),
        (SpendResponseTool.READOUT, {}, "campaign_name"),
        (SpendResponseTool.READOUT, {"campaign": "  "}, "campaign_name"),
        (SpendResponseTool.SIMULATE, {"weekly_amount": "10", "horizon_weeks": 4}, "campaign_name"),
        (
            SpendResponseTool.SIMULATE,
            {"to_campaign": "Fictional Flight A", "weekly_amount": 10, "horizon_weeks": 4},
            "weekly_amount",
        ),
        (
            SpendResponseTool.SIMULATE,
            {"to_campaign": "Fictional Flight A", "weekly_amount": "10.001", "horizon_weeks": 4},
            "weekly_amount",
        ),
        (
            SpendResponseTool.SIMULATE,
            {"to_campaign": "Fictional Flight A", "weekly_amount": "-5", "horizon_weeks": 4},
            "weekly_amount",
        ),
        (
            SpendResponseTool.SIMULATE,
            {"to_campaign": "Fictional Flight A", "weekly_amount": "0", "horizon_weeks": 4},
            "spend_change",
        ),
        (
            SpendResponseTool.SIMULATE,
            {"to_campaign": "Fictional Flight A", "weekly_amount": "10", "horizon_weeks": True},
            "horizon_weeks",
        ),
        (
            SpendResponseTool.SIMULATE,
            {"to_campaign": "Fictional Flight A", "weekly_amount": "10", "horizon_weeks": "4"},
            "horizon_weeks",
        ),
        (
            SpendResponseTool.SIMULATE,
            {"to_campaign": "Fictional Flight A", "weekly_amount": "10", "horizon_weeks": 5},
            "spend_change",
        ),
        (
            SpendResponseTool.SIMULATE,
            {
                "from_campaign": "Fictional Flight A",
                "to_campaign": "fictional flight a",
                "weekly_amount": "10",
                "horizon_weeks": 4,
            },
            "same_campaign",
        ),
    ],
)
def test_every_invalid_argument_is_refused_before_any_read(
    tool: SpendResponseTool, arguments: dict[str, object], rule: str
) -> None:
    store = _Store()
    with pytest.raises(ValidationError) as caught:
        _call(tool, _tooling(store=store), **arguments)
    assert caught.value.code == SPEND_RESPONSE_ARGUMENT_INVALID
    assert caught.value.context["rule"] == rule
    assert store.calls == []


def test_a_name_resolves_for_today_with_no_window_inside_the_deployment_scope() -> None:
    catalog = _Catalog()
    _readout(tooling=_tooling(catalog))
    (call,) = catalog.calls
    assert call.current_on == COMPUTED_AT.date()
    assert call.window is None
    assert call.kinds == frozenset({EntityKind.CAMPAIGN})
    assert call.reference.text == "Fictional Flight A"
    assert call.scope == AuthorizedAnalyticalScope(frozenset({SCOPE}))


@pytest.mark.parametrize(
    ("result", "rule"),
    [
        (EntityCatalogLookupResult(()), "campaign_not_found"),
        (EntityCatalogLookupResult((), hidden_direct_match=True), "campaign_not_found"),
        (EntityCatalogLookupResult((), truncated=True), "campaign_ambiguous"),
        (
            EntityCatalogLookupResult(
                (_alias("campaign:fictional-a"), _alias("campaign:fictional-c"))
            ),
            "campaign_ambiguous",
        ),
        (
            EntityCatalogLookupResult(
                (
                    _alias("campaign:fictional-a"),
                    _alias("campaign:fictional-a", marketplace=MarketplaceKey("amazon_uk")),
                )
            ),
            "campaign_ambiguous",
        ),
        (
            EntityCatalogLookupResult((_alias("campaign:fictional-a", marketplace=None),)),
            "campaign_marketplace",
        ),
    ],
)
def test_a_name_that_is_not_exactly_one_authorized_campaign_is_refused(
    result: EntityCatalogLookupResult, rule: str
) -> None:
    store = _Store()
    catalog = _Catalog({"Fictional Flight A": result})
    with pytest.raises(ValidationError) as caught:
        _readout(tooling=_tooling(catalog, store))
    assert caught.value.context["rule"] == rule
    assert store.calls == []


def test_a_canonical_key_is_not_a_name() -> None:
    with pytest.raises(ValidationError) as caught:
        _readout("campaign:fictional-a")
    assert caught.value.context["rule"] == "campaign_not_found"


def test_the_readout_reads_the_chat_variant_and_states_every_mandatory_qualifier() -> None:
    store = _Store()
    response = _readout(tooling=_tooling(store=store))
    (read,) = store.calls
    assert (read.variant, read.expected_revision) == (POLICY.serving.chat_variant, None)
    assert response.data.grain.dimensions == ("campaign",)
    (row,) = response.data.values
    assert row["campaign"] == "Fictional Flight A"
    assert row["state"] == CURVE.state.value
    assert _kinds(response) == [
        QualifierKind.ATTRIBUTED_NOT_INCREMENTAL,
        QualifierKind.PROJECTION,
        QualifierKind.RANGE,
        QualifierKind.FITTED_RANGE,
    ]
    assert _mandatory_qualifiers(response) == _kinds(response)
    fitted = response.metadata.qualifiers[-1]
    assert fitted.source_paths == (
        "metadata.actual_coverage_start",
        "metadata.actual_coverage_end",
    )
    assert "Fictional Flight A" in fitted.rendering
    assert response.data.additivity is None
    assert response.metadata.measurement_basis[0].value == "modelled"
    units = {item.name: item.units for item in response.data.claim_fields}
    assert units["next_dollar_roas_p50"].kind.value == "ratio"
    assert (units["fitted_spend_min"].kind.value, units["fitted_spend_min"].currency_code) == (
        "currency",
        "USD",
    )
    assert units["usable_weeks"].kind.value == "count"


def _signature() -> SafeCampaignDisplaySignature:
    return SafeCampaignDisplaySignature(
        effective_name="Fictional Flight A",
        channel="Amazon DSP",
        marketplace="United States",
        platform="Amazon Ads",
        effective_name_status=EffectiveNameStatus.AVAILABLE,
        effective_name_valid_from=date(2025, 1, 1),
    )


def _route(change: SpendChangeRequest | None = None) -> dict[str, Any]:
    """Return the page route's payload for the same stored record."""
    return cast(
        "dict[str, Any]",
        spend_response_answer_payload(
            stored_answer(
                StoredAnswerRequest(CURVE, _signature(), FreshnessStatus.FRESH, POLICY, change)
            )
        ),
    )


def test_chat_and_the_page_route_state_the_same_readout_figures() -> None:
    (row,) = _readout().data.values
    readout = _route()["readout"]
    band = readout["next_dollar_roas"]
    assert row["average_roas"] == Decimal(readout["average_roas"]["value"])
    assert [row[f"next_dollar_roas_p{q}"] for q in (10, 50, 90)] == [
        Decimal(band[f"p{q}"]["value"]) for q in (10, 50, 90)
    ]
    assert row["fitted_spend_min"] == Decimal(readout["fitted_spend_min"]["display"])
    assert row["fitted_spend_max"] == Decimal(readout["fitted_spend_max"]["display"])
    assert (row["usable_weeks"], row["settled_weeks"]) == (
        readout["usable_weeks"],
        readout["settled_weeks"],
    )


@pytest.mark.parametrize("horizon", [4, 8])
def test_a_change_returns_its_weeks_in_order_then_the_horizon_total(horizon: int) -> None:
    response = _simulate(
        to_campaign="Fictional Flight A", weekly_amount="50", horizon_weeks=horizon
    )
    weeks = [row["horizon_week"] for row in response.data.values]
    assert weeks == [*(str(week) for week in range(1, horizon + 1)), "total"]
    assert response.data.grain.dimensions == ("campaign", "horizon_week")
    assert response.data.additivity is not None
    assert response.data.additivity.across == ("horizon_week",)
    assert QualifierKind.NO_CARRYOVER in _kinds(response)
    assert QualifierKind.FITTED_RANGE in _kinds(response)
    assert _mandatory_qualifiers(response) == _kinds(response)
    route = _route(
        SpendChangeRequest(ChangeDirection.ADD, Decimal(50), horizon, POLICY.simulation)
    )["change"]
    for row, week in zip(
        response.data.values, [*route["weeks"], route["horizon_total"]], strict=True
    ):
        assert row["spend_change"] == Decimal(week["spend_change"]["display"])
        assert row["not_projected"] == Decimal(week["not_projected"]["display"])
        assert [row[f"sales_change_p{q}"] for q in (10, 50, 90)] == [
            Decimal(week["sales_change"][f"p{q}"]["display"]) for q in (10, 50, 90)
        ]


def test_a_cut_past_the_lowest_fitted_week_states_what_is_not_projected() -> None:
    response = _simulate(
        from_campaign="Fictional Flight A", weekly_amount="100000", horizon_weeks=4
    )
    total = response.data.values[-1]
    assert cast("Decimal", total["not_projected"]) > 0
    assert any(POLICY.label("below_range_cut") in line for line in response.narrative)


def test_a_change_at_the_bound_is_refused_with_its_readout_and_reason() -> None:
    at_top = replace(
        CURVE, evidence=replace(CURVE.evidence, reference_spend=CURVE.evidence.fitted_spend_max)
    )
    store = _Store()
    store.records["campaign:fictional-a"] = StoredCurveResult(at_top, "rev-1", None)
    response = _call(
        SpendResponseTool.SIMULATE,
        _tooling(store=store),
        to_campaign="Fictional Flight A",
        weekly_amount="10",
        horizon_weeks=4,
    )
    assert len(response.data.values) == 1
    assert "sales_change_p50" not in response.data.values[0]
    assert any("outside the weekly spend" in line for line in response.narrative)


def test_a_withheld_campaign_states_its_reason_and_next_step_and_no_figure() -> None:
    response = _readout("Fictional Flight B")
    assert isinstance(WITHHELD, Withheld)
    reason = POLICY.reason(WITHHELD.reason)
    assert response.data.values == ()
    assert response.metadata.qualifiers == ()
    claims = [response.narrative[index] for index in response.data.claim_narrative_indices]
    assert f"Fictional Flight B: {reason.text}" in claims
    assert f"Next step for Fictional Flight B: {reason.next_step}" in claims


@pytest.mark.parametrize("reason", list(Unavailable))
def test_every_unavailable_store_is_a_typed_refusal_with_the_policy_text(
    reason: Unavailable,
) -> None:
    store = _Store()
    store.records["campaign:fictional-a"] = StoredCurveUnavailable(reason)
    with pytest.raises(DomainError) as caught:
        _readout(tooling=_tooling(store=store))
    text = POLICY.unavailable_text(reason)
    assert caught.value.code == SPEND_RESPONSE_UNAVAILABLE
    assert caught.value.user_visible_description == f"{text.text} {text.next_step}"
    assert caught.value.context["reason"] == reason.value


def test_no_store_configured_is_store_unavailable() -> None:
    with pytest.raises(DomainError) as caught:
        _readout(tooling=_tooling(no_store=True))
    assert caught.value.context["reason"] == Unavailable.STORE_UNAVAILABLE.value


def test_a_move_states_each_campaign_on_its_own_line_and_never_a_sales_total() -> None:
    store = _Store()
    store.records["campaign:fictional-a"] = StoredCurveResult(
        replace(CURVE, evidence=replace(CURVE.evidence, overlap_group=0)), "rev-1", None
    )
    response = _call(
        SpendResponseTool.SIMULATE,
        _tooling(store=store),
        from_campaign="Fictional Flight A",
        to_campaign="Fictional Flight C",
        weekly_amount="20",
        horizon_weeks=4,
    )
    campaigns = [row["campaign"] for row in response.data.values]
    assert campaigns == ["Fictional Flight A"] * 5 + ["Fictional Flight C"] * 5
    assert response.data.population_total is None
    assert response.data.additivity is not None
    assert response.data.additivity.across == ("campaign", "horizon_week")
    assert _kinds(response).count(QualifierKind.FITTED_RANGE) == 2
    assert any(line.startswith("Net spend change:") for line in response.narrative)
    assert any(POLICY.label("separate_lines") in line for line in response.narrative)
    # Review finding F2: each campaign's modelled ROAS, now and after, with its range.
    roas = [line for line in response.narrative if POLICY.label("roas_modelled") in line]
    assert [line.split(":")[0] for line in roas] == ["Fictional Flight A", "Fictional Flight C"]
    assert all(line.count("(80% range ") == 2 and "after the change" in line for line in roas)
    # A mandatory qualifier, not a claim line: the answer must say it (dev, Q2 "net loss").
    assert QualifierKind.SEPARATE_LINES in _kinds(response)


def test_a_move_between_overlapping_campaigns_is_refused_with_its_reason() -> None:
    store = _Store()
    for key in ("campaign:fictional-a", "campaign:fictional-c"):
        record = cast("StoredCurve", cast("StoredCurveResult", store.records[key]).record)
        store.records[key] = StoredCurveResult(
            replace(record, evidence=replace(record.evidence, overlap_group=0)), "rev-1", None
        )
    response = _call(
        SpendResponseTool.SIMULATE,
        _tooling(store=store),
        from_campaign="Fictional Flight A",
        to_campaign="Fictional Flight C",
        weekly_amount="20",
        horizon_weeks=4,
    )
    assert response.data.values == ()
    assert any("share attributed products" in line for line in response.narrative)


def test_reads_of_two_revisions_are_refused_revision_changed() -> None:
    store = _Store()
    store.records["campaign:fictional-a"] = StoredCurveResult(
        replace(CURVE, evidence=replace(CURVE.evidence, overlap_group=0)), "rev-0", None
    )
    with pytest.raises(DomainError) as caught:
        _call(
            SpendResponseTool.SIMULATE,
            _tooling(store=store),
            from_campaign="Fictional Flight A",
            to_campaign="Fictional Flight C",
            weekly_amount="20",
            horizon_weeks=4,
        )
    assert caught.value.context["reason"] == Unavailable.REVISION_CHANGED.value


def test_a_stale_curve_carries_the_stale_qualifier() -> None:
    store = _Store()
    store.records["campaign:fictional-a"] = StoredCurveResult(CURVE, "rev-1", FreshnessStatus.STALE)
    response = _readout(tooling=_tooling(store=store))
    assert QualifierKind.STALE in _kinds(response)
    assert response.metadata.freshness_status is FreshnessStatus.STALE


def test_the_dispatch_resolves_both_tools_on_the_measurement_target() -> None:
    for tool in SpendResponseTool:
        assert MeasurementDispatch.tool(tool.value) is tool
    with pytest.raises(ValidationError) as caught:
        MeasurementDispatch.tool("measurement_invent_a_curve")
    assert "measurement_campaign_spend_response" in caught.value.user_visible_description


CATALOG = load_catalog(ROOT)


def test_next_dollar_roas_is_listed_as_a_modelled_projection_not_as_deferred() -> None:
    response = list_metrics(
        ListMetricsRequest(
            catalog=CATALOG,
            context=AnswerContext(computed_at=COMPUTED_AT, correlation_id="fictional"),
        )
    )
    collections = {item.collection_id: item for item in response.data.collections}
    assert collections["catalog:modelled"].items == ("Next-dollar ROAS",)
    assert "Next-dollar ROAS" not in collections["catalog:not_yet_computable"].items
    rows = {row["collection"]: row["status"] for row in response.data.values}
    assert rows["catalog:modelled"] == "available"


def test_served_by_names_declared_tools() -> None:
    declared = {contract.name for contract in TOOL_CONTRACTS}
    for metric in CATALOG.modelled:
        assert set(metric.served_by) <= declared
    # ADR-165: every served fact names declared tools too.
    assert CATALOG.served_facts
    for fact in CATALOG.served_facts:
        assert set(fact.served_by) <= declared


def test_a_marginal_roas_measurement_is_refused_naming_the_tools_that_answer_it() -> None:
    arguments = {"metric_reference": "marginal ROAS", "grains": ["campaign"]}
    with pytest.raises(AdlyticsError) as caught:
        request_from_semantic_intent(
            MeasurementTool.METRIC_BY_GRAIN,
            arguments,
            SemanticMeasurementContext(
                catalog=CATALOG,
                contracts=tuple(contract for _path, contract in load_contracts(ROOT)),
                entity_catalog=_Catalog(),
                scope=AuthorizedAnalyticalScope(frozenset({SCOPE})),
                today=COMPUTED_AT.date(),
                computed_at=COMPUTED_AT,
                correlation_id="fictional-correlation",
            ),
        )
    assert caught.value.code == gateway.BAD_INVOCATION
    assert caught.value.context["outcome"] == RefusalReason.SERVED_BY_TOOL.value
    for tool in SpendResponseTool:
        assert tool.value in caught.value.user_visible_description
