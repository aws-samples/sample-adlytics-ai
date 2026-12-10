# SPDX-License-Identifier: MIT-0
"""One Amazon forecast publish: pin, read, build, store, advance CURRENT (ADR-165).

1. Pin the newest CURRENT forecast, sourcing and product publications.
2. With no forecast publication, record `no_forecast_input` (a distributor, or nothing landed).
3. Digest the pins and the policy; an unchanged digest records `no_op_same_input`.
4. Read the pinned rows and titles; build every figure with `amazon_generation`. Titles are
   capped to `serving.title_max_bytes` (`cap_title`).
5. Above `max_asins` products, record `roster_too_large` and raise, so the error alarm fires.
6. Write the generation's items create-only, then advance CURRENT fenced on its version
   (ADR-158).
7. Any other failure, snapshot selection included, records `failed`, leaves the served
   generation unchanged, and raises.

Every terminal outcome is one fenced CURRENT write that keeps `last_attempt` current.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Protocol

from adapters.outbound.amazon_forecast_policy import LoadedAmazonPolicy
from domain.forecasting.amazon_boundary import (
    AmazonListRowV1,
    AmazonPageV1,
    MetaParts,
    build_list_row,
    build_meta,
    build_product,
)
from domain.forecasting.amazon_generation import (
    AmazonGeneration,
    BuildAmazonGenerationRequest,
    SnapshotIdentity,
    build_amazon_generation,
)
from domain.forecasting.summaries import cap_title
from ports.outbound.amazon_forecast import (
    AmazonAttempt,
    AmazonCommitRequest,
    AmazonCurrent,
    AmazonForecastStorePort,
    AmazonOutcome,
    AmazonSnapshotReadRequest,
    AmazonSnapshotSelectionPort,
    AmazonSnapshotSourcePort,
    AmazonStoredGeneration,
    SnapshotRows,
    amazon_set_id,
)
from ports.outbound.forecast_history_selection import PinnedContractHistory
from ports.outbound.publication_selection import PinnedPublication

__all__ = [
    "AmazonPublishPorts",
    "AmazonPublishRequest",
    "AmazonPublishResult",
    "RosterTooLargeError",
    "TitleSource",
    "input_digest",
    "run_publish",
]


class TitleSource(Protocol):
    """Titles by display ASIN from the pinned product hierarchy, for one observed day."""

    def titles(self, day: date, pinned: tuple[str, ...]) -> Mapping[str, str | None]:
        """Return each product's title; raise if the hierarchy moved since `pinned`."""
        ...


class RosterTooLargeError(Exception):
    """The forecast holds more products than `max_asins`; nothing was published."""


@dataclass(frozen=True, slots=True)
class AmazonPublishPorts:
    """Everything one publish reads and writes."""

    selection: AmazonSnapshotSelectionPort
    source: AmazonSnapshotSourcePort
    titles: TitleSource
    store: AmazonForecastStorePort
    now: Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class AmazonPublishRequest:
    """One marketplace's publish under one loaded policy."""

    marketplace_key: str
    policy: LoadedAmazonPolicy


@dataclass(frozen=True, slots=True)
class AmazonPublishResult:
    """How the run ended and the CURRENT it left."""

    outcome: AmazonOutcome
    current: AmazonCurrent
    generation_id: str | None = None
    product_count: int = 0


def _newest(history: PinnedContractHistory) -> tuple[PinnedPublication, date] | None:
    if not history.pins:
        return None
    return history.pins[-1], history.buckets[-1].start


def input_digest(pins: tuple[PinnedPublication | None, ...], policy_sha256: str) -> str:
    """Digest the pinned publications and the policy: the same inputs give the same generation."""
    canonical = json.dumps(
        {
            "policy_sha256": policy_sha256,
            "pins": [
                None
                if pin is None
                else [pin.partition, pin.publication_id, pin.fencing_token, pin.digest]
                for pin in pins
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"sha256:{hashlib.sha256(canonical.encode()).hexdigest()}"


def _identity(rows: SnapshotRows, observed: date, marketplace_key: str) -> SnapshotIdentity | None:
    if rows.query_period_start is None or rows.query_period_end is None:
        return None
    return SnapshotIdentity(
        marketplace_key=rows.marketplace_key or marketplace_key,
        query_period_start=rows.query_period_start,
        query_period_end=rows.query_period_end,
        observed_day=observed,
    )


def _instant(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True, slots=True)
class _StoredParts:
    generation_id: str
    set_id: str
    published_at: str
    digest: str
    titles: Mapping[str, str | None]


def _stored(
    generation: AmazonGeneration, request: AmazonPublishRequest, parts: _StoredParts
) -> AmazonStoredGeneration:
    generation_id, set_id, published_at = parts.generation_id, parts.set_id, parts.published_at
    digest = parts.digest
    policy = request.policy.policy
    titles = {
        asin: cap_title(title, policy.limits.title_max_bytes).title
        for asin, title in parts.titles.items()
    }
    rows: list[AmazonListRowV1] = [
        build_list_row(product, policy, titles.get(product.asin)) for product in generation.products
    ]
    size = policy.limits.page_rows
    pages = tuple(
        AmazonPageV1(page=index + 1, rows=tuple(rows[start : start + size]))
        for index, start in enumerate(range(0, len(rows), size))
    )
    meta = build_meta(
        generation,
        policy,
        MetaParts(
            generation_id=generation_id,
            set_id=set_id,
            published_at=published_at,
            input_digest=digest,
            policy_sha256=request.policy.sha256,
            first_page=pages[0].rows if pages else (),
            page_count=max(1, len(pages)),
        ),
    )
    return AmazonStoredGeneration(
        meta=meta,
        pages=pages,
        products=tuple(
            build_product(product, policy, titles.get(product.asin))
            for product in generation.products
        ),
    )


def run_publish(request: AmazonPublishRequest, ports: AmazonPublishPorts) -> AmazonPublishResult:
    """Publish one generation, or record why not; see the module docstring for the steps."""
    set_id = amazon_set_id(request.marketplace_key)
    current = ports.store.get_current(set_id)
    expected = None if current is None else current.version

    def record(outcome: AmazonOutcome, code: str | None = None) -> AmazonCurrent:
        return ports.store.commit(
            AmazonCommitRequest(
                set_id=set_id,
                expected_version=expected,
                attempt=AmazonAttempt(outcome, ports.now(), code),
            )
        )

    try:
        selection = ports.selection.select(request.marketplace_key)
        forecast = _newest(selection.forecast)
        if forecast is None:
            return AmazonPublishResult(
                AmazonOutcome.NO_FORECAST_INPUT, record(AmazonOutcome.NO_FORECAST_INPUT)
            )
        sourcing = _newest(selection.sourcing)
        products = selection.products.pins
        digest = input_digest(
            (forecast[0], None if sourcing is None else sourcing[0], *products),
            request.policy.sha256,
        )
        if current is not None and current.input_digest == digest:
            return AmazonPublishResult(
                AmazonOutcome.NO_OP_SAME_INPUT, record(AmazonOutcome.NO_OP_SAME_INPUT)
            )
        rows = ports.source.read(
            AmazonSnapshotReadRequest(
                forecast=forecast[0], sourcing=None if sourcing is None else sourcing[0]
            )
        )
        forecast_identity = _identity(rows.forecast, forecast[1], request.marketplace_key)
        if forecast_identity is None:
            return AmazonPublishResult(
                AmazonOutcome.NO_FORECAST_INPUT,
                record(AmazonOutcome.NO_FORECAST_INPUT, "EMPTY_FORECAST_SNAPSHOT"),
            )
        generation = build_amazon_generation(
            BuildAmazonGenerationRequest(
                policy=request.policy.policy,
                forecast=forecast_identity,
                forecast_rows=rows.forecast_rows,
                sourcing=None
                if sourcing is None
                else _identity(rows.sourcing, sourcing[1], request.marketplace_key),
                sourcing_rows=rows.sourcing_rows,
            )
        )
        if len(generation.products) > request.policy.policy.limits.max_asins:
            record(AmazonOutcome.ROSTER_TOO_LARGE, "ROSTER_TOO_LARGE")
            raise RosterTooLargeError(f"{len(generation.products)} products")
        titles = ports.titles.titles(
            forecast_identity.observed_day, tuple(pin.publication_id for pin in products)
        )
        published_at = ports.now()
        generation_id = (
            f"{forecast_identity.observed_day:%Y%m%d}-{digest.removeprefix('sha256:')[:16]}"
        )
        stored = _stored(
            generation,
            request,
            _StoredParts(generation_id, set_id, _instant(published_at), digest, titles),
        )
        ports.store.put_generation(stored)
        committed = ports.store.commit(
            AmazonCommitRequest(
                set_id=set_id,
                expected_version=expected,
                attempt=AmazonAttempt(AmazonOutcome.PUBLISHED, published_at),
                generation=stored.meta,
                forecast_observed_day=forecast_identity.observed_day,
                sourcing_observed_day=None if sourcing is None else sourcing[1],
            )
        )
    except RosterTooLargeError:
        raise
    except Exception as error:
        record(AmazonOutcome.FAILED, type(error).__name__)
        raise
    return AmazonPublishResult(
        AmazonOutcome.PUBLISHED, committed, generation_id, len(generation.products)
    )
