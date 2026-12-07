# SPDX-License-Identifier: MIT-0
"""Content-addressed storage for a bake-source pin's reads lists (ADR-164, owner decision D-5).

Each roster row's encoded reads list is one immutable object named by its own digest; the pin
item in the graph table keeps only the key and the digest, so a pin's size no longer grows with
the history or the marketplaces a bake reads. Identical reads share one object.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

__all__ = ["BakeReadsObjectStorePort"]


@runtime_checkable
class BakeReadsObjectStorePort(Protocol):
    """Create-once reads objects, read back by key."""

    def put(self, key: str, body: bytes) -> None:
        """Create `key` with `body`; an existing key holding the same bytes is adopted.

        An existing key holding other bytes is an integrity breach and raises.
        """
        ...

    def get(self, key: str) -> bytes | None:
        """Return the object's bytes, or None when the key doesn't exist."""
        ...
