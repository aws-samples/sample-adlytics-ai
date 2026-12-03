# SPDX-License-Identifier: MIT-0
"""Stored spend-response records, their shard codec, and the readouts built from them.

If a decoded record differed from the one the bake stored, the page and chat would show figures
the block didn't; an accepted foreign or tampered shard would serve another revision's curves.
"""

from __future__ import annotations

import json
import math
from array import array
from dataclasses import replace
from typing import cast

import pytest
from saturation_support import SPAN, policy, stepped_series

from domain.saturation.fit import fit_campaign
from domain.saturation.policy import Unavailable, WithheldReason
from domain.saturation.readout import (
    BlockStatus,
    EstateRequest,
    campaign_readout,
    estate_spend_response,
    unavailable_estate,
)
from domain.saturation.store import (
    CURVE_SHARD_KIND,
    CurveShardRequest,
    StoredCurve,
    Withheld,
    curve_shard_from_payload,
    curve_shard_keys,
    curve_shard_payload,
    shard_count,
    shard_of,
    shard_search_cap,
)
from domain.shared_kernel.provenance import FreshnessStatus

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

POLICY = policy()
DIGITS = POLICY.fit.significant_digits
CURVE = fit_campaign(stepped_series(campaign="campaign:a"), POLICY)
LINEAR = fit_campaign(stepped_series(b=1.0, campaign="campaign:b"), POLICY)


def _decoded(records: tuple[StoredCurve | Withheld, ...]) -> tuple[StoredCurve | Withheld, ...]:
    payload = json.loads(json.dumps(curve_shard_payload(records, 3, "rev-1")))
    return curve_shard_from_payload(payload, _request(curve_shard_keys(records)))


def _request(
    keys: tuple[tuple[str, str], ...] = (CURVE.evidence.key,),
    shard: int = 3,
    revision: str = "rev-1",
) -> CurveShardRequest:
    return CurveShardRequest(shard, revision, DIGITS, keys)


def test_a_stored_curve_keeps_its_draws_and_residuals_as_float_arrays() -> None:
    assert isinstance(CURVE, StoredCurve)
    assert all(
        isinstance(values, array) and values.typecode == "d"
        for values in (CURVE.draws_ln_a, CURVE.draws_b, CURVE.residuals)
    )


def test_a_decoded_shard_reproduces_every_record_and_readout_exactly() -> None:
    grouped = replace(CURVE, evidence=replace(CURVE.evidence, overlap_group=7))
    assert _decoded((grouped,)) == (grouped,)
    decoded = _decoded((LINEAR, CURVE))
    assert decoded == (CURVE, LINEAR)
    assert [campaign_readout(record, POLICY) for record in decoded] == [
        campaign_readout(CURVE, POLICY),
        campaign_readout(LINEAR, POLICY),
    ]


def _payload() -> dict[str, object]:
    return json.loads(json.dumps(curve_shard_payload((CURVE,), 3, "rev-1")))


def _entry_with(**changes: object) -> dict[str, object]:
    payload = _payload()
    entries: list[dict[str, object]] = payload["entries"]  # type: ignore[assignment]
    entries[0] |= changes
    return payload


@pytest.mark.parametrize(
    ("payload", "request_"),
    [
        pytest.param(_payload() | {"kind": "campaign_roster_shard"}, None, id="wrong_kind"),
        pytest.param(_payload(), _request(revision="rev-2"), id="wrong_revision"),
        pytest.param(_payload(), _request(shard=4), id="wrong_shard"),
        pytest.param(
            _payload(), _request((CURVE.evidence.key, LINEAR.evidence.key)), id="fewer_entries"
        ),
        pytest.param(_entry_with(campaign="campaign:a"), None, id="canonical_key_in_body"),
        pytest.param(_payload() | {"extra": 1}, None, id="extra_shard_key"),
        pytest.param(_entry_with(extra=1), None, id="extra_entry_key"),
        pytest.param(_entry_with(b=0.123456789), None, id="unrounded"),
        pytest.param(_entry_with(usable_weeks=True), None, id="bool_count"),
        pytest.param(_entry_with(overlap_group=-1), None, id="negative_group"),
        pytest.param(_entry_with(overlap_group="1"), None, id="text_group"),
        pytest.param(_entry_with(outcome="maybe"), None, id="unknown_outcome"),
        pytest.param(_payload() | {"entries": cast("list[object]", [])}, None, id="empty"),
    ],
)
def test_a_shard_that_is_not_exactly_the_one_baked_is_refused(
    payload: dict[str, object], request_: CurveShardRequest | None
) -> None:
    with pytest.raises(ValueError):
        curve_shard_from_payload(payload, request_ or _request())


def test_custody_keys_out_of_key_order_are_refused() -> None:
    with pytest.raises(ValueError, match="key order"):
        _request((LINEAR.evidence.key, CURVE.evidence.key))


def test_a_shard_body_names_no_campaign_and_its_custody_keys_name_each_entry() -> None:
    payload = curve_shard_payload((LINEAR, CURVE), 3, "rev-1")
    assert payload["kind"] == CURVE_SHARD_KIND
    assert "campaign:a" not in json.dumps(payload) and "campaign:b" not in json.dumps(payload)
    assert curve_shard_keys((LINEAR, CURVE)) == (("campaign:a", "US"), ("campaign:b", "US"))


def test_ten_thousand_campaigns_find_a_shard_count_within_the_search_cap() -> None:
    keys = tuple((f"campaign:{index}", "US") for index in range(10_000))
    shards = shard_count(keys, POLICY)
    # ceil(10,000 / 24) = 417; the cap is floor(1.5 x 417) = 625.
    assert shards is not None and 417 <= shards <= 625 == shard_search_cap(10_000, POLICY)
    counts = [0] * shards
    for key in keys:
        counts[shard_of(key, shards)] += 1
    assert max(counts) <= POLICY.store.entries_max


def test_no_shard_count_within_the_cap_is_none_and_an_empty_population_needs_none() -> None:
    tight = replace(POLICY, store=replace(POLICY.store, entries_max=24))
    keys = tuple((f"campaign:{index}", "US") for index in range(1_000))
    assert shard_count(keys, tight) is None
    assert shard_count((), POLICY) == 0


def test_a_published_readout_states_next_dollar_roas_over_the_stored_draws() -> None:
    assert isinstance(CURVE, StoredCurve)
    readout = campaign_readout(CURVE, POLICY)
    s0 = CURVE.evidence.reference_spend
    assert s0 is not None
    marginal = sorted(
        b * math.exp(ln_a) * s0 ** (b - 1)
        for ln_a, b in zip(CURVE.draws_ln_a, CURVE.draws_b, strict=True)
    )
    assert readout.next_dollar_roas is not None
    assert (readout.next_dollar_roas.p10, readout.next_dollar_roas.p50) == (
        marginal[19],
        marginal[99],
    )
    assert readout.next_dollar_roas.p90 == marginal[179]
    assert readout.published and readout.reason is None and readout.currency == "USD"
    # The curve flattens, so the next dollar returns less than the average dollar.
    assert readout.average_roas is not None and readout.next_dollar_roas.p90 < readout.average_roas


def test_a_withheld_readout_states_its_reason_text_and_next_step_and_no_curve_figure() -> None:
    readout = campaign_readout(LINEAR, POLICY)
    assert readout.reason is WithheldReason.NO_BETTER_THAN_STRAIGHT_LINE
    assert readout.reason_text == POLICY.reason(WithheldReason.NO_BETTER_THAN_STRAIGHT_LINE).text
    assert readout.next_step is not None
    assert readout.next_dollar_roas is None and readout.state is None


def test_a_block_counts_the_population_and_lists_published_curves_by_spend_capped() -> None:
    curves = tuple(
        fit_campaign(stepped_series(campaign=f"campaign:{i:02d}", base=100.0 + i), POLICY)
        for i in range(22)
    )
    records = (*curves, LINEAR)
    capped = replace(POLICY, serving=replace(POLICY.serving, list_max=20))
    block = estate_spend_response(
        EstateRequest("30d", SPAN, records, FreshnessStatus.STALE, "USD"), capped
    )
    assert block.status is BlockStatus.AVAILABLE and block.fitted_through == SPAN.end
    assert (block.published_count, block.shown_count, block.omitted_published_count) == (22, 20, 2)
    assert block.reason_counts == ((WithheldReason.NO_BETTER_THAN_STRAIGHT_LINE, 1),)
    assert [readout.campaign for readout in block.readouts[:2]] == ["campaign:21", "campaign:20"]
    spend = [record.evidence.span_spend for record in records]
    assert block.spend_share_with_curve == pytest.approx(sum(spend[:-1]) / sum(spend))
    assert block.freshness is FreshnessStatus.STALE and block.currency == "USD"


def test_an_unavailable_block_states_only_its_reason() -> None:
    block = unavailable_estate("7d", Unavailable.STORE_UNAVAILABLE)
    assert block.status is BlockStatus.UNAVAILABLE
    assert block.unavailable_reason is Unavailable.STORE_UNAVAILABLE
    assert (block.span, block.readouts, block.published_count) == (None, (), 0)
