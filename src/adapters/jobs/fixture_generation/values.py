# SPDX-License-Identifier: MIT-0
"""The dev seed's value functions: pure functions of the declared shape (ADR-086, design §3.2-§3.3).

Every value is a function of the catalog's declarations and its seed, through a SHA-256 draw keyed
by what it draws (entity, catalog field, period, measure). There is no RNG object, no global
state and no clock. Nothing reads `first_day` or `last_day`: every position is relative to
`shape_anchor`, and only the dated events read `event_anchor` (through their resolved dates), so
a longer span adds days without changing an earlier one.

Every computation runs under `decimal.localcontext(prec=28)`; "quantize" is `ROUND_HALF_EVEN` to
four places, "round" is `to_integral_value(ROUND_HALF_EVEN)` and "floor" is `ROUND_FLOOR`.
"""

from __future__ import annotations

import decimal
import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_FLOOR, ROUND_HALF_EVEN, Decimal

from adapters.jobs.fixture_generation.shape import (
    SATURATING,
    BudgetShift,
    CampaignDay,
    CatalogShape,
    OrderedShippedDivergence,
    Pause,
    PriceShift,
    Promotion,
    ReturnRateShift,
    ShapeError,
)

FOUR_PLACES = Decimal("0.0001")
_TWO64 = Decimal(2**64)
_CURVE_BASE = Decimal(1200)
_HALO = Decimal("1.25")
_NEW_TO_BRAND = Decimal("0.50")
_RETAIL_PURCHASED = Decimal("1.80")
_CLICK_JITTER = Decimal("0.06")
_ORDER_VALUE_JITTER = Decimal("0.04")
_CPC_JITTER = Decimal("0.02")
_VIEWABLE_JITTER = Decimal("0.03")
_FREQUENCY_JITTER = Decimal("0.04")
_RPU_DRIFT = Decimal("0.01")


def unit(seed: str, *parts: object) -> Decimal:
    """Return a declared value in [0, 1): SHA-256 of the seed and the parts, first 8 bytes."""
    texts = (seed, *map(str, parts))
    if any("|" in text for text in texts):
        # The join must be injective, or two distinct tuples could share a draw (R6-12).
        raise ShapeError(f"hash input part contains '|': {texts!r}")
    digest = hashlib.sha256("|".join(texts).encode()).digest()
    return Decimal(int.from_bytes(digest[:8], "big")) / _TWO64


def band(seed: str, low: Decimal, high: Decimal, entity_key: str, field_path: str) -> Decimal:  # noqa: PLR0913, PLR0917 -- the design §3.2 signature
    """Return a per-entity constant: one independent draw per (entity, catalog field)."""
    return low + (high - low) * unit(seed, entity_key, field_path)


def jitter(seed: str, amplitude: Decimal, entity_key: str, period: str, measure: str) -> Decimal:  # noqa: PLR0913, PLR0917 -- the design §3.2 signature
    """Return symmetric multiplicative noise: 1 + amplitude x (2u - 1)."""
    return 1 + amplitude * (2 * unit(seed, entity_key, period, measure) - 1)


def isoweek(on: date) -> str:
    """Return the ISO week of `on`, for weekly drift: '2026-W40'. Never the weekday."""
    year, week, _ = on.isocalendar()
    return f"{year}-W{week:02d}"


def quantize(value: Decimal) -> Decimal:
    """Quantize to four places, half-even."""
    return value.quantize(FOUR_PLACES, rounding=ROUND_HALF_EVEN)


def rounded(value: Decimal) -> int:
    """Round to an integer, half-even."""
    return int(value.to_integral_value(rounding=ROUND_HALF_EVEN))


def floored(value: Decimal) -> int:
    """Round down to an integer."""
    return int(value.to_integral_value(rounding=ROUND_FLOOR))


def _context() -> decimal.Context:
    return decimal.Context(prec=28, rounding=ROUND_HALF_EVEN)


def largest_remainder(total: int, weights: Sequence[Decimal]) -> tuple[int, ...]:
    """Split a non-negative integer over positive-sum weights: floors, then +1 by remainder.

    The units left after the floors go to the largest fractions, ties to the lower index, so the
    parts always sum to `total`.
    """
    with decimal.localcontext(_context()):
        weight = sum(weights, Decimal(0))
        exact = [total * item / weight for item in weights]
        parts = [floored(item) for item in exact]
        order = sorted(range(len(exact)), key=lambda index: (-(exact[index] - parts[index]), index))
        for index in order[: total - sum(parts)]:
            parts[index] += 1
        return tuple(parts)


def split_part(value: Decimal | int, parts: tuple[int, ...], slot: int) -> Decimal | int:
    """Return slot `slot`'s share of a campaign-day measure split by `parts` (dev seeding §2).

    An integer splits as is; a Decimal splits in units of its own exponent and keeps it; a zero
    value is unchanged. Every slot's shares sum to `value`.
    """
    weights = [Decimal(part) for part in parts]
    if isinstance(value, int):
        return largest_remainder(value, weights)[slot] if value else 0
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int):
        raise ShapeError(f"cannot split the non-finite value {value}.")
    quantum = Decimal(1).scaleb(exponent)
    units = int(value.scaleb(-exponent))
    if units == 0:
        return value
    return (Decimal(largest_remainder(units, weights)[slot]) * quantum).quantize(quantum)


@dataclass(frozen=True, slots=True)
class CampaignDayValues:
    """One campaign-day's generated measures, all zero on a zero-delivery day."""

    delivering: bool
    trend: Decimal
    traffic: int
    clicks: int
    purchases: int
    revenue: Decimal
    spend: Decimal
    measurable: int
    viewable: int
    viewable_estimated: int
    reach: int
    distinct_users: int


@dataclass(frozen=True, slots=True)
class ProductDayValues:
    """One product-day's final Vendor report values, net of returns."""

    units_shipped: int
    returns: int
    units_ordered: int
    revenue_per_unit: Decimal
    cost_per_unit: Decimal
    shipped_revenue: Decimal
    shipped_cogs: Decimal
    ordered_revenue: Decimal
    glance_views: int


@dataclass(slots=True)
class ShapeValues:
    """The value functions over one declared shape, with per-(entity, day) memoization."""

    shape: CatalogShape
    visible_campaigns: frozenset[str]
    forecast_shapes: dict[str, str] = field(default_factory=dict[str, str])
    """Each product's demand-forecast shape (K-4); a product absent here is `regular`."""
    campaign_scenarios: dict[str, str] = field(default_factory=dict[str, str])
    """Each visible campaign's scenario, which the budget plan's demand reads."""
    family_children: dict[str, tuple[tuple[str, str], ...]] = field(
        default_factory=dict[str, tuple[tuple[str, str], ...]]
    )
    """Each campaign's attributed products: its family's (ASIN, scenario) pairs in catalog order."""
    _campaign_cache: dict[tuple[str, str, date], CampaignDayValues] = field(
        default_factory=dict[tuple[str, str, date], CampaignDayValues]
    )
    _units_cache: dict[tuple[str, str, date], int] = field(
        default_factory=dict[tuple[str, str, date], int]
    )
    _product_cache: dict[tuple[str, str, date], ProductDayValues] = field(
        default_factory=dict[tuple[str, str, date], ProductDayValues]
    )
    _plan_cache: dict[str, dict[int, Decimal]] = field(
        default_factory=dict[str, dict[int, Decimal]]
    )
    _demand_cache: dict[tuple[str, str], Decimal] = field(
        default_factory=dict[tuple[str, str], Decimal]
    )
    _parts_cache: dict[tuple[str, date], tuple[int, ...]] = field(
        default_factory=dict[tuple[str, date], tuple[int, ...]]
    )

    # --- shared positions and seasonality -------------------------------------------------

    @property
    def story_span(self) -> int:
        """S = story_days - 1."""
        return self.shape.story_days - 1

    def position(self, on: date) -> int:
        """Return a(t): days from the shape anchor, negative in the past."""
        return (on - self.shape.shape_anchor).days

    def story(self, on: date) -> int:
        """Return u(t): 0 before the story window, counting up through it, S from the anchor on."""
        return min(max(self.position(on) + self.story_span, 0), self.story_span)

    def _band(self, pair: tuple[Decimal, Decimal], entity: str, path: str) -> Decimal:
        return band(self.shape.seed, pair[0], pair[1], entity, path)

    def _jitter(self, amplitude: Decimal, entity: str, period: str, measure: str) -> Decimal:  # noqa: PLR0913, PLR0917 -- the design §3.2 signature
        return jitter(self.shape.seed, amplitude, entity, period, measure)

    def weekday_factor(self, entity: str, on: date) -> Decimal:
        """Return wk(e, t) = 1 + amp_e x (weekday_factors[t.weekday()] - 1)."""
        with decimal.localcontext(_context()):
            amplitude = self._band(
                (self.shape.weekday_amplitude.low, self.shape.weekday_amplitude.high),
                entity,
                "weekday_amplitude",
            )
            return 1 + amplitude * (self.shape.weekday_factors[on.weekday()] - 1)

    def month_curve(self, on: date) -> Decimal:
        """Return m(t): month_factors interpolated linearly between the 15th of each month."""
        with decimal.localcontext(_context()):
            if on.day >= 15:  # noqa: PLR2004 -- the declared knot day
                start = on.replace(day=15)
            else:
                start = (on.replace(day=1) - timedelta(days=1)).replace(day=15)
            end = (start.replace(day=1) + timedelta(days=32)).replace(day=15)
            low = self.shape.month_factors[start.month - 1]
            high = self.shape.month_factors[end.month - 1]
            return low + (high - low) * Decimal((on - start).days) / Decimal((end - start).days)

    def month_factor(self, entity: str, on: date) -> Decimal:
        """Return mo(e, t) = 1 + mamp_e x (m(t) - 1)."""
        with decimal.localcontext(_context()):
            amplitude = self._band(
                (self.shape.month_amplitude.low, self.shape.month_amplitude.high),
                entity,
                "month_amplitude",
            )
            return 1 + amplitude * (self.month_curve(on) - 1)

    # --- campaigns -------------------------------------------------------------------------

    def _spread(self, campaign: str, name: str) -> Decimal:
        pair = getattr(self.shape.campaign_spread, name)
        return self._band((pair.low, pair.high), campaign, f"campaign_spread.{name}")

    def spike_centre(self, campaign: str) -> date:
        """Return the spike centre, shape_anchor - S + 30 + floor(22 x u(c, 'spike_centre'))."""
        with decimal.localcontext(_context()):
            draw = floored(22 * unit(self.shape.seed, campaign, "spike_centre"))
        return self.shape.shape_anchor - timedelta(days=self.story_span - 30 - draw)

    def curve(self, campaign: str, scenario: str, on: date) -> Decimal:
        """Return the scenario's story curve, normalized to 1 before the story window."""
        position = Decimal(self.story(on))
        if scenario in {"growth_ramp", "stable_growth", "coverage_gap"}:
            return (_CURVE_BASE + 55 * position) / _CURVE_BASE
        if scenario == "sustained_decline":
            return (Decimal(3400) - 45 * position) / Decimal(3400)
        if scenario == "spike_and_fade":
            distance = abs((on - self.spike_centre(campaign)).days)
            return (_CURVE_BASE + max(Decimal(0), Decimal(2400) - distance * 180)) / _CURVE_BASE
        return Decimal(1)

    def trend(self, campaign: str, scenario: str, on: date) -> Decimal:
        """Return long_run x curve x (1 + slope_c x u / S)."""
        with decimal.localcontext(_context()):
            growth = self._spread(campaign, "annual_growth_pct") / 100
            slope = self._spread(campaign, "slope_pct") / 100
            long_run = 1 + growth * Decimal(self.position(on)) / Decimal(365)
            story = Decimal(self.story(on)) / Decimal(self.story_span)
            return long_run * self.curve(campaign, scenario, on) * (1 + slope * story)

    def conversion_shape(self, scenario: str, on: date) -> Decimal:
        """Return s0 + (s1 - s0) x u / S for the scenario; zero-conversion has none."""
        pair = self.shape.conversion_shape[scenario]
        story = Decimal(self.story(on)) / Decimal(self.story_span)
        return pair.low + (pair.high - pair.low) * story

    # --- the spend response (ADR-164) -------------------------------------------------------

    def week_offset(self, on: date) -> int:
        """Return k(t): ISO weeks from the Monday of shape_anchor to the Monday of `on`."""
        anchor = self.shape.shape_anchor - timedelta(days=self.shape.shape_anchor.weekday())
        return ((on - timedelta(days=on.weekday())) - anchor).days // 7

    def steady_week(self, week: int) -> bool:
        """Whether plan week `week` holds at 1: its Thursday falls in a steady month."""
        plan = self.shape.saturation.budget_plan
        anchor = self.shape.shape_anchor - timedelta(days=self.shape.shape_anchor.weekday())
        return plan is not None and (
            (anchor + timedelta(days=7 * week + 3)).month in plan.steady_months
        )

    def plan_level(self, campaign: str, week: int) -> Decimal:
        """Return the budget plan's level for `campaign` in plan week `week` (dev seeding §2).

        From the last plan week back: steps of a drawn length move by a drawn factor, up and
        down in turn from a drawn direction, each week with its noise; normalised to mean 1
        over the weeks that aren't steady, and 1 on a steady week.
        """
        cached = self._plan_cache.get(campaign)
        if cached is None:
            cached = self._plan(campaign)
            self._plan_cache[campaign] = cached
        return cached[week]

    def _plan(self, campaign: str) -> dict[int, Decimal]:
        plan = self.shape.saturation.budget_plan
        if plan is None:
            raise ShapeError("saturation.budget_plan is not declared.")
        first, last = plan.weeks
        shortest, longest = plan.step_weeks
        with decimal.localcontext(_context()):
            low, high = (size.ln() for size in plan.step_size)
            direction = unit(plan.seed, campaign, "saturation.budget_plan.direction")
            sign = 1 if direction < Decimal("0.5") else -1
            raw: dict[int, Decimal] = {}
            week, step = last, 0
            while week >= first:
                length = shortest + int(
                    (longest - shortest + 1)
                    * unit(plan.seed, campaign, "saturation.budget_plan.step_weeks", step)
                )
                level = (
                    sign
                    * (
                        low
                        + (high - low)
                        * unit(plan.seed, campaign, "saturation.budget_plan.step_size", step)
                    )
                ).exp()
                for item in range(week, max(week - length, first - 1), -1):
                    noise = unit(plan.seed, campaign, "saturation.budget_plan.weekly_noise", item)
                    raw[item] = level * (1 + plan.weekly_noise * (2 * noise - 1))
                week -= length
                step += 1
                sign = -sign
            moving = [level for item, level in raw.items() if not self.steady_week(item)]
            mean = sum(moving, Decimal(0)) / len(moving)
            return {
                item: Decimal(1) if self.steady_week(item) else level / mean
                for item, level in raw.items()
            }

    def demand(self, campaign: str, on: date) -> Decimal:
        """Return D(c, t) = trend x month factor: what the campaign's traffic would follow."""
        with decimal.localcontext(_context()):
            scenario = self.campaign_scenarios[campaign]
            return self.trend(campaign, scenario, on) * self.month_factor(campaign, on)

    def _plan_days(self) -> list[date]:
        plan = self.shape.saturation.budget_plan
        if plan is None:
            return []
        anchor = self.shape.shape_anchor - timedelta(days=self.shape.shape_anchor.weekday())
        first = anchor + timedelta(days=7 * plan.weeks[0])
        return [first + timedelta(days=i) for i in range(7 * (plan.weeks[1] - plan.weeks[0] + 1))]

    def _mean_demand(self, campaign: str, *, pre_story: bool) -> Decimal:
        """Mean D(c, t) over the plan days, or over those before the story window."""
        key = (campaign, "pre_story" if pre_story else "plan")
        cached = self._demand_cache.get(key)
        if cached is None:
            days = [day for day in self._plan_days() if not pre_story or self.story(day) == 0]
            with decimal.localcontext(_context()):
                cached = sum((self.demand(campaign, day) for day in days), Decimal(0)) / len(days)
            self._demand_cache[key] = cached
        return cached

    def saturation_step(self, campaign: str, on: date) -> Decimal:
        """Return the declared spend step on `on`; 1 for a campaign `saturation` doesn't list.

        Inside the plan weeks a planted campaign's step is plan x mean demand / demand, so its
        spend follows the plan; a steady-spend campaign's is pre-story mean demand / demand
        before the story window. Outside them a `saturating` campaign keeps its step cycle:
        block = floor(ISO weeks from the Monday of shape_anchor / step_weeks) mod steps.
        """
        saturation = self.shape.saturation
        if campaign not in self.visible_campaigns:
            return Decimal(1)
        week = self.week_offset(on)
        plan = saturation.budget_plan
        if plan is not None and plan.weeks[0] <= week <= plan.weeks[1]:
            return self._plan_step(campaign, on, week)
        if (
            campaign in saturation.elasticity
            and self.campaign_scenarios.get(campaign) == SATURATING
        ):
            block = week // saturation.step_weeks
            return saturation.spend_steps[block % len(saturation.spend_steps)]
        return Decimal(1)

    def _plan_step(self, campaign: str, on: date, week: int) -> Decimal:
        """Return the step on a plan day: planted spend follows the plan, steady spend holds."""
        saturation = self.shape.saturation
        with decimal.localcontext(_context()):
            if campaign in saturation.steady_spend and self.story(on) == 0:
                return self._mean_demand(campaign, pre_story=True) / self.demand(campaign, on)
            if campaign in saturation.elasticity:
                return (
                    self.plan_level(campaign, week)
                    * self._mean_demand(campaign, pre_story=False)
                    / self.demand(campaign, on)
                )
        return Decimal(1)

    def _saturation_rate(self, campaign: str, step: Decimal) -> Decimal:
        """Return step ** (b - 1), so a listed campaign's sales follow step ** b."""
        elasticity = self.shape.saturation.elasticity.get(campaign)
        return Decimal(1) if elasticity is None else step ** (elasticity - 1)

    def delivering(self, campaign: str, on: date) -> bool:
        """Whether the campaign delivers on `on`: not before the launch, not on a pause day.

        A pause is a declared pause event or the campaign's `saturation.pauses` week.
        """
        if campaign not in self.visible_campaigns:
            return True
        if campaign == self.shape.launch.campaign and on < self.shape.launch.first_delivery:
            return False
        paused = self.shape.saturation.pauses.get(campaign)
        if paused is not None and self.week_offset(on) == paused:
            return False
        return not any(
            isinstance(event, Pause)
            and event.campaign == campaign
            and event.first <= on <= event.last
            for event in self.shape.events
        )

    def attributed_parts(self, campaign: str, scenario: str, on: date) -> tuple[int, ...]:
        """Return one campaign-day's attributed purchases split over its family's children.

        In proportion to each child's Vendor ordered revenue that day (largest remainder), so
        a product's attributed sales follow its own sales (owner decision 4). A day with no
        purchases gives its one row to the child with the most ordered revenue.
        """
        key = (campaign, on)
        cached = self._parts_cache.get(key)
        if cached is None:
            children = self.family_children[campaign]
            weights = [
                max(Decimal(0), self.product_day(asin, product_scenario, on).ordered_revenue)
                for asin, product_scenario in children
            ]
            purchases = self.campaign_day(campaign, scenario, on).purchases
            if purchases == 0:
                top = max(range(len(weights)), key=lambda index: (weights[index], -index))
                cached = tuple(1 if index == top else 0 for index in range(len(weights)))
            elif sum(weights, Decimal(0)) == 0:
                raise ShapeError(
                    f"{campaign} {on}: its family's children have no ordered revenue to split "
                    f"{purchases} purchases over."
                )
            else:
                cached = largest_remainder(purchases, weights)
            self._parts_cache[key] = cached
        return cached

    def event_factor(self, campaign: str, on: date) -> Decimal:
        """Return the traffic multiplier of every promotion and budget shift on this day."""
        factor = Decimal(1)
        if campaign not in self.visible_campaigns:
            return factor
        for event in self.shape.events:
            if isinstance(event, Promotion) and campaign in event.campaigns:
                if event.first <= on <= event.last:
                    factor *= 1 + event.lift_pct / 100
            elif isinstance(event, BudgetShift) and on >= event.on:
                if campaign == event.down:
                    factor *= 1 - event.shift_pct / 100
                elif campaign == event.up:
                    factor *= 1 + event.shift_pct / 100
        return factor

    def campaign_day(self, campaign: str, scenario: str, on: date) -> CampaignDayValues:
        """Return one campaign-day's measures (design §3.3 campaign measures)."""
        key = (campaign, scenario, on)
        cached = self._campaign_cache.get(key)
        if cached is None:
            cached = self._campaign_day(campaign, scenario, on)
            self._campaign_cache[key] = cached
        return cached

    def _campaign_day(self, campaign: str, scenario: str, on: date) -> CampaignDayValues:
        with decimal.localcontext(_context()):
            trend = self.trend(campaign, scenario, on)
            if not self.delivering(campaign, on):
                return CampaignDayValues(
                    False, trend, 0, 0, 0, Decimal(0), Decimal(0), 0, 0, 0, 0, 0
                )
            day = on.isoformat()
            step = self.saturation_step(campaign, on)
            level = self._spread(campaign, "level_pct") / 100
            volatility = self._spread(campaign, "volatility_pct") / 100
            traffic = max(
                0,
                rounded(
                    self.shape.traffic_base
                    * level
                    * trend
                    * self.weekday_factor(campaign, on)
                    * self.month_factor(campaign, on)
                    * self._jitter(volatility, campaign, day, "traffic")
                    * self.event_factor(campaign, on)
                    * step
                ),
            )
            ctr = self._spread(campaign, "ctr_pct") / 100
            clicks = min(
                traffic,
                floored(traffic * ctr * self._jitter(_CLICK_JITTER, campaign, day, "clicks")),
            )
            if scenario == "zero_conversion":
                purchases = 0
            else:
                rate = (
                    self._spread(campaign, "conversion_rate_pct")
                    / 100
                    * self.conversion_shape(scenario, on)
                    * self._jitter(volatility, campaign, day, "conversion")
                    * self._saturation_rate(campaign, step)
                )
                purchases = min(clicks, rounded(clicks * rate))
            revenue = quantize(
                purchases
                * self._spread(campaign, "order_value")
                * self._jitter(_ORDER_VALUE_JITTER, campaign, day, "order_value")
            )
            spend = quantize(
                clicks
                * self._spread(campaign, "cpc")
                * self._jitter(_CPC_JITTER, campaign, day, "cpc")
            )
            measurable = floored(traffic * self._spread(campaign, "measurable_share"))
            viewable = min(
                measurable,
                floored(
                    measurable
                    * self._spread(campaign, "viewable_share")
                    * self._jitter(_VIEWABLE_JITTER, campaign, day, "viewable")
                ),
            )
            reach = min(
                traffic,
                floored(
                    traffic
                    / (
                        self._spread(campaign, "frequency")
                        * self._jitter(_FREQUENCY_JITTER, campaign, day, "frequency")
                    )
                ),
            )
            return CampaignDayValues(
                delivering=True,
                trend=trend,
                traffic=traffic,
                clicks=clicks,
                purchases=purchases,
                revenue=revenue,
                spend=spend,
                measurable=measurable,
                viewable=viewable,
                viewable_estimated=(viewable + measurable) // 2,
                reach=reach,
                distinct_users=min(reach, clicks + 20),
            )

    def campaign_measure(self, values: CampaignDayValues, column: str) -> Decimal | int | None:
        """Map one AMC target column to its value; None when the column is not an AMC measure."""
        purchases = values.purchases
        measures: dict[str, Callable[[], Decimal | int]] = {
            "impressions": lambda: values.traffic,
            "clicks": lambda: values.clicks,
            "viewable_impressions": lambda: values.viewable,
            "measurable_impressions": lambda: values.measurable,
            "viewable_impressions_estimated": lambda: values.viewable_estimated,
            "reach_users": lambda: values.reach,
            "conversions": lambda: purchases * 2,
            "purchases": lambda: purchases,
            "purchases_incl_halo": lambda: purchases + purchases // 4,
            "purchases_new_to_brand_12mo": lambda: purchases // 2,
            "purchases_new_to_brand_incl_halo_12mo": lambda: purchases // 2 + purchases // 8,
            "units_attributed": lambda: purchases * 2,
            "units_attributed_incl_halo": lambda: purchases * 3,
            "units_purchased": lambda: purchases * 2,
            "distinct_user_count": lambda: values.distinct_users,
            "matched_purchase_credit": lambda: quantize(Decimal(purchases)),
            "spend": lambda: values.spend,
            "revenue_attributed": lambda: values.revenue,
            "revenue_attributed_incl_halo": lambda: quantize(values.revenue * _HALO),
            "revenue_attributed_deduplicated_incl_halo": lambda: quantize(values.revenue * _HALO),
            "revenue_new_to_brand_12mo": lambda: quantize(values.revenue * _NEW_TO_BRAND),
            "revenue_purchased": lambda: quantize(values.revenue * _RETAIL_PURCHASED),
        }
        produce = measures.get(column)
        return None if produce is None else produce()

    # --- retail ----------------------------------------------------------------------------

    def _retail_band(self, product: str, name: str) -> Decimal:
        pair = getattr(self.shape.retail, name)
        return self._band((pair.low, pair.high), product, f"retail.{name}")

    def vendor_day_landed(self, on: date) -> bool:
        """Whether Vendor delivers a report on `on`: no report on the declared unlanded day."""
        return on != self.shape.forecast.vendor_day_unlanded

    def vendor_present(self, product: str, on: date) -> bool:
        """Whether the product has a Vendor row on `on`; its forecasting shape may say no (K-4)."""
        forecast = self.shape.forecast
        if not self.vendor_day_landed(on):
            return False
        kind = self.forecast_shapes.get(product, "regular")
        if kind == "launch":
            return on >= forecast.launch_first_day
        if kind == "delisted":
            return on <= forecast.delisted_last_day
        if kind == "intermittent":
            draw = band(self.shape.seed, Decimal(0), Decimal(1), product, f"forecast.presence.{on}")
            return draw < forecast.intermittent_presence
        return True

    def units_demanded(self, product: str, scenario: str, on: date) -> int:
        """Return the demand D(p, t): U(p, t) before any stock-out; 0 on a day with no row."""
        key = (product, scenario, on)
        cached = self._units_cache.get(key)
        if cached is not None:
            return cached
        if not self.vendor_present(product, on):
            self._units_cache[key] = 0
            return 0
        kind = self.forecast_shapes.get(product, "regular")
        forecast = self.shape.forecast
        with decimal.localcontext(_context()):
            growth = (
                forecast.trend_seasonal_growth_pct
                if kind == "trend_seasonal"
                else self.shape.retail.annual_growth_pct[scenario]
            ) / 100
            story_trend = self.shape.retail.story_trend_pct_per_day[scenario] / 100
            trend = (1 + growth * Decimal(self.position(on)) / Decimal(365)) * (
                1 + story_trend * self.story(on)
            )
            level = self._retail_band(product, "units_level")
            if kind == "low_volume":
                level *= forecast.low_volume_units_scale
            elif kind == "intermittent":
                level *= forecast.intermittent_units_scale
            season = self.month_factor(product, on)
            if kind == "trend_seasonal":
                season = 1 + (season - 1) * forecast.trend_seasonal_month_gain
            units = max(
                1,
                rounded(
                    level
                    * trend
                    * self.weekday_factor(product, on)
                    * season
                    * self._jitter(
                        self.shape.retail.noise_pct / 100, product, on.isoformat(), "units"
                    )
                ),
            )
        self._units_cache[key] = units
        return units

    def units_shipped(self, product: str, scenario: str, on: date) -> int:
        """Return U(p, t); days before first_day evaluate the same pure function.

        A `stockout` product ships `shipped_share` of its demand inside the declared window.
        """
        demand = self.units_demanded(product, scenario, on)
        forecast = self.shape.forecast
        if (
            demand
            and self.forecast_shapes.get(product) == "stockout"
            and forecast.stockout_first <= on <= forecast.stockout_last
        ):
            with decimal.localcontext(_context()):
                return max(1, floored(demand * forecast.stockout_shipped_share))
        return demand

    def return_rate(self, product: str, scenario: str, on: date) -> Decimal:
        """Return rr_p(t): the scenario rate, or the shift product's ramp, held after its end."""
        base = self.shape.retail.return_rate[scenario]
        for event in self.shape.events:
            if isinstance(event, ReturnRateShift) and event.product == product:
                return _ramp(base, event.return_rate_end, event.first, event.ramp_end, on)
        return base

    def order_ratio(self, product: str, on: date) -> Decimal:
        """Return r_p(t): the product's ordered/shipped ratio, ramped on the divergence product."""
        with decimal.localcontext(_context()):
            base = self._retail_band(product, "order_to_ship_ratio")
            for event in self.shape.events:
                if isinstance(event, OrderedShippedDivergence) and product in event.products:
                    return _ramp(base, event.ordered_ratio_end, event.first, event.ramp_end, on)
            return base

    def price(self, product: str, on: date) -> Decimal:
        """Return the price factor: 1 + pct/100 on the price-shift product from its first day."""
        for event in self.shape.events:
            if isinstance(event, PriceShift) and event.product == product and on >= event.first:
                return 1 + Decimal(event.pct) / 100
        return Decimal(1)

    def product_day(self, product: str, scenario: str, on: date) -> ProductDayValues:
        """Return one product-day's final report (design §3.3 retail)."""
        key = (product, scenario, on)
        cached = self._product_cache.get(key)
        if cached is None:
            cached = self._product_day(product, scenario, on)
            self._product_cache[key] = cached
        return cached

    def _product_day(self, product: str, scenario: str, on: date) -> ProductDayValues:
        with decimal.localcontext(_context()):
            units = self.units_shipped(product, scenario, on)
            lagged = sum(
                (
                    lag.share
                    * self.units_shipped(product, scenario, on - timedelta(days=lag.lag_days))
                    for lag in self.shape.retail.returns_lag_profile
                ),
                Decimal(0),
            )
            returns = rounded(self.return_rate(product, scenario, on) * lagged)
            rpu = (
                self._retail_band(product, "revenue_per_unit")
                * self._jitter(_RPU_DRIFT, product, isoweek(on), "rpu")
                * self.price(product, on)
            )
            cost = rpu * self._retail_band(product, "cogs_ratio")
            demand = self.units_demanded(product, scenario, on)
            ordered = rounded(demand * self.order_ratio(product, on))
            views = max(
                1,
                rounded(
                    ordered
                    * self._retail_band(product, "views_per_ordered_unit")
                    * self._jitter(
                        self.shape.retail.views_noise_pct / 100, product, on.isoformat(), "views"
                    )
                ),
            )
            return ProductDayValues(
                units_shipped=units,
                returns=returns,
                units_ordered=ordered,
                revenue_per_unit=rpu,
                cost_per_unit=cost,
                shipped_revenue=quantize((units - returns) * rpu),
                shipped_cogs=quantize((units - returns) * cost),
                ordered_revenue=quantize((ordered - returns) * rpu),
                glance_views=views,
            )

    @staticmethod
    def product_measure(values: ProductDayValues, column: str) -> Decimal | int | None:
        """Map one Vendor target column to its value; None when it is not a Vendor measure."""
        measures: dict[str, Decimal | int] = {
            "units_shipped": values.units_shipped,
            "units_ordered": values.units_ordered,
            "customer_returns": values.returns,
            "revenue_shipped": values.shipped_revenue,
            "cogs_shipped": values.shipped_cogs,
            "revenue_ordered": values.ordered_revenue,
            "glance_views": values.glance_views,
        }
        return measures.get(column)

    # --- events read by the row plan --------------------------------------------------------

    def campaign_day_event(self, kind: str, campaign: str, on: date) -> bool:
        """Whether a declared single-day campaign event (coverage gap, suppressed rows) is here."""
        return any(
            isinstance(event, CampaignDay)
            and event.kind == kind
            and event.campaign == campaign
            and event.on == on
            for event in self.shape.events
        )


def _ramp(start: Decimal, end: Decimal, first: date, last: date, on: date) -> Decimal:  # noqa: PLR0913, PLR0917
    """Linear from `start` on `first` to `end` on `last`, `start` before and `end` after."""
    if on <= first:
        return start
    if on >= last:
        return end
    with decimal.localcontext(_context()):
        return start + (end - start) * Decimal((on - first).days) / Decimal((last - first).days)
