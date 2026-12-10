# SPDX-License-Identifier: MIT-0
"""Resolve a contract's dotted source path inside a parsed document.

Its own module so the mapper and the nested-record expansion (`records.py`) share one resolver
without importing each other. `mapping` re-exports both names for its existing callers.
"""

from __future__ import annotations

from typing import cast

__all__ = ["MappingError", "resolve"]


class MappingError(Exception):
    """A contract cannot be applied to the document it was given."""


def _walk(current: object, segment: str) -> object:
    """Follow one path segment, including an indexed one like `marketplaceIds[0]`."""
    if segment.endswith("]") and "[" in segment:
        key, _, raw_index = segment[:-1].partition("[")
        if not isinstance(current, dict):
            return None
        holder = cast("dict[str, object]", current).get(key)
        if not isinstance(holder, list):
            return None
        items = cast("list[object]", holder)
        index = int(raw_index)
        return items[index] if index < len(items) else None
    if isinstance(current, dict):
        return cast("dict[str, object]", current).get(segment)
    return None


def resolve(source: object, path: str) -> object:
    """Read a dotted path out of a parsed document, or None where it does not exist.

    None rather than raising, because absence is a legitimate outcome the contract already
    describes — `orderedRevenue` really is missing under a SOURCING pull.
    """
    current = source
    for segment in path.split("."):
        current = _walk(current, segment)
        if current is None:
            return None
    return current
