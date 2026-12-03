# SPDX-License-Identifier: MIT-0
"""Load contracts/saturation/campaign-spend-response.yaml into the typed policy (ADR-164).

Refused whole on an unknown key, a missing key or a wrong type, as the demand-forecast policy
loader is, so a typo stops a bake instead of changing a curve. Decimal values are quoted strings
in the file, so no float rounding enters a gate value.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, cast

import yaml

from domain.saturation.policy import (
    EligibilityPolicy,
    FitPolicy,
    GatePolicy,
    ReasonText,
    ServingPolicy,
    SimulationPolicy,
    SimulationRefusal,
    SpendResponsePolicy,
    StorePolicy,
    Unavailable,
    WeeksPolicy,
    WithheldReason,
)

if TYPE_CHECKING:  # pragma: no cover
    from enum import StrEnum

POLICY_PATH = Path("contracts/saturation/campaign-spend-response.yaml")
SECTIONS = (
    "schema_version",
    "weeks",
    "eligibility",
    "fit",
    "gate",
    "withheld_precedence",
    "refusals",
    "unavailable",
    "readout",
    "simulation",
    "store",
    "labels",
    "serving",
)


class PolicyError(ValueError):
    """The policy file is malformed or outside its contract; the message names the key."""


@dataclass(frozen=True, slots=True)
class LoadedPolicy:
    """The typed policy with the file's SHA-256."""

    policy: SpendResponsePolicy
    sha256: str


def _mapping(value: object, where: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise PolicyError(f"{where} must be a mapping")
    items = cast("Mapping[object, object]", value).items()
    return {str(key): item for key, item in items}


def _keys(document: Mapping[str, object], allowed: tuple[str, ...], where: str) -> None:
    missing = sorted(set(allowed) - set(document))
    unknown = sorted(set(document) - set(allowed))
    if missing or unknown:
        raise PolicyError(f"{where}: missing {missing}, unknown {unknown}")


def _int(document: Mapping[str, object], key: str, where: str) -> int:
    value = document[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise PolicyError(f"{where}.{key} must be a whole number")
    return value


def _str(document: Mapping[str, object], key: str, where: str) -> str:
    value = document[key]
    if not isinstance(value, str) or not value.strip():
        raise PolicyError(f"{where}.{key} must be a non-empty string")
    return value


def _decimal_text(value: object, where: str) -> Decimal:
    if not isinstance(value, str):
        raise PolicyError(f"{where} must be a quoted decimal string")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise PolicyError(f"{where} must be a decimal string") from None
    if not number.is_finite():
        raise PolicyError(f"{where} must be finite")
    return number


def _decimal(document: Mapping[str, object], key: str, where: str) -> Decimal:
    return _decimal_text(document[key], f"{where}.{key}")


def _list(document: Mapping[str, object], key: str, where: str) -> list[object]:
    value = document[key]
    if not isinstance(value, list):
        raise PolicyError(f"{where}.{key} must be a list")
    return list(cast("list[object]", value))


def _weeks(raw: Mapping[str, object]) -> WeeksPolicy:
    _keys(raw, ("max_weeks", "reference_weeks"), "weeks")
    return WeeksPolicy(_int(raw, "max_weeks", "weeks"), _int(raw, "reference_weeks", "weeks"))


def _eligibility(raw: Mapping[str, object]) -> EligibilityPolicy:
    counts = ("min_weeks_per_level", "min_spend_levels", "min_moved_held_out_weeks")
    _keys(raw, ("min_usable_weeks", "level_step", *counts), "eligibility")
    return EligibilityPolicy(
        _int(raw, "min_usable_weeks", "eligibility"),
        _decimal(raw, "level_step", "eligibility"),
        *(_int(raw, key, "eligibility") for key in counts),
    )


def _fit(raw: Mapping[str, object]) -> FitPolicy:
    _keys(raw, ("draws", "attempts_max", "seed", "significant_digits", "quantile_rule"), "fit")
    return FitPolicy(
        draws=_int(raw, "draws", "fit"),
        attempts_max=_int(raw, "attempts_max", "fit"),
        seed=_str(raw, "seed", "fit"),
        significant_digits=_int(raw, "significant_digits", "fit"),
        quantile_rule=_str(raw, "quantile_rule", "fit"),
    )


def _gate(raw: Mapping[str, object]) -> GatePolicy:
    bounds = ("mae_ratio_max", "b_p10_min", "b_p90_max")
    _keys(raw, ("held_out_weeks", *bounds, "range_quantiles", "min_range_hit_share"), "gate")
    quantiles = _list(raw, "range_quantiles", "gate")
    if len(quantiles) != 2:  # noqa: PLR2004 -- a range has two ends
        raise PolicyError("gate.range_quantiles must hold exactly two quantiles")
    low, high = (_decimal_text(item, "gate.range_quantiles") for item in quantiles)
    return GatePolicy(
        _int(raw, "held_out_weeks", "gate"),
        *(_decimal(raw, key, "gate") for key in bounds),
        range_low=low,
        range_high=high,
        min_range_hit_share=_decimal(raw, "min_range_hit_share", "gate"),
    )


def _reason_text(raw: Mapping[str, object], where: str, *, next_step: bool) -> ReasonText:
    _keys(raw, ("text", "next_step") if next_step else ("text",), where)
    return ReasonText(
        _str(raw, "text", where), _str(raw, "next_step", where) if next_step else None
    )


def _precedence(value: object) -> tuple[tuple[WithheldReason, ReasonText], ...]:
    if not isinstance(value, list):
        raise PolicyError("withheld_precedence must be a list")
    found: list[tuple[WithheldReason, ReasonText]] = []
    for position, item in enumerate(cast("list[object]", value)):
        where = f"withheld_precedence[{position}]"
        entry = _mapping(item, where)
        _keys(entry, ("code", "text", "next_step"), where)
        code = _str(entry, "code", where)
        if code not in set(WithheldReason):
            raise PolicyError(f"{where}.code {code!r} is not a withheld reason")
        found.append(
            (
                WithheldReason(code),
                _reason_text({k: entry[k] for k in ("text", "next_step")}, where, next_step=True),
            )
        )
    return tuple(found)


def _coded[E: StrEnum](
    value: object, codes: type[E], where: str
) -> tuple[tuple[E, ReasonText], ...]:
    # An unavailable reason tells the user what to do next; a simulation refusal doesn't.
    next_step = codes is Unavailable
    raw = _mapping(value, where)
    _keys(raw, tuple(str(code) for code in codes), where)
    return tuple(
        (
            code,
            _reason_text(
                _mapping(raw[str(code)], f"{where}.{code}"), f"{where}.{code}", next_step=next_step
            ),
        )
        for code in codes
    )


def _simulation(raw: Mapping[str, object]) -> SimulationPolicy:
    _keys(raw, ("horizons_weeks", "max_weekly_amount"), "simulation")
    horizons = _list(raw, "horizons_weeks", "simulation")
    if not all(isinstance(item, int) and not isinstance(item, bool) for item in horizons):
        raise PolicyError("simulation.horizons_weeks must be whole numbers")
    return SimulationPolicy(
        tuple(cast("list[int]", horizons)), _decimal(raw, "max_weekly_amount", "simulation")
    )


def _store(raw: Mapping[str, object]) -> StorePolicy:
    _keys(raw, ("entries_target", "entries_max", "shard_search_factor"), "store")
    return StorePolicy(
        _int(raw, "entries_target", "store"),
        _int(raw, "entries_max", "store"),
        _decimal(raw, "shard_search_factor", "store"),
    )


def _labels(raw: Mapping[str, object]) -> tuple[tuple[str, str], ...]:
    return tuple((name, _str(raw, name, "labels")) for name in raw)


def _serving(raw: Mapping[str, object]) -> ServingPolicy:
    _keys(raw, ("list_max", "chat_variant"), "serving")
    return ServingPolicy(_int(raw, "list_max", "serving"), _str(raw, "chat_variant", "serving"))


def parse_policy(document: object) -> SpendResponsePolicy:
    """Return the typed policy, refusing any structural or value defect as `PolicyError`."""
    root = _mapping(document, "policy")
    _keys(root, SECTIONS, "policy")
    readout = _mapping(root["readout"], "readout")
    _keys(readout, ("flattening_b_p90_max",), "readout")
    try:
        return SpendResponsePolicy(
            schema_version=_int(root, "schema_version", "policy"),
            weeks=_weeks(_mapping(root["weeks"], "weeks")),
            eligibility=_eligibility(_mapping(root["eligibility"], "eligibility")),
            fit=_fit(_mapping(root["fit"], "fit")),
            gate=_gate(_mapping(root["gate"], "gate")),
            withheld_precedence=_precedence(root["withheld_precedence"]),
            refusals=_coded(root["refusals"], SimulationRefusal, "refusals"),
            unavailable=_coded(root["unavailable"], Unavailable, "unavailable"),
            flattening_b_p90_max=_decimal(readout, "flattening_b_p90_max", "readout"),
            simulation=_simulation(_mapping(root["simulation"], "simulation")),
            store=_store(_mapping(root["store"], "store")),
            labels=_labels(_mapping(root["labels"], "labels")),
            serving=_serving(_mapping(root["serving"], "serving")),
        )
    except PolicyError:
        raise
    except ValueError as error:
        raise PolicyError(str(error)) from None


def load_policy(path: Path) -> LoadedPolicy:
    """Read, hash and parse the policy file (always `yaml.safe_load`)."""
    raw = path.read_bytes()
    try:
        document: object = yaml.safe_load(raw.decode("utf-8"))
    except yaml.YAMLError as error:
        raise PolicyError(f"{path.name} is not valid YAML: {error}") from None
    return LoadedPolicy(parse_policy(document), hashlib.sha256(raw).hexdigest())
