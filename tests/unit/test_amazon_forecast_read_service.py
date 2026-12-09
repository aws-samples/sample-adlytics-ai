# SPDX-License-Identifier: MIT-0
"""The Amazon forecast read service returns stored figures and honest freshness (ADR-165).

A read that mixed two generations, computed a figure, or reported a stale forecast as fresh
would show planners numbers no stored generation holds.
"""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from amazon_forecast_support import (
    GENERATION,
    POLICY,
    VALUES,
    FakeAmazonReader,
)

from adapters.inbound.forecast_read.amazon_service import AmazonForecastReadService
from adapters.inbound.forecast_read.service import ReadContext
from domain.shared_kernel.errors import AdlyticsError, ValidationError
from ports.outbound.amazon_forecast import AmazonOutcome

pytestmark = [pytest.mark.unit, pytest.mark.covers("ADR-165")]

NOW = datetime(2026, 12, 9, 9, tzinfo=UTC)


def _context(now: datetime = NOW) -> ReadContext:
    return ReadContext(now, time.monotonic() + 10)


def _service(
    reader: FakeAmazonReader | None = None,
) -> tuple[AmazonForecastReadService, FakeAmazonReader]:
    used = reader or FakeAmazonReader()
    return AmazonForecastReadService(used, VALUES, POLICY), used


def test_the_list_serves_page_one_from_meta_with_two_reads() -> None:
    service, reader = _service()
    listed = service.list_page(1, _context())
    assert listed.outcome == "complete"
    assert [kind for kind, _ in reader.calls] == ["current", "meta"]
    assert [row.asin for row in listed.rows] == [
        "B0FIXTUR01",
        "B0FIXTUR07",
        "B0FIXTUR11",
        "B0FIXTUR58",
    ]
    assert listed.accuracy == "not_yet_measured"
    assert listed.chronos_available is False
    assert listed.default_band == "p80"
    thirteen = next(total for total in listed.rows[0].totals if total.window_weeks == 13)
    # 13 weekly means of 20 units, summed by the publisher: 260 units of 1P sell-through.
    assert (thirteen.mean.display, thirteen.mean.stream) == ("260", "1p_sell_through")
    assert thirteen.p80.display == "286"


def test_a_page_past_the_last_is_refused() -> None:
    service, _ = _service()
    with pytest.raises(ValidationError):
        service.list_page(2, _context())


def test_a_product_detail_carries_its_sell_in_and_inputs_with_streams() -> None:
    service, reader = _service()
    detail = service.detail("B0FIXTUR01", _context())
    assert detail.outcome == "found"
    assert [kind for kind, _ in reader.calls] == ["current", "meta", "product"]
    product = detail.product
    assert product is not None
    estimates = {item.band: item for item in product.sell_in}
    # Lead time 10.5 days rounds up to 2 weeks: P80 22 + 22 = 44, minus 3 on-hand and 5 open PO.
    p80 = estimates["p80"].estimate
    assert p80 is not None
    assert (p80.display, p80.stream) == ("36", "1p_sell_in")
    inputs = product.sell_in_inputs
    assert inputs is not None
    assert inputs.sellable_in_transit_units is not None
    assert (inputs.sellable_in_transit_units.display, inputs.sellable_in_transit_units.stream) == (
        "100",
        "amazon_inventory",
    )
    assert inputs.vendor_lead_time_days is not None
    assert (inputs.vendor_lead_time_days.display, inputs.vendor_lead_time_days.stream) == (
        "10.5",
        "1p_sell_in",
    )


@pytest.mark.parametrize(
    ("asin", "withheld"),
    [("B0FIXTUR07", "LEAD_TIME_UNAVAILABLE"), ("B0FIXTUR58", "SOURCING_ROW_ABSENT")],
)
def test_a_withheld_sell_in_states_its_reason(asin: str, withheld: str) -> None:
    service, _ = _service()
    product = service.detail(asin, _context()).product
    assert product is not None
    assert {item.withheld for item in product.sell_in} == {withheld}
    assert all(item.estimate is None for item in product.sell_in)


def test_negative_on_hand_is_served_as_amazon_inventory() -> None:
    service, _ = _service()
    product = service.detail("B0FIXTUR11", _context()).product
    assert product is not None
    assert product.sell_in_inputs is not None
    on_hand = product.sell_in_inputs.sellable_on_hand_units
    assert on_hand is not None
    assert (on_hand.value, on_hand.stream) == ("-40", "amazon_inventory")


def test_a_product_not_in_the_forecast_says_so() -> None:
    service, _ = _service()
    detail = service.detail("B0FIXTUR92", _context())
    assert (detail.outcome, detail.product, detail.withheld_reason) == (
        "not_in_forecast",
        None,
        None,
    )


def test_no_generation_serves_no_generation_with_unavailable_freshness() -> None:
    service, _ = _service(FakeAmazonReader(stored=None, attempt=AmazonOutcome.NO_FORECAST_INPUT))
    listed = service.list_page(1, _context())
    status = service.status(_context())
    assert (listed.outcome, listed.rows, listed.freshness.state) == (
        "no_generation",
        (),
        "unavailable",
    )
    assert status.outcome == "no_generation"
    assert status.last_attempt is not None
    assert status.last_attempt.outcome == "no_forecast_input"


def test_freshness_ages_from_the_forecast_observed_day() -> None:
    service, _ = _service()
    fresh = service.status(_context(datetime(2026, 12, 23, tzinfo=UTC))).freshness
    stale = service.status(_context(datetime(2026, 12, 24, tzinfo=UTC))).freshness
    assert (fresh.state, fresh.age_days) == ("fresh", 16)
    assert (stale.state, stale.age_days, stale.causes) == ("stale", 17, ("age_over_limit",))


def test_a_failed_last_run_makes_the_served_generation_stale() -> None:
    service, _ = _service(FakeAmazonReader(attempt=AmazonOutcome.FAILED))
    freshness = service.status(_context()).freshness
    assert (freshness.state, freshness.causes) == ("stale", ("last_run_failed",))


def test_status_reports_the_next_amazon_check() -> None:
    service, _ = _service()
    status = service.status(_context())
    assert status.next_check_at == "2026-12-09T14:00:00Z"
    assert status.generation is not None
    assert status.generation.generation_id == GENERATION
    assert status.generation.aligned


def test_a_missing_meta_is_refused_store_incomplete() -> None:
    reader = FakeAmazonReader()
    service, _ = _service(reader)
    reader.read_meta = lambda _generation_id: None  # type: ignore[method-assign]
    with pytest.raises(AdlyticsError) as raised:
        service.list_page(1, _context())
    assert str(raised.value.code) == "ADLY-FORECAST_READ-0008"


def test_chronos_availability_follows_the_deployment_switch() -> None:
    service = AmazonForecastReadService(
        FakeAmazonReader(), replace(VALUES, chronos_enabled=True), POLICY
    )
    assert service.status(_context()).chronos_available is True
