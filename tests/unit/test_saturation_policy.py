# SPDX-License-Identifier: MIT-0
"""The spend-response policy loader and validator: an accepted typo would change every curve."""

from __future__ import annotations

import copy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import cast

import pytest
import yaml

from adapters.jobs.contract_validation.saturation_policy import validate_saturation_policy
from adapters.outbound.saturation_policy import POLICY_PATH, PolicyError, load_policy, parse_policy
from domain.saturation.policy import (
    CAPTION_LABELS,
    SimulationRefusal,
    Unavailable,
    WithheldReason,
)

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def document() -> dict[str, object]:
    return yaml.safe_load((ROOT / POLICY_PATH).read_text())


def test_the_committed_policy_loads_with_its_digest_and_declared_order() -> None:
    loaded = load_policy(ROOT / POLICY_PATH)
    policy = loaded.policy
    assert len(loaded.sha256) == 64
    assert policy.precedence == (
        WithheldReason.HISTORY_UNAVAILABLE,
        WithheldReason.NO_ATTRIBUTED_SALES,
        WithheldReason.TOO_FEW_SETTLED_WEEKS,
        WithheldReason.WEEKS_WITHOUT_SALES,
        WithheldReason.TOO_LITTLE_SPEND_VARIATION,
        WithheldReason.NOT_DELIVERING_RECENTLY,
        WithheldReason.NO_BETTER_THAN_STRAIGHT_LINE,
        WithheldReason.RANGE_NOT_RELIABLE,
    )
    assert (policy.eligibility.min_usable_weeks, policy.gate.held_out_weeks) == (24, 8)
    assert policy.gate.mae_ratio_max == Decimal("0.90")
    assert policy.simulation.horizons_weeks == (4, 8)
    assert policy.fit.seed == "adlytics-spend-response-v1"
    assert policy.unavailable_text(Unavailable.REVISION_CHANGED).text == (
        "Campaigns has newer data. Reopen the campaign to use it."
    )
    assert "two campaigns" in policy.refusal(SimulationRefusal.OVERLAP_UNVERIFIED).text
    assert validate_saturation_policy(ROOT) == ()


def _broken(document: dict[str, object], path: tuple[str, ...], value: object) -> object:
    changed = copy.deepcopy(document)
    target: dict[str, object] = changed
    for key in path[:-1]:
        target = target[key]  # type: ignore[assignment]
    if value is _DELETE:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return changed


_DELETE = object()


@pytest.mark.parametrize(
    "case",
    [
        (("weeks", "extra"), 1, "unknown ['extra']"),
        (("gate", "held_out_weeks"), _DELETE, "missing ['held_out_weeks']"),
        (("gate", "mae_ratio_max"), 0.9, "quoted decimal string"),
        (("eligibility", "min_usable_weeks"), True, "whole number"),
        (("fit", "seed"), "a|b", "cannot contain '|'"),
        (("fit", "quantile_rule"), "linear", "nearest_rank"),
        (("simulation", "horizons_weeks"), [4, 12], "cannot exceed gate.held_out_weeks"),
        (("store", "entries_max"), 10, "cannot be below store.entries_target"),
        (("labels", "fitted_range"), "Fitted on {min} to {max}", "must name"),
        (("refusals", "products_overlap"), _DELETE, "missing ['products_overlap']"),
        (("gate", "range_quantiles"), ["0.6", "0.9"], "straddle the median"),
    ],
)
def test_a_defective_policy_is_refused_naming_the_key(
    document: dict[str, object], case: tuple[tuple[str, ...], object, str]
) -> None:
    path, value, message = case
    with pytest.raises(PolicyError, match=message.replace("[", r"\[").replace("]", r"\]")):
        parse_policy(_broken(document, path, value))


def test_a_precedence_that_drops_or_repeats_a_reason_is_refused(
    document: dict[str, object],
) -> None:
    precedence = cast("list[object]", document["withheld_precedence"])
    repeated = _broken(document, ("withheld_precedence",), [*precedence[:-1], precedence[0]])
    with pytest.raises(PolicyError, match="every reason exactly once"):
        parse_policy(repeated)


def test_validation_reports_a_broken_policy_file_as_a_finding(
    document: dict[str, object], tmp_path: Path
) -> None:
    target = tmp_path / POLICY_PATH
    target.parent.mkdir(parents=True)
    target.write_text(yaml.safe_dump(_broken(document, ("serving", "list_max"), 0)))
    (finding,) = validate_saturation_policy(tmp_path)
    assert finding.rule == "saturation_policy_value"
    assert "serving.list_max" in finding.message


@pytest.mark.covers("ADR-164")
def test_the_observed_and_the_modelled_roas_never_share_a_caption() -> None:
    # The readout's average ROAS is observed over the fitted weeks; a change's ROAS is the
    # curve's at a spend. Two bases, so the policy owns two captions and refuses them equal.
    policy = load_policy(ROOT / POLICY_PATH).policy
    observed, modelled = (policy.label(name) for name in CAPTION_LABELS)
    assert observed != modelled
    assert "observed" in observed.casefold() and "modelled" in modelled.casefold()
    labels = tuple(
        (name, observed if name == "roas_modelled" else text) for name, text in policy.labels
    )
    with pytest.raises(ValueError, match="captions must differ"):
        replace(policy, labels=labels)
