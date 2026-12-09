# SPDX-License-Identifier: MIT-0
"""The synthetic Data Kiosk deliveries carry every declared case in the real nested shape.

Dev validation is only as good as the variance its fixture declares (ADR-165, plan R7): a case
the generator invented, or a delivery the reader can't round-trip, would pass dev on a shape no
declaration reviewed.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from adapters.jobs.contract_validation.loader import load_contracts
from adapters.jobs.curation.manifests import (
    BuildManifestRequest,
    build_manifest,
    checksum_of,
    declared_columns_of,
)
from adapters.jobs.curation.readers import (
    DATA_KIOSK_ERROR_DOCUMENT,
    DataKioskErrorDocumentError,
    DeliveredFile,
    read,
)
from adapters.jobs.fixture_generation.catalog import (
    SyntheticEntityCatalog,
    load_synthetic_entity_catalog,
)
from adapters.jobs.fixture_generation.data_kiosk_shape import (
    DataKioskShapeError,
    load_data_kiosk_shape,
)
from adapters.jobs.land_fixtures import __main__ as land_main
from adapters.jobs.land_fixtures import bundle
from adapters.jobs.land_fixtures.bundle import (
    LANDABLE,
    REFUSAL_PROBE_FIXTURES,
    plan_refusal_probe,
)
from adapters.outbound.source_pack import load_source_packs
from domain.curation.landing import LandedObject, LandingError
from domain.curation.mapping import MappingRequest, map_rows
from domain.curation.records import RecordElementsRequest, record_elements
from domain.data_contracts.contract import SourceFormat
from domain.semantics.source_aligned import LandedDeliveryRef
from domain.semantics.source_compiler import CompileSourceRequest, compile_source_publication

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-165", "ADR-089")]

ROOT = Path(__file__).resolve().parents[2]
GENERATED = ROOT / "tests/fixtures/generated"
TRAP = "traps/vendor-demand-forecast-distributor-error.jsonl"
CA = "A2EUQ1WTGCTBG2"


@pytest.fixture(scope="module")
def catalog() -> SyntheticEntityCatalog:
    return load_synthetic_entity_catalog(ROOT)


def _lines(name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (GENERATED / f"{name}.jsonl").read_text().splitlines()]


def _records(name: str) -> dict[str, dict[str, Any]]:
    return {record["groupByKey"]["asin"]: record for record in _lines(name)[0]["metrics"]}


@pytest.mark.parametrize("name", ["vendor-demand-forecast", "vendor-sourcing-inventory"])
def test_each_delivery_round_trips_through_reader_mapper_and_compiler(name: str) -> None:
    contract = next(item for _, item in load_contracts(ROOT) if item.contract_id == name)
    pack = next(item for item in load_source_packs(ROOT) if item.contract_id == name)
    text = (GENERATED / f"{name}.jsonl").read_text()
    declaration_text = (GENERATED / f"{name}.manifest.json").read_text()
    manifest = build_manifest(
        BuildManifestRequest(
            declaration=json.loads(declaration_text),
            objects=(
                LandedObject("data-0001.jsonl", len(text.encode()), checksum_of(text.encode())),
            ),
            declared_columns=declared_columns_of(text, source_format="jsonl_records"),
        )
    )
    document = read(DeliveredFile(text, contract.source_format, declaration_text))
    mapped = map_rows(MappingRequest(contract, document))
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
                first_observed_at=datetime(2026, 11, 12, 1, tzinfo=UTC),
            ),
            published_at=datetime(2026, 11, 12, 2, tzinfo=UTC),
        )
    )
    assert mapped
    assert len(publication.rowset.rows) == len(mapped)
    excluded = record_elements(
        RecordElementsRequest(contract, document.rows, manifest.marketplace)
    ).excluded_marketplace_lines
    assert excluded == 1
    assert {row["marketplace_key"] for row in mapped} == {manifest.marketplace}


def test_the_forecast_declares_every_case(catalog: SyntheticEntityCatalog) -> None:
    records = _records("vendor-demand-forecast")
    shape = catalog.shape.data_kiosk
    for asin, record in records.items():
        state = shape.scenario_of(asin).forecast
        forecasting = record["metrics"]["forecasting"]
        assert {"present": list, "empty": list, "null": type(None)}[state] is type(forecasting)
        if state == "present":
            assert [week["weekNumber"] for week in forecasting] == list(range(48))
        if state == "empty":
            assert forecasting == []
    assert records["B0FIXTUR92"]["metrics"]["forecasting"] == []
    assert records["B0FIXTUR93"]["metrics"]["forecasting"] is None
    assert records["B0FIXTUR90"]["groupByKey"]["releaseDate"] is not None
    assert len(records["B0FIXTUR90"]["metrics"]["forecasting"]) == 48
    week = records["B0FIXTUR01"]["metrics"]["forecasting"][0]["demand"]
    assert week["mean"] <= week["p70"] <= week["p80"] <= week["p90"]


def test_sourcing_declares_null_lead_time_backorder_and_an_absent_product() -> None:
    records = _records("vendor-sourcing-inventory")
    assert records["B0FIXTUR07"]["metrics"]["sourcing"]["overallVendorLeadTime"] is None
    on_hand = records["B0FIXTUR11"]["metrics"]["productAvailability"]["sellableOnHandInventory"]
    assert on_hand["units"] == -40
    assert "B0FIXTUR58" not in records
    assert {
        records[asin]["metrics"]["sourcing"]["overallVendorLeadTime"]
        for asin in ("B0FIXTUR42", "B0FIXTUR01", "B0FIXTUR03")
    } == {7.0, 10.5, 21.2}


@pytest.mark.parametrize("name", ["vendor-demand-forecast", "vendor-sourcing-inventory"])
def test_both_deliveries_share_one_query_week_and_retrieval(name: str) -> None:
    lines = _lines(name)
    declaration = json.loads((GENERATED / f"{name}.manifest.json").read_text())
    assert [line["marketplaceId"] for line in lines] == ["ATVPDKIKX0DER", CA]
    assert {(line["startDate"], line["endDate"]) for line in lines} == {
        ("2026-11-01", "2026-11-07")
    }
    assert (declaration["period_start"], declaration["period_end"]) == ("2026-11-01", "2026-11-07")
    # The declaration keeps the shared replay base; planning adds the retrieval generation.
    assert declaration["retrieved_at"] == "2026-11-12T00:00:00Z"
    shape = load_synthetic_entity_catalog(ROOT).shape
    context = bundle._plan_context(ROOT, shape)  # pyright: ignore[reportPrivateUsage]
    (planned,) = bundle._plan_fixture(context, f"generated/{name}.jsonl")  # pyright: ignore[reportPrivateUsage]
    assert planned.manifest.retrieved_at == datetime(2026, 11, 12, 0, 0, 1, tzinfo=UTC)


def test_the_hierarchy_gains_exactly_the_four_new_products(catalog: SyntheticEntityCatalog) -> None:
    asins = set(_records("vendor-product-hierarchy"))
    catalog_asins = {product.asin for product in catalog.products}
    assert asins - catalog_asins == {"B0FIXTUR90", "B0FIXTUR91", "B0FIXTUR92", "B0FIXTUR93"}
    assert catalog_asins <= asins


def test_every_fixture_product_has_exactly_one_declared_scenario(
    catalog: SyntheticEntityCatalog,
) -> None:
    shape = catalog.shape.data_kiosk
    delivered = set(_records("vendor-demand-forecast"))
    assert set(shape.product_scenarios) == delivered
    assert set(shape.product_scenarios.values()) == set(shape.scenarios)


def test_a_product_in_two_scenarios_is_refused() -> None:
    raw = _raw_shape()
    raw["products"]["short_lead"] = [*raw["products"]["short_lead"], "B0FIXTUR01"]
    with pytest.raises(DataKioskShapeError, match="two scenarios"):
        load_data_kiosk_shape(raw, frozenset(f"B0FIXTUR{n:02d}" for n in range(60)))


def _raw_shape() -> dict[str, Any]:
    import yaml  # noqa: PLC0415

    document = yaml.safe_load((ROOT / "contracts/shared/synthetic-entity-catalog.yaml").read_text())
    return document["shape"]["data_kiosk"]


def test_the_distributor_trap_is_refused_as_an_error_document() -> None:
    text = (ROOT / "tests/fixtures" / TRAP).read_text()
    with pytest.raises(DataKioskErrorDocumentError) as raised:
        read(DeliveredFile(text, load_contracts_format()))
    assert raised.value.finding.startswith(DATA_KIOSK_ERROR_DOCUMENT)


def load_contracts_format() -> SourceFormat:
    return next(
        item for _, item in load_contracts(ROOT) if item.contract_id == "vendor-demand-forecast"
    ).source_format


def test_the_trap_is_never_landable_and_plans_only_as_a_refusal_probe() -> None:
    assert TRAP in REFUSAL_PROBE_FIXTURES
    assert TRAP not in LANDABLE
    planned = plan_refusal_probe(ROOT, TRAP)
    assert [item.fixture for item in planned] == [TRAP]
    with pytest.raises(LandingError, match="not a refusal probe"):
        plan_refusal_probe(ROOT, "generated/vendor-demand-forecast.jsonl")


def test_the_refusal_probe_runs_only_against_dev() -> None:
    arguments = (
        "--profile",
        "fictional",
        "--region",
        "us-east-1",
        "--expected-account",
        "000000000000",
        "--operation-id",
        "op",
        "--stack",
        "stack",
        "--bucket",
        "bucket",
        "--refusal-probe",
        TRAP,
    )
    with pytest.raises(SystemExit):
        land_main._parse_args((*arguments, "--env", "prod"))  # pyright: ignore[reportPrivateUsage]
    parsed = land_main._parse_args((*arguments, "--env", "dev"))  # pyright: ignore[reportPrivateUsage]
    assert parsed.refusal_probe == TRAP
