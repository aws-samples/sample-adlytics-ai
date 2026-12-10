# SPDX-License-Identifier: MIT-0
"""`DynamoDbAmazonForecastStore` against the deployed demand-forecast table (ADR-165, ADR-158).

What no unit fake can establish: that the real `TransactWriteItems` refuses a CURRENT write whose
version moved and a publish whose META is absent, and that a generation item reads back exactly
as written. A failure here means an older run could move what planners see.

Every key lives under an `ASET#`/`AGEN#` set named from the probe prefix and the test's node ID,
and teardown deletes exactly the items the test wrote, then re-reads to prove none is left. Dev
only, synthetic values.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import boto3
import pytest
from amazon_forecast_support_live import stored_generation_for
from botocore.exceptions import ClientError, NoCredentialsError
from probe_identity import PROBE_PREFIX, pytest_node_id

from adapters.outbound.dynamodb.amazon_forecast_store import (
    CURRENT_SK,
    ITEM_SK,
    META_SK,
    DynamoDbAmazonForecastStore,
    amazon_asin_key,
    amazon_meta_key,
    amazon_page_key,
    amazon_set_key,
)
from ports.outbound.amazon_forecast import (
    AmazonAttempt,
    AmazonCommitRequest,
    AmazonForecastStoreConflictError,
    AmazonOutcome,
)

pytestmark = pytest.mark.integration

ENV_NAME = os.environ.get("ADL_TEST_ENV", "dev")
NOW = datetime(2030, 1, 6, 14, tzinfo=UTC)


@dataclass
class Probe:
    """One test's store, its set and every key it wrote."""

    store: DynamoDbAmazonForecastStore
    table: str
    set_id: str
    written: set[tuple[str, str]] = field(default_factory=set[tuple[str, str]])


@pytest.fixture
def probe(request: pytest.FixtureRequest) -> Iterator[Probe]:
    """Yield the deployed table and a fresh probe set; skip without credentials or a table."""
    if ENV_NAME != "dev":
        pytest.skip("Amazon forecast store probes run only against dev")
    try:
        parameter = boto3.client("ssm").get_parameter(
            Name=f"/adlytics/{ENV_NAME}/data/demand-forecast-table-name"
        )["Parameter"]
    except NoCredentialsError:
        pytest.skip("integration tier needs AWS credentials")
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ParameterNotFound":
            raise
        pytest.skip(f"integration tier needs the deployed {ENV_NAME} forecast table")
    name = str(parameter.get("Value", ""))
    digest = hashlib.sha256(f"{pytest_node_id(request)}:{uuid.uuid4().hex}".encode()).hexdigest()
    found = Probe(DynamoDbAmazonForecastStore(name, 350_000), name, f"{PROBE_PREFIX}-{digest[:12]}")
    yield found
    client = boto3.client("dynamodb")
    for pk, sk in sorted(found.written):
        assert pk.split("#", 1)[1].startswith(PROBE_PREFIX)
        key: Any = {"PK": {"S": pk}, "SK": {"S": sk}}
        try:
            client.delete_item(TableName=name, Key=key, ConditionExpression="attribute_exists(PK)")
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise
    left = [
        key
        for key in found.written
        if "Item"
        in client.get_item(
            TableName=name, Key={"PK": {"S": key[0]}, "SK": {"S": key[1]}}, ConsistentRead=True
        )
    ]
    assert left == []


def test_a_generation_reads_back_and_current_moves_only_from_its_version(probe: Probe) -> None:
    generation = stored_generation_for(probe.set_id)
    gid = generation.meta.generation_id
    probe.written |= {(amazon_meta_key(gid), META_SK), (amazon_set_key(probe.set_id), CURRENT_SK)}
    probe.written |= {(amazon_page_key(gid, page.page), ITEM_SK) for page in generation.pages}
    probe.written |= {(amazon_asin_key(gid, item.asin), ITEM_SK) for item in generation.products}
    probe.store.put_generation(generation)
    probe.store.put_generation(generation)  # an identical replay is accepted
    assert probe.store.read_meta(gid) == generation.meta
    first = generation.products[0]
    assert probe.store.read_product(gid, first.asin) == first
    current = probe.store.commit(
        AmazonCommitRequest(
            set_id=probe.set_id,
            expected_version=None,
            attempt=AmazonAttempt(AmazonOutcome.PUBLISHED, NOW),
            generation=generation.meta,
        )
    )
    assert probe.store.get_current(probe.set_id) == current
    with pytest.raises(AmazonForecastStoreConflictError):
        probe.store.commit(
            AmazonCommitRequest(
                set_id=probe.set_id,
                expected_version=None,
                attempt=AmazonAttempt(AmazonOutcome.NO_OP_SAME_INPUT, NOW),
            )
        )
    after = probe.store.commit(
        AmazonCommitRequest(
            set_id=probe.set_id,
            expected_version=current.version,
            attempt=AmazonAttempt(AmazonOutcome.NO_OP_SAME_INPUT, NOW),
        )
    )
    assert (after.version, after.generation_id) == (current.version + 1, gid)
