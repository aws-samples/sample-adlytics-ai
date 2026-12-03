# SPDX-License-Identifier: MIT-0
"""Stored spend-response records read from the Campaigns bake's curve shards (ADR-164).

The read follows the page's own chain exactly (ADR-145): the variant's current pointer, the
serving gate (S6 §2.9), the attested body and its All-channels block, the attested parent
custody's index, then the campaign's curve shard body and custody, each digest-checked. The
shard's custody rows name its entries, so a campaign is found by its canonical key without the
public body ever carrying one. Bytes that don't attest are `malformed`, never a fallback.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from adapters.outbound.preset_artifact_reads import (
    ARTIFACT_MALFORMED,
    PresetArtifactReaders,
    attest_preset_body,
    attest_preset_custody,
    indexed_descriptor,
    malformed_artifact,
    parent_index,
    read_indexed,
    serving_gate,
)
from domain.presentation.campaign_custody import campaign_custody_manifest_from_payload
from domain.presentation.campaign_portfolio import (
    campaign_portfolio_artifact_from_payload,
    campaign_portfolio_artifact_superseded,
    curve_shard_identity,
)
from domain.presentation.preset_artifacts import PresetArtifactPage, PresetArtifactVariant
from domain.saturation.policy import Unavailable
from domain.saturation.readout import BlockStatus
from domain.saturation.store import CurveShardRequest, curve_shard_from_payload, shard_of
from domain.shared_kernel.errors import InvariantError
from ports.outbound.spend_response import (
    StoredCurveRequest,
    StoredCurveResult,
    StoredCurveUnavailable,
)

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Callable
    from datetime import datetime

    from domain.presentation.campaign_spend_response import CampaignSpendResponseBlock
    from domain.presentation.preset_artifacts import PresetArtifactPointer
    from domain.saturation.policy import SpendResponsePolicy
    from ports.outbound.presentation_graph import PresentationGraphReadPort
    from ports.outbound.preset_artifacts import (
        PresetArtifactBodyStorePort,
        PresetArtifactCustodyStorePort,
        PresetArtifactPointerStorePort,
    )

__all__ = ["SpendResponseStore", "SpendResponseStoreDependencies"]

CAMPAIGNS_PAGE = PresetArtifactPage("campaigns")


@dataclass(frozen=True, slots=True)
class SpendResponseStoreDependencies:
    """The preset artifact stores, the serving gate's graph read, the policy and a clock."""

    pointers: PresetArtifactPointerStorePort
    bodies: PresetArtifactBodyStorePort
    custody: PresetArtifactCustodyStorePort
    graph: PresentationGraphReadPort | None
    policy: SpendResponsePolicy
    clock: Callable[[], datetime]


class _Unavailable(Exception):  # noqa: N818 -- a control-flow signal, not an error
    def __init__(self, reason: Unavailable) -> None:
        super().__init__(reason.value)
        self.reason = reason


class SpendResponseStore:
    """`SpendResponseReadPort` over the Campaigns preset artifact stores."""

    def __init__(self, dependencies: SpendResponseStoreDependencies) -> None:
        """Hold the stores one attested read uses."""
        self._dependencies = dependencies
        self._readers = PresetArtifactReaders(dependencies.bodies, dependencies.custody)

    def curve(self, request: StoredCurveRequest) -> StoredCurveResult | StoredCurveUnavailable:
        """Return the campaign's stored record from its variant's current revision."""
        dependencies = self._dependencies
        pointer = dependencies.pointers.current(
            CAMPAIGNS_PAGE, PresetArtifactVariant(request.variant)
        )
        if pointer is None:
            return StoredCurveUnavailable(Unavailable.NOT_BAKED)
        if (
            request.expected_revision is not None
            and pointer.revision.value != request.expected_revision
        ):
            return StoredCurveUnavailable(Unavailable.REVISION_CHANGED)
        serving_gate(dependencies.graph, pointer, dependencies.clock)
        try:
            return self._read(pointer, (request.campaign, request.marketplace))
        except _Unavailable as unavailable:
            return StoredCurveUnavailable(unavailable.reason)
        except InvariantError as error:
            if error.code != ARTIFACT_MALFORMED:
                raise
            return StoredCurveUnavailable(Unavailable.MALFORMED)

    def _block(self, pointer: PresetArtifactPointer) -> tuple[CampaignSpendResponseBlock, str]:
        """Read the attested body's All-channels block and the body's digest."""
        body = self._dependencies.bodies.read(pointer)
        attest_preset_body(pointer, body)
        try:
            payload = json.loads(body.payload_json)
            if campaign_portfolio_artifact_superseded(payload):
                raise _Unavailable(Unavailable.NOT_BAKED)
            block = campaign_portfolio_artifact_from_payload(payload).spend_response
        except TypeError, ValueError, json.JSONDecodeError:
            raise malformed_artifact() from None
        if block is None:
            raise _Unavailable(Unavailable.NOT_BAKED)
        if block.status is BlockStatus.UNAVAILABLE:
            raise _Unavailable(block.unavailable_reason or Unavailable.STORE_UNAVAILABLE)
        if (block.revision, block.variant) != (pointer.revision.value, pointer.variant.value):
            raise malformed_artifact()
        return block, body.digest

    def _read(self, pointer: PresetArtifactPointer, key: tuple[str, str]) -> StoredCurveResult:
        block, body_digest = self._block(pointer)
        custody_store = self._dependencies.custody
        if pointer.custody_digest is None:
            raise malformed_artifact()
        manifest = custody_store.read(pointer)
        attest_preset_custody(pointer, manifest)
        header, index = parent_index(manifest)
        if header.get("body_digest") != body_digest:
            raise malformed_artifact()
        shard = shard_of(key, block.shards)
        identity = curve_shard_identity(shard)
        descriptor = indexed_descriptor(self._readers, pointer, index, identity)
        if descriptor is None:
            raise malformed_artifact()
        sibling = read_indexed(self._readers, pointer, identity, descriptor)
        try:
            rows = campaign_custody_manifest_from_payload(json.loads(sibling.custody.payload_json))
            keys = tuple((row.campaign.value, row.marketplace.value) for row in rows.rows)
            if rows.body_digest != sibling.body.digest:
                raise malformed_artifact()
            if key not in keys:
                raise _Unavailable(Unavailable.NOT_IN_BAKE)
            records = curve_shard_from_payload(
                json.loads(sibling.body.payload_json),
                CurveShardRequest(
                    shard,
                    pointer.revision.value,
                    self._dependencies.policy.fit.significant_digits,
                    keys,
                ),
            )
        except TypeError, ValueError, json.JSONDecodeError:
            raise malformed_artifact() from None
        return StoredCurveResult(records[keys.index(key)], pointer.revision.value, block.freshness)
