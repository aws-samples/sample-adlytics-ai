// SPDX-License-Identifier: MIT-0
import {
  parseSafeCampaignDisplaySignature,
  parseSpendResponseReadout,
  spendResponseBand,
  spendResponseLabels,
  spendResponseMoney,
  spendResponseRatio,
  spendResponseUnavailableReasons,
  spendResponseWithheldReasons,
  type SafeCampaignDisplaySignature,
  type SpendResponseBand,
  type SpendResponseLabel,
  type SpendResponseReadout,
  type SpendResponseValue,
} from './campaign-attribution';
import { CAMPAIGN_SPEND_RESPONSE_PATH } from './config';
import type { DateWindow } from './presentation';
import { PresentationResponseError } from './presentation';
import { responseJson } from './presentation-v2';
import { callApi, type JsonValue } from './session';
/**
 * The spend response route's browser side (ADR-164): the closed request grammar, the strict
 * answer decoder and the fetch. The server computes every figure from one stored curve and
 * writes every label, reason and next step; this module never rounds, sums or derives a figure.
 * An unknown code, a money figure without its two-place display or a ratio with one fails
 * decoding, so it can never render.
 */
/** The horizons the route accepts, in weeks (the policy's `simulation.horizons_weeks`). */
export const spendResponseHorizons = [4, 8] as const;
export type SpendResponseHorizon = typeof spendResponseHorizons[number];
/** The route's weekly amount grammar: a positive decimal with at most two places. */
const WEEKLY_AMOUNT = /^[0-9]+(\.[0-9]{1,2})?$/;
const REFERENCE = /^[A-Za-z0-9_-]{43}$/;
const CURRENCY_CODE = /^[A-Z]{3}$/;
const refusalCodes = [
  ...spendResponseWithheldReasons,
  ...spendResponseUnavailableReasons,
  'outside_fitted_range', 'products_overlap', 'overlap_unverified', 'different_marketplace',
] as const;
export type SpendResponseRefusalCode = typeof refusalCodes[number];
export interface SpendChangeWeek {
  readonly not_projected: SpendResponseValue;
  readonly sales_change: SpendResponseBand;
  readonly spend_change: SpendResponseValue;
  readonly week_index: number;
}
/** One campaign's projected cut or add, weekly and over the horizon. */
export interface SpendChange {
  readonly currency: string;
  readonly direction: 'add' | 'cut';
  readonly horizon_total: {
    readonly not_projected: SpendResponseValue;
    readonly sales_change: SpendResponseBand;
    readonly spend_change: SpendResponseValue;
  };
  readonly horizon_weeks: SpendResponseHorizon;
  readonly new_spend: SpendResponseValue;
  readonly not_projected: SpendResponseValue;
  readonly reference_spend: SpendResponseValue;
  readonly roas_current: SpendResponseBand;
  readonly roas_new: SpendResponseBand;
  readonly spend_change: SpendResponseValue;
  readonly weeks: readonly SpendChangeWeek[];
}
/** One campaign of a move on its own line; there is no sales total across lines (Q2). */
export interface SpendMoveLine {
  readonly change: SpendChange;
  readonly readout: SpendResponseReadout;
  readonly side: 'from' | 'to';
  readonly signature: SafeCampaignDisplaySignature;
}
export interface SpendMove {
  readonly currency: string;
  readonly horizon_net_spend_change: SpendResponseValue;
  readonly horizon_not_projected: SpendResponseValue;
  readonly horizon_weeks: SpendResponseHorizon;
  readonly lines: readonly [SpendMoveLine, SpendMoveLine];
  readonly moved: SpendResponseValue;
  readonly net_spend_change: SpendResponseValue;
  readonly not_projected: SpendResponseValue;
  readonly weekly_amount: SpendResponseValue;
}
export interface SpendResponseRefusal {
  readonly code: SpendResponseRefusalCode;
  readonly next_step: string | null;
  readonly side: 'from' | 'to' | null;
  readonly text: string;
}
/** One answer of the route: a readout, a projected change or move, or why nothing is projected. */
export interface SpendResponseAnswer {
  readonly change: SpendChange | null;
  readonly fitted_span: DateWindow | null;
  readonly freshness: 'fresh' | 'stale' | null;
  readonly labels: readonly SpendResponseLabel[];
  readonly move: SpendMove | null;
  readonly outcome: 'readout' | 'refused' | 'simulated';
  readonly readout: SpendResponseReadout | null;
  readonly refusal: SpendResponseRefusal | null;
}
const fail = (): never => {
  throw new PresentationResponseError();
};
type UnknownRecord = Record<string, unknown>;
function exact(value: unknown, keys: readonly string[]): UnknownRecord {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return fail();
  const item = value as UnknownRecord;
  const actual = Object.keys(item);
  if (actual.length !== keys.length || !actual.every((key) => keys.includes(key))) return fail();
  return item;
}
function text(value: unknown): string {
  if (typeof value !== 'string' || !value.trim()) return fail();
  return value;
}
function member<const Values extends readonly (string | number)[]>(value: unknown, values: Values): Values[number] {
  if (!values.includes(value as Values[number])) return fail();
  return value as Values[number];
}
/** The campaign decoders throw their own contract error; this route reports a response error. */
function decoded<T>(read: () => T): T {
  try {
    return read();
  } catch {
    return fail();
  }
}
function isoDate(value: unknown): string {
  const result = text(value);
  const parsed = new Date(`${result}T00:00:00Z`);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(result) || Number.isNaN(parsed.valueOf()) || parsed.toISOString().slice(0, 10) !== result) return fail();
  return result;
}
function currency(value: unknown): string {
  const code = text(value);
  return CURRENCY_CODE.test(code) ? code : fail();
}
function change(value: unknown): SpendChange {
  const item = exact(value, [
    'currency', 'direction', 'horizon_total', 'horizon_weeks', 'new_spend', 'not_projected',
    'reference_spend', 'roas_current', 'roas_new', 'spend_change', 'weeks',
  ]);
  const total = exact(item.horizon_total, ['not_projected', 'sales_change', 'spend_change']);
  const horizon = member(item.horizon_weeks, spendResponseHorizons);
  if (!Array.isArray(item.weeks)) return fail();
  const weeks = item.weeks.map((entry, index): SpendChangeWeek => {
    const week = exact(entry, ['not_projected', 'sales_change', 'spend_change', 'week_index']);
    if (week.week_index !== index + 1) return fail();
    return {
      not_projected: spendResponseMoney(week.not_projected),
      sales_change: spendResponseBand(week.sales_change, spendResponseMoney),
      spend_change: spendResponseMoney(week.spend_change),
      week_index: index + 1,
    };
  });
  // Exactly one entry per horizon week, in order (ADR-164).
  if (weeks.length !== horizon) return fail();
  return {
    currency: currency(item.currency),
    direction: member(item.direction, ['add', 'cut'] as const),
    horizon_total: {
      not_projected: spendResponseMoney(total.not_projected),
      sales_change: spendResponseBand(total.sales_change, spendResponseMoney),
      spend_change: spendResponseMoney(total.spend_change),
    },
    horizon_weeks: horizon,
    new_spend: spendResponseMoney(item.new_spend),
    not_projected: spendResponseMoney(item.not_projected),
    reference_spend: spendResponseMoney(item.reference_spend),
    roas_current: spendResponseBand(item.roas_current, spendResponseRatio),
    roas_new: spendResponseBand(item.roas_new, spendResponseRatio),
    spend_change: spendResponseMoney(item.spend_change),
    weeks,
  };
}
function move(value: unknown): SpendMove {
  const item = exact(value, [
    'currency', 'horizon_net_spend_change', 'horizon_not_projected', 'horizon_weeks', 'lines', 'moved',
    'net_spend_change', 'not_projected', 'weekly_amount',
  ]);
  if (!Array.isArray(item.lines) || item.lines.length !== 2) return fail();
  const lines = item.lines.map((entry, index): SpendMoveLine => {
    const line = exact(entry, ['change', 'readout', 'side', 'signature']);
    const side = member(line.side, ['from', 'to'] as const);
    if (side !== (index === 0 ? 'from' : 'to')) return fail();
    return { change: change(line.change), readout: parseSpendResponseReadout(line.readout), side, signature: parseSafeCampaignDisplaySignature(line.signature) };
  }) as unknown as readonly [SpendMoveLine, SpendMoveLine];
  const served: SpendMove = {
    currency: currency(item.currency),
    horizon_net_spend_change: spendResponseMoney(item.horizon_net_spend_change),
    horizon_not_projected: spendResponseMoney(item.horizon_not_projected),
    horizon_weeks: member(item.horizon_weeks, spendResponseHorizons),
    lines,
    moved: spendResponseMoney(item.moved),
    net_spend_change: spendResponseMoney(item.net_spend_change),
    not_projected: spendResponseMoney(item.not_projected),
    weekly_amount: spendResponseMoney(item.weekly_amount),
  };
  if (lines.some((line) => line.change.horizon_weeks !== served.horizon_weeks || line.change.currency !== served.currency)) return fail();
  return served;
}
function refusal(value: unknown): SpendResponseRefusal {
  const item = exact(value, ['code', 'next_step', 'side', 'text']);
  return {
    code: member(item.code, refusalCodes),
    next_step: item.next_step === null ? null : text(item.next_step),
    side: item.side === null ? null : member(item.side, ['from', 'to'] as const),
    text: text(item.text),
  };
}
/** Decode one route answer for `session`, refusing anything but the shape the server writes. */
export function parseSpendResponseAnswer(value: unknown, session: string): SpendResponseAnswer {
  const item = exact(value, [
    'change', 'fitted_span', 'freshness', 'kind', 'labels', 'move', 'outcome', 'readout', 'refusal', 'session_id',
  ]);
  if (item.kind !== 'campaign_spend_response' || item.session_id !== session) return fail();
  let fitted_span: DateWindow | null = null;
  if (item.fitted_span !== null) {
    const span = exact(item.fitted_span, ['end', 'start']);
    fitted_span = { end: isoDate(span.end), start: isoDate(span.start) };
    if (fitted_span.end < fitted_span.start) return fail();
  }
  const answer: SpendResponseAnswer = decoded(() => ({
    change: item.change === null ? null : change(item.change),
    fitted_span,
    freshness: item.freshness === null ? null : member(item.freshness, ['fresh', 'stale'] as const),
    labels: spendResponseLabels(item.labels),
    move: item.move === null ? null : move(item.move),
    outcome: member(item.outcome, ['readout', 'refused', 'simulated'] as const),
    readout: item.readout === null ? null : parseSpendResponseReadout(item.readout),
    refusal: item.refusal === null ? null : refusal(item.refusal),
  }));
  const refused = answer.outcome === 'refused';
  if (
    refused !== (answer.refusal !== null) ||
    (answer.outcome === 'simulated') !== ((answer.change !== null) !== (answer.move !== null)) ||
    (answer.change !== null && answer.move !== null) ||
    (answer.outcome === 'readout' && answer.readout === null) ||
    (answer.change !== null && answer.readout === null) ||
    (answer.move !== null && answer.readout !== null) ||
    // An answer with no span states no figure and no label (an unavailable store).
    (answer.fitted_span === null && (answer.readout !== null || answer.labels.length > 0)) ||
    // Each ROAS figure is stated under its own caption (ADR-164): observed and modelled differ.
    // A change's readout only names its fitted range; a readout states the observed average.
    (answer.readout !== null && answer.change === null && !answer.labels.some((label) => label.name === 'average_roas_observed')) ||
    ((answer.change !== null || answer.move !== null) && !answer.labels.some((label) => label.name === 'roas_modelled'))
  ) return fail();
  return answer;
}
/** What the dialog asks: a readout, a cut or an add on one campaign, or a move between two. */
export type SpendResponseRequest =
  | { readonly kind: 'readout'; readonly reference: string }
  | {
    readonly kind: 'change';
    readonly direction: 'add' | 'cut';
    readonly horizon: SpendResponseHorizon;
    readonly reference: string;
    readonly weeklyAmount: string;
  }
  | {
    readonly from: string;
    readonly horizon: SpendResponseHorizon;
    readonly kind: 'move';
    readonly to: string;
    readonly weeklyAmount: string;
  };
/** Whether `value` is a weekly amount the route accepts: a positive decimal, two places at most. */
export function isWeeklyAmount(value: string): boolean {
  return WEEKLY_AMOUNT.test(value) && Number(value) > 0;
}
function requestBody(session: string, request: SpendResponseRequest): JsonValue {
  if (!session.trim() || session.length > 200) return fail();
  if (request.kind === 'readout') {
    if (!REFERENCE.test(request.reference)) return fail();
    return { selection_reference: request.reference, session_id: session };
  }
  if (!isWeeklyAmount(request.weeklyAmount) || !spendResponseHorizons.includes(request.horizon)) return fail();
  const amount = { horizon_weeks: request.horizon, weekly_amount: request.weeklyAmount };
  if (request.kind === 'move') {
    if (!REFERENCE.test(request.from) || !REFERENCE.test(request.to) || request.from === request.to) return fail();
    return { move: { ...amount, from_reference: request.from, to_reference: request.to }, session_id: session };
  }
  if (!REFERENCE.test(request.reference)) return fail();
  const endpoint = request.direction === 'cut' ? { from_reference: request.reference } : { to_reference: request.reference };
  return { move: { ...amount, ...endpoint }, session_id: session };
}
/** Ask the route for one answer; a session failure is `callApi`'s own throw. */
export async function fetchSpendResponse(
  session: string,
  request: SpendResponseRequest,
  signal?: AbortSignal,
): Promise<SpendResponseAnswer> {
  const response = await callApi(CAMPAIGN_SPEND_RESPONSE_PATH, 'POST', requestBody(session, request), signal);
  return parseSpendResponseAnswer(await responseJson(response), session);
}
/** The curve state's plain words; the code itself never renders. */
export function curveStateText(state: SpendResponseReadout['state']): string {
  return state === 'flattening' ? 'Flattening' : 'Still rising';
}
