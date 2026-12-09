# SPDX-License-Identifier: MIT-0
"""The Amazon forecast tools answer from stored figures with their labels (ADR-165).

A chat answer that totalled weeks itself, called a sum of P80s "the P80", read an estimate as
an order, or dropped the stream a figure measures would mislead a planner in plain words.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import pytest
from amazon_forecast_support import POLICY, VALUES, FakeAmazonReader

from adapters.inbound.forecast_read.amazon_service import AmazonForecastReadService
from adapters.inbound.forecast_read.service import ReadContext
from adapters.inbound.tool_handlers.forecast_amazon import (
    ACCURACY_RENDERING,
    BACKORDER_RENDERING,
    BAND_SUM_TOTAL,
    ESTIMATE_RENDERING,
    AmazonForecastTool,
    AmazonToolRequest,
    band_sum_sell_in,
    handle_amazon,
)
from domain.narrative.publication import QualifierKind
from domain.narrative.shaped_response import ShapedResponse, UnitKind
from domain.shared_kernel.errors import ValidationError
from domain.shared_kernel.provenance import FreshnessStatus, MeasurementBasis
from ports.outbound.amazon_forecast import AmazonOutcome

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-165")]

NOW = datetime(2026, 12, 9, 9, tzinfo=UTC)


def _answer(
    tool: AmazonForecastTool, reader: FakeAmazonReader | None = None, **arguments: Any
) -> ShapedResponse:
    service = AmazonForecastReadService(reader or FakeAmazonReader(), VALUES, POLICY)
    request = AmazonToolRequest(tool, arguments, NOW, "c" * 32)
    return handle_amazon(request, service, ReadContext(NOW, time.monotonic() + 60)).response


def _kinds(response: ShapedResponse) -> list[QualifierKind]:
    return [qualifier.kind for qualifier in response.metadata.qualifiers]


def test_the_list_returns_stored_totals_labelled_as_amazon_sell_through() -> None:
    response = _answer(AmazonForecastTool.LIST)
    first = response.data.values[0]
    # 13 weekly means of 20 units, stored by the publisher.
    assert (first["asin"], first["window_weeks"], first["mean"], first["p80"]) == (
        "B0FIXTUR01",
        13,
        "260",
        "286",
    )
    assert response.data.units is not None
    assert response.data.units.kind is UnitKind.COUNT
    assert response.metadata.measurement_basis == (MeasurementBasis.AMAZON_FORECAST,)
    assert _kinds(response) == [
        QualifierKind.STREAM,
        QualifierKind.ACCURACY_NOT_MEASURED,
        QualifierKind.BAND_SUM,
    ]
    assert ACCURACY_RENDERING in response.narrative
    assert BAND_SUM_TOTAL in response.narrative
    assert response.data.additivity is not None


@pytest.mark.parametrize("view", [4, 8])
def test_a_view_returns_its_stored_window(view: int) -> None:
    response = _answer(AmazonForecastTool.LIST, view_weeks=view)
    assert response.data.values[0]["mean"] == str(20 * view)


def test_query_returns_each_week_in_every_band() -> None:
    response = _answer(AmazonForecastTool.QUERY, asins=["b0fixtur01 "], view_weeks=4)
    assert [row["week_number"] for row in response.data.values] == [0, 1, 2, 3]
    assert {(row["mean"], row["p70"], row["p80"], row["p90"]) for row in response.data.values} == {
        ("20", "21", "22", "24")
    }
    assert any(
        "4-week forecast total for B0FIXTUR01: mean 80 units, P80 88 units" in line
        for line in response.narrative
    )


def test_compare_states_a_product_not_in_amazons_forecast() -> None:
    response = _answer(AmazonForecastTool.COMPARE, asins=["B0FIXTUR01", "B0FIXTUR92"])
    assert [row["asin"] for row in response.data.values] == ["B0FIXTUR01"]
    assert "B0FIXTUR92 is not in Amazon's forecast." in response.narrative


def test_the_sell_in_estimate_carries_estimate_and_band_sum_but_not_the_accuracy_line() -> None:
    response = _answer(AmazonForecastTool.SELL_IN, asins=["B0FIXTUR01"])
    (row,) = response.data.values
    # Lead time 10.5 days rounds up to 2 weeks: P80 22 + 22 = 44, minus 3 on-hand and 5 open PO.
    assert (row["band"], row["sell_in_estimate"], row["band_sum_over_lead_time"]) == (
        "p80",
        "36",
        "44",
    )
    assert (row["lead_time_weeks"], row["sellable_in_transit_units"]) == (2, "100")
    kinds = _kinds(response)
    assert QualifierKind.ESTIMATE in kinds
    assert QualifierKind.BAND_SUM in kinds
    assert QualifierKind.ACCURACY_NOT_MEASURED not in kinds
    assert ESTIMATE_RENDERING in response.narrative
    assert band_sum_sell_in("p80") in response.narrative
    assert "not the P80 of lead-time demand" in band_sum_sell_in("p80")
    streams = {
        qualifier.rendering
        for qualifier in response.metadata.qualifiers
        if qualifier.kind is QualifierKind.STREAM
    }
    assert len(streams) == 2
    assert all(
        "will order" not in line or "not what Amazon will order" in line
        for line in response.narrative
    )


def test_a_p90_sell_in_names_its_own_band_sum() -> None:
    response = _answer(AmazonForecastTool.SELL_IN, asins=["B0FIXTUR01"], band="p90")
    (row,) = response.data.values
    assert (row["band"], row["sell_in_estimate"]) == ("p90", str(24 + 24 - 8))
    assert band_sum_sell_in("p90") in response.narrative


@pytest.mark.parametrize(
    ("asin", "code"),
    [("B0FIXTUR07", "LEAD_TIME_UNAVAILABLE"), ("B0FIXTUR58", "SOURCING_ROW_ABSENT")],
)
def test_a_withheld_sell_in_names_its_reason_and_no_estimate(asin: str, code: str) -> None:
    response = _answer(AmazonForecastTool.SELL_IN, asins=[asin])
    (row,) = response.data.values
    assert (row["sell_in_estimate"], row["withheld_reason"]) == (None, code)
    assert any(line.endswith(f"(withheld as {code}).") for line in response.narrative)
    assert QualifierKind.ESTIMATE not in _kinds(response)


def test_negative_on_hand_is_stated_with_the_amazon_inventory_stream() -> None:
    response = _answer(AmazonForecastTool.SELL_IN, asins=["B0FIXTUR11"])
    (row,) = response.data.values
    assert row["sellable_on_hand_units"] == "-40"
    assert any("Amazon inventory" in line for line in response.narrative)
    # A1: the backorder reading is the tool's, so the answer needs no reading of its own.
    assert QualifierKind.BACKORDER in _kinds(response)
    assert BACKORDER_RENDERING in response.narrative


def test_positive_on_hand_carries_no_backorder_qualifier() -> None:
    response = _answer(AmazonForecastTool.SELL_IN, asins=["B0FIXTUR01"])
    assert QualifierKind.BACKORDER not in _kinds(response)


def test_no_generation_is_answered_no_amazon_forecast() -> None:
    reader = FakeAmazonReader(stored=None, attempt=AmazonOutcome.NO_FORECAST_INPUT)
    response = _answer(AmazonForecastTool.SELL_IN, reader, asins=["B0FIXTUR01"])
    assert response.data.values == ()
    assert any("(NO_AMAZON_FORECAST)" in line for line in response.narrative)


def test_a_failed_last_run_marks_the_answer_stale() -> None:
    response = _answer(AmazonForecastTool.LIST, FakeAmazonReader(attempt=AmazonOutcome.FAILED))
    assert response.metadata.freshness_status is FreshnessStatus.STALE
    assert QualifierKind.STALE in _kinds(response)


@pytest.mark.parametrize(
    ("tool", "arguments", "rule"),
    [
        (AmazonForecastTool.QUERY, {"asins": ["B0FIXTUR01", "b0fixtur01"]}, "asins_unique"),
        (AmazonForecastTool.QUERY, {"asins": []}, "asins_count"),
        (AmazonForecastTool.COMPARE, {"asins": ["B0FIXTUR01"]}, "asins_count"),
        (AmazonForecastTool.LIST, {"view_weeks": 48}, "view_unknown"),
        (AmazonForecastTool.SELL_IN, {"asins": ["B0FIXTUR01"], "band": "mean"}, "band_unknown"),
        (AmazonForecastTool.LIST, {"asin": "short"}, "asin_format"),
        (AmazonForecastTool.LIST, {"target": "units_ordered"}, "unknown_argument"),
    ],
)
def test_a_malformed_argument_is_refused_with_its_rule(
    tool: AmazonForecastTool, arguments: dict[str, object], rule: str
) -> None:
    with pytest.raises(ValidationError) as raised:
        _answer(tool, None, **arguments)
    assert str(raised.value.code) == "ADLY-FORECAST_READ-0005"
    assert raised.value.context["rule"] == rule
