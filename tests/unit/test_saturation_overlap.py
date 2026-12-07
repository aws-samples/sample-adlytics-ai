# SPDX-License-Identifier: MIT-0
"""Attributed-product overlap groups, which decide whether a two-campaign move may run (D-4).

If two campaigns sharing an attributed product, directly or through another campaign, landed in
different groups, a move between them would be projected from two separate curves although a
change in one moves the other's attributed sales. If a failed read still gave groups, a move
would run without evidence that the products are disjoint.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from saturation_support import policy, stepped_series

from domain.measurement.figures import Figure
from domain.measurement.folds import FoldResult
from domain.narrative.shaped_response import Metadata, UnitKind, Units
from domain.saturation.fit import fit_campaign
from domain.saturation.overlap import (
    AttributedProductOverlap,
    OverlapGroupsValue,
    overlap_groups,
    with_overlap_groups,
)
from domain.saturation.weekly import SpendResponseSpan
from domain.shared_kernel.provenance import FreshnessStatus, MeasurementBasis, Suppression

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-164")]

SPAN = SpendResponseSpan(date(2026, 9, 7), date(2026, 10, 4))
A, B, C, D = (
    ("campaign:a", "US"),
    ("campaign:b", "US"),
    ("campaign:c", "US"),
    ("campaign:d", "US"),
)
COLUMNS = ("campaign", "marketplace")


def _figure(key: tuple[str, str], product: str) -> Figure:
    return Figure(
        (("campaign", key[0]), ("marketplace", key[1]), ("product", product)), Decimal("0")
    )


def _fold(*rows: tuple[tuple[str, str], str], max_kept: int = 10) -> AttributedProductOverlap:
    fold = AttributedProductOverlap(
        frozenset({A, B, C, D}), key_columns=COLUMNS, product_column="product", max_kept=max_kept
    )
    for key, product in rows:
        fold.add(_figure(key, product))
    return fold


def test_campaigns_linked_directly_or_through_another_share_one_group() -> None:
    # a-b share P1, b-c share P2: a and c share no product but are linked through b.
    groups = _fold((A, "P1"), (B, "P1"), (B, "P2"), (C, "P2"), (D, "P9")).value().groups
    assert groups[A] == groups[B] == groups[C] == 0
    assert groups[D] == 3


def test_a_product_seen_with_a_campaign_not_asked_about_links_nothing() -> None:
    fold = _fold((A, "P1"), (B, "P2"))
    fold.add(_figure(("campaign:hidden", "US"), "P1"))
    fold.add(_figure(("campaign:hidden", "US"), "P2"))
    groups = fold.value().groups
    assert groups[A] != groups[B]
    assert ("campaign:hidden", "US") not in groups


def test_one_asin_in_two_marketplaces_is_two_products() -> None:
    fold = AttributedProductOverlap(
        frozenset({A, ("campaign:a", "UK")}),
        key_columns=COLUMNS,
        product_column="product",
        max_kept=10,
    )
    fold.add(_figure(A, "P1"))
    fold.add(_figure(("campaign:a", "UK"), "P1"))
    groups = fold.value().groups
    assert groups[A] != groups[("campaign:a", "UK")]


def test_a_row_off_the_grain_marks_the_read_off_grain() -> None:
    fold = _fold((A, "P1"))
    fold.add(Figure((*_figure(B, "P1").dimensions, ("date", "2026-09-07")), Decimal(1)))
    value = fold.value()
    assert not value.grain_matched
    assert value.groups[A] != value.groups[B]


def test_a_product_past_the_bound_overflows_the_fold() -> None:
    fold = _fold((A, "P1"), (B, "P2"), max_kept=1)
    assert fold.overflowed and fold.max_kept == 1


_METADATA = Metadata(
    facts_read=("fct_attributed_conversion",),
    measurement_basis=(MeasurementBasis.AD_ATTRIBUTED,),
    coverage_start=datetime(2026, 9, 7, tzinfo=UTC),
    coverage_end=datetime(2026, 10, 4, tzinfo=UTC),
    freshness_status=FreshnessStatus.FRESH,
    suppression=Suppression(rows_suppressed=False),
    row_count=2,
    computed_at=datetime(2026, 10, 4, tzinfo=UTC),
    correlation_id="corr",
    actual_coverage_intervals=(SPAN.window,),
)
_VALUE = _fold((A, "P1"), (B, "P2")).value()
_READ = FoldResult(_VALUE, 2, False, Units(UnitKind.CURRENCY, "USD"), 0, _METADATA)


def test_an_accepted_read_gives_every_asked_campaign_its_group() -> None:
    assert overlap_groups(_READ, SPAN) == {A: 0, B: 1, C: 2, D: 3}


@pytest.mark.parametrize(
    "read",
    [
        pytest.param(replace(_READ, truncated=True), id="truncated"),
        pytest.param(
            replace(_READ, value=OverlapGroupsValue(_VALUE.groups, grain_matched=False)),
            id="off-grain",
        ),
    ],
)
def test_a_read_that_fails_acceptance_gives_no_group(
    read: FoldResult[OverlapGroupsValue],
) -> None:
    assert overlap_groups(read, SPAN) is None


def test_records_take_their_group_and_a_failed_read_leaves_none() -> None:
    first = fit_campaign(stepped_series(campaign="campaign:a", seed=7), policy())
    second = fit_campaign(stepped_series(campaign="campaign:b", seed=3), policy())
    joined = with_overlap_groups((first, second), {first.evidence.key: 4, second.evidence.key: 5})
    assert [record.evidence.overlap_group for record in joined] == [4, 5]
    assert with_overlap_groups((first, second), None) == (first, second)
    assert first.evidence.overlap_group is None
