# SPDX-License-Identifier: MIT-0
"""The Amazon publisher pins the newest Data Kiosk snapshots and reads only those (ADR-165).

An older snapshot pinned, or a statement that read beyond its pinned publication, would serve a
forecast or a sell-in estimate from a retrieval the generation doesn't name.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import cast

import pytest
from forecast_publication_support import Declarations, MemoryCurrent, declarations

from adapters.outbound.athena.amazon_forecast_snapshot import forecast_statement, sourcing_statement
from adapters.outbound.dynamodb.amazon_forecast_store import (
    amazon_asin_key,
    amazon_meta_key,
    amazon_page_key,
    amazon_set_key,
    generation_item,
    next_current,
)
from adapters.outbound.publication_selection import AmazonSnapshotSelector
from domain.forecasting.amazon_boundary import AmazonPageV1
from ports.outbound.amazon_forecast import (
    AmazonAttempt,
    AmazonCommitRequest,
    AmazonOutcome,
    amazon_set_id,
)
from ports.outbound.semantic_state import CurrentPublicationInspectionPort

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-165")]

US = {"marketplace_key": "amazon_us"}


@pytest.fixture(scope="module")
def known() -> Declarations:
    return declarations()


def _selector(known: Declarations, current: MemoryCurrent) -> AmazonSnapshotSelector:
    return AmazonSnapshotSelector(
        cast("CurrentPublicationInspectionPort", current),
        known.packs,
        known.contracts,
        known.bridge,
    )


def test_the_newest_forecast_and_sourcing_snapshots_are_pinned(known: Declarations) -> None:
    current = MemoryCurrent()
    forecast = known.scope("vendor-demand-forecast", US)
    sourcing = known.scope("vendor-sourcing-inventory", US)
    current.load_days(forecast, date(2026, 11, 5), date(2026, 11, 12))
    current.load_days(sourcing, date(2026, 11, 5), date(2026, 11, 11))
    selected = _selector(known, current).select("amazon_us")
    assert [bucket.start for bucket in selected.forecast.buckets] == [date(2026, 11, 12)]
    assert [bucket.start for bucket in selected.sourcing.buckets] == [date(2026, 11, 11)]
    assert selected.products.pins == ()


def test_no_forecast_publication_pins_nothing(known: Declarations) -> None:
    selected = _selector(known, MemoryCurrent()).select("amazon_us")
    assert (selected.forecast.pins, selected.sourcing.pins) == ((), ())


@pytest.mark.parametrize("statement", [forecast_statement(), sourcing_statement()])
def test_each_statement_is_fenced_to_one_bound_publication(statement: str) -> None:
    assert statement.count("?") == 1
    assert '"publication_id" = ?' in statement
    assert "'" not in statement


def test_keys_never_overlap_the_chronos_key_space() -> None:
    keys = (
        amazon_set_key("amazon|amazon_us"),
        amazon_meta_key("g1"),
        amazon_page_key("g1", 1),
        amazon_asin_key("g1", "B0FIXTUR01"),
    )
    assert keys == (
        "ASET#amazon|amazon_us",
        "AGEN#g1",
        "AGEN#g1#PAGE#00001",
        "AGEN#g1#ASIN#B0FIXTUR01",
    )
    assert not any(key.startswith(("SET#", "GEN#")) for key in keys)
    assert amazon_set_id("amazon_us") == "amazon|amazon_us"


def test_an_item_carries_the_digest_of_its_canonical_body() -> None:
    page = AmazonPageV1(page=1, rows=())
    item = generation_item(amazon_page_key("g1", 1), "ITEM", page)
    assert item["body"] == {"page": 1, "rows": []}
    assert item == generation_item(amazon_page_key("g1", 1), "ITEM", page)
    assert len(str(item["item_sha256"])) == 64


def test_a_non_publish_commit_keeps_the_served_generation_and_moves_the_version() -> None:
    at = datetime(2026, 12, 8, tzinfo=UTC)
    first = next_current(
        AmazonCommitRequest("amazon|amazon_us", None, AmazonAttempt(AmazonOutcome.FAILED, at, "X")),
        None,
    )
    assert (first.version, first.generation_id, first.last_attempt) == (
        1,
        None,
        AmazonAttempt(AmazonOutcome.FAILED, at, "X"),
    )
