# SPDX-License-Identifier: MIT-0
"""Read the pinned Data Kiosk forecast and sourcing snapshots from the lake (ADR-165).

Two `SELECT`s on the batch workgroup, each fenced to one pinned publication with a bound
`publication_id = ?` predicate, as every governed read is. The results are streamed from the
workgroup's result object (`stream_result_rows`): the publisher's Lambda has no Parquet reader,
so no `UNLOAD` is used. Canonical product keys become display ASINs here (`display_asin`).

A-SQL-001 (docs/security-dispositions.md): identifiers are literals in this file and the one
value binds as `?` through `execution.start`; no caller text reaches a statement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Final

from adapters.outbound.athena.execution import (
    StatementRequest,
    await_completion,
    start,
    stream_result_rows,
)
from adapters.outbound.athena.literals import quoted
from domain.forecasting.amazon_generation import AmazonWeekRow, SourcingRow
from domain.forecasting.identity import display_map
from ports.outbound.amazon_forecast import (
    AmazonSnapshotReadRequest,
    AmazonSnapshotReadResult,
    SnapshotRows,
)

if TYPE_CHECKING:  # pragma: no cover
    from types_boto3_athena.client import AthenaClient
    from types_boto3_s3.client import S3Client

__all__ = [
    "AthenaAmazonSnapshotSource",
    "AthenaAmazonTarget",
    "forecast_statement",
    "sourcing_statement",
]

FORECAST_FACT: Final = "fct_vendor_demand_forecast"
SOURCING_FACT: Final = "fct_vendor_sourcing_inventory"
STATEMENT_LIMIT_SECONDS: Final = 300.0

_FORECAST_COLUMNS: Final = (
    "amazon_asin",
    "marketplace_key",
    "query_period_start_date",
    "query_period_end_date",
    "release_date",
    "forecast_week_number",
    "forecast_week_start_date",
    "forecast_week_end_date",
    "forecast_units_mean",
    "forecast_units_p70",
    "forecast_units_p80",
    "forecast_units_p90",
)
_SOURCING_COLUMNS: Final = (
    "amazon_asin",
    "marketplace_key",
    "query_period_start_date",
    "query_period_end_date",
    "open_purchase_order_units",
    "vendor_lead_time_days",
    "confirmed_units",
    "most_recent_submitted_units",
    "net_received_units",
    "sellable_on_hand_units",
    "sellable_in_transit_units",
)


def _statement(table: str, columns: tuple[str, ...], order: tuple[str, ...]) -> str:
    selected = ", ".join(f"CAST({quoted(column)} AS VARCHAR)" for column in columns)
    ordered = ", ".join(quoted(column) for column in order)
    return (
        f"SELECT {selected} FROM {quoted(table)} "  # noqa: S608  # nosec B608
        f"WHERE {quoted('publication_id')} = ? ORDER BY {ordered}"
    )


def forecast_statement() -> str:
    """Return the forecast snapshot's fenced `SELECT`, one row per product and week."""
    return _statement(FORECAST_FACT, _FORECAST_COLUMNS, ("amazon_asin", "forecast_week_number"))


def sourcing_statement() -> str:
    """Return the sourcing snapshot's fenced `SELECT`, one row per product."""
    return _statement(SOURCING_FACT, _SOURCING_COLUMNS, ("amazon_asin",))


def _int(value: str | None) -> int | None:
    return None if value is None or value == "" else int(value)


def _required_int(value: str | None) -> int:
    parsed = _int(value)
    if parsed is None:
        raise ValueError("a required forecast column is null.")
    return parsed


def _day(value: str | None) -> date | None:
    return None if value is None or value == "" else date.fromisoformat(value[:10])


def _required_day(value: str | None) -> date:
    parsed = _day(value)
    if parsed is None:
        raise ValueError("a required forecast date is null.")
    return parsed


def _decimal(value: str | None) -> Decimal | None:
    return None if value is None or value == "" else Decimal(value)


def _period(rows: list[list[str | None]]) -> SnapshotRows:
    """Return the one query period and marketplace a snapshot's rows carry."""
    periods = {(row[1], row[2], row[3]) for row in rows}
    if not periods:
        return SnapshotRows(None, None, None)
    if len(periods) != 1:
        raise ValueError("one snapshot carries one marketplace and query period.")
    marketplace, first, last = next(iter(periods))
    return SnapshotRows(_day(first), _day(last), marketplace)


@dataclass(frozen=True, slots=True)
class AthenaAmazonTarget:
    """The batch workgroup and the CURRENT database the snapshots are read from."""

    workgroup: str
    database: str
    athena: AthenaClient
    s3: S3Client


class AthenaAmazonSnapshotSource:
    """`AmazonSnapshotSourcePort` over Athena."""

    def __init__(self, target: AthenaAmazonTarget) -> None:
        self._target = target

    def _rows(self, sql: str, publication_id: str, cells: int) -> list[list[str | None]]:
        target = self._target
        execution_id = start(
            target.athena,
            StatementRequest(
                sql=sql,
                parameters=(publication_id,),
                workgroup=target.workgroup,
                database=target.database,
                reuse_minutes=0,
            ),
        )
        outcome = await_completion(target.athena, execution_id, limit=STATEMENT_LIMIT_SECONDS)
        return list(stream_result_rows(target.s3, outcome, execution_id=execution_id, cells=cells))

    def read(self, request: AmazonSnapshotReadRequest) -> AmazonSnapshotReadResult:
        """Read both pinned snapshots; a sourcing pin of None reads no sourcing rows."""
        forecast = self._rows(forecast_statement(), request.forecast.publication_id, 12)
        sourcing = (
            []
            if request.sourcing is None
            else self._rows(sourcing_statement(), request.sourcing.publication_id, 11)
        )
        shown = display_map(str(row[0]) for row in [*forecast, *sourcing]).by_canonical
        return AmazonSnapshotReadResult(
            forecast_rows=tuple(
                AmazonWeekRow(
                    asin=shown[str(row[0])],
                    week_number=_required_int(row[5]),
                    week_start=_required_day(row[6]),
                    week_end=_required_day(row[7]),
                    mean=_int(row[8]),
                    p70=_int(row[9]),
                    p80=_int(row[10]),
                    p90=_int(row[11]),
                    release_date=_day(row[4]),
                )
                for row in forecast
            ),
            forecast=_period(forecast),
            sourcing_rows=tuple(
                SourcingRow(
                    asin=shown[str(row[0])],
                    open_purchase_order_units=_int(row[4]),
                    vendor_lead_time_days=_decimal(row[5]),
                    confirmed_units=_int(row[6]),
                    most_recent_submitted_units=_int(row[7]),
                    net_received_units=_int(row[8]),
                    sellable_on_hand_units=_int(row[9]),
                    sellable_in_transit_units=_int(row[10]),
                )
                for row in sourcing
            ),
            sourcing=_period(sourcing),
        )
