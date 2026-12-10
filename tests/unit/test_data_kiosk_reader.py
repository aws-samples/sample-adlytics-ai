# SPDX-License-Identifier: MIT-0
"""Nested Data Kiosk JSONL reads through one record-path function (ADR-089 point 5)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from adapters.jobs.contract_validation.loader import contract_from_mapping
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
from adapters.outbound.source_pack import load_source_packs
from domain.curation.landing import LandedObject
from domain.curation.mapping import MappingError, MappingRequest, map_rows
from domain.curation.records import RecordElementsRequest, record_elements
from domain.data_contracts.contract import ContractError, DataContract, SourceFormat
from domain.semantics.source_aligned import LandedDeliveryRef
from domain.semantics.source_compiler import CompileSourceRequest, compile_source_publication
from domain.semantics.source_pack import IdentityField

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-089")]

ROOT = Path(__file__).resolve().parents[2]
US = "ATVPDKIKX0DER"
CA = "A2EUQ1WTGCTBG2"


def _contract(**overrides: object) -> DataContract:
    raw: dict[str, Any] = {
        "contract_id": "test-nested-forecast",
        "contract_version": 1,
        "source_system": "vendor_data_kiosk",
        "source_dataset": "analytics_vendorAnalytics_2024_09_30.manufacturingView",
        "source_format": "jsonl_records",
        "record_path": "metrics[].metrics.forecasting[]",
        "target_table": "fct_test_nested_forecast",
        "grain": ["amazon_asin", "marketplace_key", "forecast_week_number"],
        "partition_keys": ["marketplace_key"],
        "measurement_basis": "retail_actual",
        "source_timezone": "PST",
        "ecosystem_key": "amazon",
        "platform_key": "amazon_retail",
        "restatement_window_days": 0,
        "staleness_threshold_hours": 384,
        "fields": [
            {"source_path": "marketplaceId", "target_column": "marketplace_key"},
            {"source_path": "startDate", "target_column": "query_period_start_date"},
            {"source_path": "metrics[].groupByKey.asin", "target_column": "amazon_asin"},
            {
                "source_path": "metrics[].groupByKey.releaseDate",
                "target_column": "release_date",
                "nullable": True,
                "null_meaning": "not_yet_available",
            },
            {
                "source_path": "metrics[].metrics.forecasting[].weekNumber",
                "target_column": "forecast_week_number",
            },
            {
                "source_path": "metrics[].metrics.forecasting[].demand.mean",
                "target_column": "forecast_units_mean",
            },
        ],
    }
    raw.update(overrides)
    return contract_from_mapping(raw, where="test")


def _line(marketplace: str, metrics: object) -> dict[str, Any]:
    return {
        "startDate": "2026-11-29",
        "endDate": "2026-12-05",
        "marketplaceId": marketplace,
        "totals": {"orders": {"orderedUnitsWithRevenue": {"units": 9}}},
        "metrics": metrics,
    }


def _product(asin: str, forecasting: object, release: str | None = None) -> dict[str, Any]:
    return {
        "groupByKey": {"asin": asin, "releaseDate": release},
        "metrics": {"forecasting": forecasting},
    }


def _weeks(*means: int) -> list[dict[str, Any]]:
    return [
        {"weekNumber": number, "startDate": "2026-12-06", "demand": {"mean": mean}}
        for number, mean in enumerate(means)
    ]


LINES = (
    _line(
        US,
        [
            _product("B0FIXTUR01", _weeks(10, 11), "2024-01-01"),
            _product("B0FIXTUR92", []),
            _product("B0FIXTUR93", None),
            _product("B0FIXTUR42", _weeks(3)),
        ],
    ),
    _line(CA, [_product("B0FIXTUR01", _weeks(99))]),
)


def _text(lines: tuple[dict[str, Any], ...] = LINES) -> str:
    return "".join(json.dumps(line) + "\n" for line in lines)


DECLARATION: dict[str, object] = {
    "source_system": "vendor_data_kiosk",
    "source_dataset": "analytics_vendorAnalytics_2024_09_30.manufacturingView",
    "source_scope": {"namespace": "vendor_data_kiosk.vendor_group", "value": "fictional"},
    "marketplace": US,
    "option_set": {},
    "period_start": "2026-11-29",
    "period_end": "2026-12-05",
    "source_watermark": None,
    "retrieved_at": "2026-12-07T00:00:00Z",
}


def test_records_expand_down_the_record_path_with_ancestors() -> None:
    rows = map_rows(
        MappingRequest(
            _contract(),
            read(DeliveredFile(_text(), SourceFormat.JSONL_RECORDS, json.dumps(DECLARATION))),
        )
    )
    assert [
        (row["amazon_asin"], row["forecast_week_number"], row["forecast_units_mean"])
        for row in rows
    ] == [
        ("B0FIXTUR01", 0, 10),
        ("B0FIXTUR01", 1, 11),
        ("B0FIXTUR42", 0, 3),
    ]
    assert {row["marketplace_key"] for row in rows} == {US}
    assert rows[0]["query_period_start_date"] == "2026-11-29"
    assert rows[0]["release_date"] == "2024-01-01"
    assert rows[2]["release_date"] is None


def test_null_and_empty_inner_arrays_yield_no_records() -> None:
    lines = (_line(US, [_product("B0FIXTUR92", []), _product("B0FIXTUR93", None)]),)
    result = record_elements(RecordElementsRequest(_contract(), lines, US))
    assert result.elements == ()
    assert (
        record_elements(RecordElementsRequest(_contract(), (_line(US, None),), US)).elements == ()
    )


@pytest.mark.parametrize("member", [7, "B0FIXTUR01", None, []])
def test_a_non_object_array_member_is_refused(member: object) -> None:
    # A malformed member used to be dropped, so the other records published as if complete.
    product = _product("B0FIXTUR01", _weeks(10, 11))
    product["metrics"]["forecasting"].insert(1, member)
    lines = (_line(US, [product, _product("B0FIXTUR42", _weeks(3))]),)
    with pytest.raises(MappingError, match=r"metrics\.forecasting\[1\] is not an object"):
        record_elements(RecordElementsRequest(_contract(), lines, US))
    outer = (_line(US, [_product("B0FIXTUR42", _weeks(3)), member]),)
    with pytest.raises(MappingError, match=r"metrics\[1\] is not an object"):
        record_elements(RecordElementsRequest(_contract(), outer, US))


def test_a_line_without_metrics_is_refused() -> None:
    with pytest.raises(MappingError, match="no `metrics` array"):
        record_elements(RecordElementsRequest(_contract(), ({"marketplaceId": US},), US))


def test_lines_for_another_marketplace_are_excluded_and_counted() -> None:
    result = record_elements(RecordElementsRequest(_contract(), LINES, US))
    assert result.excluded_marketplace_lines == 1
    assert all(element.line["marketplaceId"] == US for element in result.elements)


def test_mapping_refuses_a_manifest_without_a_marketplace() -> None:
    document = read(DeliveredFile(_text(), SourceFormat.JSONL_RECORDS))
    with pytest.raises(MappingError, match="manifest's marketplace"):
        map_rows(MappingRequest(_contract(), document))


def test_compiled_rows_pair_with_mapped_rows_by_ordinal() -> None:
    contract = _contract()
    hierarchy = next(
        pack for pack in load_source_packs(ROOT) if pack.contract_id == "vendor-product-hierarchy"
    )
    pack = replace(
        hierarchy,
        contract_id=contract.contract_id,
        product=IdentityField("vendor_data_kiosk.asin", "metrics[].groupByKey.asin"),
    )
    text = _text()
    manifest = build_manifest(
        BuildManifestRequest(
            declaration=DECLARATION,
            objects=(
                LandedObject("data-0001.jsonl", len(text.encode()), checksum_of(text.encode())),
            ),
            declared_columns=declared_columns_of(text, source_format="jsonl_records"),
        )
    )
    document = read(DeliveredFile(text, SourceFormat.JSONL_RECORDS, json.dumps(DECLARATION)))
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
                first_observed_at=datetime(2026, 12, 7, 3, tzinfo=UTC),
            ),
            published_at=datetime(2026, 12, 7, 4, tzinfo=UTC),
        )
    )
    rows = publication.rowset.rows
    assert len(rows) == len(mapped)
    for row, mapped_row in zip(rows, mapped, strict=True):
        fields = {field.name: field.value for field in row.fields}
        assert fields["metrics[].groupByKey.asin"] == mapped_row["amazon_asin"]
        assert (
            fields["metrics[].metrics.forecasting[].weekNumber"]
            == mapped_row["forecast_week_number"]
        )
        assert fields["marketplaceId"] == US
        assert fields["totals.orders.orderedUnitsWithRevenue.units"] == 9
        product = next(i for i in row.source_identifiers if i.namespace == "vendor_data_kiosk.asin")
        assert product.value == mapped_row["amazon_asin"]


def test_an_error_document_is_refused_with_its_finding() -> None:
    text = json.dumps({"errorMessage": "VendorGroup does not have relevant rights"}) + "\n"
    with pytest.raises(DataKioskErrorDocumentError) as raised:
        read(DeliveredFile(text, SourceFormat.JSONL_RECORDS))
    assert raised.value.finding.startswith(DATA_KIOSK_ERROR_DOCUMENT)


def test_declared_columns_are_canonical_leaf_paths() -> None:
    columns = declared_columns_of(_text(), source_format="jsonl_records")
    assert "metrics[].groupByKey.asin" in columns
    assert "metrics[].metrics.forecasting[].demand.mean" in columns
    assert "marketplaceId" in columns
    assert "metrics" not in columns


def test_record_path_is_required_and_canonical() -> None:
    with pytest.raises(ContractError, match="canonical notation"):
        _contract(record_path=None)
    with pytest.raises(ContractError, match="canonical notation"):
        _contract(record_path="metrics")
    with pytest.raises(ContractError, match="passes through arrays"):
        _contract(record_path="metrics[]")


def test_record_path_is_refused_on_another_format() -> None:
    with pytest.raises(ContractError, match="read only by source_format jsonl_records"):
        _contract(
            source_format="jsonl",
            fields=[{"source_path": "asin", "target_column": "amazon_asin"}],
        )
