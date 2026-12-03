# SPDX-License-Identifier: MIT-0
"""In-memory preset artifact stores over one Campaigns publication, read as the S3 adapters do.

Shared by the spend-response store and route tests: every object comes from the bake's own
publication request, so a read sees exactly what the stage writes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from preset_artifact_support import staged_custody, staged_index, staged_pointer

from adapters.outbound.spend_response_store import (
    SpendResponseStore,
    SpendResponseStoreDependencies,
)
from domain.presentation.preset_artifacts import (
    PresetArtifactBody,
    PresetArtifactChildIdentity,
    PresetArtifactCustodyManifest,
    PresetArtifactIndexShardIdentity,
    PresetArtifactPage,
    PresetArtifactPointer,
    PresetArtifactPointerRosterRequest,
    PresetArtifactPointerRosterResult,
    PresetArtifactPublicationRequest,
    PresetArtifactSiblingBody,
    PresetArtifactSiblingCustody,
    PresetArtifactSiblingReadRequest,
    PresetArtifactVariant,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from domain.saturation.policy import SpendResponsePolicy
    from ports.outbound.presentation_graph import PresentationGraphReadPort
    from ports.outbound.preset_artifacts import (
        PresetArtifactBodyStorePort,
        PresetArtifactCustodyStorePort,
        PresetArtifactPointerStorePort,
    )


@dataclass
class PublishedStores:
    """Pointer, body and custody stores over one publication.

    `tamper` rewrites the public bytes of one sibling (its digest no longer matches), and
    `pointer_override` serves the same revision under another pointer, as a grant-bearing one.
    """

    request: PresetArtifactPublicationRequest
    tamper: Callable[[PresetArtifactSiblingBody], PresetArtifactSiblingBody] | None = None
    tamper_identity: PresetArtifactChildIdentity | None = None
    pointer_override: PresetArtifactPointer | None = None
    body_reads: list[PresetArtifactPointer] = field(default_factory=list[PresetArtifactPointer])

    @property
    def pointer(self) -> PresetArtifactPointer:
        return self.pointer_override or staged_pointer(self.request)

    def current(
        self, page: PresetArtifactPage, variant: PresetArtifactVariant
    ) -> PresetArtifactPointer | None:
        pointer = self.pointer
        return pointer if (page, variant) == (pointer.page, pointer.variant) else None

    def roster(
        self, request: PresetArtifactPointerRosterRequest
    ) -> PresetArtifactPointerRosterResult:
        return PresetArtifactPointerRosterResult(
            request, tuple(self.current(request.page, variant) for variant in request.variants)
        )

    def read(self, pointer: PresetArtifactPointer) -> PresetArtifactBody:
        self.body_reads.append(pointer)
        return self.request.body

    def read_sibling(self, request: PresetArtifactSiblingReadRequest) -> PresetArtifactSiblingBody:
        identity = request.descriptor.identity
        body = next(public for public, _ in self.request.siblings if public.identity == identity)
        if self.tamper is not None and identity == self.tamper_identity:
            return self.tamper(body)
        return body


@dataclass
class PublishedCustody:
    """The publication's parent custody, index shards and sibling custody."""

    request: PresetArtifactPublicationRequest

    def read(self, pointer: PresetArtifactPointer) -> PresetArtifactCustodyManifest:
        del pointer
        custody = staged_custody(self.request)
        assert custody is not None
        return custody

    def read_sibling(
        self, request: PresetArtifactSiblingReadRequest
    ) -> PresetArtifactSiblingCustody:
        identity = request.descriptor.identity
        if isinstance(identity, PresetArtifactIndexShardIdentity):
            return staged_index(self.request)[identity.shard_index][0]
        return next(private for _, private in self.request.siblings if private.identity == identity)


def spend_response_store(  # noqa: PLR0913 -- a test builder: stores, policy, clock, graph
    stores: PublishedStores,
    policy: SpendResponsePolicy,
    clock: Callable[[], datetime],
    *,
    graph: PresentationGraphReadPort | None = None,
) -> SpendResponseStore:
    """Return the real store over these in-memory stores (read methods only)."""
    return SpendResponseStore(
        SpendResponseStoreDependencies(
            cast("PresetArtifactPointerStorePort", stores),
            cast("PresetArtifactBodyStorePort", stores),
            cast("PresetArtifactCustodyStorePort", PublishedCustody(stores.request)),
            graph,
            policy,
            clock,
        )
    )
