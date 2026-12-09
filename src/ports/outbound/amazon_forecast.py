# SPDX-License-Identifier: MIT-0
"""Ports of the Amazon forecast publisher and its read path (ADR-165).

- `AmazonSnapshotSelectionPort` pins the newest CURRENT forecast, sourcing and product
  publications for one marketplace, as the Chronos selector pins its inputs.
- `AmazonSnapshotSourcePort` reads exactly the pinned rows.
- `AmazonForecastStorePort` writes one immutable generation and advances one fenced CURRENT;
  `AmazonForecastReaderPort` only reads them, so the read API cannot write.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from domain.forecasting.amazon_boundary import (
    AmazonGenerationMetaV1,
    AmazonPageV1,
    AmazonProductV1,
)
from domain.forecasting.amazon_generation import AmazonWeekRow, SourcingRow
from ports.outbound.forecast_history_selection import PinnedContractHistory
from ports.outbound.publication_selection import PinnedPublication

__all__ = [
    "AmazonAttempt",
    "AmazonCommitRequest",
    "AmazonCurrent",
    "AmazonForecastReaderPort",
    "AmazonForecastStoreConflictError",
    "AmazonForecastStorePort",
    "AmazonOutcome",
    "AmazonSnapshotReadRequest",
    "AmazonSnapshotReadResult",
    "AmazonSnapshotSelection",
    "AmazonSnapshotSelectionPort",
    "AmazonSnapshotSourcePort",
    "AmazonStoredGeneration",
    "SnapshotRows",
    "amazon_set_id",
]


def amazon_set_id(marketplace_key: str) -> str:
    """Return the Amazon forecast set of one marketplace: `amazon|<marketplace_key>`."""
    if not marketplace_key.strip() or "|" in marketplace_key:
        raise ValueError("an Amazon forecast set names one marketplace key.")
    return f"amazon|{marketplace_key}"


@dataclass(frozen=True, slots=True)
class AmazonSnapshotSelection:
    """The newest CURRENT forecast, sourcing and product publications of one marketplace."""

    forecast: PinnedContractHistory
    sourcing: PinnedContractHistory
    products: PinnedContractHistory


class AmazonSnapshotSelectionPort(Protocol):
    """Pins the publications one Amazon generation reads."""

    def select(self, marketplace_key: str) -> AmazonSnapshotSelection:
        """Return the newest pins; a scope with no CURRENT publication adds none."""
        ...


@dataclass(frozen=True, slots=True)
class AmazonSnapshotReadRequest:
    """Exactly the pinned publications to read."""

    forecast: PinnedPublication
    sourcing: PinnedPublication | None


@dataclass(frozen=True, slots=True)
class SnapshotRows:
    """One snapshot's query period, as its rows carry it, or None when it has no rows."""

    query_period_start: date | None
    query_period_end: date | None
    marketplace_key: str | None


@dataclass(frozen=True, slots=True)
class AmazonSnapshotReadResult:
    """The pinned rows, keyed by display ASIN, and the period each snapshot's rows carry."""

    forecast_rows: tuple[AmazonWeekRow, ...]
    forecast: SnapshotRows
    sourcing_rows: tuple[SourcingRow, ...]
    sourcing: SnapshotRows


class AmazonSnapshotSourcePort(Protocol):
    """Reads pinned Data Kiosk snapshot rows from the lake."""

    def read(self, request: AmazonSnapshotReadRequest) -> AmazonSnapshotReadResult:
        """Return every pinned row; raise on a read failure, never return a partial read."""
        ...


class AmazonOutcome(StrEnum):
    """How one publisher run ended (ADR-165)."""

    PUBLISHED = "published"
    NO_OP_SAME_INPUT = "no_op_same_input"
    NO_FORECAST_INPUT = "no_forecast_input"
    ROSTER_TOO_LARGE = "roster_too_large"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class AmazonAttempt:
    """`CURRENT.last_attempt`: the last run's outcome, when it ended, and its code."""

    outcome: AmazonOutcome
    at: datetime
    code: str | None = None


@dataclass(frozen=True, slots=True)
class AmazonCurrent:
    """`ASET#<set>/CURRENT`: the served generation, its inputs and the last run."""

    version: int
    generation_id: str | None
    published_at: datetime | None
    input_digest: str | None
    forecast_observed_day: date | None
    sourcing_observed_day: date | None
    last_attempt: AmazonAttempt | None

    def __post_init__(self) -> None:
        if self.version < 1:
            raise ValueError("a CURRENT version starts at 1.")
        if (self.generation_id is None) != (self.published_at is None):
            raise ValueError("a served generation carries its publication time.")


@dataclass(frozen=True, slots=True)
class AmazonStoredGeneration:
    """Every item of one generation, written before CURRENT may name it."""

    meta: AmazonGenerationMetaV1
    pages: tuple[AmazonPageV1, ...]
    products: tuple[AmazonProductV1, ...]


@dataclass(frozen=True, slots=True)
class AmazonCommitRequest:
    """One fenced CURRENT transition: a new generation, or only the last attempt."""

    set_id: str
    expected_version: int | None
    """None when no CURRENT exists yet."""
    attempt: AmazonAttempt
    generation: AmazonGenerationMetaV1 | None = None
    forecast_observed_day: date | None = None
    sourcing_observed_day: date | None = None


class AmazonForecastStoreConflictError(Exception):
    """CURRENT moved between this run's read and its commit; nothing was changed."""


class AmazonForecastReaderPort(Protocol):
    """Reads one CURRENT and the items of the generation it names."""

    def get_current(self, set_id: str) -> AmazonCurrent | None:
        """Return CURRENT with a strongly consistent read, or None when none exists."""
        ...

    def read_meta(self, generation_id: str) -> AmazonGenerationMetaV1 | None:
        """Return a generation's META item."""
        ...

    def read_page(self, generation_id: str, page: int) -> AmazonPageV1 | None:
        """Return one roster page; page 1 also lives on META."""
        ...

    def read_product(self, generation_id: str, asin: str) -> AmazonProductV1 | None:
        """Return one product's item, or None when the generation doesn't serve it."""
        ...


class AmazonForecastStorePort(AmazonForecastReaderPort, Protocol):
    """Writes generations and moves CURRENT; only the publisher holds it."""

    def put_generation(self, generation: AmazonStoredGeneration) -> None:
        """Write every item with a create-only condition; an identical replay is accepted."""
        ...

    def commit(self, request: AmazonCommitRequest) -> AmazonCurrent:
        """Advance CURRENT conditioned on its version; raise the conflict error if it moved."""
        ...
