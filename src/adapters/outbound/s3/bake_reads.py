# SPDX-License-Identifier: MIT-0
"""S3 storage for bake-source reads objects under `bake-reads/` (ADR-164, owner decision D-5).

The objects live in the existing preset artifact bucket. A write is `PutObject` with
`IfNoneMatch="*"`, as preset artifact bodies are, so a key is created once; a 412 means the key
exists, and its bytes are read back and must be identical.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from domain.shared_kernel.errors import DependencyError, ErrorCode, InvariantError
from ports.outbound.bake_reads import BakeReadsObjectStorePort

if TYPE_CHECKING:  # pragma: no cover
    from types_boto3_s3.client import S3Client

__all__ = ["BAKE_READS_PREFIX", "S3BakeReadsObjectStore"]

BAKE_READS_PREFIX = "bake-reads/"
"""The one prefix the Baker may create and read these objects under (its IAM statement's)."""

BAKE_READS_UNREADABLE = ErrorCode("BAKE_READS", 1)
BAKE_READS_UNWRITABLE = ErrorCode("BAKE_READS", 2)
BAKE_READS_CONFLICT = ErrorCode("BAKE_READS", 3)

_MISSING_OBJECT_CODES = frozenset({"NoSuchKey", "404"})
_EXISTS_CODES = frozenset({"PreconditionFailed", "412"})


def _code(error: ClientError) -> str:
    return str(error.response.get("Error", {}).get("Code", ""))


class S3BakeReadsObjectStore(BakeReadsObjectStorePort):
    """Create-once reads objects in the preset artifact bucket."""

    def __init__(self, bucket: str, client: S3Client | None = None) -> None:
        if not bucket.strip():
            raise ValueError("the bake reads bucket cannot be blank.")
        self._bucket = bucket
        self._client = client or boto3.client("s3")

    @staticmethod
    def _checked(key: str) -> str:
        if not key.startswith(BAKE_READS_PREFIX):
            raise ValueError("a bake reads object lives under bake-reads/.")
        return key

    def put(self, key: str, body: bytes) -> None:
        """Create `key` once; adopt an existing key only when it holds exactly `body`."""
        try:
            self._client.put_object(
                Bucket=self._bucket,
                Key=self._checked(key),
                Body=body,
                ContentType="application/gzip",
                IfNoneMatch="*",
            )
        except ClientError as error:
            if _code(error) not in _EXISTS_CODES:
                raise DependencyError(
                    BAKE_READS_UNWRITABLE,
                    "A bake reads object could not be written.",
                    context={"cause": _code(error) or type(error).__name__},
                ) from None
            if self.get(key) != body:
                raise InvariantError(
                    BAKE_READS_CONFLICT,
                    "A bake reads key already holds different bytes.",
                    context={"key": key},
                ) from None
        except BotoCoreError as error:
            raise DependencyError(
                BAKE_READS_UNWRITABLE,
                "A bake reads object could not be written.",
                context={"cause": type(error).__name__},
            ) from None

    def get(self, key: str) -> bytes | None:
        """Return the object's bytes, or None when S3 says the key doesn't exist."""
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=self._checked(key))
            return response["Body"].read()
        except ClientError as error:
            if _code(error) in _MISSING_OBJECT_CODES:
                return None
            raise DependencyError(
                BAKE_READS_UNREADABLE,
                "A bake reads object could not be read.",
                context={"cause": _code(error) or type(error).__name__},
            ) from None
        except BotoCoreError as error:
            raise DependencyError(
                BAKE_READS_UNREADABLE,
                "A bake reads object could not be read.",
                context={"cause": type(error).__name__},
            ) from None
