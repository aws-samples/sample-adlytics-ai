# SPDX-License-Identifier: MIT-0
"""The declared spend-response policy (contracts/saturation/campaign-spend-response.yaml).

Refused whole on anything it doesn't fully define, so a typo stops a bake instead of changing a
curve. The loader (`adapters.outbound.saturation_policy`) records the file's SHA-256.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final


class WithheldReason(StrEnum):
    """Why a campaign has no published curve; the policy orders them (`withheld_precedence`)."""

    HISTORY_UNAVAILABLE = "history_unavailable"
    NO_ATTRIBUTED_SALES = "no_attributed_sales"
    TOO_FEW_SETTLED_WEEKS = "too_few_settled_weeks"
    WEEKS_WITHOUT_SALES = "weeks_without_sales"
    TOO_LITTLE_SPEND_VARIATION = "too_little_spend_variation"
    NOT_DELIVERING_RECENTLY = "not_delivering_recently"
    NO_BETTER_THAN_STRAIGHT_LINE = "no_better_than_straight_line"
    RANGE_NOT_RELIABLE = "range_not_reliable"


class SimulationRefusal(StrEnum):
    """Why a simulation on a published curve projects nothing."""

    OUTSIDE_FITTED_RANGE = "outside_fitted_range"
    PRODUCTS_OVERLAP = "products_overlap"
    OVERLAP_UNVERIFIED = "overlap_unverified"
    DIFFERENT_MARKETPLACE = "different_marketplace"


class Unavailable(StrEnum):
    """Why no stored curve can be served; one mapping for the page and chat (review finding 3)."""

    READ_REFUSED = "read_refused"
    STORE_UNAVAILABLE = "store_unavailable"
    NOT_BAKED = "not_baked"
    REVISION_CHANGED = "revision_changed"
    NOT_IN_BAKE = "not_in_bake"
    MALFORMED = "malformed"


LABEL_NAMES: Final = (
    "attributed",
    "projection",
    "readout_range",
    "simulation_range",
    "fitted_range",
    "no_carryover",
    "non_additive",
    "below_range_cut",
    "disjoint_products",
    "separate_lines",
    "average_roas_observed",
    "roas_modelled",
)
CAPTION_LABELS: Final = ("average_roas_observed", "roas_modelled")
"""Figure captions, not qualifiers: the observed and the modelled ROAS, never one label."""
FITTED_RANGE_FIELDS: Final = ("{min}", "{max}", "{n}", "{m}", "{start}", "{end}")
QUANTILE_RULE: Final = "nearest_rank"


def _at_least(name: str, value: int, minimum: int = 1) -> None:
    if isinstance(value, bool) or value < minimum:
        raise ValueError(f"{name} must be a whole number of at least {minimum}, got {value!r}")


def _open_unit(name: str, value: Decimal) -> None:
    if not Decimal(0) < value < Decimal(1):
        raise ValueError(f"{name} must lie strictly between 0 and 1, got {value}")


def _text(name: str, value: str) -> None:
    if not value.strip():
        raise ValueError(f"{name} must be non-empty")


@dataclass(frozen=True, slots=True)
class WeeksPolicy:
    """How many settled weeks a curve reads, and the reference-spend window."""

    max_weeks: int
    reference_weeks: int

    def __post_init__(self) -> None:
        _at_least("weeks.max_weeks", self.max_weeks)
        _at_least("weeks.reference_weeks", self.reference_weeks)
        if self.reference_weeks > self.max_weeks:
            raise ValueError("weeks.reference_weeks cannot exceed weeks.max_weeks")


@dataclass(frozen=True, slots=True)
class EligibilityPolicy:
    """The cheap checks every campaign passes before any fit."""

    min_usable_weeks: int
    level_step: Decimal
    min_weeks_per_level: int
    min_spend_levels: int
    min_moved_held_out_weeks: int

    def __post_init__(self) -> None:
        _at_least("eligibility.min_usable_weeks", self.min_usable_weeks)
        if not self.level_step > 0:
            raise ValueError("eligibility.level_step must be positive")
        _at_least("eligibility.min_weeks_per_level", self.min_weeks_per_level)
        _at_least("eligibility.min_spend_levels", self.min_spend_levels)
        _at_least("eligibility.min_moved_held_out_weeks", self.min_moved_held_out_weeks)


@dataclass(frozen=True, slots=True)
class FitPolicy:
    """The bootstrap: draws, attempts, seed, stored precision and quantile rule."""

    draws: int
    attempts_max: int
    seed: str
    significant_digits: int
    quantile_rule: str

    def __post_init__(self) -> None:
        _at_least("fit.draws", self.draws)
        if self.attempts_max < self.draws:
            raise ValueError("fit.attempts_max cannot be below fit.draws")
        _text("fit.seed", self.seed)
        if "|" in self.seed:
            raise ValueError("fit.seed cannot contain '|', the hash input separator")
        _at_least("fit.significant_digits", self.significant_digits)
        if self.quantile_rule != QUANTILE_RULE:
            raise ValueError(f"fit.quantile_rule must be {QUANTILE_RULE}")


@dataclass(frozen=True, slots=True)
class GatePolicy:
    """The publish gate: held-out accuracy against constant ROAS, the exponent, the range."""

    held_out_weeks: int
    mae_ratio_max: Decimal
    b_p10_min: Decimal
    b_p90_max: Decimal
    range_low: Decimal
    range_high: Decimal
    min_range_hit_share: Decimal

    def __post_init__(self) -> None:
        _at_least("gate.held_out_weeks", self.held_out_weeks)
        if not self.mae_ratio_max > 0:
            raise ValueError("gate.mae_ratio_max must be positive")
        if not self.b_p10_min < self.b_p90_max:
            raise ValueError("gate.b_p10_min must be below gate.b_p90_max")
        _open_unit("gate.range_quantiles[0]", self.range_low)
        _open_unit("gate.range_quantiles[1]", self.range_high)
        if not self.range_low < Decimal("0.5") < self.range_high:
            raise ValueError("gate.range_quantiles must straddle the median")
        if not Decimal(0) < self.min_range_hit_share <= Decimal(1):
            raise ValueError("gate.min_range_hit_share must lie in (0, 1]")


@dataclass(frozen=True, slots=True)
class ReasonText:
    """One reason's server text and, where it applies, its next step."""

    text: str
    next_step: str | None

    def __post_init__(self) -> None:
        _text("reason text", self.text)
        if self.next_step is not None:
            _text("reason next_step", self.next_step)


@dataclass(frozen=True, slots=True)
class SimulationPolicy:
    """The horizons a change is projected over, and the largest weekly amount accepted."""

    horizons_weeks: tuple[int, ...]
    max_weekly_amount: Decimal

    def __post_init__(self) -> None:
        if not self.horizons_weeks or list(self.horizons_weeks) != sorted(set(self.horizons_weeks)):
            raise ValueError("simulation.horizons_weeks must be distinct and ascending")
        for horizon in self.horizons_weeks:
            _at_least("simulation.horizons_weeks", horizon)
        if not self.max_weekly_amount > 0:
            raise ValueError("simulation.max_weekly_amount must be positive")


@dataclass(frozen=True, slots=True)
class StorePolicy:
    """Curve-shard sizing: entries per shard and the shard-count search."""

    entries_target: int
    entries_max: int
    shard_search_factor: Decimal

    def __post_init__(self) -> None:
        _at_least("store.entries_target", self.entries_target)
        if self.entries_max < self.entries_target:
            raise ValueError("store.entries_max cannot be below store.entries_target")
        if self.shard_search_factor < 1:
            raise ValueError("store.shard_search_factor must be at least 1")


@dataclass(frozen=True, slots=True)
class ServingPolicy:
    """How many published readouts a block lists, and the variant chat reads."""

    list_max: int
    chat_variant: str

    def __post_init__(self) -> None:
        _at_least("serving.list_max", self.list_max)
        _text("serving.chat_variant", self.chat_variant)


@dataclass(frozen=True, slots=True)
class SpendResponsePolicy:
    """The whole policy; each section validates itself, this checks them together."""

    schema_version: int
    weeks: WeeksPolicy
    eligibility: EligibilityPolicy
    fit: FitPolicy
    gate: GatePolicy
    withheld_precedence: tuple[tuple[WithheldReason, ReasonText], ...]
    refusals: tuple[tuple[SimulationRefusal, ReasonText], ...]
    unavailable: tuple[tuple[Unavailable, ReasonText], ...]
    flattening_b_p90_max: Decimal
    simulation: SimulationPolicy
    store: StorePolicy
    labels: tuple[tuple[str, str], ...]
    serving: ServingPolicy

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ValueError("schema_version must be 1")
        if sorted(code for code, _ in self.withheld_precedence) != sorted(WithheldReason):
            raise ValueError("withheld_precedence must list every reason exactly once")
        if sorted(code for code, _ in self.refusals) != sorted(SimulationRefusal):
            raise ValueError("refusals must list every simulation refusal exactly once")
        if sorted(code for code, _ in self.unavailable) != sorted(Unavailable):
            raise ValueError("unavailable must list every unavailable reason exactly once")
        if any(text.next_step is None for _, text in self.withheld_precedence):
            raise ValueError("every withheld reason states a next step")
        self._check_lengths()
        self._check_labels()

    def _check_lengths(self) -> None:
        fit_weeks = self.eligibility.min_usable_weeks - self.gate.held_out_weeks
        if fit_weeks < 2:  # noqa: PLR2004 -- a slope needs two fit weeks
            raise ValueError("eligibility.min_usable_weeks must leave at least 2 fit weeks")
        if self.eligibility.min_usable_weeks > self.weeks.max_weeks:
            raise ValueError("eligibility.min_usable_weeks cannot exceed weeks.max_weeks")
        if self.eligibility.min_moved_held_out_weeks > self.gate.held_out_weeks:
            raise ValueError("min_moved_held_out_weeks cannot exceed gate.held_out_weeks")
        if max(self.simulation.horizons_weeks) > self.gate.held_out_weeks:
            raise ValueError("simulation horizons cannot exceed gate.held_out_weeks")
        if not Decimal(0) < self.flattening_b_p90_max <= self.gate.b_p90_max:
            raise ValueError("readout.flattening_b_p90_max must lie in (0, gate.b_p90_max]")

    def _check_labels(self) -> None:
        if tuple(name for name, _ in self.labels) != LABEL_NAMES:
            raise ValueError(f"labels must be exactly {list(LABEL_NAMES)} in order")
        captions = [dict(self.labels)[name].casefold() for name in CAPTION_LABELS]
        if len(set(captions)) != len(captions):
            raise ValueError("the observed and the modelled ROAS captions must differ")
        for name, text in self.labels:
            _text(f"labels.{name}", text)
        fitted = self.label("fitted_range")
        if any(field not in fitted for field in FITTED_RANGE_FIELDS):
            raise ValueError(f"labels.fitted_range must name {list(FITTED_RANGE_FIELDS)}")

    @property
    def precedence(self) -> tuple[WithheldReason, ...]:
        """The withheld reasons in the order they are checked."""
        return tuple(code for code, _ in self.withheld_precedence)

    def reason(self, code: WithheldReason) -> ReasonText:
        """Return one withheld reason's text and next step."""
        return dict(self.withheld_precedence)[code]

    def refusal(self, code: SimulationRefusal) -> ReasonText:
        """Return one simulation refusal's text."""
        return dict(self.refusals)[code]

    def unavailable_text(self, code: Unavailable) -> ReasonText:
        """Return one unavailable reason's text and next step."""
        return dict(self.unavailable)[code]

    def label(self, name: str) -> str:
        """Return one label's server text."""
        return dict(self.labels)[name]
