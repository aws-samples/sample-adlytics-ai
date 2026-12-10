# SPDX-License-Identifier: MIT-0
"""A stored Amazon forecast generation and a fake reader over it, for read and tool tests.

The generation is built by the same domain code the publisher runs, from fictional rows, so the
read path is tested against items the publisher could have written.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from adapters.config import DemandForecastReaderValues
from adapters.outbound.amazon_forecast_policy import AMAZON_POLICY_PATH, load_amazon_policy
from domain.forecasting.amazon_boundary import (
    AmazonGenerationMetaV1,
    AmazonPageV1,
    AmazonProductV1,
    MetaParts,
    build_list_row,
    build_meta,
    build_product,
)
from domain.forecasting.amazon_generation import (
    AmazonForecastPolicy,
    AmazonWeekRow,
    BuildAmazonGenerationRequest,
    SnapshotIdentity,
    SourcingRow,
    build_amazon_generation,
)
from domain.forecasting.read_api import parse_daily_schedule
from ports.outbound.amazon_forecast import AmazonAttempt, AmazonCurrent, AmazonOutcome

ROOT = Path(__file__).resolve().parents[2]
POLICY: AmazonForecastPolicy = load_amazon_policy(ROOT / AMAZON_POLICY_PATH).policy
OBSERVED = date(2026, 12, 7)
PUBLISHED = datetime(2026, 12, 8, 14, tzinfo=UTC)
WEEK0 = date(2026, 12, 6)
GENERATION = "20261207-0123456789abcdef"
SNAPSHOT = SnapshotIdentity(
    "fictional-marketplace", date(2026, 11, 29), date(2026, 12, 5), OBSERVED
)
VALUES = DemandForecastReaderValues(
    forecast_table="adlytics-test-demand-forecast",
    marketplace_key="fictional-marketplace",
    check_schedule=parse_daily_schedule("cron(0 13 * * ? *)"),
    chronos_enabled=False,
    amazon_check_schedule=parse_daily_schedule("cron(0 14 * * ? *)"),
)


def weeks(asin: str, mean: int) -> tuple[AmazonWeekRow, ...]:
    """Weeks 0-47 at a flat `mean`; P70, P80 and P90 one, two and four units above it."""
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


SOURCING = (
    SourcingRow("B0FIXTUR01", 5, Decimal("10.5"), 3, sellable_in_transit_units=100),
    SourcingRow("B0FIXTUR07", 5, None, 3),
    SourcingRow("B0FIXTUR11", 0, Decimal("7.0"), -40, sellable_in_transit_units=0),
)
ROWS = (
    *weeks("B0FIXTUR01", 20),
    *weeks("B0FIXTUR07", 9),
    *weeks("B0FIXTUR11", 5),
    *weeks("B0FIXTUR58", 3),
)
TITLES = {"B0FIXTUR01": "Northstar Home Product 1"}


@dataclass(frozen=True)
class StoredGeneration:
    """META, its pages and every product item of one fictional generation."""

    meta: AmazonGenerationMetaV1
    pages: tuple[AmazonPageV1, ...]
    products: dict[str, AmazonProductV1]


def stored_generation(policy: AmazonForecastPolicy = POLICY) -> StoredGeneration:
    """Build the generation the publisher would store from `ROWS` and `SOURCING`."""
    generation = build_amazon_generation(
        BuildAmazonGenerationRequest(policy, SNAPSHOT, ROWS, SNAPSHOT, SOURCING)
    )
    rows = [build_list_row(item, policy, TITLES.get(item.asin)) for item in generation.products]
    size = policy.limits.page_rows
    pages = tuple(
        AmazonPageV1(page=index + 1, rows=tuple(rows[start : start + size]))
        for index, start in enumerate(range(0, len(rows), size))
    )
    meta = build_meta(
        generation,
        policy,
        MetaParts(
            generation_id=GENERATION,
            set_id="amazon|fictional-marketplace",
            published_at="2026-12-08T14:00:00Z",
            input_digest="sha256:" + "0" * 64,
            policy_sha256="0" * 64,
            first_page=pages[0].rows,
            page_count=len(pages),
        ),
    )
    return StoredGeneration(
        meta,
        pages,
        {
            item.asin: build_product(item, policy, TITLES.get(item.asin))
            for item in generation.products
        },
    )


@dataclass
class FakeAmazonReader:
    """`AmazonForecastReaderPort` over one stored generation, recording each read."""

    stored: StoredGeneration | None = field(default_factory=stored_generation)
    attempt: AmazonOutcome = AmazonOutcome.PUBLISHED
    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def get_current(self, set_id: str) -> AmazonCurrent | None:
        self.calls.append(("current", set_id))
        if self.stored is None:
            return AmazonCurrent(
                1, None, None, None, None, None, AmazonAttempt(self.attempt, PUBLISHED)
            )
        return AmazonCurrent(
            2,
            GENERATION,
            PUBLISHED,
            self.stored.meta.input_digest,
            OBSERVED,
            OBSERVED,
            AmazonAttempt(self.attempt, PUBLISHED),
        )

    def read_meta(self, generation_id: str) -> AmazonGenerationMetaV1 | None:
        self.calls.append(("meta", generation_id))
        return None if self.stored is None else self.stored.meta

    def read_page(self, generation_id: str, page: int) -> AmazonPageV1 | None:
        self.calls.append(("page", f"{generation_id}#{page}"))
        if self.stored is None:
            return None
        return next((item for item in self.stored.pages if item.page == page), None)

    def read_product(self, generation_id: str, asin: str) -> AmazonProductV1 | None:
        self.calls.append(("product", f"{generation_id}#{asin}"))
        return None if self.stored is None else self.stored.products.get(asin)
