# SPDX-License-Identifier: MIT-0
"""Nested Data Kiosk forecast and sourcing deliveries, from declared cases only (ADR-165).

Real Data Kiosk JSONL is one view element per line: `startDate`, `endDate`, `marketplaceId`,
`totals{}` and `metrics[{groupByKey{...}, metrics{...}}]`, and a forecast nests one level deeper
in `metrics[].metrics.forecasting[]` [verified, schema and report 2026-12-08 sections 6 and 8].

Every value follows `shape.data_kiosk` (`data_kiosk_shape.py`) and the catalog's declared sales:

- the query week is the last complete Sunday-to-Saturday week before `fixture_span.last_day`, and
  forecast week 0 starts the day after it;
- a product's base is its declared demand over the query week (`ShapeValues.units_demanded`), or
  its scenario's `weekly_mean_units`; week w's mean is `base x (1 + weekly_growth_pct/100 x w)`,
  and each band is the mean times its `band_profile` multiple, half up;
- on-hand, open POs and in-transit are the scenario's weeks of base, or its literal on-hand;
  confirmed units equal open POs, and most-recent-submitted and net received equal one week of
  base, a declared rule rather than a measured one;
- the other store's line repeats the declared products under `foreign_marketplace`, so the load
  must exclude it.

Generated from our own declarations, so it proves the reader handles the shape we believe Amazon
sends; it is not evidence of what Amazon sends.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any

from adapters.jobs.fixture_generation.shapes import Fixture
from domain.data_contracts.contract import SourceFormat

if TYPE_CHECKING:  # pragma: no cover
    from adapters.jobs.fixture_generation.catalog import SyntheticEntityCatalog
    from adapters.jobs.fixture_generation.data_kiosk_shape import DataKioskScenario
    from domain.data_contracts.contract import DataContract

__all__ = [
    "DATA_KIOSK_FACTS",
    "FORECAST_CONTRACT",
    "HIERARCHY_CONTRACT",
    "SOURCING_CONTRACT",
    "build_data_kiosk",
    "query_week",
    "with_new_products",
]

FORECAST_CONTRACT = "vendor-demand-forecast"
SOURCING_CONTRACT = "vendor-sourcing-inventory"
HIERARCHY_CONTRACT = "vendor-product-hierarchy"
DATA_KIOSK_FACTS = frozenset({FORECAST_CONTRACT, SOURCING_CONTRACT})
_SATURDAY = 5
_WEEK = 7


def query_week(last_day: date) -> tuple[date, date]:
    """Return the last complete Sunday-to-Saturday week ending before `last_day`."""
    end = last_day - timedelta(days=1)
    while end.weekday() != _SATURDAY:
        end -= timedelta(days=1)
    return end - timedelta(days=_WEEK - 1), end


def _half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


@dataclass(frozen=True, slots=True)
class _Context:
    catalog: SyntheticEntityCatalog
    start: date
    end: date

    @property
    def shape(self):
        return self.catalog.shape.data_kiosk

    def base(self, asin: str, scenario: DataKioskScenario) -> int:
        """Return a product's weekly base: its declared mean, or its declared week of demand."""
        if scenario.weekly_mean_units is not None:
            return scenario.weekly_mean_units
        product = next(item for item in self.catalog.products if item.asin == asin)
        values = self.catalog.values
        return sum(
            values.units_demanded(asin, product.scenario, self.start + timedelta(days=offset))
            for offset in range(_WEEK)
        )


def _declaration(contract: DataContract, context: _Context) -> dict[str, Any]:
    catalog = context.catalog
    return {
        "$comment": (
            "GENERATED landing declaration. Provenance only — the manifest that reaches the "
            "raw zone is built from the bytes at landing time. See docs/concepts/"
            "provenance-chain.md section 2.5 and ADR-030."
        ),
        "source_system": contract.source_system,
        "source_dataset": contract.source_dataset,
        "source_scope": {
            "namespace": "vendor_data_kiosk.vendor_group",
            "value": "fictional-fixture-vendor-group",
        },
        "marketplace": catalog.marketplace_aliases["amazon.marketplace_id"],
        "option_set": {},
        "period_start": context.start.isoformat(),
        "period_end": context.end.isoformat(),
        "source_watermark": None,
        "retrieved_at": retrieved_at(catalog),
    }


def retrieved_at(catalog: SyntheticEntityCatalog) -> str:
    """Return the declared `retrieved_at`: the span's last day, as every generated fixture's.

    The replay base is shared by every generated declaration; the Data Kiosk retrieval
    generation is added when a delivery is planned (`land_fixtures.bundle`).
    """
    return f"{catalog.shape.fixture_span.last_day.isoformat()}T00:00:00Z"


def _asins(context: _Context) -> tuple[str, ...]:
    shape = context.shape
    return tuple(
        [item.asin for item in context.catalog.products]
        + [item.asin for item in shape.new_products]
    )


def _forecasting(context: _Context, asin: str) -> list[dict[str, Any]] | None:
    shape = context.shape
    scenario = shape.scenario_of(asin)
    if scenario.forecast == "null":
        return None
    if scenario.forecast == "empty":
        return []
    base = Decimal(context.base(asin, scenario))
    growth = shape.weekly_growth_pct / 100
    weeks: list[dict[str, Any]] = []
    for week in range(shape.horizon_weeks):
        mean = base * (1 + growth * week)
        start = context.end + timedelta(days=1 + _WEEK * week)
        weeks.append(
            {
                "weekNumber": week,
                "startDate": start.isoformat(),
                "endDate": (start + timedelta(days=_WEEK - 1)).isoformat(),
                "demand": {
                    "mean": _half_up(mean),
                    "p70": _half_up(mean * shape.band_profile["p70"]),
                    "p80": _half_up(mean * shape.band_profile["p80"]),
                    "p90": _half_up(mean * shape.band_profile["p90"]),
                },
            }
        )
    return weeks


def _release(context: _Context, scenario: DataKioskScenario) -> str | None:
    weeks = scenario.release_weeks_before
    return None if weeks is None else (context.start - timedelta(weeks=weeks)).isoformat()


def _forecast_record(context: _Context, asin: str) -> dict[str, Any]:
    scenario = context.shape.scenario_of(asin)
    return {
        "groupByKey": {"asin": asin, "releaseDate": _release(context, scenario)},
        "metrics": {"forecasting": _forecasting(context, asin)},
    }


def _sourcing_record(context: _Context, asin: str) -> dict[str, Any]:
    scenario = context.shape.scenario_of(asin)
    base = Decimal(context.base(asin, scenario))
    lead = scenario.lead_time_days
    open_po = _half_up(base * scenario.open_po_weeks)
    on_hand = (
        scenario.on_hand_units
        if scenario.on_hand_units is not None
        else _half_up(base * scenario.on_hand_weeks)
    )
    return {
        "groupByKey": {"asin": asin},
        "metrics": {
            "sourcing": {
                "openPurchaseOrderQuantity": open_po,
                "overallVendorLeadTime": None if lead is None else float(lead),
                "confirmedUnits": open_po,
                "mostRecentSubmitted": _half_up(base),
                "netReceived": {"units": _half_up(base)},
            },
            "productAvailability": {
                "sellableOnHandInventory": {"units": on_hand},
                "sellableInTransitInventory": _half_up(base * scenario.in_transit_weeks),
            },
        },
    }


def _line(context: _Context, marketplace: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "startDate": context.start.isoformat(),
        "endDate": context.end.isoformat(),
        "marketplaceId": marketplace,
        "totals": {},
        "metrics": records,
    }


def build_data_kiosk(contract: DataContract, catalog: SyntheticEntityCatalog) -> Fixture:
    """Build the forecast or the sourcing delivery: a US line and the other store's line."""
    start, end = query_week(catalog.shape.fixture_span.last_day)
    context = _Context(catalog, start, end)
    shape = context.shape
    if contract.contract_id == FORECAST_CONTRACT:
        record = _forecast_record
        asins = _asins(context)
    elif contract.contract_id == SOURCING_CONTRACT:
        record = _sourcing_record
        asins = tuple(a for a in _asins(context) if shape.scenario_of(a).sourcing == "present")
    else:
        raise ValueError(f"{contract.contract_id} is not a Data Kiosk fact.")
    home = catalog.marketplace_aliases["amazon.marketplace_id"]
    foreign = [asin for asin in shape.foreign_asins if asin in asins]
    return Fixture(
        contract_id=contract.contract_id,
        source_format=SourceFormat.JSONL_RECORDS,
        manifest=_declaration(contract, context),
        rows=(
            _line(context, home, [record(context, asin) for asin in asins]),
            _line(context, shape.foreign_marketplace_id, [record(context, a) for a in foreign]),
        ),
    )


def with_new_products(fixture: Fixture, catalog: SyntheticEntityCatalog) -> Fixture:
    """Cycle the hierarchy's records over the catalog's and the new products (ADR-165).

    Record i stays day i of the span (the landing splits by that rule), so the record count is
    unchanged and every chunk still holds every product. The new products share the catalog's
    first brand, as declared.
    """
    shape = catalog.shape.data_kiosk
    (line,) = fixture.rows
    brand, code = next(iter(catalog.brand_names.values()))
    identities = [
        {
            "asin": product.asin,
            "parentAsin": product.parent_asin,
            "productTitle": product.title,
            "brand": catalog.brand_names[product.brand][0],
            "brandCode": catalog.brand_names[product.brand][1],
        }
        for product in catalog.products
    ] + [
        {
            "asin": product.asin,
            "parentAsin": product.parent_asin,
            "productTitle": product.title,
            "brand": brand,
            "brandCode": code,
        }
        for product in shape.new_products
    ]
    records = [{"groupByKey": identities[i % len(identities)]} for i in range(len(line["metrics"]))]
    return Fixture(
        contract_id=fixture.contract_id,
        source_format=fixture.source_format,
        manifest=fixture.manifest,
        rows=({**line, "metrics": records},),
    )
