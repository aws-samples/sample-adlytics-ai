# SPDX-License-Identifier: MIT-0
"""The Campaigns spend-response route: readouts, one-campaign changes and moves (ADR-164).

If the route answered for a capability it didn't redeem, another owner or session could read a
campaign's curve; if it projected past the fitted spend range, answered when the store is
unavailable, or moved spend between campaigns that may share attributed products, the page would
show a figure no stored curve supports.
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, cast

import pytest
from campaign_channel_filter_support import ESTATE, FilterCompiler
from saturation_support import stepped_series
from spend_response_support import PublishedCustody, PublishedStores, spend_response_store
from test_campaign_channel_filter import (
    LABELS,
    _alias,  # pyright: ignore[reportPrivateUsage]
    _bake,  # pyright: ignore[reportPrivateUsage]
)
from test_campaign_spend_response_bake import POLICY, SPAN
from test_presentation_handler import (
    METRIC_CATALOG,
    NOW,
    OWNER,
    SCHEMAS,
    SESSION,
    RecordingCatalog,
    RecordingPages,
    _body,  # pyright: ignore[reportPrivateUsage]
    _event,  # pyright: ignore[reportPrivateUsage]
    _PresentationModule,  # pyright: ignore[reportPrivateUsage]
    presentation_module,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)

from adapters.campaign_artifact_renderer import (
    CampaignArtifactRenderInput,
    CampaignPortfolioRenderResult,
    SpendResponseFit,
)
from domain.presentation.campaign_portfolio import (
    CampaignPortfolioArtifact,
    campaign_portfolio_artifact_from_payload,
    curve_shard_identity,
)
from domain.presentation.campaign_spend_response import spend_response_block_payload
from domain.presentation.preset_artifacts import (
    PresetArtifactPublicationRequest,
    PresetArtifactSiblingBody,
    canonical_preset_artifact_json,
)
from domain.saturation.fit import fit_estate
from domain.saturation.overlap import with_overlap_groups
from domain.saturation.weekly import CampaignWeeklySeries
from domain.semantics.analytical_resolution import AuthorizedAnalyticalScope
from domain.shared_kernel.errors import ErrorCode, ValidationError
from ports.outbound.entity_catalog import EntityCatalogLookupResult

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

LIST_PATH = "/api/presentation/campaigns"
ROUTE = "/api/presentation/campaign-spend-response"
PRESENTATION_REFUSED = ErrorCode("PRESENTATION", 1)
_TOKENS = tuple(f"{letter * 43}" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
PUBLISHED = ("Fictional DSP Retargeting", "Fictional SP Exact")
"""Fitted on stepped spend; the other two campaigns have no spend in the span."""


def _series(index: int, campaign: str) -> CampaignWeeklySeries:
    item = next(entry for entry in ESTATE if entry.selection.campaign.value == campaign)
    marketplace = item.selection.marketplace.value
    if item.name in PUBLISHED:
        series = stepped_series(campaign=campaign, seed=index, span=SPAN)
        return replace(series, marketplace=marketplace)
    zeros = (0.0,) * SPAN.weeks
    return CampaignWeeklySeries(campaign, marketplace, SPAN, zeros, zeros, "USD")


@dataclass
class _FittingFilterCompiler(FilterCompiler):
    """The channel-filter estate, with a spend-response fit over its campaigns.

    `groups` names each campaign's overlap group by display name; None stores none.
    """

    groups: dict[str, int] | None = None

    def render_portfolio(
        self, request: CampaignArtifactRenderInput
    ) -> CampaignPortfolioRenderResult:
        rendered = super().render_portfolio(request)
        series = tuple(
            _series(index, item.campaign.value) for index, item in enumerate(request.selections)
        )
        records = fit_estate(series, POLICY)
        if self.groups is not None:
            names = {
                (item.selection.campaign.value, item.selection.marketplace.value): item.name
                for item in ESTATE
            }
            groups = self.groups
            records = with_overlap_groups(
                records, {key: groups[name] for key, name in names.items()}
            )
        return replace(rendered, spend_response=SpendResponseFit(SPAN, records, None, "USD"))


def _publication(groups: dict[str, int] | None = None) -> PresetArtifactPublicationRequest:
    """Bake the channel-filter estate with the spend-response policy set."""
    return _bake(_FittingFilterCompiler(groups=groups), spend_response=POLICY)


@dataclass
class _Served:
    """One runtime over one publication: the list page it serves and the route it answers."""

    module: _PresentationModule
    stores: PublishedStores
    pages: RecordingPages
    runtime: object
    now: list[Any]

    def post(self, path: str, body: dict[str, object], owner: str = OWNER) -> dict[str, Any]:
        event = _event(path, {"session_id": SESSION, **body}, owner)
        if path == LIST_PATH:
            event["headers"] = {"Accept": "application/vnd.adlytics.presentation-v2+json"}
        return self.module.handle(event, self.runtime)

    def page(self, **fields: object) -> CampaignPortfolioArtifact:
        response = self.post(LIST_PATH, dict(fields))
        assert response["statusCode"] == 200, response["body"]
        payload = cast("dict[str, Any]", _body(response)["page"])["artifact"]
        return campaign_portfolio_artifact_from_payload(payload)

    def reference(self, name: str, **fields: object) -> str:
        artifact = self.page(**fields)
        row = next(row for row in artifact.rows if row.signature.effective_name == name)
        return row.capability.value

    def answer(self, body: dict[str, object], owner: str = OWNER) -> dict[str, Any]:
        response = self.post(ROUTE, body, owner)
        assert response["statusCode"] == 200, response["body"]
        return _body(response)


def _served(
    module: _PresentationModule,
    stores: PublishedStores | None = None,
    groups: dict[str, int] | None = None,
) -> _Served:
    request = _publication(groups)
    published = stores or PublishedStores(request)
    pages = RecordingPages(tokens=_TOKENS)
    now = [NOW]
    runtime = module.runtime_factory(
        catalog=RecordingCatalog(
            lookup_result=EntityCatalogLookupResult(tuple(_alias(item) for item in ESTATE))
        ),
        page_context=pages,
        page_artifacts=pages,
        parent_capability_issuance=pages,
        campaign_capabilities=pages,
        scope=AuthorizedAnalyticalScope(frozenset({ESTATE[0].selection.campaign.commerce_scope})),
        clock=lambda: now[0],
        token_minter=iter(_TOKENS).__next__,
        schemas=SCHEMAS,
        metric_catalog=METRIC_CATALOG,
        preset_artifact_bodies=published,
        preset_artifact_pointers=published,
        preset_artifact_custody=PublishedCustody(request),
        dimension_labels=LABELS,
        spend_response=spend_response_store(published, POLICY, lambda: now[0]),
        spend_response_policy=POLICY,
    )
    return _Served(module, published, pages, runtime, now)


def _block_readout(artifact: CampaignPortfolioArtifact, name: str) -> dict[str, Any]:
    block = cast("dict[str, Any]", spend_response_block_payload(artifact.spend_response))
    return next(item for item in block["readouts"] if item["signature"]["effective_name"] == name)


def test_a_channel_filters_segment_row_reads_the_same_figures_as_its_block(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """A non-canonical segment of a channel filter carries the filter's block (C13)."""
    served = _served(presentation_module)
    fields: dict[str, object] = {
        "filter_id": "amazon_dsp",
        "sort": {"field": "spend", "direction": "asc"},
        "segment": 0,
    }
    artifact = served.page(**fields)
    assert artifact.spend_response is not None
    reference = served.reference("Fictional DSP Retargeting", **fields)
    answer = served.answer({"selection_reference": reference})
    assert answer["kind"] == "campaign_spend_response" and answer["session_id"] == SESSION
    assert answer["outcome"] == "readout" and answer["refusal"] is None
    assert answer["readout"] == _block_readout(artifact, "Fictional DSP Retargeting")
    readout = answer["readout"]
    # Money carries its two-place display, a ratio none, and the label names the fitted range.
    assert readout["fitted_spend_min"]["display"] is not None
    assert readout["average_roas"]["display"] is None
    assert readout["fitted_range_label"].startswith("Fitted on weekly spend of ")
    assert answer["fitted_span"] == {"start": "2025-07-21", "end": "2026-07-19"}
    assert [label["name"] for label in answer["labels"]] == [
        "attributed",
        "projection",
        "readout_range",
        "average_roas_observed",
    ]
    assert answer["labels"][0]["text"] == "Attributed, not incremental"


def test_an_add_projects_its_horizon_weeks_and_a_cut_past_the_range_states_the_rest(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    served = _served(presentation_module)
    reference = served.reference("Fictional SP Exact")
    added = served.answer(
        {"move": {"to_reference": reference, "weekly_amount": "50.00", "horizon_weeks": 4}}
    )
    assert added["outcome"] == "simulated" and added["refusal"] is None
    change = added["change"]
    assert (change["direction"], change["horizon_weeks"], change["currency"]) == ("add", 4, "USD")
    assert [week["week_index"] for week in change["weeks"]] == [1, 2, 3, 4]
    # With no carryover every week shows the same projection, and the labels say so.
    figures = {json.dumps({**week, "week_index": None}, sort_keys=True) for week in change["weeks"]}
    assert len(figures) == 1
    assert change["spend_change"] == {"display": "50.00", "value": "50.0"}
    assert change["horizon_total"]["spend_change"] == {"display": "200.00", "value": "200.0"}
    assert {"no_carryover", "non_additive", "simulation_range"} <= {
        label["name"] for label in added["labels"]
    }
    # A cut larger than the whole fitted range is clipped at the lowest fitted week.
    cut = served.answer(
        {"move": {"from_reference": reference, "weekly_amount": "100000", "horizon_weeks": 8}}
    )
    assert cut["outcome"] == "simulated"
    cut_change = cut["change"]
    readout = cut["readout"]
    assert cut_change["new_spend"]["value"] == readout["fitted_spend_min"]["value"]
    projected = float(cut_change["spend_change"]["value"])
    assert float(cut_change["not_projected"]["value"]) == pytest.approx(100000 + projected)
    assert len(cut_change["weeks"]) == 8


def test_a_withheld_campaign_is_refused_with_its_reason_and_next_step(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    served = _served(presentation_module)
    withheld = served.answer({"selection_reference": served.reference("Fictional SB Launch")})
    assert withheld["outcome"] == "refused"
    assert withheld["readout"] is None and withheld["change"] is None
    assert withheld["refusal"] == {
        "code": "too_few_settled_weeks",
        "next_step": "Check back as more weeks settle.",
        "side": None,
        "text": "There aren't enough settled weeks with both spend and attributed sales to fit a "
        "curve.",
    }
    assert withheld["fitted_span"] == {"start": "2025-07-21", "end": "2026-07-19"}


DISJOINT = {
    "Fictional DSP Prospecting": 0,
    "Fictional DSP Retargeting": 1,
    "Fictional SP Exact": 2,
    "Fictional SB Launch": 3,
}


def _move_body(
    references: tuple[str, str], amount: str = "10", horizon: int = 4
) -> dict[str, object]:
    source, target = references
    return {
        "move": {
            "from_reference": source,
            "to_reference": target,
            "weekly_amount": amount,
            "horizon_weeks": horizon,
        }
    }


def test_a_move_between_disjoint_campaigns_shows_each_line_and_the_net_spend_only(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    served = _served(presentation_module, groups=DISJOINT)
    source = served.reference("Fictional DSP Retargeting")
    target = served.reference("Fictional SP Exact")
    answer = served.answer(_move_body((source, target), "25.50", 8))
    assert answer["outcome"] == "simulated" and answer["refusal"] is None
    assert (answer["readout"], answer["change"]) == (None, None)
    move = answer["move"]
    assert (move["currency"], move["horizon_weeks"]) == ("USD", 8)
    assert move["moved"] == {"display": "25.50", "value": "25.5"}
    assert move["not_projected"] == {"display": "0.00", "value": "0.0"}
    assert move["net_spend_change"] == {"display": "0.00", "value": "0.0"}
    assert move["horizon_net_spend_change"] == {"display": "0.00", "value": "0.0"}
    # Each line is that campaign's own one-campaign change; no sales total crosses them (Q2).
    cut = served.answer(
        {"move": {"from_reference": source, "weekly_amount": "25.50", "horizon_weeks": 8}}
    )
    add = served.answer(
        {"move": {"to_reference": target, "weekly_amount": "25.50", "horizon_weeks": 8}}
    )
    assert [line["side"] for line in move["lines"]] == ["from", "to"]
    assert [line["signature"]["effective_name"] for line in move["lines"]] == [
        "Fictional DSP Retargeting",
        "Fictional SP Exact",
    ]
    assert [line["change"] for line in move["lines"]] == [cut["change"], add["change"]]
    assert [line["readout"] for line in move["lines"]] == [cut["readout"], add["readout"]]
    assert "sales_change" not in move
    assert {"disjoint_products", "separate_lines", "non_additive"} <= {
        label["name"] for label in answer["labels"]
    }


@pytest.mark.parametrize(
    ("groups", "code"),
    [
        (DISJOINT | {"Fictional SP Exact": 1}, "products_overlap"),
        (None, "overlap_unverified"),
    ],
    ids=["shared-products", "products-unread"],
)
def test_a_move_without_evidence_of_disjoint_products_is_refused_with_no_figure(
    presentation_module: _PresentationModule,  # noqa: F811
    groups: dict[str, int] | None,
    code: str,
) -> None:
    served = _served(presentation_module, groups=groups)
    body = _move_body(
        (served.reference("Fictional DSP Retargeting"), served.reference("Fictional SP Exact"))
    )
    answer = served.answer(body)
    assert answer["outcome"] == "refused" and answer["refusal"]["code"] == code
    assert answer["refusal"]["side"] is None
    assert "on its own can't stand in" in answer["refusal"]["text"]
    assert (answer["readout"], answer["change"], answer["move"], answer["labels"]) == (
        None,
        None,
        None,
        [],
    )
    assert answer["fitted_span"] == {"start": "2025-07-21", "end": "2026-07-19"}


def test_a_move_to_a_withheld_campaign_is_refused_with_that_campaigns_reason(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    served = _served(presentation_module, groups=DISJOINT)
    body = _move_body(
        (served.reference("Fictional SP Exact"), served.reference("Fictional SB Launch"))
    )
    refusal = served.answer(body)["refusal"]
    assert (refusal["code"], refusal["side"]) == ("too_few_settled_weeks", "to")


def _tampered(body: PresetArtifactSiblingBody) -> PresetArtifactSiblingBody:
    payload = json.loads(body.payload_json)
    payload["entries"][0]["b"] = 0.5
    return replace(body, payload_json=canonical_preset_artifact_json(payload))


def test_an_unattested_curve_shard_is_a_refusal_with_text_and_no_figure(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    request = _publication()
    stores = PublishedStores(request, tamper=_tampered, tamper_identity=curve_shard_identity(0))
    served = _served(presentation_module, stores)
    answer = served.answer({"selection_reference": served.reference("Fictional SP Exact")})
    assert answer == {
        "change": None,
        "fitted_span": None,
        "freshness": None,
        "kind": "campaign_spend_response",
        "labels": [],
        "move": None,
        "outcome": "refused",
        "readout": None,
        "refusal": {
            "code": "malformed",
            "next_step": "Check back after the next data refresh.",
            "side": None,
            "text": "Spend response for this campaign couldn't be read safely, so nothing is "
            "shown.",
        },
        "session_id": SESSION,
    }


def _refused(served: _Served, body: dict[str, object], owner: str = OWNER) -> ValidationError:
    with pytest.raises(ValidationError) as refused:
        served.post(ROUTE, body, owner)
    assert refused.value.code == PRESENTATION_REFUSED
    return refused.value


def test_a_reference_redeems_only_for_its_owner_session_and_lifetime(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    served = _served(presentation_module)
    reference = served.reference("Fictional SP Exact")
    unavailable = "The requested campaign is not available."
    assert (
        _refused(served, {"selection_reference": reference}, "another-owner").description
        == unavailable
    )
    with pytest.raises(ValidationError) as other_session:
        served.module.handle(
            _event(ROUTE, {"session_id": "another-session", "selection_reference": reference}),
            served.runtime,
        )
    assert other_session.value.description == unavailable
    assert _refused(served, {"selection_reference": "campaign:fictional-sp-exact"}).description == (
        unavailable
    )
    served.now[0] = NOW + timedelta(hours=2)
    assert _refused(served, {"selection_reference": reference}).description == unavailable
    served.now[0] = NOW
    assert served.answer({"selection_reference": reference})["outcome"] == "readout"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"selection_reference": "x", "move": {}},
        {"selection_reference": "x", "extra": 1},
        {"move": []},
        {"move": {"weekly_amount": "10", "horizon_weeks": 4}},
        {"move": {"to_reference": "x", "weekly_amount": "10"}},
        {"move": {"to_reference": "x", "weekly_amount": "10", "horizon_weeks": 4, "why": 1}},
        {
            "move": {
                "from_reference": _TOKENS[0],
                "to_reference": _TOKENS[0],
                "weekly_amount": "10",
                "horizon_weeks": 4,
            }
        },
    ],
    ids=[
        "no-request",
        "both-shapes",
        "unknown-field",
        "move-not-object",
        "no-endpoint",
        "no-horizon",
        "unknown-move-field",
        "same-reference-twice",
    ],
)
def test_a_request_outside_the_closed_grammar_is_refused(
    presentation_module: _PresentationModule,  # noqa: F811
    body: dict[str, object],
) -> None:
    assert _refused(_served(presentation_module), body).description == (
        "The presentation request fields are invalid."
    )


@pytest.mark.parametrize(
    ("amount", "horizon", "description"),
    [
        ("0", 4, "The spend change is invalid."),
        ("1000000000.01", 4, "The spend change is invalid."),
        ("10.001", 4, "The weekly amount is invalid."),
        ("-5", 4, "The weekly amount is invalid."),
        ("1e3", 4, "The weekly amount is invalid."),
        (10, 4, "The weekly amount is invalid."),
        ("10", 6, "The spend change is invalid."),
        ("10", True, "The horizon is invalid."),
        ("10", "4", "The horizon is invalid."),
    ],
    ids=[
        "zero",
        "over-max",
        "three-places",
        "negative",
        "exponent",
        "number",
        "undeclared-horizon",
        "bool-horizon",
        "text-horizon",
    ],
)
def test_each_bad_amount_and_horizon_is_refused(  # noqa: PLR0913, PLR0917 -- fixture and cases
    presentation_module: _PresentationModule,  # noqa: F811
    amount: object,
    horizon: object,
    description: str,
) -> None:
    served = _served(presentation_module)
    reference = served.reference("Fictional SP Exact")
    move: dict[str, object] = {
        "to_reference": reference,
        "weekly_amount": amount,
        "horizon_weeks": horizon,
    }
    body: dict[str, object] = {"move": move}
    assert _refused(served, body).description == description


# --- The browser decodes the server's own responses ----------------------------------------
_FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "frontend/test/fixtures"
SPEND_RESPONSE_FIXTURE = "campaigns-spend-response-v2.json"
"""The served All channels page with its block, and one answer of each kind (fictional)."""


def browser_fixture_responses(module: _PresentationModule) -> dict[str, dict[str, Any]]:
    """Serve the page, then a readout, an add, a clipped cut, a move and two refusals."""
    served = _served(module, groups=DISJOINT)
    page = served.post(LIST_PATH, {})
    assert page["statusCode"] == 200, page["body"]
    body = _body(page)
    artifact = cast("dict[str, Any]", body["page"])["artifact"]
    rows = cast("list[dict[str, Any]]", artifact["rows"])
    references = {
        row["signature"]["effective_name"]: row["capability"]["selection_reference"] for row in rows
    }
    source, target = references["Fictional DSP Retargeting"], references["Fictional SP Exact"]
    withheld = references["Fictional SB Launch"]
    return {
        "page": body,
        "readout": served.answer({"selection_reference": source}),
        "add": served.answer(
            {"move": {"to_reference": source, "weekly_amount": "50.00", "horizon_weeks": 4}}
        ),
        "cut": served.answer(
            {"move": {"from_reference": source, "weekly_amount": "100000", "horizon_weeks": 8}}
        ),
        "move": served.answer(_move_body((source, target), "25.50", 8)),
        "withheld": served.answer({"selection_reference": withheld}),
        "move_refused": served.answer(_move_body((source, withheld), "25.50", 4)),
    }


def test_the_browser_fixture_is_the_servers_own_page_and_answers(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """`frontend/test` decodes these bytes, so a server change the browser can't read fails."""
    served = json.loads(json.dumps(browser_fixture_responses(presentation_module)))
    committed = json.loads((_FIXTURES / SPEND_RESPONSE_FIXTURE).read_text())
    assert committed == served, f"regenerate frontend/test/fixtures/{SPEND_RESPONSE_FIXTURE}"


@pytest.mark.covers("ADR-164")
def test_the_observed_and_the_modelled_roas_are_served_under_different_captions(
    presentation_module: _PresentationModule,  # noqa: F811
) -> None:
    """A readout's ROAS is observed and a change's is modelled; one caption would conflate them."""
    served = browser_fixture_responses(presentation_module)
    caption = {
        kind: {label["name"]: label["text"] for label in served[kind]["labels"]}
        for kind in ("readout", "add", "move")
    }
    observed = caption["readout"]["average_roas_observed"]
    assert "roas_modelled" not in caption["readout"]
    for kind in ("add", "move"):
        assert caption[kind]["roas_modelled"] != observed
        assert "average_roas_observed" not in caption[kind]
