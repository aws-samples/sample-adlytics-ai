# SPDX-License-Identifier: MIT-0
"""Read one campaign's stored spend-response record from a Campaigns bake revision (ADR-164).

The page route and the chat tools read the same stored records through this one port, so both
answer from the same draws; nothing is refit or read from Athena at request time.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:  # pragma: no cover
    from domain.saturation.policy import Unavailable
    from domain.saturation.store import SpendResponseRecord
    from domain.shared_kernel.provenance import FreshnessStatus

__all__ = [
    "SpendResponseReadPort",
    "StoredCurveRequest",
    "StoredCurveResult",
    "StoredCurveUnavailable",
]


@dataclass(frozen=True, slots=True)
class StoredCurveRequest:
    """One campaign of one Campaigns variant; `expected_revision` binds the read to a page.

    With an expected revision, a pointer that has moved on is `revision_changed`; chat reads the
    current revision with None.
    """

    campaign: str
    marketplace: str
    variant: str
    expected_revision: str | None = None

    def __post_init__(self) -> None:
        if not self.campaign.strip() or not self.marketplace.strip() or not self.variant.strip():
            raise ValueError("a stored curve read names its campaign, marketplace and variant.")
        if self.expected_revision is not None and not self.expected_revision.strip():
            raise ValueError("an expected revision is nonblank.")


@dataclass(frozen=True, slots=True)
class StoredCurveResult:
    """The campaign's stored record, the revision it was read from and the bake's freshness."""

    record: SpendResponseRecord
    revision: str
    freshness: FreshnessStatus | None


@dataclass(frozen=True, slots=True)
class StoredCurveUnavailable:
    """Why no stored record can be served; its text is the policy's (`unavailable`)."""

    reason: Unavailable


@runtime_checkable
class SpendResponseReadPort(Protocol):
    """Stored spend-response records of the current Campaigns bake, attested end to end."""

    def curve(self, request: StoredCurveRequest) -> StoredCurveResult | StoredCurveUnavailable:
        """Return the campaign's stored record, or why it can't be served.

        A pointer the serving gate refuses raises the page's own not-available error.
        """
        ...
