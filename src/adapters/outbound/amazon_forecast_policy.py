# SPDX-License-Identifier: MIT-0
"""Load contracts/forecasting/amazon-demand-forecast.yaml into the typed policy (ADR-165).

Refused whole on an unknown key, a missing key or a wrong type, so a typo stops a publish
instead of changing a served figure. The value rules are the domain policy's.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import yaml

from domain.forecasting.amazon_generation import (
    AccuracyState,
    AmazonForecastPolicy,
    AmazonServingLimits,
    Band,
    ForecastStream,
    ServedFigure,
)

__all__ = [
    "AMAZON_POLICY_PATH",
    "AmazonForecastInput",
    "AmazonPolicyError",
    "LoadedAmazonPolicy",
    "load_amazon_policy",
]

AMAZON_POLICY_PATH = Path("contracts/forecasting/amazon-demand-forecast.yaml")

_TOP = frozenset({"schema_version", "input", "bands", "serving", "accuracy", "sell_in", "streams"})
_INPUT = frozenset({"forecast", "sourcing", "product_metadata", "week_starts_on", "horizon_weeks"})
_SERVING = frozenset(
    {
        "stale_after_days",
        "page_rows",
        "tool_list_max",
        "compare_max_asins",
        "views",
        "default_view_weeks",
        "served_weeks",
        "rank_by",
        "search",
        "title_max_bytes",
        "item_max_bytes",
        "max_asins",
    }
)
_ACCURACY = frozenset({"state", "score_after_weekly_snapshots"})
_SELL_IN = frozenset(
    {
        "bands",
        "default_band",
        "lead_time_rounding",
        "subtract_in_transit",
        "open_po_source",
        "alignment",
    }
)
_FIXED = {
    ("serving", "rank_by"): "mean_13w",
    ("serving", "search"): "exact_asin",
    ("sell_in", "lead_time_rounding"): "ceil_week",
    ("sell_in", "subtract_in_transit"): False,
    ("sell_in", "open_po_source"): "sourcing_view",
    ("sell_in", "alignment"): "same_marketplace_query_period_and_observed_day",
}
"""Choices the owner made (P5) that the code implements one way only; any other value refuses."""


class AmazonPolicyError(ValueError):
    """The Amazon forecast policy is malformed or outside its contract."""


@dataclass(frozen=True, slots=True)
class AmazonForecastInput:
    """The lake tables the publisher reads and the forecast horizon they hold."""

    forecast: str
    sourcing: str
    product_metadata: str
    week_starts_on: int
    horizon_weeks: int


@dataclass(frozen=True, slots=True)
class LoadedAmazonPolicy:
    """The typed policy, its input tables and the file's SHA-256 (part of the input digest)."""

    policy: AmazonForecastPolicy
    input: AmazonForecastInput
    sha256: str


def _section(raw: object, keys: frozenset[str], where: str) -> Mapping[str, object]:
    if not isinstance(raw, Mapping):
        raise AmazonPolicyError(f"{where} must be a mapping")
    section = {str(key): value for key, value in cast("Mapping[object, object]", raw).items()}
    if frozenset(section) != keys:
        raise AmazonPolicyError(
            f"{where} keys differ: missing {sorted(keys - set(section))}, "
            f"unknown {sorted(set(section) - keys)}"
        )
    return section


def _int(section: Mapping[str, object], key: str, where: str) -> int:
    value = section[key]
    if not isinstance(value, int) or isinstance(value, bool):
        raise AmazonPolicyError(f"{where}.{key} must be an integer")
    return value


def _ints(section: Mapping[str, object], key: str, where: str) -> tuple[int, ...]:
    value = section[key]
    if not isinstance(value, list) or not all(
        isinstance(item, int) and not isinstance(item, bool) for item in cast("list[object]", value)
    ):
        raise AmazonPolicyError(f"{where}.{key} must be a list of integers")
    return tuple(cast("list[int]", value))


def _text(section: Mapping[str, object], key: str, where: str) -> str:
    value = section[key]
    if not isinstance(value, str) or not value:
        raise AmazonPolicyError(f"{where}.{key} must be text")
    return value


def _bands(value: object, where: str) -> tuple[Band, ...]:
    if not isinstance(value, list):
        raise AmazonPolicyError(f"{where} must be a list")
    try:
        return tuple(Band(str(item)) for item in cast("list[object]", value))
    except ValueError as error:
        raise AmazonPolicyError(f"{where}: {error}") from None


def _check_fixed(sections: Mapping[str, Mapping[str, object]]) -> None:
    for (name, key), expected in _FIXED.items():
        if sections[name][key] != expected:
            raise AmazonPolicyError(f"{name}.{key} must be {expected!r}")


def _streams(raw: object) -> dict[ServedFigure, ForecastStream]:
    section = _section(raw, frozenset(item.value for item in ServedFigure), "streams")
    try:
        return {ServedFigure(key): ForecastStream(str(value)) for key, value in section.items()}
    except ValueError as error:
        raise AmazonPolicyError(f"streams: {error}") from None


def load_amazon_policy(path: Path) -> LoadedAmazonPolicy:
    """Read and validate the policy file; raise `AmazonPolicyError` naming the first fault."""
    body = path.read_bytes()
    document = _section(yaml.safe_load(body), _TOP, "policy")
    if document["schema_version"] != 1:
        raise AmazonPolicyError("schema_version must be 1")
    sections = {
        "input": _section(document["input"], _INPUT, "input"),
        "serving": _section(document["serving"], _SERVING, "serving"),
        "accuracy": _section(document["accuracy"], _ACCURACY, "accuracy"),
        "sell_in": _section(document["sell_in"], _SELL_IN, "sell_in"),
    }
    _check_fixed(sections)
    if _bands(document["bands"], "bands") != tuple(Band):
        raise AmazonPolicyError("bands must be mean, p70, p80 and p90, in that order")
    source, serving, accuracy, sell_in = (
        sections["input"],
        sections["serving"],
        sections["accuracy"],
        sections["sell_in"],
    )
    try:
        policy = AmazonForecastPolicy(
            served_weeks=_int(serving, "served_weeks", "serving"),
            views=_ints(serving, "views", "serving"),
            default_view_weeks=_int(serving, "default_view_weeks", "serving"),
            sell_in_bands=_bands(sell_in["bands"], "sell_in.bands"),
            default_band=Band(_text(sell_in, "default_band", "sell_in")),
            limits=AmazonServingLimits(
                stale_after_days=_int(serving, "stale_after_days", "serving"),
                page_rows=_int(serving, "page_rows", "serving"),
                tool_list_max=_int(serving, "tool_list_max", "serving"),
                compare_max_asins=_int(serving, "compare_max_asins", "serving"),
                title_max_bytes=_int(serving, "title_max_bytes", "serving"),
                item_max_bytes=_int(serving, "item_max_bytes", "serving"),
                max_asins=_int(serving, "max_asins", "serving"),
            ),
            streams=_streams(document["streams"]),
            accuracy=AccuracyState(_text(accuracy, "state", "accuracy")),
            score_after_weekly_snapshots=_int(accuracy, "score_after_weekly_snapshots", "accuracy"),
        )
        loaded_input = AmazonForecastInput(
            forecast=_text(source, "forecast", "input"),
            sourcing=_text(source, "sourcing", "input"),
            product_metadata=_text(source, "product_metadata", "input"),
            week_starts_on=_int(source, "week_starts_on", "input"),
            horizon_weeks=_int(source, "horizon_weeks", "input"),
        )
    except ValueError as error:
        if isinstance(error, AmazonPolicyError):
            raise
        raise AmazonPolicyError(str(error)) from None
    if loaded_input.horizon_weeks < policy.served_weeks:
        raise AmazonPolicyError("input.horizon_weeks must cover serving.served_weeks")
    return LoadedAmazonPolicy(policy, loaded_input, hashlib.sha256(body).hexdigest())
