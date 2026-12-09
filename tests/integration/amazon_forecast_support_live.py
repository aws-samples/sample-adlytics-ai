# SPDX-License-Identifier: MIT-0
"""A small fictional Amazon forecast generation for the live store probe, under a probe set."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from adapters.outbound.amazon_forecast_policy import AMAZON_POLICY_PATH, load_amazon_policy
from domain.forecasting.amazon_boundary import (
    AmazonPageV1,
    MetaParts,
    build_list_row,
    build_meta,
    build_product,
)
from domain.forecasting.amazon_generation import (
    AmazonWeekRow,
    BuildAmazonGenerationRequest,
    SnapshotIdentity,
    SourcingRow,
    build_amazon_generation,
)
from ports.outbound.amazon_forecast import AmazonStoredGeneration

ROOT = Path(__file__).resolve().parents[2]
WEEK0 = date(2030, 1, 6)
SNAPSHOT = SnapshotIdentity("fictional-marketplace", date(2029, 12, 30), date(2030, 1, 5), WEEK0)


def stored_generation_for(set_id: str) -> AmazonStoredGeneration:
    """Build one two-product generation whose generation id carries the probe set's prefix."""
    policy = load_amazon_policy(ROOT / AMAZON_POLICY_PATH).policy
    rows = tuple(
        AmazonWeekRow(
            asin,
            week,
            WEEK0 + timedelta(weeks=week),
            WEEK0 + timedelta(weeks=week, days=6),
            mean,
            mean + 1,
            mean + 2,
            mean + 3,
        )
        for asin, mean in (("B0PROBE001", 10), ("B0PROBE002", 4))
        for week in range(13)
    )
    sourcing = (SourcingRow("B0PROBE001", 2, Decimal("7.0"), 3),)
    generation = build_amazon_generation(
        BuildAmazonGenerationRequest(policy, SNAPSHOT, rows, SNAPSHOT, sourcing)
    )
    listed = tuple(build_list_row(item, policy, None) for item in generation.products)
    gid = f"{set_id}-gen"
    meta = build_meta(
        generation,
        policy,
        MetaParts(
            generation_id=gid,
            set_id=set_id,
            published_at="2030-01-06T14:00:00Z",
            input_digest="sha256:" + "a" * 64,
            policy_sha256="a" * 64,
            first_page=listed,
            page_count=1,
        ),
    )
    return AmazonStoredGeneration(
        meta=meta,
        pages=(AmazonPageV1(page=1, rows=listed),),
        products=tuple(build_product(item, policy, None) for item in generation.products),
    )
