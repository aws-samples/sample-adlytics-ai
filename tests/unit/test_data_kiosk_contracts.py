# SPDX-License-Identifier: MIT-0
"""The Data Kiosk forecast and sourcing contracts, their packs and their policy (ADR-165).

A contract that mapped a flat path, summed a percentile, or let a null read as zero would publish
a forecast or a purchase-order estimate the source does not support.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from adapters.jobs.contract_validation.forecast_policy import validate_amazon_forecast_policy
from adapters.jobs.contract_validation.loader import load_contracts
from adapters.jobs.curation.manifests import (
    BuildManifestRequest,
    build_manifest,
    checksum_of,
    declared_columns_of,
)
from adapters.jobs.curation.readers import DeliveredFile, read
from adapters.outbound.amazon_forecast_policy import (
    AMAZON_POLICY_PATH,
    AmazonPolicyError,
    load_amazon_policy,
)
from adapters.outbound.metric_dictionary import load_catalog
from adapters.outbound.source_pack import load_source_packs
from domain.catalog.capability import Catalog, CatalogError, ServedFact
from domain.curation.landing import LandedObject
from domain.curation.mapping import MappingRequest, map_rows
from domain.data_contracts.contract import DataContract, NullMeaning, SourceFormat
from domain.forecasting.amazon_generation import Band, ForecastStream, ServedFigure
from domain.semantics.source_aligned import LandedDeliveryRef
from domain.semantics.source_compiler import CompileSourceRequest, compile_source_publication
from domain.semantics.time import ObservationTimeBasis, TimeGrain
from domain.shared_kernel.provenance import MeasurementBasis

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-165", "ADR-020")]

ROOT = Path(__file__).resolve().parents[2]
FORECAST = "vendor-demand-forecast"
SOURCING = "vendor-sourcing-inventory"
US = "ATVPDKIKX0DER"


@pytest.fixture(scope="module")
def contracts() -> dict[str, DataContract]:
    return {contract.contract_id: contract for _, contract in load_contracts(ROOT)}


def _line(metrics: list[dict[str, Any]], marketplace: str = US) -> dict[str, Any]:
    return {
        "startDate": "2026-11-29",
        "endDate": "2026-12-05",
        "marketplaceId": marketplace,
        "totals": {},
        "metrics": metrics,
    }


FORECAST_TEXT = (
    json.dumps(
        _line(
            [
                {
                    "groupByKey": {"asin": "B0FIXTUR01", "releaseDate": None},
                    "metrics": {
                        "forecasting": [
                            {
                                "weekNumber": week,
                                "startDate": "2026-12-06",
                                "endDate": "2026-12-12",
                                "demand": {"mean": 10, "p70": 11, "p80": 12, "p90": 14},
                            }
                            for week in range(2)
                        ]
                    },
                },
                {"groupByKey": {"asin": "B0FIXTUR92"}, "metrics": {"forecasting": []}},
            ]
        )
    )
    + "\n"
)
SOURCING_TEXT = (
    json.dumps(
        _line(
            [
                {
                    "groupByKey": {"asin": "B0FIXTUR11"},
                    "metrics": {
                        "sourcing": {
                            "openPurchaseOrderQuantity": -2,
                            "overallVendorLeadTime": 10.5,
                            "confirmedUnits": 0,
                            "mostRecentSubmitted": None,
                            "netReceived": {"units": 4},
                        },
                        "productAvailability": {
                            "sellableOnHandInventory": {"units": -40},
                            "sellableInTransitInventory": 6,
                        },
                    },
                }
            ]
        )
    )
    + "\n"
)


def _declaration(dataset: str) -> dict[str, object]:
    return {
        "source_system": "vendor_data_kiosk",
        "source_dataset": dataset,
        "source_scope": {"namespace": "vendor_data_kiosk.vendor_group", "value": "fictional"},
        "marketplace": US,
        "option_set": {},
        "period_start": "2026-11-29",
        "period_end": "2026-12-05",
        "source_watermark": None,
        "retrieved_at": "2026-12-07T00:00:00Z",
    }


def _compiled(contract: DataContract, text: str) -> tuple[Any, tuple[dict[str, object], ...]]:
    pack = next(
        item for item in load_source_packs(ROOT) if item.contract_id == contract.contract_id
    )
    declaration = _declaration(contract.source_dataset)
    manifest = build_manifest(
        BuildManifestRequest(
            declaration=declaration,
            objects=(
                LandedObject("data-0001.jsonl", len(text.encode()), checksum_of(text.encode())),
            ),
            declared_columns=declared_columns_of(text, source_format="jsonl_records"),
        )
    )
    document = read(DeliveredFile(text, SourceFormat.JSONL_RECORDS, json.dumps(declaration)))
    publication = compile_source_publication(
        CompileSourceRequest(
            pack=pack,
            contract=contract,
            manifest=manifest,
            document=document,
            landed_delivery=LandedDeliveryRef(
                manifest_key=manifest.manifest_key,
                manifest_version="v1",
                manifest_checksum="sha256:manifest",
                object_key=f"{manifest.prefix}data-0001.jsonl",
                object_version="v1",
                object_checksum=manifest.objects[0].checksum,
                first_observed_at=datetime(2026, 12, 7, 3, tzinfo=UTC),
            ),
            published_at=datetime(2026, 12, 7, 4, tzinfo=UTC),
        )
    )
    return publication, map_rows(MappingRequest(contract, document))


@pytest.mark.parametrize(
    "case",
    [
        (FORECAST, "metrics[].metrics.forecasting[]", MeasurementBasis.AMAZON_FORECAST),
        (SOURCING, "metrics[]", MeasurementBasis.RETAIL_ACTUAL),
    ],
)
def test_each_contract_reads_nested_records_at_its_basis(
    contracts: dict[str, DataContract], case: tuple[str, str, MeasurementBasis]
) -> None:
    contract_id, record_path, basis = case
    contract = contracts[contract_id]
    assert contract.source_format is SourceFormat.JSONL_RECORDS
    assert contract.record_path == record_path
    assert contract.measurement_basis is basis
    assert contract.restatement_window_days == 0
    assert contract.staleness_threshold_hours == 384


@pytest.mark.parametrize("contract_id", [FORECAST, SOURCING])
def test_no_amc_or_money_check_is_declared(
    contracts: dict[str, DataContract], contract_id: str
) -> None:
    contract = contracts[contract_id]
    assert contract.suppression is None
    assert contract.currency_agreement == ()
    assert contract.marketplace_filter_check is None
    assert contract.repeated_totals == ()
    assert contract.monetary_fields == ()


@pytest.mark.parametrize("contract_id", [FORECAST, SOURCING])
def test_every_nullable_column_declares_not_yet_available(
    contracts: dict[str, DataContract], contract_id: str
) -> None:
    nullable = [field for field in contracts[contract_id].fields if field.nullable]
    assert nullable
    assert {field.null_meaning for field in nullable} == {NullMeaning.NOT_YET_AVAILABLE}


@pytest.mark.parametrize("contract_id", [FORECAST, SOURCING])
def test_both_packs_are_system_observed_daily_snapshots(contract_id: str) -> None:
    pack = next(item for item in load_source_packs(ROOT) if item.contract_id == contract_id)
    assert pack.time.observation_basis is ObservationTimeBasis.SYSTEM_FIRST_OBSERVED
    assert pack.time.grain is TimeGrain.DAY
    assert pack.product is not None
    assert pack.product.source_path == "metrics[].groupByKey.asin"


def test_the_forecast_compiles_one_row_per_week_on_the_observed_day(
    contracts: dict[str, DataContract],
) -> None:
    publication, mapped = _compiled(contracts[FORECAST], FORECAST_TEXT)
    rows = publication.rowset.rows
    assert len(rows) == len(mapped) == 2
    assert {row.measurement.window.start.isoformat() for row in rows} == {"2026-12-07"}
    assert [(row["amazon_asin"], row["forecast_week_number"]) for row in mapped] == [
        ("B0FIXTUR01", 0),
        ("B0FIXTUR01", 1),
    ]
    assert mapped[0]["forecast_units_p80"] == 12
    assert mapped[0]["release_date"] is None


def test_sourcing_keeps_negative_and_null_values_as_reported(
    contracts: dict[str, DataContract],
) -> None:
    _, mapped = _compiled(contracts[SOURCING], SOURCING_TEXT)
    (row,) = mapped
    assert row["sellable_on_hand_units"] == -40
    assert row["open_purchase_order_units"] == -2
    assert row["most_recent_submitted_units"] is None
    assert row["confirmed_units"] == 0
    assert str(row["vendor_lead_time_days"]) == "10.5"


def test_the_policy_loads_with_its_owner_defaults() -> None:
    loaded = load_amazon_policy(ROOT / AMAZON_POLICY_PATH)
    policy = loaded.policy
    assert policy.views == (4, 8, 13)
    assert policy.default_band is Band.P80
    assert policy.sell_in_bands == (Band.P70, Band.P80, Band.P90)
    assert policy.stream(ServedFigure.FORECAST) is ForecastStream.SELL_THROUGH
    assert policy.stream(ServedFigure.SELL_IN_ESTIMATE) is ForecastStream.SELL_IN
    assert policy.stream(ServedFigure.SELLABLE_ON_HAND_UNITS) is ForecastStream.AMAZON_INVENTORY
    assert loaded.input.horizon_weeks == 48
    assert validate_amazon_forecast_policy(ROOT) == ()


@pytest.mark.parametrize(
    "case",
    [
        ("subtract_in_transit: false", "subtract_in_transit: true", "subtract_in_transit"),
        ("default_band: p80", "default_band: mean", "default sell-in band"),
        ("  forecast: 1p_sell_through", "  forecast: 1p_sell_in", "1P sell-through"),
        ("views: [4, 8, 13]", "views: [4, 8, 26]", "served weeks"),
    ],
)
def test_the_policy_refuses_a_value_outside_its_contract(
    tmp_path: Path, case: tuple[str, str, str]
) -> None:
    old, new, match = case
    text = (ROOT / AMAZON_POLICY_PATH).read_text()
    assert old in text
    path = tmp_path / "policy.yaml"
    path.write_text(text.replace(old, new, 1))
    with pytest.raises(AmazonPolicyError, match=match):
        load_amazon_policy(path)


def _fact(name: str = "amazon_forecast_units", label: str = "Amazon forecast units") -> ServedFact:
    return ServedFact(
        name=name,
        label=label,
        basis=MeasurementBasis.AMAZON_FORECAST,
        canonical_datasets=("fct_vendor_demand_forecast",),
        served_by=("forecast_amazon_query_asins",),
        explanation="Served by its own tools.",
    )


def test_a_served_fact_binds_its_dataset_and_refuses_planning() -> None:
    catalog = _catalog((_fact(),))
    assert catalog.served_fact_for_dataset("fct_vendor_demand_forecast") is not None
    assert catalog.served_fact_for_dataset("fct_retail_sales") is None
    refusal = catalog.refusal_for("Amazon forecast units")
    assert refusal is not None
    assert refusal.offer_instead == ("forecast_amazon_query_asins",)


def test_a_served_fact_declared_twice_is_refused() -> None:
    with pytest.raises(CatalogError, match="declared twice"):
        _catalog((_fact(), _fact(label="Other label")))


def _catalog(facts: tuple[ServedFact, ...]) -> Catalog:
    base = load_catalog(ROOT)
    return Catalog(
        metrics=base.metrics,
        deferred=base.deferred,
        inventory_categories=base.inventory_categories,
        modelled=base.modelled,
        served_facts=facts,
    )
