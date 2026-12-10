# SPDX-License-Identifier: MIT-0
"""The Amazon forecast publisher Lambda, run daily by EventBridge Scheduler (ADR-165).

The event is `{"scheduled_time": "<ISO instant>"}` and is only logged: every run publishes from
whatever is CURRENT, and the input digest makes a repeat a no-op, so the next day's run is the
retry. `publish.run_publish` owns the steps; this module composes its ports.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import boto3
from aws_lambda_powertools import Logger

from adapters.config import amazon_forecast_publisher_settings, tracing_settings
from adapters.jobs.amazon_forecast_publisher.publish import (
    AmazonPublishPorts,
    AmazonPublishRequest,
    run_publish,
)
from adapters.jobs.contract_validation.loader import load_contracts
from adapters.jobs.preset_artifact_publisher.retail_source import CanonicalRetailProductHierarchy
from adapters.outbound.amazon_forecast_policy import AMAZON_POLICY_PATH, load_amazon_policy
from adapters.outbound.athena.amazon_forecast_snapshot import (
    AthenaAmazonSnapshotSource,
    AthenaAmazonTarget,
)
from adapters.outbound.commerce_identity import load_commerce_identity_bridge
from adapters.outbound.dynamodb.amazon_forecast_store import DynamoDbAmazonForecastStore
from adapters.outbound.dynamodb.semantic_state import DynamoCurrentPublications
from adapters.outbound.publication_selection import AmazonSnapshotSelector
from adapters.outbound.s3.semantic_storage import S3CanonicalAdapter
from adapters.outbound.source_pack import load_source_packs
from adapters.outbound.telemetry.bootstrap import configure_tracing, flushes_traces
from adapters.outbound.telemetry.reporting import LogSeverity, OperationLog, report_operation
from adapters.outbound.telemetry.tracing import AMAZON_FORECAST_PUBLISH, span, trace_boundary
from domain.forecasting.identity import display_asin
from domain.shared_kernel.values import DateRange

__all__ = ["HierarchyTitles", "handler"]

_LOGGER = Logger(service="amazon-forecast-publisher")
_TRACING = configure_tracing(tracing_settings())


@dataclass(frozen=True, slots=True)
class HierarchyTitles:
    """Titles by display ASIN from the hierarchy effective on the forecast's observed day."""

    hierarchy: CanonicalRetailProductHierarchy

    def titles(self, day: date, pinned: tuple[str, ...]) -> Mapping[str, str | None]:
        """Return each product's title; refuse when the hierarchy moved since it was pinned."""
        found = self.hierarchy.hierarchy(DateRange(day, day))
        if found is None:
            return {}
        if set(found.publication_identities) != set(pinned):
            raise ValueError("SELECTION_MOVED: the product hierarchy changed since it was pinned.")
        return {display_asin(key): identity.title for key, identity in found.by_asin.items()}


def _root() -> Path:
    for candidate in (Path(__file__).resolve(), *Path(__file__).resolve().parents):
        if (candidate / "contracts").is_dir():
            return candidate
    raise FileNotFoundError("the governed contracts directory is not packaged.")


@lru_cache(maxsize=1)
def _ports() -> tuple[AmazonPublishPorts, AmazonPublishRequest]:
    settings = amazon_forecast_publisher_settings()
    root = _root()
    contracts = tuple(contract for _, contract in load_contracts(root))
    packs = load_source_packs(root)
    bridge = load_commerce_identity_bridge(root)
    current = DynamoCurrentPublications(settings.semantic_publications_table)
    policy = load_amazon_policy(root / AMAZON_POLICY_PATH)
    ports = AmazonPublishPorts(
        selection=AmazonSnapshotSelector(current, packs, contracts, bridge),
        source=AthenaAmazonSnapshotSource(
            AthenaAmazonTarget(
                settings.athena_batch_workgroup,
                settings.semantic_v2_current_database,
                boto3.client("athena"),
                boto3.client("s3"),
            )
        ),
        titles=HierarchyTitles(
            CanonicalRetailProductHierarchy(
                current,
                S3CanonicalAdapter(settings.semantic_v2_bucket),
                packs,
                contracts,
                bridge,
                marketplace_key=settings.marketplace_key,
            )
        ),
        store=DynamoDbAmazonForecastStore(
            settings.forecast_table, policy.policy.limits.item_max_bytes
        ),
        now=lambda: datetime.now(UTC),
    )
    return ports, AmazonPublishRequest(settings.marketplace_key, policy)


@trace_boundary(AMAZON_FORECAST_PUBLISH)
@flushes_traces
@_LOGGER.inject_lambda_context
def handler(event: dict[str, Any], context: Any) -> dict[str, object]:  # noqa: ARG001 -- Lambda signature
    """Publish one generation, or record why not; raise on `failed` and `roster_too_large`."""
    ports, request = _ports()
    with span(AMAZON_FORECAST_PUBLISH, operation="publish") as recording:
        result = run_publish(request, ports)
        recording.record(outcome=result.outcome.value, product_count=result.product_count)
    summary: dict[str, object] = {
        "outcome": result.outcome.value,
        "generation_id": result.current.generation_id,
        "version": result.current.version,
        "product_count": result.product_count,
        "scheduled_time": str(event.get("scheduled_time", "")),
    }
    report_operation(
        OperationLog(
            operation="amazon_forecast.publish",
            component="amazon_forecast_publisher",
            phase="publish",
            outcome=result.outcome.value,
            severity=LogSeverity.INFO,
            description="The Amazon forecast publisher finished one run.",
            details=summary,
        ),
        _LOGGER,
    )
    return summary
