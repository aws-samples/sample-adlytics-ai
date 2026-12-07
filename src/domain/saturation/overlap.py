# SPDX-License-Identifier: MIT-0
"""Attributed-product overlap groups: which campaigns a move may run between (ADR-164, D-4).

The bake reads attributed sales at `(campaign, product, marketplace)` over exactly the fitted
span and joins two campaigns whenever one attributed product appears for both. A group is a
connected set: campaigns linked directly or through other campaigns share one group, the overlap
cluster of ADR-093 (owner Q5). A move runs only between two campaigns in different groups,
which is positive evidence that their attributed products in the fitted span are disjoint. A read
that fails acceptance gives no group to any campaign, so every move is unverified.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from domain.saturation.weekly import accepted_currency

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Mapping

    from domain.measurement.figures import Figure
    from domain.measurement.folds import FoldResult
    from domain.saturation.store import SpendResponseRecord
    from domain.saturation.weekly import CampaignKey, SpendResponseSpan


@dataclass(frozen=True, slots=True)
class OverlapGroupsValue:
    """Each asked campaign's overlap group, and whether every row was at the grain."""

    groups: Mapping[CampaignKey, int]
    grain_matched: bool


class AttributedProductOverlap:
    """`(campaign, marketplace) → overlap group`, joined over shared attributed products.

    Every row with a figure counts, a zero included, so a product appearing for two campaigns
    always joins them. `max_kept` bounds the distinct `(product, marketplace)` pairs held; past
    it the fold overflows and its read is refused. A row for a campaign not asked about is
    ignored, and a row not exactly at `(campaign, marketplace, product)` marks the read off-grain.
    """

    def __init__(  # noqa: PLR0913 -- the keys asked, the columns and the bound
        self,
        among: frozenset[CampaignKey],
        *,
        key_columns: tuple[str, str],
        product_column: str,
        max_kept: int,
    ) -> None:
        if not among:
            raise ValueError("overlap groups are asked about at least one campaign.")
        if isinstance(max_kept, bool) or max_kept < 1:
            raise ValueError("an overlap fold keeps at least one product.")
        self._keys = tuple(sorted(among))
        self._index = {key: position for position, key in enumerate(self._keys)}
        self._parent = list(range(len(self._keys)))
        self._owner: dict[tuple[str, str], int] = {}
        self._key_columns = key_columns
        self._product_column = product_column
        self._columns = frozenset((*key_columns, product_column))
        self._max_kept = max_kept
        self._overflowed = False
        self._grain_matched = True

    @property
    def max_kept(self) -> int:
        """The most distinct `(product, marketplace)` pairs held."""
        return self._max_kept

    @property
    def overflowed(self) -> bool:
        """Whether a product past `max_kept` was refused."""
        return self._overflowed

    def _root(self, position: int) -> int:
        parent = self._parent
        while parent[position] != position:
            parent[position] = parent[parent[position]]
            position = parent[position]
        return position

    def add(self, figure: Figure) -> None:
        """Join the figure's campaign with every campaign seen for the same product."""
        dimensions = dict(figure.dimensions)
        if frozenset(dimensions) != self._columns or len(figure.dimensions) != len(self._columns):
            self._grain_matched = False
            return
        campaign, marketplace = (dimensions[column] for column in self._key_columns)
        position = self._index.get((campaign, marketplace))
        if position is None:
            return
        product = (dimensions[self._product_column], marketplace)
        owner = self._owner.get(product)
        if owner is None:
            if len(self._owner) >= self._max_kept:
                self._overflowed = True
                return
            self._owner[product] = position
            return
        first, second = self._root(owner), self._root(position)
        if first != second:
            self._parent[max(first, second)] = min(first, second)

    def value(self) -> OverlapGroupsValue:
        """Return each campaign's group: the key order position of its group's first campaign."""
        return OverlapGroupsValue(
            {key: self._root(position) for key, position in self._index.items()},
            self._grain_matched,
        )


def overlap_groups(
    read: FoldResult[OverlapGroupsValue], span: SpendResponseSpan
) -> Mapping[CampaignKey, int] | None:
    """Return the groups when the read passes the weekly reads' acceptance, else None."""
    return read.value.groups if accepted_currency(read, span) is not None else None


def with_overlap_groups(
    records: tuple[SpendResponseRecord, ...], groups: Mapping[CampaignKey, int] | None
) -> tuple[SpendResponseRecord, ...]:
    """Return the records with their overlap group; None, or a campaign not read, has none."""
    if groups is None:
        return records
    return tuple(
        replace(record, evidence=replace(record.evidence, overlap_group=groups.get(key)))
        for record in records
        for key in (record.evidence.key,)
    )
