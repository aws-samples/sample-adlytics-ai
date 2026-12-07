# SPDX-License-Identifier: MIT-0
"""Bake-source reads objects against real S3 (ADR-164, owner decision D-5).

A pin's reads lists are create-once objects the Baker writes before its pin transaction and every
task reads back; a key that could be overwritten, or a missing key read as empty, would let a task
replay reads other than the pinned ones.
"""

from __future__ import annotations

import gzip
import hashlib

import boto3
import pytest
from probe_identity import PROBE_PREFIX, pytest_node_id

from adapters.outbound.s3.bake_reads import S3BakeReadsObjectStore
from domain.shared_kernel.errors import InvariantError

pytestmark = [pytest.mark.integration, pytest.mark.covers("ADR-164")]


@pytest.fixture(scope="module")
def artifact_bucket(deployed_env: dict[str, str]) -> str:
    """Use the deployed artifact bucket or skip when the store is absent."""
    bucket = deployed_env.get("ADL_PRESET_ARTIFACT_BUCKET")
    if not bucket:
        pytest.skip("integration tier needs a deployed preset artifact bucket")
    return bucket


def test_a_reads_object_is_created_once_replayed_refused_when_different_and_missing_is_none(
    artifact_bucket: str,
    request: pytest.FixtureRequest,
) -> None:
    node_id = pytest_node_id(request)
    key = f"bake-reads/{PROBE_PREFIX}-{hashlib.sha256(node_id.encode()).hexdigest()[:16]}.json.gz"
    body = gzip.compress(b'[["inspect_exact",["fictional"],[]]]', mtime=0)
    store = S3BakeReadsObjectStore(artifact_bucket)
    s3 = boto3.client("s3")
    try:
        assert store.get(key) is None
        store.put(key, body)
        store.put(key, body)  # an identical replay is adopted
        assert store.get(key) == body
        with pytest.raises(InvariantError, match="different bytes"):
            store.put(key, gzip.compress(b"[]", mtime=0))
        assert store.get(key) == body
    finally:
        s3.delete_object(Bucket=artifact_bucket, Key=key)
