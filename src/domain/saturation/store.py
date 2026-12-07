# SPDX-License-Identifier: MIT-0
"""Stored spend-response records and their curve-shard codec (ADR-164).

The bake builds one record per campaign once and never recomputes it. Every float is rounded when
the record is built (spend to cents, so the fitted range never exceeds observed spend; every other
float to `fit.significant_digits`), and every figure the block, the page route and chat show is
computed from the rounded record, so all three agree exactly. Draws and
residuals are held as `array('d')`: no Decimal before display (review finding 4).
"""

from __future__ import annotations

import hashlib
import math
from array import array
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, Final, cast

from domain.saturation.policy import WithheldReason
from domain.saturation.weekly import SpendResponseSpan

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Iterable

    from domain.saturation.policy import SpendResponsePolicy
    from domain.saturation.weekly import CampaignKey

CURVE_SHARD_KIND: Final = "campaign_spend_response_shard"


class CurveState(StrEnum):
    """A published curve's shape over its fitted spend range."""

    FLATTENING = "flattening"
    STILL_RISING = "still_rising"


def significant(value: float, digits: int) -> float:
    """Round a finite float to `digits` significant digits; idempotent."""
    if not math.isfinite(value):
        raise ValueError("a stored spend-response figure must be finite.")
    return float(f"{value:.{digits - 1}e}")


def cents(value: float) -> float:
    """Round a finite money figure to 2 decimal places; idempotent."""
    if not math.isfinite(value):
        raise ValueError("a stored spend-response figure must be finite.")
    return round(value, 2)


def _optional(value: float | None, digits: int) -> float | None:
    return None if value is None else significant(value, digits)


def _optional_cents(value: float | None) -> float | None:
    return None if value is None else cents(value)


def _rounded_array(values: Iterable[float], digits: int) -> array[float]:
    return array("d", (significant(value, digits) for value in values))


@dataclass(frozen=True, slots=True)
class CurveEvidence:
    """What every record states, published or withheld: the weeks and spend it rests on.

    The usable-week figures are None when the campaign has no usable week. `currency` is None
    only when its history couldn't be read. `overlap_group` is the campaign's attributed-product
    overlap group (`domain.saturation.overlap`), None when the products read failed acceptance.
    """

    campaign: str
    marketplace: str
    span: SpendResponseSpan
    currency: str | None
    settled_weeks: int
    usable_weeks: int
    first_usable_start: date | None
    last_usable_end: date | None
    fitted_spend_min: float | None
    fitted_spend_max: float | None
    reference_spend: float | None
    average_roas: float | None
    span_spend: float
    overlap_group: int | None = None

    def __post_init__(self) -> None:
        if not self.campaign.strip() or not self.marketplace.strip():
            raise ValueError("a spend-response record names its campaign and marketplace.")
        if not 0 <= self.usable_weeks <= self.settled_weeks <= self.span.weeks:
            raise ValueError("usable weeks lie within the settled weeks of the span.")
        usable = (
            self.first_usable_start,
            self.last_usable_end,
            self.fitted_spend_min,
            self.fitted_spend_max,
            self.reference_spend,
            self.average_roas,
        )
        if (self.usable_weeks > 0) != all(value is not None for value in usable) or (
            self.usable_weeks == 0 and any(value is not None for value in usable)
        ):
            raise ValueError("usable-week figures are present exactly when a week is usable.")
        if self.span_spend < 0 or (
            self.fitted_spend_min is not None
            and self.fitted_spend_max is not None
            and not 0 < self.fitted_spend_min <= self.fitted_spend_max
        ):
            raise ValueError("fitted spend is a positive range and span spend nonnegative.")
        if self.overlap_group is not None and (
            isinstance(self.overlap_group, bool) or self.overlap_group < 0
        ):
            raise ValueError("an overlap group is a nonnegative whole number.")

    @property
    def key(self) -> CampaignKey:
        """`(campaign, marketplace)`."""
        return (self.campaign, self.marketplace)


def rounded_evidence(evidence: CurveEvidence, digits: int) -> CurveEvidence:
    """Return the evidence rounded: spend to cents, the ratio to `digits` significant digits.

    Spend is rounded to cents so the fitted range is exactly the observed one.
    """
    return replace(
        evidence,
        fitted_spend_min=_optional_cents(evidence.fitted_spend_min),
        fitted_spend_max=_optional_cents(evidence.fitted_spend_max),
        reference_spend=_optional_cents(evidence.reference_spend),
        average_roas=_optional(evidence.average_roas, digits),
        span_spend=cents(evidence.span_spend),
    )


@dataclass(frozen=True, slots=True)
class Withheld:
    """A campaign with no published curve, and the first gate it failed."""

    evidence: CurveEvidence
    reason: WithheldReason


@dataclass(frozen=True, slots=True)
class StoredCurve:
    """A published curve: the refit's point fit, its residuals and its stored draws.

    `draws_ln_a[d]` and `draws_b[d]` are publish draw `d`; `residuals` are the point fit's log
    residuals over the usable weeks, in time order.
    """

    evidence: CurveEvidence
    state: CurveState
    ln_a: float
    b: float
    draws_ln_a: array[float]
    draws_b: array[float]
    residuals: array[float]

    def __post_init__(self) -> None:
        if self.evidence.currency is None or self.evidence.reference_spend is None:
            raise ValueError("a published curve states its currency and reference spend.")
        if not self.draws_b or len(self.draws_ln_a) != len(self.draws_b):
            raise ValueError("a published curve holds paired parameter draws.")
        if len(self.residuals) != self.evidence.usable_weeks:
            raise ValueError("a published curve holds one residual per usable week.")


type SpendResponseRecord = StoredCurve | Withheld


def rounded_record(record: SpendResponseRecord, digits: int) -> SpendResponseRecord:
    """Return the record with every float rounded to `digits` significant digits."""
    evidence = rounded_evidence(record.evidence, digits)
    if isinstance(record, Withheld):
        return Withheld(evidence, record.reason)
    return StoredCurve(
        evidence,
        record.state,
        significant(record.ln_a, digits),
        significant(record.b, digits),
        _rounded_array(record.draws_ln_a, digits),
        _rounded_array(record.draws_b, digits),
        _rounded_array(record.residuals, digits),
    )


def shard_of(key: CampaignKey, shards: int) -> int:
    """Return the curve shard a campaign's record is written in, of `shards`."""
    if shards < 1:
        raise ValueError("a curve store holds at least one shard.")
    campaign, marketplace = key
    digest = hashlib.sha256(f"{campaign}|{marketplace}".encode()).digest()[:8]
    return int.from_bytes(digest, "big") % shards


def shard_count(keys: tuple[CampaignKey, ...], policy: SpendResponsePolicy) -> int | None:
    """Return the smallest shard count whose shards each hold 1 to `entries_max` records.

    Searched from `ceil(N / entries_target)` to `floor(shard_search_factor x that)`; None when no
    count in that range fits, and 0 for an empty population. A count that leaves a shard empty
    is passed over: every shard of a revision is written, and a shard holds at least one record.
    """
    if len(set(keys)) != len(keys):
        raise ValueError("curve shard keys are distinct.")
    if not keys:
        return 0
    store = policy.store
    base = -(-len(keys) // store.entries_target)
    ceiling = math.floor(store.shard_search_factor * base)
    for shards in range(base, ceiling + 1):
        counts = [0] * shards
        for key in keys:
            counts[shard_of(key, shards)] += 1
        if min(counts) > 0 and max(counts) <= store.entries_max:
            return shards
    return None


def shard_search_cap(population: int, policy: SpendResponsePolicy) -> int:
    """Return the most shards `shard_count` can return for a population (the write term)."""
    if population < 1:
        return 0
    base = -(-population // policy.store.entries_target)
    return math.floor(policy.store.shard_search_factor * base)


_EVIDENCE_KEYS: Final = frozenset(
    {
        "span_start",
        "span_end",
        "currency",
        "settled_weeks",
        "usable_weeks",
        "first_usable_start",
        "last_usable_end",
        "fitted_spend_min",
        "fitted_spend_max",
        "reference_spend",
        "average_roas",
        "span_spend",
        "overlap_group",
        "outcome",
    }
)
_WITHHELD_KEYS: Final = _EVIDENCE_KEYS | {"reason"}
_PUBLISHED_KEYS: Final = _EVIDENCE_KEYS | {
    "state",
    "ln_a",
    "b",
    "draws_ln_a",
    "draws_b",
    "residuals",
}
_SHARD_KEYS: Final = frozenset({"kind", "parent_revision", "shard", "entries"})


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def record_payload(record: SpendResponseRecord) -> dict[str, object]:
    """Encode one stored record exactly as the shard decoder reads it, without its key.

    A curve shard is a public sibling body, which never carries a canonical selector: the
    campaign and marketplace are its custody rows', aligned to the entries (ADR-164).
    """
    evidence = record.evidence
    payload: dict[str, object] = {
        "span_start": evidence.span.start.isoformat(),
        "span_end": evidence.span.end.isoformat(),
        "currency": evidence.currency,
        "settled_weeks": evidence.settled_weeks,
        "usable_weeks": evidence.usable_weeks,
        "first_usable_start": _iso(evidence.first_usable_start),
        "last_usable_end": _iso(evidence.last_usable_end),
        "fitted_spend_min": evidence.fitted_spend_min,
        "fitted_spend_max": evidence.fitted_spend_max,
        "reference_spend": evidence.reference_spend,
        "average_roas": evidence.average_roas,
        "span_spend": evidence.span_spend,
        "overlap_group": evidence.overlap_group,
    }
    if isinstance(record, Withheld):
        return {**payload, "outcome": "withheld", "reason": record.reason.value}
    return {
        **payload,
        "outcome": "published",
        "state": record.state.value,
        "ln_a": record.ln_a,
        "b": record.b,
        "draws_ln_a": list(record.draws_ln_a),
        "draws_b": list(record.draws_b),
        "residuals": list(record.residuals),
    }


def curve_shard_payload(
    records: tuple[SpendResponseRecord, ...], shard: int, revision: str
) -> dict[str, object]:
    """Encode one curve shard of a bake revision: its records in key order.

    The shard's custody rows name the entries' campaigns in the same order
    (`curve_shard_keys`).
    """
    if not records:
        raise ValueError("a curve shard holds at least one record.")
    ordered = sorted(records, key=lambda record: record.evidence.key)
    return {
        "kind": CURVE_SHARD_KIND,
        "parent_revision": revision,
        "shard": shard,
        "entries": [record_payload(record) for record in ordered],
    }


def _object(value: object, keys: frozenset[str], where: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{where} is not an object.")
    item = {str(key): entry for key, entry in cast("Mapping[object, object]", value).items()}
    if frozenset(item) != keys:
        raise ValueError(f"{where} does not hold exactly its fields.")
    return item


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} is not text.")
    return value


def _count(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{where} is not a count.")
    return value


def _number(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where} is not a number.")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{where} is not finite.")
    return number


def _maybe_number(value: object, where: str) -> float | None:
    return None if value is None else _number(value, where)


def _maybe_date(value: object, where: str) -> date | None:
    return None if value is None else date.fromisoformat(_text(value, where))


def _numbers(value: object, where: str) -> array[float]:
    if not isinstance(value, list):
        raise ValueError(f"{where} is not a list.")
    return array("d", (_number(item, where) for item in cast("list[object]", value)))


def curve_shard_keys(records: tuple[SpendResponseRecord, ...]) -> tuple[CampaignKey, ...]:
    """Return the keys of a shard's entries, in entry order: what its custody rows name."""
    return tuple(sorted(record.evidence.key for record in records))


def record_from_payload(value: object, digits: int, key: CampaignKey) -> SpendResponseRecord:
    """Decode one stored record for the campaign its custody row names, refusing anything else."""
    if not isinstance(value, Mapping):
        raise ValueError("spend-response record is not an object.")
    value = cast("Mapping[str, object]", value)
    outcome = value.get("outcome")
    keys = _WITHHELD_KEYS if outcome == "withheld" else _PUBLISHED_KEYS
    if outcome not in {"withheld", "published"}:
        raise ValueError("spend-response record outcome is unknown.")
    item = _object(value, keys, "spend-response record")
    currency = item["currency"]
    evidence = CurveEvidence(
        campaign=key[0],
        marketplace=key[1],
        span=SpendResponseSpan(
            date.fromisoformat(_text(item["span_start"], "span_start")),
            date.fromisoformat(_text(item["span_end"], "span_end")),
        ),
        currency=None if currency is None else _text(currency, "currency"),
        settled_weeks=_count(item["settled_weeks"], "settled_weeks"),
        usable_weeks=_count(item["usable_weeks"], "usable_weeks"),
        first_usable_start=_maybe_date(item["first_usable_start"], "first_usable_start"),
        last_usable_end=_maybe_date(item["last_usable_end"], "last_usable_end"),
        fitted_spend_min=_maybe_number(item["fitted_spend_min"], "fitted_spend_min"),
        fitted_spend_max=_maybe_number(item["fitted_spend_max"], "fitted_spend_max"),
        reference_spend=_maybe_number(item["reference_spend"], "reference_spend"),
        average_roas=_maybe_number(item["average_roas"], "average_roas"),
        span_spend=_number(item["span_spend"], "span_spend"),
        overlap_group=(
            None
            if item["overlap_group"] is None
            else _count(item["overlap_group"], "overlap_group")
        ),
    )
    if outcome == "withheld":
        decoded: SpendResponseRecord = Withheld(
            evidence, WithheldReason(_text(item["reason"], "reason"))
        )
    else:
        decoded = StoredCurve(
            evidence,
            CurveState(_text(item["state"], "state")),
            _number(item["ln_a"], "ln_a"),
            _number(item["b"], "b"),
            _numbers(item["draws_ln_a"], "draws_ln_a"),
            _numbers(item["draws_b"], "draws_b"),
            _numbers(item["residuals"], "residuals"),
        )
    if rounded_record(decoded, digits) != decoded:
        raise ValueError("spend-response record is not at its stored precision.")
    return decoded


@dataclass(frozen=True, slots=True)
class CurveShardRequest:
    """Which curve shard a read expects: its index, revision, precision and custody keys.

    `keys` are the shard custody rows' `(campaign, marketplace)`, in row order: entry `i` is
    the record of `keys[i]`.
    """

    shard: int
    revision: str
    digits: int
    keys: tuple[CampaignKey, ...]

    def __post_init__(self) -> None:
        if isinstance(self.shard, bool) or self.shard < 0 or not self.revision.strip():
            raise ValueError("a curve shard request names a shard and a revision.")
        if not self.keys or list(self.keys) != sorted(set(self.keys)):
            raise ValueError("a curve shard's custody keys are distinct and in key order.")


def curve_shard_from_payload(
    value: object, request: CurveShardRequest
) -> tuple[SpendResponseRecord, ...]:
    """Refuse a curve shard that isn't exactly what the bake writes for the requested shard."""
    item = _object(value, _SHARD_KEYS, "curve shard")
    if (
        item["kind"] != CURVE_SHARD_KIND
        or item["parent_revision"] != request.revision
        or isinstance(item["shard"], bool)
        or item["shard"] != request.shard
    ):
        raise ValueError("curve shard is not the one requested.")
    entries = item["entries"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("curve shard holds no entries.")
    listed = cast("list[object]", entries)
    if len(listed) != len(request.keys):
        raise ValueError("curve shard entries are not aligned to its custody rows.")
    return tuple(
        record_from_payload(entry, request.digits, key)
        for entry, key in zip(listed, request.keys, strict=True)
    )
