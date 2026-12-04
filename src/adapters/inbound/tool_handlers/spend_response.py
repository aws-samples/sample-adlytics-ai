# SPDX-License-Identifier: MIT-0
"""The two spend-response tools over the Campaigns bake's stored curves (ADR-164).

Callers may rely on:

- every figure comes from one stored record of the current Campaigns bake, through the same
  read port and the same answer builders (`stored_answer`, `moved_answer`) as the page route,
  so chat and the page state the same figures. Nothing is refit, summed or read from Athena;
- a campaign is named by its customer-visible name only: resolved inside the deployment scope
  for today (`current_on`, no window), refused when hidden, ambiguous, missing or without a
  marketplace (review finding 9). A canonical key is never accepted;
- every answer with figures carries the mandatory qualifiers: attributed not incremental,
  projection, what its 80% range covers, the campaign's fitted spend range and, for a change,
  that no carryover is modelled. A change's weeks and campaigns are declared non-additive;
- a withheld curve or a refused change is an answer: its server text and next step are claim
  lines and no figure is stated beyond the readout. An unavailable store is a typed refusal
  with the policy's text and next step and no figure (review finding 3);
- a move between two campaigns states each campaign's change on its own line plus the net
  spend change, never an attributed-sales total across them (Q2). That the lines aren't added
  is a mandatory qualifier, so the answer must say it beside the figures.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from domain.narrative.publication import AnswerQualifier, QualifierKind
from domain.narrative.shaped_response import (
    ClaimField,
    DescriptorField,
    Metadata,
    NonAdditivity,
    ResponseData,
    ShapedResponse,
    UnitKind,
    Units,
    non_additivity,
)
from domain.presentation.campaign_attribution import (
    EffectiveNameStatus,
    SafeCampaignDisplaySignature,
)
from domain.presentation.campaign_spend_response import (
    MoveAnswerRequest,
    SpendChangeView,
    SpendResponseAnswer,
    SpendResponseBand,
    SpendResponseReadoutView,
    SpendResponseValue,
    StoredAnswerRequest,
    decimal_text,
    moved_answer,
    stored_answer,
)
from domain.presentation.currency_display import currency_display_text
from domain.saturation.policy import CAPTION_LABELS, Unavailable
from domain.saturation.simulate import (
    ChangeDirection,
    MoveRecords,
    MoveSide,
    SpendChangeRequest,
    SpendMoveRequest,
)
from domain.saturation.store import CurveState
from domain.semantics.analytical_resolution import (
    AuthorizedAnalyticalScope,
    EffectiveLabel,
    EntityAlias,
    EntityContext,
    EntityKind,
    EntityReference,
    normalize_exact_text,
)
from domain.semantics.calendar_periods import day_label
from domain.shared_kernel.errors import DomainError, ErrorCode, ValidationError
from domain.shared_kernel.provenance import FreshnessStatus, MeasurementBasis, Suppression
from domain.shared_kernel.values import Grain
from ports.outbound.entity_catalog import (
    MAX_ENTITY_CANDIDATES,
    AnalyticalEntityCatalogPort,
    EntityCatalogLookupRequest,
)
from ports.outbound.spend_response import (
    SpendResponseReadPort,
    StoredCurveRequest,
    StoredCurveResult,
    StoredCurveUnavailable,
)

if TYPE_CHECKING:  # pragma: no cover
    from domain.saturation.policy import SpendResponsePolicy
    from domain.saturation.weekly import SpendResponseSpan

__all__ = [
    "SPEND_RESPONSE_ARGUMENT_INVALID",
    "SPEND_RESPONSE_UNAVAILABLE",
    "SpendResponseTool",
    "SpendResponseToolRequest",
    "SpendResponseTooling",
    "handle",
]


class SpendResponseTool(StrEnum):
    """The two spend-response tools, by their declared names."""

    READOUT = "measurement_campaign_spend_response"
    SIMULATE = "measurement_simulate_spend_change"


SPEND_RESPONSE_ARGUMENT_INVALID: Final = ErrorCode("SPEND_RESPONSE", 1)
"""An argument the schema can't constrain (a closed value, an amount's form) is invalid."""
SPEND_RESPONSE_UNAVAILABLE: Final = ErrorCode("SPEND_RESPONSE", 2)
"""No stored curve can be served; the description is the policy's text and next step."""

_ARGUMENTS: Final[Mapping[SpendResponseTool, frozenset[str]]] = {
    SpendResponseTool.READOUT: frozenset({"campaign"}),
    SpendResponseTool.SIMULATE: frozenset(
        {"from_campaign", "to_campaign", "weekly_amount", "horizon_weeks"}
    ),
}
_WEEKLY_AMOUNT: Final = re.compile(r"^[0-9]+(\.[0-9]{1,2})?$")
_FACT: Final = "campaign_spend_response"
_NO_SUPPRESSION: Final = Suppression(rows_suppressed=False)
_MEASUREMENT_BASIS: Final = ("metadata.measurement_basis",)
_COVERAGE: Final = ("metadata.actual_coverage_start", "metadata.actual_coverage_end")
_QUALIFIER_LABELS: Final = {
    "attributed": QualifierKind.ATTRIBUTED_NOT_INCREMENTAL,
    "projection": QualifierKind.PROJECTION,
    "readout_range": QualifierKind.RANGE,
    "simulation_range": QualifierKind.RANGE,
    "no_carryover": QualifierKind.NO_CARRYOVER,
    "separate_lines": QualifierKind.SEPARATE_LINES,
}
"""Answer labels that are mandatory qualifiers; every other label is a claim line."""
_CAPTION_LABELS: Final = frozenset(CAPTION_LABELS)
"""Figure captions: they name a field or a claim's figure, so they are never a line of their own."""
_STATE_LINES: Final = {
    CurveState.FLATTENING: (
        "{name}'s fitted curve is flattening: within its fitted spend, each added dollar "
        "returns less attributed sales than the one before."
    ),
    CurveState.STILL_RISING: (
        "{name}'s fitted curve is still rising: within its fitted spend, the fit can't yet "
        "show returns per added dollar falling much."
    ),
}
_STALE_LINE: Final = (
    "The weekly history this curve was fitted on was stale when the Campaigns page was "
    "last published."
)


@dataclass(frozen=True)
class SpendResponseToolRequest:
    """One tool call: the tool, the wire arguments, the adapter clock and the correlation id."""

    tool: SpendResponseTool
    arguments: Mapping[str, object]
    computed_at: datetime
    correlation_id: str

    def __post_init__(self) -> None:
        if self.computed_at.tzinfo is None:
            raise ValueError("computed_at is timezone-aware")


@dataclass(frozen=True)
class SpendResponseTooling:
    """Name resolution in the deployment scope, the stored-curve read port and the policy.

    `store` is None where the function holds no preset artifact configuration; every call is
    then refused `store_unavailable`.
    """

    entity_catalog: AnalyticalEntityCatalogPort
    scope: AuthorizedAnalyticalScope
    store: SpendResponseReadPort | None
    policy: SpendResponsePolicy


@dataclass(frozen=True)
class _Campaign:
    """One resolved campaign: its read key, its governed name, and a signature for the builder.

    The signature satisfies the shared answer builder only; chat never serializes it and names
    the campaign by `name`.
    """

    campaign: str
    marketplace: str
    name: str
    signature: SafeCampaignDisplaySignature


@dataclass(frozen=True)
class _Arguments:
    """Validated arguments: one or two names, and the change or move asked for."""

    names: tuple[str, ...]
    change: SpendChangeRequest | None = None
    move: SpendMoveRequest | None = None


def _refuse(rule: str, description: str) -> ValidationError:
    return ValidationError(SPEND_RESPONSE_ARGUMENT_INVALID, description, context={"rule": rule})


def _name(value: object, argument: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _refuse("campaign_name", f"{argument} is a campaign's name.")
    return value


def _parse(
    tool: SpendResponseTool, raw: Mapping[str, object], policy: SpendResponsePolicy
) -> _Arguments:
    if set(raw) - _ARGUMENTS[tool]:
        raise _refuse("unknown_argument", f"{tool.value} takes only {sorted(_ARGUMENTS[tool])}.")
    if tool is SpendResponseTool.READOUT:
        return _Arguments((_name(raw.get("campaign"), "campaign"),))
    endpoints = tuple(name for name in ("from_campaign", "to_campaign") if name in raw)
    if not endpoints:
        raise _refuse(
            "campaign_name",
            "Name from_campaign for a cut, to_campaign for an add, or both for a move.",
        )
    names = tuple(_name(raw[name], name) for name in endpoints)
    if len(names) > 1 and normalize_exact_text(names[0]) == normalize_exact_text(names[1]):
        raise _refuse("same_campaign", "A move names two different campaigns.")
    amount, horizon = raw.get("weekly_amount"), raw.get("horizon_weeks")
    if not isinstance(amount, str) or not _WEEKLY_AMOUNT.fullmatch(amount):
        raise _refuse(
            "weekly_amount", "weekly_amount is a positive amount with at most two decimals."
        )
    if isinstance(horizon, bool) or not isinstance(horizon, int):
        raise _refuse(
            "horizon_weeks", f"horizon_weeks is one of {list(policy.simulation.horizons_weeks)}."
        )
    try:
        if len(names) > 1:
            return _Arguments(
                names, move=SpendMoveRequest(Decimal(amount), horizon, policy.simulation)
            )
        direction = ChangeDirection.CUT if endpoints == ("from_campaign",) else ChangeDirection.ADD
        return _Arguments(
            names,
            change=SpendChangeRequest(direction, Decimal(amount), horizon, policy.simulation),
        )
    except ValueError:
        raise _refuse(
            "spend_change",
            f"weekly_amount is above 0 and at most {policy.simulation.max_weekly_amount}; "
            f"horizon_weeks is one of {list(policy.simulation.horizons_weeks)}.",
        ) from None


def _label_on(labels: tuple[EffectiveLabel, ...], today: date) -> EffectiveLabel:
    """Return the label in use today, else the latest one the alias carries."""
    current = [
        label
        for label in labels
        if label.valid_from <= today and (label.valid_to is None or today < label.valid_to)
    ]
    return max(current or labels, key=lambda label: label.valid_from)


def _campaign(alias: EntityAlias, today: date) -> _Campaign:
    if alias.marketplace is None or not alias.labels:
        raise _refuse(
            "campaign_marketplace", "That campaign has no marketplace to read its curve in."
        )
    label = _label_on(alias.labels, today)
    platform = alias.platform.value if alias.platform is not None else alias.kind.value
    return _Campaign(
        alias.key.value,
        alias.marketplace.value,
        label.value,
        SafeCampaignDisplaySignature(
            effective_name=label.value,
            channel=alias.channel.value if alias.channel is not None else platform,
            marketplace=alias.marketplace.value,
            platform=platform,
            effective_name_status=EffectiveNameStatus.AVAILABLE,
            effective_name_valid_from=label.valid_from,
            effective_name_valid_to=label.valid_to,
        ),
    )


def _resolve(name: str, tooling: SpendResponseTooling, today: date) -> _Campaign:
    """Resolve one customer-visible campaign name for today, or refuse it (finding 9)."""
    result = tooling.entity_catalog.lookup(
        EntityCatalogLookupRequest(
            scope=tooling.scope,
            reference=EntityReference(text=name),
            kinds=frozenset({EntityKind.CAMPAIGN}),
            window=None,
            current_on=today,
            context=EntityContext(),
            max_candidates=MAX_ENTITY_CANDIDATES,
        )
    )
    if result.truncated:
        raise _refuse("campaign_ambiguous", f"{name} matched too many campaigns; clarify it.")
    found = {(alias.key, alias.marketplace): alias for alias in result.aliases}
    if result.hidden_direct_match or not found:
        raise _refuse("campaign_not_found", f"No campaign named {name} could be found.")
    if len(found) > 1:
        names = sorted({_label_on(alias.labels, today).value for alias in found.values()})
        raise _refuse(
            "campaign_ambiguous",
            f"{name} names more than one campaign or marketplace: {'; '.join(names)}.",
        )
    return _campaign(next(iter(found.values())), today)


def _unavailable(reason: Unavailable, policy: SpendResponsePolicy) -> DomainError:
    """Refuse with the policy's text and next step and no figure (finding 3)."""
    text = policy.unavailable_text(reason)
    description = text.text if text.next_step is None else f"{text.text} {text.next_step}"
    return DomainError(SPEND_RESPONSE_UNAVAILABLE, description, context={"reason": reason.value})


def _read(campaign: _Campaign, tooling: SpendResponseTooling) -> StoredCurveResult:
    if tooling.store is None:
        raise _unavailable(Unavailable.STORE_UNAVAILABLE, tooling.policy)
    stored = tooling.store.curve(
        StoredCurveRequest(
            campaign.campaign, campaign.marketplace, tooling.policy.serving.chat_variant
        )
    )
    if isinstance(stored, StoredCurveUnavailable):
        raise _unavailable(stored.reason, tooling.policy)
    return stored


def _answer(
    arguments: _Arguments, campaigns: tuple[_Campaign, ...], tooling: SpendResponseTooling
) -> tuple[SpendResponseAnswer, str | None]:
    """Return the shared builder's answer and the first record's currency."""
    policy = tooling.policy
    reads = tuple(_read(campaign, tooling) for campaign in campaigns)
    currency = reads[0].record.evidence.currency
    if len(reads) == 1:
        return stored_answer(
            StoredAnswerRequest(
                reads[0].record,
                campaigns[0].signature,
                reads[0].freshness,
                policy,
                arguments.change,
            )
        ), currency
    if reads[0].revision != reads[1].revision or arguments.move is None:
        raise _unavailable(Unavailable.REVISION_CHANGED, policy)
    return moved_answer(
        MoveAnswerRequest(
            MoveRecords(reads[0].record, reads[1].record),
            campaigns[0].signature,
            campaigns[1].signature,
            reads[0].freshness,
            policy,
            arguments.move,
        )
    ), currency


def _money(value: SpendResponseValue) -> Decimal:
    """Return a money figure as served: its two-place display value."""
    if value.display is None:  # pragma: no cover -- every served money figure has a display
        raise ValueError("a money figure carries its display value.")
    return Decimal(value.display)


def _ratio(value: SpendResponseValue) -> Decimal:
    return Decimal(decimal_text(value.value))


def _money_text(value: SpendResponseValue, currency: str) -> str:
    return currency_display_text(_money(value), currency)


def _band_text(band: SpendResponseBand) -> str:
    return f"{_ratio(band.p50)} (80% range {_ratio(band.p10)} to {_ratio(band.p90)})"


@dataclass
class _Draft:
    """The response being built: rows, narrative lines, which lines are claims, qualifiers."""

    narrative: list[str]
    claims: list[int]
    values: list[dict[str, str | int | Decimal | None]]
    qualifiers: list[AnswerQualifier]

    def claim(self, line: str) -> None:
        self.claims.append(len(self.narrative))
        self.narrative.append(line)

    def qualify(self, kind: QualifierKind, rendering: str, paths: tuple[str, ...]) -> None:
        self.qualifiers.append(AnswerQualifier(kind, rendering, paths))


def _labels(draft: _Draft, answer: SpendResponseAnswer) -> None:
    """Each qualifier label becomes its typed qualifier; every other label a claim line."""
    for name, text in answer.labels:
        if name in _CAPTION_LABELS:
            continue
        kind = _QUALIFIER_LABELS.get(name)
        if kind is None:
            draft.claim(text)
        else:
            draft.qualify(kind, text, _MEASUREMENT_BASIS)


def _readout_row(
    name: str, readout: SpendResponseReadoutView
) -> dict[str, str | int | Decimal | None]:
    band = readout.next_dollar_roas
    return {
        "campaign": name,
        "state": readout.state.value,
        "average_roas": _ratio(readout.average_roas),
        "next_dollar_roas_p10": _ratio(band.p10),
        "next_dollar_roas_p50": _ratio(band.p50),
        "next_dollar_roas_p90": _ratio(band.p90),
        "fitted_spend_min": _money(readout.fitted_spend_min),
        "fitted_spend_max": _money(readout.fitted_spend_max),
        "usable_weeks": readout.usable_weeks,
        "settled_weeks": readout.settled_weeks,
    }


def _readout_fields(currency: str, average_caption: str) -> tuple[ClaimField, ...]:
    ratio, money, count = (
        Units(UnitKind.RATIO),
        Units(UnitKind.CURRENCY, currency),
        Units(UnitKind.COUNT),
    )
    return (
        ClaimField("average_roas", ratio, average_caption),
        ClaimField("next_dollar_roas_p10", ratio, "Next-dollar ROAS, low (p10)"),
        ClaimField("next_dollar_roas_p50", ratio, "Next-dollar ROAS (p50)"),
        ClaimField("next_dollar_roas_p90", ratio, "Next-dollar ROAS, high (p90)"),
        ClaimField("fitted_spend_min", money, "Lowest fitted weekly spend"),
        ClaimField("fitted_spend_max", money, "Highest fitted weekly spend"),
        ClaimField("usable_weeks", count, "Usable weeks"),
        ClaimField("settled_weeks", count, "Settled weeks"),
    )


def _change_rows(name: str, change: SpendChangeView) -> list[dict[str, str | int | Decimal | None]]:
    rows: list[dict[str, str | int | Decimal | None]] = [
        {
            "campaign": name,
            "horizon_week": str(week.week_index),
            "spend_change": _money(week.spend_change),
            "not_projected": _money(week.not_projected),
            "sales_change_p10": _money(week.sales_change.p10),
            "sales_change_p50": _money(week.sales_change.p50),
            "sales_change_p90": _money(week.sales_change.p90),
        }
        for week in change.weeks
    ]
    total = change.horizon_sales_change
    rows.append(
        {
            "campaign": name,
            "horizon_week": "total",
            "spend_change": _money(change.horizon_spend_change),
            "not_projected": _money(change.horizon_not_projected),
            "sales_change_p10": _money(total.p10),
            "sales_change_p50": _money(total.p50),
            "sales_change_p90": _money(total.p90),
        }
    )
    return rows


def _change_fields(currency: str) -> tuple[ClaimField, ...]:
    money = Units(UnitKind.CURRENCY, currency)
    return (
        ClaimField("spend_change", money, "Weekly spend change"),
        ClaimField("not_projected", money, "Spend change not projected"),
        ClaimField("sales_change_p10", money, "Attributed sales change, low (p10)"),
        ClaimField("sales_change_p50", money, "Attributed sales change (p50)"),
        ClaimField("sales_change_p90", money, "Attributed sales change, high (p90)"),
    )


def _change_claims(draft: _Draft, name: str, change: SpendChangeView) -> None:
    currency = change.currency
    draft.claim(
        f"{name}: weekly spend {'cut' if change.direction is ChangeDirection.CUT else 'added'} "
        f"from {_money_text(change.reference_spend, currency)} to "
        f"{_money_text(change.new_spend, currency)} for {change.horizon_weeks} weeks."
    )


def _modelled_roas_line(name: str, change: SpendChangeView, answer: SpendResponseAnswer) -> str:
    """State the curve's ROAS at the old and new spend under its own caption, never "average"."""
    return (
        f"{name}: {dict(answer.labels)['roas_modelled']}, at current weekly spend "
        f"{_band_text(change.roas_current)}; after the change {_band_text(change.roas_new)}."
    )


def _fitted_range(draft: _Draft, readout: SpendResponseReadoutView, name: str) -> None:
    draft.qualify(QualifierKind.FITTED_RANGE, f"{name}: {readout.fitted_range_label}.", _COVERAGE)


def _refusal_claims(
    draft: _Draft, answer: SpendResponseAnswer, names: Mapping[MoveSide | None, str]
) -> None:
    refusal = answer.refusal
    if refusal is None:
        return
    draft.claim(f"{names[refusal.side]}: {refusal.text}")
    if refusal.next_step is not None:
        draft.claim(f"Next step for {names[refusal.side]}: {refusal.next_step}")


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


def _end_of(day: date) -> datetime:
    return datetime.combine(day, time.max, tzinfo=UTC)


@dataclass(frozen=True)
class _Shape:
    grain: Grain
    claim_fields: tuple[ClaimField, ...]
    descriptors: tuple[str, ...]
    additivity: NonAdditivity | None


@dataclass(frozen=True)
class _Answered:
    """The shared builder's answer, the campaigns it names and the first record's currency."""

    answer: SpendResponseAnswer
    campaigns: tuple[_Campaign, ...]
    currency: str | None


def _shape(answered: _Answered, draft: _Draft) -> _Shape:
    """Fill the draft from the answer and return the envelope's shape."""
    answer, campaigns, currency = answered.answer, answered.campaigns, answered.currency
    names: dict[MoveSide | None, str] = {None: campaigns[0].name, MoveSide.FROM: campaigns[0].name}
    if len(campaigns) > 1:
        names[MoveSide.TO] = campaigns[1].name
    move, change, readout = answer.move, answer.change, answer.readout
    if move is not None:
        currency = move.currency
        for line in move.lines:
            draft.values.extend(_change_rows(names[line.side], line.change))
        draft.claim(
            f"Moved {_money_text(move.moved, currency)} a week of the "
            f"{_money_text(move.weekly_amount, currency)} asked, from {names[MoveSide.FROM]} to "
            f"{names[MoveSide.TO]}, for {move.horizon_weeks} weeks; "
            f"{_money_text(move.not_projected, currency)} a week isn't projected."
        )
        draft.claim(
            f"Net spend change: {_money_text(move.net_spend_change, currency)} a week, "
            f"{_money_text(move.horizon_net_spend_change, currency)} over "
            f"{move.horizon_weeks} weeks."
        )
        # Each campaign's modelled ROAS on its own line, as a one-campaign change states it.
        for line in move.lines:
            draft.claim(_modelled_roas_line(names[line.side], line.change, answer))
        _labels(draft, answer)
        for line in move.lines:
            _fitted_range(draft, line.readout, names[line.side])
        return _Shape(
            Grain(("campaign", "horizon_week")),
            _change_fields(currency),
            ("campaign", "horizon_week"),
            non_additivity(("campaign", "horizon_week"), "campaigns or projection weeks"),
        )
    if change is not None and readout is not None:
        draft.values.extend(_change_rows(names[None], change))
        _change_claims(draft, names[None], change)
        draft.claim(_modelled_roas_line(names[None], change, answer))
        _labels(draft, answer)
        _fitted_range(draft, readout, names[None])
        return _Shape(
            Grain(("campaign", "horizon_week")),
            _change_fields(change.currency),
            ("campaign", "horizon_week"),
            non_additivity(("horizon_week",), "projection weeks"),
        )
    _refusal_claims(draft, answer, names)
    if readout is None:
        return _Shape(Grain(("campaign",)), (), (), None)
    draft.values.append(_readout_row(names[None], readout))
    draft.claim(_STATE_LINES[readout.state].format(name=names[None]))
    _labels(draft, answer)
    _fitted_range(draft, readout, names[None])
    if currency is None:  # pragma: no cover -- a published curve's history has its currency
        raise ValueError("a readout states its currency.")
    caption = dict(answer.labels)["average_roas_observed"]
    return _Shape(
        Grain(("campaign",)), _readout_fields(currency, caption), ("campaign", "state"), None
    )


def handle(request: SpendResponseToolRequest, tooling: SpendResponseTooling) -> ShapedResponse:
    """Answer one spend-response tool call from the stored curves, or raise its refusal."""
    arguments = _parse(request.tool, request.arguments, tooling.policy)
    today = request.computed_at.date()
    campaigns = tuple(_resolve(name, tooling, today) for name in arguments.names)
    if len(campaigns) > 1 and (campaigns[0].campaign, campaigns[0].marketplace) == (
        campaigns[1].campaign,
        campaigns[1].marketplace,
    ):
        raise _refuse("same_campaign", "A move names two different campaigns.")
    answer, currency = _answer(arguments, campaigns, tooling)
    span = answer.span
    if span is None:  # pragma: no cover -- only an unavailable store has no span, raised above
        raise _unavailable(Unavailable.STORE_UNAVAILABLE, tooling.policy)
    draft = _Draft([_provenance(span)], [0], [], [])
    shape = _shape(_Answered(answer, campaigns, currency), draft)
    stale = answer.freshness is FreshnessStatus.STALE
    if stale:
        draft.qualify(QualifierKind.STALE, _STALE_LINE, ("metadata.freshness_status",))
    if not draft.values:
        # No figure is stated, so no figure's qualifier is either.
        draft.qualifiers.clear()
    narrative = [*draft.narrative, *(qualifier.rendering for qualifier in draft.qualifiers)]
    units = shape.claim_fields[0].units if draft.values else None
    return ShapedResponse(
        data=ResponseData(
            values=tuple(draft.values),
            units=units,
            grain=shape.grain,
            claim_fields=shape.claim_fields if draft.values else (),
            descriptor_fields=tuple(DescriptorField(name) for name in shape.descriptors)
            if draft.values
            else (),
            claim_narrative_indices=tuple(draft.claims),
            additivity=shape.additivity,
        ),
        narrative=tuple(narrative),
        metadata=Metadata(
            facts_read=(_FACT,),
            measurement_basis=(MeasurementBasis.MODELLED,),
            coverage_start=_midnight(span.start),
            coverage_end=_end_of(span.end),
            actual_coverage_start=_midnight(span.start),
            actual_coverage_end=_end_of(span.end),
            freshness_status=FreshnessStatus.STALE if stale else FreshnessStatus.FRESH,
            suppression=_NO_SUPPRESSION,
            row_count=len(draft.values),
            computed_at=request.computed_at,
            correlation_id=request.correlation_id,
            qualifiers=tuple(draft.qualifiers),
        ),
    )


def _provenance(span: SpendResponseSpan) -> str:
    return (
        "From the Campaigns page's stored spend-response curves, fitted on settled weeks "
        f"{day_label(span.start)} to {day_label(span.end)}."
    )
