# SPDX-License-Identifier: MIT-0
"""The gated power-curve fit: `ln sales = ln a + b ln spend` on usable weeks (ADR-164).

A *span week* is a week of the span; a *usable week* is a span week with spend > 0 and
attributed sales > 0. Each campaign is checked against the withheld reasons in the policy's
order, cheap checks first in the declared order, and the first failure is its reason. The
held-out comparison with constant ROAS runs before any bootstrap. Draws are deterministic: one
`shake_256` call per attempt, no random generator.
"""

from __future__ import annotations

import hashlib
import math
import struct
from array import array
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from functools import cached_property
from typing import TYPE_CHECKING, Final

from domain.saturation.policy import WithheldReason
from domain.saturation.store import (
    CurveEvidence,
    CurveState,
    StoredCurve,
    Withheld,
    rounded_record,
)

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Callable, Sequence

    from domain.saturation.policy import SpendResponsePolicy
    from domain.saturation.store import SpendResponseRecord
    from domain.saturation.weekly import CampaignWeeklySeries, SpendResponseSpan

GATE_STREAM: Final = "gate"
PUBLISH_STREAM: Final = "publish"
SIMULATE_STREAM: Final = "simulate"
MEDIAN: Final = Decimal("0.5")
_POSITION_BYTES: Final = 8
_DEGENERATE: Final = 1e-12
"""A spend variance at most this share of the summed squares is zero variance (float noise)."""
_ONE_DAY: Final = timedelta(days=1)


def quantile(values: Sequence[float], q: Decimal) -> float:
    """Nearest-rank quantile: the sorted value at index `ceil(q x n) - 1`."""
    if not values:
        raise ValueError("a quantile needs at least one value.")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def positions(text: str, count: int) -> tuple[int, ...]:
    """Return the `count` big-endian 64-bit positions of one `shake_256` call over `text`."""
    raw = hashlib.shake_256(text.encode()).digest(_POSITION_BYTES * count)
    return struct.unpack(f">{count}Q", raw)


@dataclass(frozen=True, slots=True)
class DrawSubject:
    """Whose draws these are: the policy seed, the campaign and its span."""

    seed: str
    campaign: str
    span: SpendResponseSpan

    def text(self, stream: str, attempt: int) -> str:
        """Return the hash input `{seed}|{campaign}|{span_start}|{span_end}|{stream}|{attempt}`."""
        span = self.span
        return f"{self.seed}|{self.campaign}|{span.start}|{span.end}|{stream}|{attempt}"

    def positions(self, stream: str, attempt: int, count: int) -> tuple[int, ...]:
        """Return the `count` positions of one attempt of one stream."""
        return positions(self.text(stream, attempt), count)


@dataclass(frozen=True, slots=True)
class PointFit:
    """A least-squares fit of log sales on log spend, and its log residuals in week order."""

    ln_a: float
    b: float
    residuals: tuple[float, ...]


def ols(xs: Sequence[float], ys: Sequence[float]) -> PointFit | None:
    """Fit `y = ln_a + b x`; None when x has zero variance or any result isn't finite."""
    n = len(xs)
    mean_x = math.fsum(xs) / n
    mean_y = math.fsum(ys) / n
    sxx = math.fsum((x - mean_x) ** 2 for x in xs)
    if sxx <= _DEGENERATE * math.fsum(x * x for x in xs):
        return None
    b = math.fsum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / sxx
    ln_a = mean_y - b * mean_x
    residuals = tuple(y - ln_a - b * x for x, y in zip(xs, ys, strict=True))
    if not (math.isfinite(b) and math.isfinite(ln_a) and all(map(math.isfinite, residuals))):
        return None
    return PointFit(ln_a, b, residuals)


@dataclass(frozen=True, slots=True)
class Draws:
    """Valid bootstrap draws of one stream, and each draw's residual-pair positions."""

    ln_a: tuple[float, ...]
    b: tuple[float, ...]
    extra: tuple[tuple[int, ...], ...]


@dataclass(frozen=True, slots=True)
class Stream:
    """One bootstrap stream over a set of weeks; `pairs` residual pairs ride on each attempt."""

    name: str
    xs: tuple[float, ...]
    ys: tuple[float, ...]
    pairs: int


def bootstrap(subject: DrawSubject, stream: Stream, policy: SpendResponsePolicy) -> Draws | None:
    """Resample the stream's weeks until `fit.draws` valid draws, or None past `attempts_max`.

    A resample with zero spend variance or a non-finite slope is invalid, and attempts continue
    over indices 0, 1, ... Positions `0..n-1` (mod n) pick the weeks; `n..n+2k-1` are the raw
    residual-pair positions, reduced by the caller mod its residual count.
    """
    xs, ys, n = stream.xs, stream.ys, len(stream.xs)
    fit = policy.fit
    ln_as: list[float] = []
    bs: list[float] = []
    extras: list[tuple[int, ...]] = []
    for attempt in range(fit.attempts_max):
        drawn = subject.positions(stream.name, attempt, n + 2 * stream.pairs)
        sample_x = [xs[index % n] for index in drawn[:n]]
        sample_y = [ys[index % n] for index in drawn[:n]]
        # Raw sums: the hot loop of every bake, about twice as fast as the centred `ols`.
        sx, sy = sum(sample_x), sum(sample_y)
        sxx = sum(x * x for x in sample_x)
        variance = sxx - sx * sx / n
        if variance <= _DEGENERATE * sxx:
            continue
        b = (sum(x * y for x, y in zip(sample_x, sample_y, strict=True)) - sx * sy / n) / variance
        ln_a = (sy - b * sx) / n
        if not (math.isfinite(b) and math.isfinite(ln_a)):
            continue
        ln_as.append(ln_a)
        bs.append(b)
        extras.append(drawn[n:])
        if len(bs) == fit.draws:
            return Draws(tuple(ln_as), tuple(bs), tuple(extras))
    return None


def _levels(spends: Sequence[float], step: float, per_level: int) -> int:
    bins: dict[int, int] = {}
    for spend in spends:
        level = math.floor(math.log(spend) / step)
        bins[level] = bins.get(level, 0) + 1
    return sum(1 for count in bins.values() if count >= per_level)


class _Evaluation:
    """One campaign's checks, each computed at most once and only when its gate is reached."""

    def __init__(self, series: CampaignWeeklySeries, policy: SpendResponsePolicy) -> None:
        self.series = series
        self.policy = policy
        self.weeks = tuple(zip(series.spend, series.sales, strict=True))
        self.usable = tuple(
            (index, spend, sales)
            for index, (spend, sales) in enumerate(self.weeks)
            if spend > 0 and sales > 0
        )
        self.held = policy.gate.held_out_weeks
        self.step = math.log1p(float(policy.eligibility.level_step))
        self.subject = DrawSubject(policy.fit.seed, series.campaign, series.span)

    def fails(self, reason: WithheldReason) -> bool:
        """Whether the campaign fails one withheld reason's check."""
        checks: dict[WithheldReason, Callable[[], bool]] = {
            WithheldReason.HISTORY_UNAVAILABLE: lambda: not self.series.history_available,
            WithheldReason.NO_ATTRIBUTED_SALES: self._no_attributed_sales,
            WithheldReason.TOO_FEW_SETTLED_WEEKS: self._too_few_weeks,
            WithheldReason.WEEKS_WITHOUT_SALES: lambda: any(
                spend > 0 and sales == 0 for spend, sales in self.weeks
            ),
            WithheldReason.TOO_LITTLE_SPEND_VARIATION: self._too_little_variation,
            WithheldReason.NOT_DELIVERING_RECENTLY: lambda: (
                not self.weeks or self.weeks[-1][0] == 0
            ),
            WithheldReason.NO_BETTER_THAN_STRAIGHT_LINE: self._no_better,
            WithheldReason.RANGE_NOT_RELIABLE: self._range_not_reliable,
        }
        return checks[reason]()

    def _no_attributed_sales(self) -> bool:
        return any(spend > 0 for spend, _ in self.weeks) and not any(
            sales > 0 for _, sales in self.weeks
        )

    def _too_few_weeks(self) -> bool:
        return len(self.usable) < self.policy.eligibility.min_usable_weeks

    def _short(self) -> bool:
        """Too few usable weeks to hold out and fit: only reachable when reasons are reordered."""
        return len(self.usable) < self.held + 2

    @cached_property
    def moved(self) -> tuple[bool, ...]:
        """For each held-out week, whether spend moved a level from the usable week before."""
        usable = self.usable
        return tuple(
            abs(math.log(usable[j][1] / usable[j - 1][1])) >= self.step
            for j in range(len(usable) - self.held, len(usable))
        )

    def _too_little_variation(self) -> bool:
        if self._short():
            return True
        eligibility = self.policy.eligibility
        levels = _levels(
            [spend for _, spend, _ in self.usable], self.step, eligibility.min_weeks_per_level
        )
        return (
            levels < eligibility.min_spend_levels
            or sum(self.moved) < eligibility.min_moved_held_out_weeks
        )

    @cached_property
    def logs(self) -> tuple[tuple[float, ...], tuple[float, ...]]:
        """Log spend and log sales of the usable weeks."""
        return (
            tuple(math.log(spend) for _, spend, _ in self.usable),
            tuple(math.log(sales) for _, _, sales in self.usable),
        )

    @cached_property
    def fit_point(self) -> PointFit | None:
        """The point fit on the fit weeks (every usable week but the held-out ones)."""
        xs, ys = self.logs
        return ols(xs[: -self.held], ys[: -self.held])

    @cached_property
    def publish_point(self) -> PointFit | None:
        """The refit on every usable week."""
        return ols(*self.logs)

    @cached_property
    def gate_draws(self) -> Draws | None:
        """The fit-week bootstrap, with one residual pair per held-out week."""
        xs, ys = self.logs
        stream = Stream(GATE_STREAM, xs[: -self.held], ys[: -self.held], self.held)
        return bootstrap(self.subject, stream, self.policy)

    @cached_property
    def publish_draws(self) -> Draws | None:
        """The refit bootstrap over every usable week."""
        xs, ys = self.logs
        return bootstrap(self.subject, Stream(PUBLISH_STREAM, xs, ys, 0), self.policy)

    def _held_out_mae_fails(self, point: PointFit) -> bool:
        fit_weeks, held = self.usable[: -self.held], self.usable[-self.held :]
        # Every fit week is usable, so its spend sum is positive.
        roas = math.fsum(r for _, _, r in fit_weeks) / math.fsum(s for _, s, _ in fit_weeks)
        line = math.fsum(abs(roas * s - r) for _, s, r in held) / len(held)
        if line == 0:
            return True
        a = math.exp(point.ln_a)
        curve = math.fsum(abs(a * s**point.b - r) for _, s, r in held) / len(held)
        return not math.isfinite(curve) or curve > float(self.policy.gate.mae_ratio_max) * line

    def _b_outside(self, draws: Draws) -> bool:
        gate = self.policy.gate
        return quantile(draws.b, gate.range_low) <= float(gate.b_p10_min) or quantile(
            draws.b, gate.range_high
        ) >= float(gate.b_p90_max)

    def _no_better(self) -> bool:
        if self._short():
            return True
        point = self.fit_point
        if point is None or self.publish_point is None or self._held_out_mae_fails(point):
            return True
        gate, publish = self.gate_draws, self.publish_draws
        return (gate is not None and self._b_outside(gate)) or (
            publish is not None and self._b_outside(publish)
        )

    def _range_not_reliable(self) -> bool:
        if self._short():
            return True
        point, gate = self.fit_point, self.gate_draws
        if point is None or gate is None or self.publish_draws is None:
            return True
        residuals, r = point.residuals, len(point.residuals)
        usable, start = self.usable, len(self.usable) - self.held
        low, high = self.policy.gate.range_low, self.policy.gate.range_high
        hits = moved = 0
        for j, did_move in enumerate(self.moved):
            if not did_move:
                continue
            moved += 1
            (_, s0, r0), (_, s1, r1) = usable[start + j - 1], usable[start + j]
            band = [
                math.exp(ln_a)
                * (
                    s1**b * math.exp(residuals[extra[2 * j] % r])
                    - s0**b * math.exp(residuals[extra[2 * j + 1] % r])
                )
                for ln_a, b, extra in zip(gate.ln_a, gate.b, gate.extra, strict=True)
            ]
            hits += quantile(band, low) <= r1 - r0 <= quantile(band, high)
        return Decimal(hits) < self.policy.gate.min_range_hit_share * moved

    def evidence(self) -> CurveEvidence:
        """Return what the record states about its weeks and spend, unrounded."""
        series, usable = self.series, self.usable
        weeks = self.policy.weeks
        span_spend = math.fsum(series.spend)
        if not usable:
            return CurveEvidence(
                series.campaign,
                series.marketplace,
                series.span,
                series.currency,
                series.span.weeks,
                0,
                None,
                None,
                None,
                None,
                None,
                None,
                span_spend,
            )
        spends = [spend for _, spend, _ in usable]
        low, high = min(spends), max(spends)
        recent = series.spend[-weeks.reference_weeks :]
        reference = min(high, max(low, math.fsum(recent) / len(recent)))
        return CurveEvidence(
            series.campaign,
            series.marketplace,
            series.span,
            series.currency,
            series.span.weeks,
            len(usable),
            series.span.week_start(usable[0][0]),
            series.span.week_start(usable[-1][0] + 1) - _ONE_DAY,
            low,
            high,
            reference,
            math.fsum(r for _, _, r in usable) / math.fsum(spends),
            span_spend,
        )


def fit_campaign(series: CampaignWeeklySeries, policy: SpendResponsePolicy) -> SpendResponseRecord:
    """Return the campaign's rounded stored record: a published curve or its withheld reason."""
    evaluation = _Evaluation(series, policy)
    digits = policy.fit.significant_digits
    for reason in policy.precedence:
        if evaluation.fails(reason):
            return rounded_record(Withheld(evaluation.evidence(), reason), digits)
    point, draws = evaluation.publish_point, evaluation.publish_draws
    if point is None or draws is None:  # pragma: no cover -- every gate above passed
        raise AssertionError("a published curve has a refit and its draws.")
    flattening = quantile(draws.b, policy.gate.range_high) < float(policy.flattening_b_p90_max)
    curve = StoredCurve(
        evaluation.evidence(),
        CurveState.FLATTENING if flattening else CurveState.STILL_RISING,
        point.ln_a,
        point.b,
        array("d", draws.ln_a),
        array("d", draws.b),
        array("d", point.residuals),
    )
    return rounded_record(curve, digits)


def fit_estate(
    series: tuple[CampaignWeeklySeries, ...], policy: SpendResponsePolicy
) -> tuple[SpendResponseRecord, ...]:
    """Fit every campaign once, in the given order."""
    keys = [(item.campaign, item.marketplace) for item in series]
    if len(set(keys)) != len(keys):
        raise ValueError("an estate fits each campaign once.")
    return tuple(fit_campaign(item, policy) for item in series)
