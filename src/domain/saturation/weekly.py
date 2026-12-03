# SPDX-License-Identifier: MIT-0
"""The fitted span, the weekly fold and the acceptance of the two weekly reads (ADR-164).

The span comes from published coverage before any read, and the read window is exactly the
span, so the selection binds every day of it all-or-none. A span week is a complete settled ISO
week (Monday to Sunday) of the span. Each read folds its daily figures into one `array('d')` of
week sums per campaign: never its rows, and never a Decimal.
"""

from __future__ import annotations

import math
from array import array
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Final, Protocol

from domain.measurement.folds import FOLD_UNDECLARED_CELL
from domain.narrative.shaped_response import UnitKind
from domain.shared_kernel.errors import InvariantError
from domain.shared_kernel.provenance import FreshnessStatus, MeasurementBasis
from domain.shared_kernel.values import DateRange

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Mapping

    from domain.measurement.figures import Figure
    from domain.measurement.folds import FoldResult
    from domain.saturation.policy import SpendResponsePolicy

WEEK_DAYS: Final = 7
ACCEPTED_FRESHNESS: Final = frozenset({FreshnessStatus.FRESH, FreshnessStatus.STALE})
"""`QUARANTINED` must not be answered from; `NEVER_LOADED` has nothing to answer from."""

type CampaignKey = tuple[str, str]
"""`(campaign, marketplace)`: the key every weekly series and stored record carries."""


@dataclass(frozen=True, slots=True)
class SpendResponseSpan:
    """The settled ISO weeks a curve is fitted on: Monday `start` to Sunday `end`."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.start.weekday() != 0 or self.end.weekday() != WEEK_DAYS - 1:
            raise ValueError("a spend-response span runs Monday to Sunday.")
        if self.end < self.start:
            raise ValueError("a spend-response span ends after it starts.")

    @property
    def weeks(self) -> int:
        """How many span weeks it holds."""
        return ((self.end - self.start).days + 1) // WEEK_DAYS

    @property
    def window(self) -> DateRange:
        """The exact read window: every day of the span."""
        return DateRange(self.start, self.end)

    def week_of(self, day: date) -> int | None:
        """Return the span week a day falls in, or None outside the span."""
        if not self.start <= day <= self.end:
            return None
        return (day - self.start).days // WEEK_DAYS

    def week_start(self, index: int) -> date:
        """Return the Monday of span week `index`."""
        return self.start + timedelta(days=WEEK_DAYS * index)

    def readable(self, policy: SpendResponsePolicy) -> bool:
        """Whether the span holds enough weeks to read at all (else no campaign can publish)."""
        return self.weeks >= policy.eligibility.min_usable_weeks


def resolve_span(
    intervals: tuple[DateRange, ...], policy: SpendResponsePolicy, restatement_days: int
) -> SpendResponseSpan | None:
    """Return the latest settled complete weeks of the latest covered interval, or None.

    `intervals` are the page source's published coverage. `restatement_days` is the largest
    restatement window of the contracts the reads use: a week settles once it ends that many
    days before the last data day. None when no complete settled week remains.
    """
    if isinstance(restatement_days, bool) or restatement_days < 0:
        raise ValueError("restatement_days must be a whole number of at least 0.")
    if not intervals:
        return None
    latest = max(intervals, key=lambda interval: (interval.end, interval.start))
    cutoff = latest.end - timedelta(days=restatement_days)
    first_monday = latest.start + timedelta(days=(-latest.start.weekday()) % WEEK_DAYS)
    last_sunday = cutoff - timedelta(days=(cutoff.weekday() + 1) % WEEK_DAYS)
    if last_sunday < first_monday + timedelta(days=WEEK_DAYS - 1):
        return None
    weeks = ((last_sunday - first_monday).days + 1) // WEEK_DAYS
    kept = min(weeks, policy.weeks.max_weeks)
    start = last_sunday - timedelta(days=WEEK_DAYS * kept - 1)
    return SpendResponseSpan(start, last_sunday)


def _dimension(figure: Figure, column: str) -> str | None:
    for name, value in figure.dimensions:
        if name == column:
            return value
    return None


@dataclass(frozen=True, slots=True)
class WeeklySumsValue:
    """A weekly fold's summary: week sums per campaign, and whether every row was at the grain."""

    sums: Mapping[CampaignKey, array[float]]
    grain_matched: bool


class WeeklySums:
    """`(campaign, marketplace) → week sums` over the span, for the campaigns asked about.

    Every record is declared before the first figure (`among`), so the fold never overflows and
    a figure for any other campaign is never kept. A day outside the span is a defect: the read
    is fenced to the span. A row whose dimensions aren't exactly `(day, *key)` marks the read as
    off-grain, which its acceptance refuses. `per_key_slots` is the bound the memory model
    counts per key: `weeks.max_weeks` week sums.
    """

    def __init__(  # noqa: PLR0913 -- the span, the keys asked, the columns and the slot bound
        self,
        span: SpendResponseSpan,
        among: frozenset[CampaignKey],
        *,
        key_columns: tuple[str, str],
        day_column: str,
        per_key_slots: int,
    ) -> None:
        if not among:
            raise ValueError("weekly sums are asked about at least one campaign.")
        if span.weeks > per_key_slots:
            raise ValueError("a span cannot hold more weeks than the declared slots.")
        self._span = span
        self._key_columns = key_columns
        self._day_column = day_column
        self._columns = frozenset((day_column, *key_columns))
        self._per_key_slots = per_key_slots
        self._sums: dict[CampaignKey, array[float]] = {
            key: array("d", bytes(8 * span.weeks)) for key in among
        }
        self._grain_matched = True

    @property
    def max_kept(self) -> int:
        """The declared campaigns."""
        return len(self._sums)

    @property
    def per_key_slots(self) -> int:
        """The week sums the memory model counts per kept campaign."""
        return self._per_key_slots

    @property
    def overflowed(self) -> bool:
        """Never: every kept campaign is declared before the first figure."""
        return False

    def add(self, figure: Figure) -> None:
        """Add the figure to its campaign's week, if that campaign is asked about."""
        names = frozenset(name for name, _ in figure.dimensions)
        if names != self._columns or len(figure.dimensions) != len(self._columns):
            self._grain_matched = False
            return
        day = date.fromisoformat(str(_dimension(figure, self._day_column)))
        week = self._span.week_of(day)
        if week is None:
            raise InvariantError(
                FOLD_UNDECLARED_CELL,
                "A daily figure arrived for a day outside the spend-response span.",
                context={"problem": "the read is fenced to the span"},
            )
        campaign, marketplace = (str(_dimension(figure, c)) for c in self._key_columns)
        sums = self._sums.get((campaign, marketplace))
        if sums is not None:
            sums[week] += float(figure.value)

    def value(self) -> WeeklySumsValue:
        """Return the week sums per campaign."""
        return WeeklySumsValue(self._sums, self._grain_matched)


@dataclass(frozen=True, slots=True)
class CampaignWeeklySeries:
    """One campaign's span-week spend and attributed sales, in span-week order.

    `currency` is the accepted reads' currency, None when nothing was read. `history_available`
    is False when its read was refused or failed acceptance, or a week sum was negative or not
    finite: the campaign is then `history_unavailable`.
    """

    campaign: str
    marketplace: str
    span: SpendResponseSpan
    spend: tuple[float, ...]
    sales: tuple[float, ...]
    currency: str | None = None
    history_available: bool = True

    def __post_init__(self) -> None:
        expected = self.span.weeks if self.history_available else 0
        if len(self.spend) != expected or len(self.sales) != expected:
            raise ValueError("a weekly series holds one spend and one sales sum per span week.")


@dataclass(frozen=True, slots=True)
class WeeklyReads:
    """The two folded reads over exactly the span, for the campaigns of one population."""

    span: SpendResponseSpan
    population: tuple[CampaignKey, ...]
    spend: FoldResult[WeeklySumsValue]
    sales: FoldResult[WeeklySumsValue]


@dataclass(frozen=True, slots=True)
class WeeklyJoin:
    """Every population campaign's series, and what the accepted reads said about themselves.

    `accepted` is False when either read failed acceptance; every series is then unavailable and
    `currency` and `freshness` are None.
    """

    series: tuple[CampaignWeeklySeries, ...]
    accepted: bool
    currency: str | None
    freshness: FreshnessStatus | None


def unavailable_series(
    population: tuple[CampaignKey, ...], span: SpendResponseSpan
) -> tuple[CampaignWeeklySeries, ...]:
    """Every campaign as `history_unavailable`: the read was refused."""
    return tuple(
        CampaignWeeklySeries(campaign, marketplace, span, (), (), history_available=False)
        for campaign, marketplace in population
    )


def unread_series(
    population: tuple[CampaignKey, ...], span: SpendResponseSpan
) -> tuple[CampaignWeeklySeries, ...]:
    """Every campaign with no spend: the span is too short to read, so none has enough weeks."""
    zeros = (0.0,) * span.weeks
    return tuple(
        CampaignWeeklySeries(campaign, marketplace, span, zeros, zeros)
        for campaign, marketplace in population
    )


class GrainChecked(Protocol):
    """A fold summary that says whether every row it saw was at its declared grain."""

    @property
    def grain_matched(self) -> bool:
        """Whether every row was at the declared grain."""
        ...


def accepted_currency[T: GrainChecked](read: FoldResult[T], span: SpendResponseSpan) -> str | None:
    """Return a span read's currency when it passes acceptance, else None.

    Accepted only when untruncated, unsuppressed, ad-attributed, `FRESH` or `STALE`, at the
    declared grain, in one currency, and covering exactly the span with no hole.
    """
    metadata = read.metadata
    units = read.units
    accepted = (
        not read.truncated
        and not metadata.truncated
        and not metadata.suppression.rows_suppressed
        and metadata.measurement_basis == (MeasurementBasis.AD_ATTRIBUTED,)
        and metadata.freshness_status in ACCEPTED_FRESHNESS
        and read.value.grain_matched
        and metadata.actual_coverage_intervals == (span.window,)
        and not metadata.coverage_holes
        and units is not None
        and units.kind is UnitKind.CURRENCY
    )
    return units.currency_code if accepted and units is not None else None


def _finite(values: array[float]) -> bool:
    return all(math.isfinite(value) and value >= 0 for value in values)


def join_weekly(reads: WeeklyReads, policy: SpendResponsePolicy) -> WeeklyJoin:
    """Join the spend and sales week sums per campaign, refusing a read that fails acceptance.

    A read is accepted only when untruncated, unsuppressed, ad-attributed, `FRESH` or `STALE`,
    at the declared grain, in one currency shared by both reads, and covering exactly the span
    with no hole. Otherwise every campaign is `history_unavailable`. A covered day with no row
    adds 0. A negative or non-finite week sum makes that campaign `history_unavailable`.
    """
    span = reads.span
    if span.weeks > policy.weeks.max_weeks:
        raise ValueError("a spend-response span cannot exceed weeks.max_weeks.")
    spend_currency = accepted_currency(reads.spend, span)
    sales_currency = accepted_currency(reads.sales, span)
    if spend_currency is None or spend_currency != sales_currency:
        return WeeklyJoin(unavailable_series(reads.population, span), False, None, None)
    stale = FreshnessStatus.STALE in {
        reads.spend.metadata.freshness_status,
        reads.sales.metadata.freshness_status,
    }
    spend_sums, sales_sums = reads.spend.value.sums, reads.sales.value.sums
    series: list[CampaignWeeklySeries] = []
    for campaign, marketplace in reads.population:
        spend = spend_sums.get((campaign, marketplace))
        sales = sales_sums.get((campaign, marketplace))
        if spend is None or sales is None or not (_finite(spend) and _finite(sales)):
            series.append(
                CampaignWeeklySeries(campaign, marketplace, span, (), (), history_available=False)
            )
            continue
        series.append(
            CampaignWeeklySeries(
                campaign, marketplace, span, tuple(spend), tuple(sales), spend_currency
            )
        )
    freshness = FreshnessStatus.STALE if stale else FreshnessStatus.FRESH
    return WeeklyJoin(tuple(series), True, spend_currency, freshness)
