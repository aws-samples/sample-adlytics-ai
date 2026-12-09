# SPDX-License-Identifier: MIT-0
"""Amazon forecast generations and their fenced CURRENT in the forecast table (ADR-165).

Key layout, beside the Chronos keys and never overlapping them (`SET#`/`GEN#`):

| PK | SK |
|---|---|
| `ASET#<set_id>` | `CURRENT` |
| `AGEN#<generation_id>` | `META` |
| `AGEN#<generation_id>#PAGE#<page, 5 digits>` | `ITEM` |
| `AGEN#<generation_id>#ASIN#<asin>` | `ITEM` |

- Every generation item holds its boundary model as a DynamoDB map under `body` and the SHA-256
  of its canonical JSON under `item_sha256`, so a replay is recognised by one attribute. Each is
  written create-only; a key holding other bytes is a conflict, never overwritten (ADR-158).
- CURRENT moves only in `TransactWriteItems`, conditioned on its `version`; a publish also checks
  that the generation's META exists. The writer's IAM mirrors the Chronos publisher's with `A`
  prefixes, so this adapter uses only those actions.
- Item sizes are checked against `item_max_bytes` with the shared byte oracle before any write.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Final, cast

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.config import Config
from botocore.exceptions import ClientError
from pydantic import BaseModel

from adapters.outbound.dynamodb.byte_oracle import Stage1DynamoByteOracle
from domain.forecasting.amazon_boundary import (
    AmazonGenerationMetaV1,
    AmazonPageV1,
    AmazonProductV1,
)
from ports.outbound.amazon_forecast import (
    AmazonAttempt,
    AmazonCommitRequest,
    AmazonCurrent,
    AmazonForecastStoreConflictError,
    AmazonOutcome,
    AmazonStoredGeneration,
)
from ports.outbound.forecast_store import ForecastItemTooLargeError

if TYPE_CHECKING:  # pragma: no cover
    from types_boto3_dynamodb.client import DynamoDBClient
    from types_boto3_dynamodb.type_defs import AttributeValueTypeDef, TransactWriteItemTypeDef

__all__ = [
    "DynamoDbAmazonForecastStore",
    "amazon_asin_key",
    "amazon_meta_key",
    "amazon_page_key",
    "amazon_set_key",
]

PK: Final = "PK"
SK: Final = "SK"
CURRENT_SK: Final = "CURRENT"
META_SK: Final = "META"
ITEM_SK: Final = "ITEM"
BODY: Final = "body"
ITEM_SHA256: Final = "item_sha256"
PAGE_DIGITS: Final = 5
CLIENT_CONFIG: Final = Config(retries={"mode": "adaptive", "max_attempts": 10})
_ORACLE: Final = Stage1DynamoByteOracle()
_SERIALIZER: Final = TypeSerializer()
_DESERIALIZER: Final = TypeDeserializer()

Item = dict[str, "AttributeValueTypeDef"]


def amazon_set_key(set_id: str) -> str:
    """Return the set's partition key."""
    return f"ASET#{set_id}"


def amazon_meta_key(generation_id: str) -> str:
    """Return META's partition key."""
    return f"AGEN#{generation_id}"


def amazon_page_key(generation_id: str, page: int) -> str:
    """Return one page's partition key; the page has at most five digits."""
    if not 1 <= page < 10**PAGE_DIGITS:
        raise ValueError(f"page {page} is outside 1 to {10**PAGE_DIGITS - 1}")
    return f"AGEN#{generation_id}#PAGE#{page:0{PAGE_DIGITS}d}"


def amazon_asin_key(generation_id: str, asin: str) -> str:
    """Return one product item's partition key."""
    return f"AGEN#{generation_id}#ASIN#{asin}"


def _plain(value: object) -> object:
    """Turn a deserialized DynamoDB value back into JSON-shaped Python."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else str(value)
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in cast("dict[object, object]", value).items()}
    if isinstance(value, list):
        return [_plain(item) for item in cast("list[object]", value)]
    return value


def generation_item(pk: str, sk: str, model: BaseModel) -> dict[str, object]:
    """Return one generation item: its keys, its body and the body's SHA-256."""
    body = model.model_dump(mode="json")
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return {
        PK: pk,
        SK: sk,
        BODY: body,
        ITEM_SHA256: hashlib.sha256(canonical.encode()).hexdigest(),
    }


def _current_item(set_id: str, current: AmazonCurrent) -> dict[str, object]:
    attempt = current.last_attempt
    return {
        PK: amazon_set_key(set_id),
        SK: CURRENT_SK,
        "version": current.version,
        "generation_id": current.generation_id,
        "published_at": None if current.published_at is None else _moment(current.published_at),
        "input_digest": current.input_digest,
        "forecast_observed_day": _day(current.forecast_observed_day),
        "sourcing_observed_day": _day(current.sourcing_observed_day),
        "last_attempt": None
        if attempt is None
        else {"outcome": attempt.outcome.value, "at": _moment(attempt.at), "code": attempt.code},
    }


def _moment(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _day(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _read_current(item: Item) -> AmazonCurrent:
    raw = cast("dict[str, Any]", _plain({k: _DESERIALIZER.deserialize(v) for k, v in item.items()}))
    attempt = raw.get("last_attempt")
    published = raw.get("published_at")
    return AmazonCurrent(
        version=int(raw["version"]),
        generation_id=raw.get("generation_id"),
        published_at=None if published is None else datetime.fromisoformat(str(published)),
        input_digest=raw.get("input_digest"),
        forecast_observed_day=_parse_day(raw.get("forecast_observed_day")),
        sourcing_observed_day=_parse_day(raw.get("sourcing_observed_day")),
        last_attempt=None
        if attempt is None
        else AmazonAttempt(
            outcome=AmazonOutcome(str(attempt["outcome"])),
            at=datetime.fromisoformat(str(attempt["at"])),
            code=attempt.get("code"),
        ),
    )


def _parse_day(value: object) -> date | None:
    return None if value is None else date.fromisoformat(str(value))


def _code(error: ClientError) -> str:
    return str(error.response.get("Error", {}).get("Code", ""))


def next_current(request: AmazonCommitRequest, previous: AmazonCurrent | None) -> AmazonCurrent:
    """Return CURRENT after one commit: the new generation, or the old one with a new attempt."""
    version = 1 if previous is None else previous.version + 1
    meta = request.generation
    if meta is not None:
        return AmazonCurrent(
            version=version,
            generation_id=meta.generation_id,
            published_at=datetime.fromisoformat(meta.published_at.replace("Z", "+00:00")),
            input_digest=meta.input_digest,
            forecast_observed_day=request.forecast_observed_day,
            sourcing_observed_day=request.sourcing_observed_day,
            last_attempt=request.attempt,
        )
    return AmazonCurrent(
        version=version,
        generation_id=None if previous is None else previous.generation_id,
        published_at=None if previous is None else previous.published_at,
        input_digest=None if previous is None else previous.input_digest,
        forecast_observed_day=None if previous is None else previous.forecast_observed_day,
        sourcing_observed_day=None if previous is None else previous.sourcing_observed_day,
        last_attempt=request.attempt,
    )


class DynamoDbAmazonForecastStore:
    """`AmazonForecastStorePort` over the forecast table (`PK`, `SK` string keys)."""

    def __init__(
        self, table_name: str, item_max_bytes: int, client: DynamoDBClient | None = None
    ) -> None:
        if not table_name.strip():
            raise ValueError("the forecast table name is required.")
        if item_max_bytes < 1:
            raise ValueError("item_max_bytes is positive.")
        self._table = table_name
        self._item_max_bytes = item_max_bytes
        self._dynamodb = client or boto3.client("dynamodb", config=CLIENT_CONFIG)

    # Writes

    def _wired(self, item: dict[str, object]) -> Item:
        size = _ORACLE.conservative_service_item_bytes(item)
        if size > self._item_max_bytes:
            raise ForecastItemTooLargeError(str(item[PK]), size, self._item_max_bytes)
        return {
            name: cast("AttributeValueTypeDef", _SERIALIZER.serialize(value))
            for name, value in item.items()
        }

    def put_generation(self, generation: AmazonStoredGeneration) -> None:
        """Size every item first, then write each create-only; META last."""
        generation_id = generation.meta.generation_id
        items = [
            *(
                generation_item(amazon_page_key(generation_id, page.page), ITEM_SK, page)
                for page in generation.pages
            ),
            *(
                generation_item(amazon_asin_key(generation_id, product.asin), ITEM_SK, product)
                for product in generation.products
            ),
            generation_item(amazon_meta_key(generation_id), META_SK, generation.meta),
        ]
        for wired in [self._wired(item) for item in items]:
            self._put_once(wired)

    def _put_once(self, item: Item) -> None:
        try:
            self._dynamodb.put_item(
                TableName=self._table,
                Item=item,
                ConditionExpression="attribute_not_exists(#pk)",
                ExpressionAttributeNames={"#pk": PK},
            )
        except ClientError as error:
            if _code(error) != "ConditionalCheckFailedException":
                raise
            key = cast("str", item[PK].get("S"))
            stored = self._get(key, cast("str", item[SK].get("S")))
            if stored is None or stored.get(ITEM_SHA256) != item[ITEM_SHA256]:
                raise AmazonForecastStoreConflictError(f"{key} holds other bytes") from None

    def commit(self, request: AmazonCommitRequest) -> AmazonCurrent:
        """Move CURRENT in one transaction conditioned on the version this run read."""
        previous = self.get_current(request.set_id)
        found = None if previous is None else previous.version
        if found != request.expected_version:
            raise AmazonForecastStoreConflictError(
                f"CURRENT is at version {found}, not {request.expected_version}"
            )
        current = next_current(request, previous)
        wired = self._wired(_current_item(request.set_id, current))
        put: TransactWriteItemTypeDef = (
            {
                "Put": {
                    "TableName": self._table,
                    "Item": wired,
                    "ConditionExpression": "attribute_not_exists(#pk)",
                    "ExpressionAttributeNames": {"#pk": PK},
                }
            }
            if request.expected_version is None
            else {
                "Put": {
                    "TableName": self._table,
                    "Item": wired,
                    "ConditionExpression": "#version = :expected",
                    "ExpressionAttributeNames": {"#version": "version"},
                    "ExpressionAttributeValues": {
                        ":expected": {"N": str(request.expected_version)}
                    },
                }
            }
        )
        actions: list[TransactWriteItemTypeDef] = [put]
        if request.generation is not None:
            actions.append(
                {
                    "ConditionCheck": {
                        "TableName": self._table,
                        "Key": {
                            PK: {"S": amazon_meta_key(request.generation.generation_id)},
                            SK: {"S": META_SK},
                        },
                        "ConditionExpression": "attribute_exists(#pk)",
                        "ExpressionAttributeNames": {"#pk": PK},
                    }
                }
            )
        try:
            self._dynamodb.transact_write_items(TransactItems=actions)
        except ClientError as error:
            if _code(error) == "TransactionCanceledException":
                raise AmazonForecastStoreConflictError("CURRENT moved during the commit") from None
            raise
        return current

    # Reads

    def _get(self, pk: str, sk: str) -> Item | None:
        response = self._dynamodb.get_item(
            TableName=self._table, Key={PK: {"S": pk}, SK: {"S": sk}}, ConsistentRead=True
        )
        return response.get("Item")

    def _body(self, pk: str, sk: str) -> dict[str, Any] | None:
        item = self._get(pk, sk)
        if item is None or BODY not in item:
            return None
        return cast("dict[str, Any]", _plain(_DESERIALIZER.deserialize(item[BODY])))

    def get_current(self, set_id: str) -> AmazonCurrent | None:
        """Return CURRENT with a strongly consistent read."""
        item = self._get(amazon_set_key(set_id), CURRENT_SK)
        return None if item is None else _read_current(item)

    def read_meta(self, generation_id: str) -> AmazonGenerationMetaV1 | None:
        """Return a generation's META."""
        body = self._body(amazon_meta_key(generation_id), META_SK)
        return None if body is None else AmazonGenerationMetaV1.model_validate(body)

    def read_page(self, generation_id: str, page: int) -> AmazonPageV1 | None:
        """Return one stored roster page."""
        body = self._body(amazon_page_key(generation_id, page), ITEM_SK)
        return None if body is None else AmazonPageV1.model_validate(body)

    def read_product(self, generation_id: str, asin: str) -> AmazonProductV1 | None:
        """Return one product's stored item."""
        body = self._body(amazon_asin_key(generation_id, asin), ITEM_SK)
        return None if body is None else AmazonProductV1.model_validate(body)
