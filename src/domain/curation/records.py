# SPDX-License-Identifier: MIT-0
"""Expand nested Data Kiosk lines into the records one contract reads (ADR-089 point 5).

Real Data Kiosk JSONL is nested: each line is one view element for one marketplace and query
period, holding `metrics[]`, and a forecast nests one level deeper in
`metrics[].metrics.forecasting[]`. A `jsonl_records` contract names that repeating path as its
`record_path`; every record it maps is one element at the end of that path.

**One function, two callers.** The mapper (`mapping.map_rows`) and the source compiler
(`semantics.source_compiler`) both expand records here, so a mapped row and a compiled source
row are the same record at the same ordinal. Canonical compilation pairs them by position
(`canonical_compiler.compile_canonical_rows`), so two expansions that disagreed would attach one
record's identity to another record's figures.

**Ancestors stay addressable.** A path under the record path resolves against the matching
ancestor (`metrics[].groupByKey.asin` against the `metrics[]` element), and any other path
resolves from the line root (`marketplaceId`, `startDate`).

**One marketplace per delivery.** A landing manifest names exactly one marketplace
(`landing.Manifest.marketplace`), while one Data Kiosk call returns a line per store. A line for
another store is excluded and counted, never loaded under the wrong marketplace.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from domain.curation.paths import MappingError, resolve
from domain.data_contracts.contract import ARRAY_MARKER, SourceFormat

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Mapping

    from domain.data_contracts.contract import DataContract

__all__ = [
    "MARKETPLACE_PATH",
    "RecordElement",
    "RecordElementsRequest",
    "RecordElementsResult",
    "record_elements",
    "resolve_in_record",
]

MARKETPLACE_PATH = "marketplaceId"
"""Where a Data Kiosk line names its store. Every vendor analytics view carries it at the root."""

RECORDS_KEY = "metrics"
"""The array every Data Kiosk view line carries. A line without it is not a view element."""


@dataclass(frozen=True, slots=True)
class RecordElement:
    """One record at the end of a contract's record path, with the chain that holds it.

    `ancestors[0]` is the element of the first array on the path and `ancestors[-1]` is the
    record itself. `line` is the parsed line the record came from, and `line_number` its 1-based
    position among the delivery's non-blank lines.
    """

    line_number: int
    line: Mapping[str, Any]
    ancestors: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True, slots=True)
class RecordElementsRequest:
    """The parsed lines of one delivery, read through one contract, for one marketplace."""

    contract: DataContract
    lines: tuple[Mapping[str, Any], ...]
    marketplace: str


@dataclass(frozen=True, slots=True)
class RecordElementsResult:
    """Every record in delivery order, plus how many lines another store's data filled."""

    elements: tuple[RecordElement, ...]
    excluded_marketplace_lines: int = 0


def _array_segments(path: str) -> tuple[str, ...]:
    """Split a canonical path into the dotted path of each array it passes through.

    `metrics[].metrics.forecasting[].demand.mean` passes through `metrics` and then, inside each
    of its elements, `metrics.forecasting`.
    """
    parts = path.split(ARRAY_MARKER)
    return tuple(part.lstrip(".") for part in parts[:-1])


def _children(holder: object, *, where: str) -> tuple[Mapping[str, Any], ...]:
    """Read one array's object elements; null or empty is a legitimate no-record outcome.

    Any other member refuses the delivery: dropping it would publish the rest as complete.
    """
    if holder is None:
        return ()
    if not isinstance(holder, list):
        raise MappingError(f"{where} is not an array.")
    items = cast("list[object]", holder)
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise MappingError(f"{where}[{index}] is not an object.")
    return tuple(cast("Mapping[str, Any]", item) for item in items)


def _expand(
    line: Mapping[str, Any], segments: tuple[str, ...]
) -> tuple[tuple[Mapping[str, Any], ...], ...]:
    """Return every ancestor chain from a line down the record path, in document order."""
    chains: list[tuple[Mapping[str, Any], ...]] = [()]
    current: list[Mapping[str, Any]] = [line]
    for segment in segments:
        next_chains: list[tuple[Mapping[str, Any], ...]] = []
        next_current: list[Mapping[str, Any]] = []
        for chain, holder in zip(chains, current, strict=True):
            for child in _children(resolve(holder, segment), where=segment):
                next_chains.append((*chain, child))
                next_current.append(child)
        chains, current = next_chains, next_current
    return tuple(chains)


def record_elements(request: RecordElementsRequest) -> RecordElementsResult:
    """Expand a delivery's lines into the records the contract's record path names.

    Raises `MappingError` when the contract isn't `jsonl_records` or a line carries no `metrics`
    key at all: an absent array is a different event from an empty one, and only the second is a
    quiet delivery.
    """
    contract = request.contract
    if contract.source_format is not SourceFormat.JSONL_RECORDS or contract.record_path is None:
        raise MappingError(f"{contract.contract_id} does not read nested Data Kiosk records.")
    segments = _array_segments(contract.record_path)
    elements: list[RecordElement] = []
    excluded = 0
    for number, line in enumerate(request.lines, start=1):
        if RECORDS_KEY not in line:
            raise MappingError(
                f"{contract.contract_id}: line {number} has no `{RECORDS_KEY}` array, so it is "
                "not a Data Kiosk view element."
            )
        if str(line.get(MARKETPLACE_PATH)) != request.marketplace:
            excluded += 1
            continue
        elements.extend(
            RecordElement(line_number=number, line=line, ancestors=chain)
            for chain in _expand(line, segments)
        )
    return RecordElementsResult(elements=tuple(elements), excluded_marketplace_lines=excluded)


def resolve_in_record(element: RecordElement, path: str) -> object:
    """Resolve one source path for one record, or None where it does not exist.

    A path through k arrays resolves its remainder against the k-th ancestor; a path through no
    array resolves from the line root. The contract validates that every array path follows its
    record path, so the depth always names an ancestor that exists.
    """
    depth = len(_array_segments(path))
    if depth == 0:
        return resolve(element.line, path)
    if depth > len(element.ancestors):
        raise MappingError(f"{path} reaches deeper than the record path.")
    remainder = path.rsplit(ARRAY_MARKER, maxsplit=1)[-1].lstrip(".")
    holder = element.ancestors[depth - 1]
    return holder if not remainder else resolve(holder, remainder)
