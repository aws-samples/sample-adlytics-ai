# SPDX-License-Identifier: MIT-0
"""Attested reads of baked preset artifacts, shared by the page handler and stored-curve reads.

One home for the S6 §2.9 serving gate and the ADR-145 custody chain (pointer -> body and parent
custody, each attested -> the covering index shard -> a sibling's body and custody, each
digest-checked), so the page and the spend-response store (ADR-164) refuse exactly the same
generations and bytes. Every refusal is the existing error the page has always raised.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from adapters.outbound.telemetry.reporting import report_serving_refusal
from domain.operations.execution_graph_release import UngrantedGenerationError
from domain.presentation.absence_copy import SERVING_CHECK_TEXT
from domain.presentation.graph_serving import (
    SERVING_REFUSAL_SETTLE,
    UNGRANTED_GENERATION_REASON,
    RefreshPendingError,
    granted_generation,
    refusal_age_seconds,
)
from domain.presentation.preset_artifacts import (
    PresetArtifactIndexShardIdentity,
    PresetArtifactSiblingDescriptor,
    PresetArtifactSiblingReadRequest,
    covering_index_shard,
    index_shard_descriptors,
    split_parent_custody,
)
from domain.shared_kernel.errors import DomainError, ErrorCode, InvariantError

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Callable
    from datetime import datetime

    from domain.presentation.graph_serving import PageGeneration
    from domain.presentation.preset_artifacts import (
        PresetArtifactBody,
        PresetArtifactChildIdentity,
        PresetArtifactCustodyManifest,
        PresetArtifactPointer,
        PresetArtifactSiblingBody,
        PresetArtifactSiblingCustody,
        PresetArtifactSiblingIndexEntry,
    )
    from ports.outbound.presentation_graph import PresentationGraphReadPort
    from ports.outbound.preset_artifacts import (
        PresetArtifactBodyStorePort,
        PresetArtifactCustodyStorePort,
    )

__all__ = [
    "ARTIFACT_MALFORMED",
    "PRESENTATION_UNAVAILABLE",
    "IndexedSibling",
    "PresetArtifactReaders",
    "attest_preset_body",
    "attest_preset_custody",
    "indexed_descriptor",
    "indexed_sibling",
    "malformed_artifact",
    "parent_index",
    "read_indexed",
    "serving_gate",
]

PRESENTATION_UNAVAILABLE = ErrorCode("PRESENTATION", 2)
ARTIFACT_MALFORMED = ErrorCode("PAGE_CONTEXT", 4)


def malformed_artifact() -> InvariantError:
    """Return the malformed-artifact refusal (ADR-145): never a fallback to other bytes."""
    return InvariantError(
        ARTIFACT_MALFORMED,
        "Persisted durable artifact bytes are malformed.",
        context={"record_kind": "artifact"},
    )


def serving_gate(
    graph: PresentationGraphReadPort | None,
    pointer: PresetArtifactPointer,
    clock: Callable[[], datetime],
) -> PageGeneration | None:
    """S6 §2.9 cases 3 and 4: serve a grant-bearing pointer only if its binding names it.

    A grant-less pointer (case 1) is legacy history: it is served with no read, and this
    returns None. A refusal is the existing not-available error, with its reason in the context:
    `ungranted_generation` (case 3), or `serving_refresh_pending` while the pointer's cohort is
    still open (case 4, D7 Q1 "refresh pending"). Every refusal is counted
    `PresentationServingRefused` with its settle class (ADR-139): the finalizer moves `CURRENT`
    only under an authorizing binding, so a refusal means the write-side invariant broke.
    """
    if pointer.grant_id is None:
        return None
    if graph is None:
        raise RuntimeError("graph serving runtime is unavailable for a grant-bearing pointer.")
    binding = graph.serving_binding(pointer.grant_id)
    try:
        return granted_generation(pointer, binding)
    except UngrantedGenerationError:
        reason = UNGRANTED_GENERATION_REASON
    except RefreshPendingError as pending:
        reason = pending.reason
    age = refusal_age_seconds(pointer, binding, clock())
    report_serving_refusal(reason, past_settle=age >= SERVING_REFUSAL_SETTLE.total_seconds())
    raise DomainError(
        PRESENTATION_UNAVAILABLE,
        SERVING_CHECK_TEXT,
        context={"reason": reason, "refusal_age_seconds": age},
    )


def attest_preset_custody(
    pointer: PresetArtifactPointer, manifest: PresetArtifactCustodyManifest
) -> None:
    """Reject an adapter response whose identity or immutable bytes differ from the pointer."""
    if (
        manifest.page,
        manifest.variant,
        manifest.revision,
        manifest.digest,
    ) != (
        pointer.page,
        pointer.variant,
        pointer.revision,
        pointer.custody_digest,
    ):
        raise malformed_artifact()


def attest_preset_body(pointer: PresetArtifactPointer, body: PresetArtifactBody) -> None:
    """Reject an adapter response whose identity or immutable bytes differ from the pointer."""
    if (
        body.page,
        body.variant,
        body.revision,
        body.digest,
    ) != (
        pointer.page,
        pointer.variant,
        pointer.revision,
        pointer.body_digest,
    ):
        raise malformed_artifact()


def parent_index(
    manifest: PresetArtifactCustodyManifest,
) -> tuple[dict[str, object], tuple[PresetArtifactSiblingIndexEntry, ...]]:
    """Split an attested parent custody into its page header and its sibling index."""
    try:
        return split_parent_custody(manifest)
    except TypeError, ValueError, json.JSONDecodeError:
        raise malformed_artifact() from None


@dataclass(frozen=True, slots=True)
class PresetArtifactReaders:
    """The body and custody stores one attested read uses; None where they aren't composed."""

    bodies: PresetArtifactBodyStorePort | None
    custody: PresetArtifactCustodyStorePort | None


@dataclass(frozen=True, slots=True)
class IndexedSibling:
    """One sibling read through the index: its descriptor, public body and private custody."""

    descriptor: PresetArtifactSiblingDescriptor
    body: PresetArtifactSiblingBody
    custody: PresetArtifactSiblingCustody


def indexed_sibling(  # noqa: PLR0913, PLR0917 -- one pointer-bound, index-bound read
    readers: PresetArtifactReaders,
    pointer: PresetArtifactPointer,
    index: tuple[PresetArtifactSiblingIndexEntry, ...],
    identity: PresetArtifactChildIdentity,
) -> IndexedSibling:
    """Read one sibling through the parent custody's index (ADR-145, the two-level read).

    pointer -> parent custody (attested by the caller) -> the index shard whose range covers the
    identity, digest-checked against the parent's entry -> the identity's descriptor -> its body
    and custody, each digest-checked. An identity no shard covers or lists, an unreadable or
    tampered shard, or a sibling whose bytes don't match is the malformed-artifact refusal,
    never a fallback.
    """
    descriptor = indexed_descriptor(readers, pointer, index, identity)
    if descriptor is None:
        raise malformed_artifact()
    return read_indexed(readers, pointer, identity, descriptor)


def indexed_descriptor(  # noqa: PLR0913, PLR0917 -- one pointer-bound, index-bound lookup
    readers: PresetArtifactReaders,
    pointer: PresetArtifactPointer,
    index: tuple[PresetArtifactSiblingIndexEntry, ...],
    identity: PresetArtifactChildIdentity,
) -> PresetArtifactSiblingDescriptor | None:
    """Find an identity's descriptor in the covering index shard, or None when it isn't listed.

    An unreadable or tampered shard is the malformed-artifact refusal; an identity no shard
    covers or lists is the caller's to refuse.
    """
    custody_store = readers.custody
    position = covering_index_shard(index, identity)
    if custody_store is None:
        raise malformed_artifact()
    if position is None:
        return None
    entry = index[position]
    try:
        shard = custody_store.read_sibling(
            PresetArtifactSiblingReadRequest(
                pointer.page,
                pointer.variant,
                pointer.revision,
                PresetArtifactSiblingDescriptor(
                    PresetArtifactIndexShardIdentity(position), None, entry.digest
                ),
            )
        )
        descriptors = index_shard_descriptors(shard, entry)
    except InvariantError, TypeError, ValueError, json.JSONDecodeError:
        raise malformed_artifact() from None
    return next((item for item in descriptors if item.identity == identity), None)


def read_indexed(  # noqa: PLR0913, PLR0917 -- one pointer-bound read of a listed sibling
    readers: PresetArtifactReaders,
    pointer: PresetArtifactPointer,
    identity: PresetArtifactChildIdentity,
    descriptor: PresetArtifactSiblingDescriptor,
) -> IndexedSibling:
    """Read a listed sibling's body and custody, each checked against its descriptor."""
    bodies, custody_store = readers.bodies, readers.custody
    if bodies is None or custody_store is None:
        raise malformed_artifact()
    request = PresetArtifactSiblingReadRequest(
        pointer.page, pointer.variant, pointer.revision, descriptor
    )
    try:
        public = bodies.read_sibling(request)
        private = custody_store.read_sibling(request)
    except InvariantError:
        raise malformed_artifact() from None
    expected = (pointer.page, pointer.variant, pointer.revision, identity)
    if (
        (public.page, public.variant, public.revision, public.identity) != expected
        or (private.page, private.variant, private.revision, private.identity) != expected
        or public.digest != descriptor.body_digest
        or private.digest != descriptor.custody_digest
    ):
        raise malformed_artifact()
    return IndexedSibling(descriptor, public, private)
