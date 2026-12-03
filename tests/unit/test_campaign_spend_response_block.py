# SPDX-License-Identifier: MIT-0
"""The Campaigns body's served spend response block and its exact codec (ADR-164).

A block that leaked a canonical campaign key would put a selector in a public body; one that
decoded a tampered figure would show the page a curve the bake never stored.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from typing import Any, cast

import pytest
from saturation_support import SPAN, policy, stepped_series

from domain.presentation.campaign_attribution import SafeCampaignDisplaySignature
from domain.presentation.campaign_spend_response import (
    ServedSpendResponseRequest,
    served_spend_response,
    spend_response_block_from_payload,
    spend_response_block_payload,
)
from domain.presentation.campaigns import EffectiveNameStatus
from domain.saturation.fit import fit_campaign
from domain.saturation.policy import Unavailable, WithheldReason
from domain.saturation.readout import (
    BlockStatus,
    EstateRequest,
    estate_spend_response,
    unavailable_estate,
)
from domain.saturation.store import StoredCurve
from domain.shared_kernel.provenance import FreshnessStatus

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

POLICY = policy()
CURVE = fit_campaign(stepped_series(campaign="campaign:fictional-a"), POLICY)
LINEAR = fit_campaign(stepped_series(b=1.0, campaign="campaign:fictional-b"), POLICY)


def _signature(name: str) -> SafeCampaignDisplaySignature:
    return SafeCampaignDisplaySignature(
        effective_name=name,
        channel="Amazon DSP",
        marketplace="United States",
        platform="Amazon Ads",
        effective_name_status=EffectiveNameStatus.AVAILABLE,
        effective_name_valid_from=date(2025, 1, 1),
    )


SIGNATURES = {
    CURVE.evidence.key: _signature("Fictional Flight A"),
    LINEAR.evidence.key: _signature("Fictional Flight B"),
}


def _served(estate_policy: Any = POLICY) -> dict[str, Any]:
    estate = estate_spend_response(
        EstateRequest("30d", SPAN, (CURVE, LINEAR), FreshnessStatus.STALE, "USD"), estate_policy
    )
    block = served_spend_response(
        ServedSpendResponseRequest(estate, "rev-1", 2, SIGNATURES, POLICY)
    )
    return cast("dict[str, Any]", json.loads(json.dumps(spend_response_block_payload(block))))


def test_a_served_block_names_campaigns_by_display_signature_and_never_by_key() -> None:
    payload = _served()
    text = json.dumps(payload)
    assert "campaign:fictional" not in text
    (readout,) = payload["readouts"]
    assert readout["signature"]["effective_name"] == "Fictional Flight A"
    assert (payload["published_count"], payload["shown_count"]) == (1, 1)
    assert payload["reasons"] == [
        {
            "code": "no_better_than_straight_line",
            "count": 1,
            "next_step": "Use average ROAS for this campaign, and check back as more weeks settle.",
            "text": "A curve didn't predict held-out weeks better than the campaign's average "
            "ROAS does.",
        }
    ]
    assert (payload["status"], payload["revision"], payload["shards"]) == ("available", "rev-1", 2)
    assert payload["span"] == {"end": "2026-11-01", "start": "2025-11-03"}
    assert payload["freshness"] == "stale"


def test_money_figures_carry_their_display_value_and_ratios_none() -> None:
    assert isinstance(CURVE, StoredCurve)
    (readout,) = _served()["readouts"]
    low = CURVE.evidence.fitted_spend_min
    assert low is not None
    assert readout["fitted_spend_min"] == {"display": f"{low:.2f}", "value": repr(low)}
    assert readout["average_roas"]["display"] is None
    assert readout["next_dollar_roas"]["p10"]["display"] is None
    band = readout["next_dollar_roas"]
    assert float(band["p10"]["value"]) <= float(band["p50"]["value"]) <= float(band["p90"]["value"])


def test_the_fitted_range_label_states_the_campaigns_own_range_weeks_and_dates() -> None:
    assert isinstance(CURVE, StoredCurve)
    (readout,) = _served()["readouts"]
    evidence = CURVE.evidence
    assert evidence.fitted_spend_min is not None and evidence.fitted_spend_max is not None
    assert readout["fitted_range_label"] == (
        f"Fitted on weekly spend of {evidence.fitted_spend_min:,.2f} USD\u2013"
        f"{evidence.fitted_spend_max:,.2f} USD, 52 usable weeks of 52 settled weeks, "
        "3 Nov 2025\u20131 Nov 2026"
    )


def test_a_served_block_decodes_to_itself() -> None:
    payload = _served()
    block = spend_response_block_from_payload(payload)
    assert block is not None and block.status is BlockStatus.AVAILABLE
    assert block.fitted_through == date(2026, 11, 1)
    assert spend_response_block_payload(block) == payload
    assert spend_response_block_from_payload(None) is None


def _with(path: tuple[str | int, ...], value: object) -> dict[str, Any]:
    payload = _served()
    node: Any = payload
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return payload


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(_served() | {"extra": 1}, id="extra_key"),
        pytest.param(_with(("readouts", 0, "average_roas", "value"), "2.50"), id="non_canonical"),
        pytest.param(_with(("readouts", 0, "campaign"), "campaign:fictional-a"), id="key_field"),
        pytest.param(_with(("shown_count",), 0), id="counts_disagree"),
        pytest.param(_with(("reasons", 0, "code"), "paused"), id="unknown_reason"),
        pytest.param(_with(("shards",), 0), id="available_without_shards"),
    ],
)
def test_a_block_that_is_not_exactly_the_one_baked_is_refused(payload: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        spend_response_block_from_payload(payload)


def test_an_unavailable_block_states_its_server_text_and_no_figure() -> None:
    block = served_spend_response(
        ServedSpendResponseRequest(
            unavailable_estate("7d", Unavailable.STORE_UNAVAILABLE), "rev-1", 0, {}, POLICY
        )
    )
    payload = cast("dict[str, Any]", spend_response_block_payload(block))
    assert payload["unavailable"] == {
        "code": "store_unavailable",
        "next_step": "Check back after the next data refresh.",
        "text": "Spend response isn't available for this view right now.",
    }
    assert (payload["span"], payload["readouts"], payload["shards"]) == (None, [], 0)
    assert spend_response_block_from_payload(payload) == block


def test_a_capped_block_lists_the_first_published_curves_and_counts_the_rest() -> None:
    capped = replace(POLICY, serving=replace(POLICY.serving, list_max=1))
    second = fit_campaign(stepped_series(campaign="campaign:fictional-c", base=50.0), POLICY)
    estate = estate_spend_response(
        EstateRequest("30d", SPAN, (CURVE, second), FreshnessStatus.FRESH, "USD"), capped
    )
    signatures = {**SIGNATURES, second.evidence.key: _signature("Fictional Flight C")}
    block = served_spend_response(
        ServedSpendResponseRequest(estate, "rev-1", 1, signatures, POLICY)
    )
    assert (block.published_count, block.shown_count, block.omitted_published_count) == (2, 1, 1)
    assert block.readouts[0].signature.effective_name == "Fictional Flight A"
    assert not any(item.reason is WithheldReason.HISTORY_UNAVAILABLE for item in block.reasons)
