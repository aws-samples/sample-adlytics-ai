# SPDX-License-Identifier: MIT-0
"""The declared Data Kiosk forecast and sourcing cases, `shape.data_kiosk` (ADR-165, R7).

Every case the synthetic Data Kiosk deliveries carry is declared here, never chosen by the
generator: which products Amazon forecasts, which are new, which lead time or stock position
each has, whether it is in the vendor's sourcing view, the band profile and the other store's
line. `data_kiosk.py` reads only this and the catalog's declared sales.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import cast

__all__ = [
    "DataKioskProduct",
    "DataKioskScenario",
    "DataKioskShape",
    "load_data_kiosk_shape",
]

_TOP = frozenset(
    {
        "retrieval_generation",
        "horizon_weeks",
        "band_profile",
        "weekly_growth_pct",
        "foreign_marketplace",
        "new_products",
        "scenarios",
        "products",
    }
)
_SCENARIO = frozenset(
    {
        "forecast",
        "release_weeks_before",
        "weekly_mean_units",
        "lead_time_days",
        "sourcing",
        "on_hand_weeks",
        "on_hand_units",
        "open_po_weeks",
        "in_transit_weeks",
    }
)
_FORECAST_STATES = frozenset({"present", "empty", "null"})
_SOURCING_STATES = frozenset({"present", "absent"})
_NEW_PRODUCT = frozenset({"asin", "parent_asin", "title"})


class DataKioskShapeError(ValueError):
    """The `shape.data_kiosk` section is malformed."""


@dataclass(frozen=True, slots=True)
class DataKioskScenario:
    """One declared case: forecast presence, release timing, series, lead time and stock."""

    name: str
    forecast: str
    """`present`, `empty` (`forecasting: []`) or `null` (`forecasting: null`)."""
    release_weeks_before: int | None
    """Weeks before the query week the product was released; None means no releaseDate."""
    weekly_mean_units: int | None
    """A declared weekly mean for a product with no sales history; None reads declared sales."""
    lead_time_days: Decimal | None
    sourcing: str
    """`present` in the vendor's sourcingView, or `absent`."""
    on_hand_weeks: Decimal
    on_hand_units: int | None
    """A literal on-hand figure (a backorder is negative); None derives it from the weeks."""
    open_po_weeks: Decimal
    in_transit_weeks: Decimal


@dataclass(frozen=True, slots=True)
class DataKioskProduct:
    """A new product only the Data Kiosk deliveries and the hierarchy carry."""

    asin: str
    parent_asin: str
    title: str


@dataclass(frozen=True, slots=True)
class DataKioskShape:
    """The loaded `shape.data_kiosk` section."""

    retrieval_generation: int
    """Seconds added to every Data Kiosk delivery's `retrieved_at`, so new bytes land at fresh
    keys: 1 for the nested hierarchy and the first forecast and sourcing deliveries."""
    horizon_weeks: int
    band_profile: dict[str, Decimal]
    """P70, P80 and P90 as multiples of the weekly mean."""
    weekly_growth_pct: Decimal
    foreign_marketplace_id: str
    foreign_asins: tuple[str, ...]
    new_products: tuple[DataKioskProduct, ...]
    scenarios: dict[str, DataKioskScenario]
    product_scenarios: dict[str, str]
    """Every product in the Data Kiosk deliveries and its one declared scenario."""

    def scenario_of(self, asin: str) -> DataKioskScenario:
        """Return a product's declared scenario."""
        return self.scenarios[self.product_scenarios[asin]]


def _fail(path: str, why: str) -> DataKioskShapeError:
    return DataKioskShapeError(f"shape.data_kiosk.{path}: {why}")


def _mapping(value: object, path: str, keys: frozenset[str] | None = None) -> dict[str, object]:
    if not isinstance(value, dict):
        raise _fail(path, "must be a mapping.")
    raw = {str(key): item for key, item in cast("dict[object, object]", value).items()}
    if keys is not None and frozenset(raw) != keys:
        raise _fail(path, f"keys must be {sorted(keys)}.")
    return raw


def _decimal(value: object, path: str) -> Decimal:
    if not isinstance(value, str):
        raise _fail(path, "must be a quoted decimal.")
    try:
        return Decimal(value)
    except InvalidOperation:
        raise _fail(path, "must be a decimal.") from None


def _optional_int(value: object, path: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise _fail(path, "must be an integer or null.")
    return value


def _scenario(name: str, value: object) -> DataKioskScenario:
    raw = _mapping(value, f"scenarios.{name}", _SCENARIO)
    forecast, sourcing = str(raw["forecast"]), str(raw["sourcing"])
    if forecast not in _FORECAST_STATES or sourcing not in _SOURCING_STATES:
        raise _fail(f"scenarios.{name}", "forecast or sourcing is not a declared state.")
    lead = raw["lead_time_days"]
    return DataKioskScenario(
        name=name,
        forecast=forecast,
        release_weeks_before=_optional_int(raw["release_weeks_before"], f"{name}.release"),
        weekly_mean_units=_optional_int(raw["weekly_mean_units"], f"{name}.weekly_mean_units"),
        lead_time_days=None if lead is None else _decimal(lead, f"{name}.lead_time_days"),
        sourcing=sourcing,
        on_hand_weeks=_decimal(raw["on_hand_weeks"], f"{name}.on_hand_weeks"),
        on_hand_units=_optional_int(raw["on_hand_units"], f"{name}.on_hand_units"),
        open_po_weeks=_decimal(raw["open_po_weeks"], f"{name}.open_po_weeks"),
        in_transit_weeks=_decimal(raw["in_transit_weeks"], f"{name}.in_transit_weeks"),
    )


def _strings(value: object, path: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(
        isinstance(item, str) for item in cast("list[object]", value)
    ):
        raise _fail(path, "must be a list of strings.")
    return tuple(cast("list[str]", value))


def load_data_kiosk_shape(value: object, catalog_asins: frozenset[str]) -> DataKioskShape:
    """Narrow and validate the section: every product exactly once, every scenario used."""
    raw = _mapping(value, "(root)", _TOP)
    scenarios = {
        name: _scenario(name, item)
        for name, item in _mapping(raw["scenarios"], "scenarios").items()
    }
    new_products = tuple(
        DataKioskProduct(**{key: str(item[key]) for key in sorted(_NEW_PRODUCT)})
        for item in (
            _mapping(entry, "new_products[]", _NEW_PRODUCT)
            for entry in cast("list[object]", raw["new_products"])
        )
    )
    product_scenarios: dict[str, str] = {}
    for scenario, asins in _mapping(raw["products"], "products").items():
        if scenario not in scenarios:
            raise _fail("products", f"{scenario} is not a declared scenario.")
        for asin in _strings(asins, f"products.{scenario}"):
            if asin in product_scenarios:
                raise _fail("products", f"{asin} is declared in two scenarios.")
            product_scenarios[asin] = scenario
    expected = catalog_asins | {product.asin for product in new_products}
    if frozenset(product_scenarios) != expected:
        raise _fail(
            "products",
            f"must name every catalog and new product once; missing "
            f"{sorted(expected - set(product_scenarios))}, unknown "
            f"{sorted(set(product_scenarios) - expected)}.",
        )
    if set(product_scenarios.values()) != set(scenarios):
        raise _fail("scenarios", "every declared scenario must be used by a product.")
    for product in new_products:
        if scenarios[product_scenarios[product.asin]].weekly_mean_units is None and (
            scenarios[product_scenarios[product.asin]].forecast == "present"
        ):
            raise _fail("products", f"{product.asin} has no sales, so it declares its series.")
    band_profile = {
        name: _decimal(item, f"band_profile.{name}")
        for name, item in _mapping(
            raw["band_profile"], "band_profile", frozenset({"p70", "p80", "p90"})
        ).items()
    }
    if not Decimal(1) <= band_profile["p70"] <= band_profile["p80"] <= band_profile["p90"]:
        raise _fail("band_profile", "must be ordered 1 <= p70 <= p80 <= p90.")
    foreign = _mapping(
        raw["foreign_marketplace"], "foreign_marketplace", frozenset({"marketplace_id", "asins"})
    )
    generation = raw["retrieval_generation"]
    horizon = raw["horizon_weeks"]
    if not isinstance(generation, int) or not 0 <= generation <= 59:  # noqa: PLR2004 -- seconds
        raise _fail("retrieval_generation", "must be an integer from 0 to 59.")
    if not isinstance(horizon, int) or horizon < 1:
        raise _fail("horizon_weeks", "must be a positive integer.")
    return DataKioskShape(
        retrieval_generation=generation,
        horizon_weeks=horizon,
        band_profile=band_profile,
        weekly_growth_pct=_decimal(raw["weekly_growth_pct"], "weekly_growth_pct"),
        foreign_marketplace_id=str(foreign["marketplace_id"]),
        foreign_asins=_strings(foreign["asins"], "foreign_marketplace.asins"),
        new_products=new_products,
        scenarios=scenarios,
        product_scenarios=product_scenarios,
    )
