# SPDX-License-Identifier: MIT-0
"""The Amazon forecast publisher stores one immutable generation per new input (ADR-165).

A publisher that overwrote a served generation, skipped `last_attempt`, or published a sell-in
estimate across misaligned snapshots would show planners figures no stored input supports.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from adapters.jobs.amazon_forecast_publisher.publish import (
    AmazonPublishPorts,
    AmazonPublishRequest,
    RosterTooLargeError,
    run_publish,
)
from adapters.outbound.amazon_forecast_policy import AMAZON_POLICY_PATH, load_amazon_policy
from adapters.outbound.dynamodb.amazon_forecast_store import next_current
from domain.forecasting.amazon_boundary import (
    AmazonGenerationMetaV1,
    AmazonPageV1,
    AmazonProductV1,
)
from domain.forecasting.amazon_generation import AmazonWeekRow, SourcingRow
from domain.shared_kernel.values import DateRange
from ports.outbound.amazon_forecast import (
    AmazonCommitRequest,
    AmazonCurrent,
    AmazonForecastStoreConflictError,
    AmazonOutcome,
    AmazonSnapshotReadRequest,
    AmazonSnapshotReadResult,
    AmazonSnapshotSelection,
    AmazonStoredGeneration,
    SnapshotRows,
)
from ports.outbound.forecast_history_selection import PinnedContractHistory
from ports.outbound.publication_selection import PinnedPublication

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-165", "ADR-158")]

ROOT = Path(__file__).resolve().parents[2]
POLICY = load_amazon_policy(ROOT / AMAZON_POLICY_PATH)
OBSERVED = date(2026, 12, 7)
NOW = datetime(2026, 12, 8, 14, tzinfo=UTC)
WEEK0 = date(2026, 12, 6)


def _history(publication: str | None, day: date = OBSERVED) -> PinnedContractHistory:
    if publication is None:
        return PinnedContractHistory("x", (), (), (), None)
    return PinnedContractHistory(
        "x",
        (
            PinnedPublication(
                f"part-{publication}",
                publication,
                1,
                hashlib.sha256(publication.encode()).hexdigest(),
            ),
        ),
        (DateRange(day, day),),
        (DateRange(day, day),),
        NOW,
    )


@dataclass
class FakeSelection:
    forecast: str | None = "forecast-1"
    sourcing: str | None = "sourcing-1"
    sourcing_day: date = OBSERVED

    def select(self, marketplace_key: str) -> AmazonSnapshotSelection:
        assert marketplace_key == "amazon_us"
        return AmazonSnapshotSelection(
            forecast=_history(self.forecast),
            sourcing=_history(self.sourcing, self.sourcing_day),
            products=_history("products-1"),
        )


def _weeks(asin: str, mean: int) -> tuple[AmazonWeekRow, ...]:
    return tuple(
        AmazonWeekRow(
            asin,
            week,
            WEEK0 + timedelta(weeks=week),
            WEEK0 + timedelta(weeks=week, days=6),
            mean,
            mean + 1,
            mean + 2,
            mean + 4,
        )
        for week in range(48)
    )


PERIOD = SnapshotRows(date(2026, 11, 29), date(2026, 12, 5), "amazon_us")


@dataclass
class FakeSource:
    asins: tuple[str, ...] = ("B0FIXTUR01", "B0FIXTUR42")
    reads: list[AmazonSnapshotReadRequest] = field(default_factory=list[AmazonSnapshotReadRequest])
    fail: bool = False

    def read(self, request: AmazonSnapshotReadRequest) -> AmazonSnapshotReadResult:
        self.reads.append(request)
        if self.fail:
            raise RuntimeError("athena")
        return AmazonSnapshotReadResult(
            forecast_rows=tuple(
                row for index, asin in enumerate(self.asins) for row in _weeks(asin, 10 + index)
            ),
            forecast=PERIOD,
            sourcing_rows=(
                SourcingRow("B0FIXTUR01", 5, Decimal("10.5"), 3, sellable_in_transit_units=100),
            ),
            sourcing=PERIOD,
        )


@dataclass
class FakeTitles:
    by_asin: Mapping[str, str | None] = field(
        default_factory=lambda: {"B0FIXTUR01": "Northstar Home Product 1"}
    )

    def titles(self, day: date, pinned: tuple[str, ...]) -> Mapping[str, str | None]:
        assert (day, pinned) == (OBSERVED, ("products-1",))
        return self.by_asin


@dataclass
class FakeStore:
    current: AmazonCurrent | None = None
    items: dict[str, object] = field(default_factory=dict[str, object])
    commits: list[AmazonCommitRequest] = field(default_factory=list[AmazonCommitRequest])
    move_before_commit: bool = False

    def get_current(self, set_id: str) -> AmazonCurrent | None:
        assert set_id == "amazon|amazon_us"
        return self.current

    def put_generation(self, generation: AmazonStoredGeneration) -> None:
        key = generation.meta.generation_id
        if key in self.items and self.items[key] != generation:
            raise AmazonForecastStoreConflictError(key)
        self.items[key] = generation

    def commit(self, request: AmazonCommitRequest) -> AmazonCurrent:
        if self.move_before_commit:
            raise AmazonForecastStoreConflictError("moved")
        found = None if self.current is None else self.current.version
        if found != request.expected_version:
            raise AmazonForecastStoreConflictError("version")
        self.commits.append(request)
        self.current = next_current(request, self.current)
        return self.current

    def read_meta(self, generation_id: str) -> AmazonGenerationMetaV1 | None:
        found = self.items.get(generation_id)
        return found.meta if isinstance(found, AmazonStoredGeneration) else None

    def read_page(self, generation_id: str, page: int) -> AmazonPageV1 | None:
        del generation_id, page
        return None

    def read_product(self, generation_id: str, asin: str) -> AmazonProductV1 | None:
        del generation_id, asin
        return None


def _ports(**overrides: object) -> tuple[AmazonPublishPorts, FakeStore, FakeSource]:
    store = overrides.pop("store", FakeStore())
    source = overrides.pop("source", FakeSource())
    ports = AmazonPublishPorts(
        selection=overrides.pop("selection", FakeSelection()),  # type: ignore[arg-type]
        source=source,  # type: ignore[arg-type]
        titles=overrides.pop("titles", FakeTitles()),  # type: ignore[arg-type]
        store=store,  # type: ignore[arg-type]
        now=lambda: NOW,
    )
    return ports, store, source  # type: ignore[return-value]


REQUEST = AmazonPublishRequest("amazon_us", POLICY)


def test_a_new_snapshot_publishes_one_generation_and_advances_current() -> None:
    ports, store, _ = _ports()
    result = run_publish(REQUEST, ports)
    assert result.outcome is AmazonOutcome.PUBLISHED
    assert result.product_count == 2
    current = store.current
    assert current is not None
    assert current.version == 1
    assert current.generation_id == result.generation_id
    assert current.forecast_observed_day == current.sourcing_observed_day == OBSERVED
    assert current.last_attempt is not None
    assert current.last_attempt.outcome is AmazonOutcome.PUBLISHED
    stored = store.items[str(result.generation_id)]
    assert isinstance(stored, AmazonStoredGeneration)
    assert stored.meta.accuracy == "not_yet_measured"
    assert stored.meta.aligned
    assert [row.asin for row in stored.meta.first_page] == ["B0FIXTUR42", "B0FIXTUR01"]
    assert stored.meta.first_page[1].title == "Northstar Home Product 1"
    product = next(item for item in stored.products if item.asin == "B0FIXTUR01")
    p80 = next(item for item in product.sell_in if item.band == "p80")
    # Lead time 10.5 days is 2 weeks: P80 12 + 12 = 24 units, minus 3 on-hand and 5 open PO.
    assert p80.estimate is not None
    assert (p80.estimate.value, p80.estimate.stream) == ("16", "1p_sell_in")
    assert p80.lead_time_weeks == 2
    assert product.sell_in_inputs is not None
    on_hand = product.sell_in_inputs.sellable_on_hand_units
    assert on_hand is not None
    assert on_hand.stream == "amazon_inventory"
    assert product.weeks[0].p80.stream == "1p_sell_through"


def test_the_same_inputs_record_a_no_op_and_keep_the_generation() -> None:
    ports, store, source = _ports()
    first = run_publish(REQUEST, ports)
    second = run_publish(REQUEST, ports)
    assert second.outcome is AmazonOutcome.NO_OP_SAME_INPUT
    assert store.current is not None
    assert store.current.generation_id == first.generation_id
    assert store.current.version == 2
    assert len(source.reads) == 1


def test_no_forecast_publication_records_no_forecast_input() -> None:
    ports, store, source = _ports(selection=FakeSelection(forecast=None))
    result = run_publish(REQUEST, ports)
    assert result.outcome is AmazonOutcome.NO_FORECAST_INPUT
    assert store.current is not None
    assert store.current.generation_id is None
    assert source.reads == []


def test_a_failure_records_failed_and_leaves_the_served_generation() -> None:
    ports, store, _ = _ports()
    served = run_publish(REQUEST, ports).generation_id
    failing, _, _ = _ports(
        store=store, source=FakeSource(fail=True), selection=FakeSelection(forecast="forecast-2")
    )
    with pytest.raises(RuntimeError, match="athena"):
        run_publish(REQUEST, failing)
    assert store.current is not None
    assert store.current.generation_id == served
    assert store.current.last_attempt is not None
    assert (store.current.last_attempt.outcome, store.current.last_attempt.code) == (
        AmazonOutcome.FAILED,
        "RuntimeError",
    )


@dataclass
class FailingSelection:
    def select(self, marketplace_key: str) -> AmazonSnapshotSelection:
        raise RuntimeError(f"selection {marketplace_key}")


def test_a_selection_failure_records_failed_and_leaves_the_served_generation() -> None:
    # Before the fix the selector ran outside the failure boundary, so last_attempt kept the
    # previous success and the page kept calling the old generation fresh.
    ports, store, _ = _ports()
    served = run_publish(REQUEST, ports).generation_id
    failing, _, source = _ports(store=store, selection=FailingSelection())
    with pytest.raises(RuntimeError, match="selection amazon_us"):
        run_publish(REQUEST, failing)
    assert source.reads == []
    assert store.current is not None
    assert store.current.generation_id == served
    assert store.current.last_attempt is not None
    assert (store.current.last_attempt.outcome, store.current.last_attempt.code) == (
        AmazonOutcome.FAILED,
        "RuntimeError",
    )


def test_a_roster_over_the_cap_records_roster_too_large_and_raises() -> None:
    small = replace(
        POLICY, policy=replace(POLICY.policy, limits=replace(POLICY.policy.limits, max_asins=1))
    )
    ports, store, _ = _ports()
    with pytest.raises(RosterTooLargeError):
        run_publish(AmazonPublishRequest("amazon_us", small), ports)
    assert store.current is not None
    assert store.current.generation_id is None
    assert store.current.last_attempt is not None
    assert store.current.last_attempt.outcome is AmazonOutcome.ROSTER_TOO_LARGE


def test_titles_are_capped_to_the_policy_byte_limit_in_both_item_forms() -> None:
    limit = POLICY.policy.limits.title_max_bytes
    at_limit = "é" * (limit // 2)  # two UTF-8 bytes each: exactly the limit
    over = at_limit + "x"
    ports, store, _ = _ports(titles=FakeTitles({"B0FIXTUR01": at_limit, "B0FIXTUR42": over}))
    stored = store.items[str(run_publish(REQUEST, ports).generation_id)]
    assert isinstance(stored, AmazonStoredGeneration)
    rows = {row.asin: row.title for page in stored.pages for row in page.rows}
    products = {product.asin: product.title for product in stored.products}
    for titles in (rows, products):
        assert titles["B0FIXTUR01"] == at_limit
        capped = titles["B0FIXTUR42"]
        assert capped is not None
        assert capped.endswith("…")
        assert len(capped.encode("utf-8")) <= limit
        assert capped.removesuffix("…") == at_limit[: len(capped) - 1]


def test_a_fenced_conflict_publishes_nothing() -> None:
    store = FakeStore(move_before_commit=True)
    ports, _, _ = _ports(store=store)
    with pytest.raises(AmazonForecastStoreConflictError):
        run_publish(REQUEST, ports)
    assert store.current is None


def test_a_misaligned_sourcing_snapshot_publishes_with_every_sell_in_withheld() -> None:
    ports, store, _ = _ports(selection=FakeSelection(sourcing_day=date(2026, 12, 6)))
    result = run_publish(REQUEST, ports)
    stored = store.items[str(result.generation_id)]
    assert isinstance(stored, AmazonStoredGeneration)
    assert not stored.meta.aligned
    assert {estimate.withheld for product in stored.products for estimate in product.sell_in} == {
        "SOURCING_SNAPSHOT_MISALIGNED"
    }
    assert store.current is not None
    assert (store.current.forecast_observed_day, store.current.sourcing_observed_day) == (
        OBSERVED,
        date(2026, 12, 6),
    )
