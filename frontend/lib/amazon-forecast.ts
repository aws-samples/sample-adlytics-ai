// SPDX-License-Identifier: MIT-0
import { formatCount, formatIsoDate } from './exact-format';
import { fetchDecoded, type FetchResult } from './demand-forecast';

/**
 * The Amazon forecast read API's browser side (ADR-165): three fetchers, strict decoders and the
 * plain-words copy for every closed code. Every figure arrives as the publisher's stored
 * `{value, display, stream}`; this module never rounds, sums or derives one. An unknown enum
 * value or a figure that isn't a stored display fails decoding, so it can never render as text.
 */

export const streams = ['1p_sell_through', '1p_sell_in', 'amazon_inventory'] as const;
export type Stream = typeof streams[number];
export const bands = ['mean', 'p70', 'p80', 'p90'] as const;
export type Band = typeof bands[number];
export const sellInBands = ['p70', 'p80', 'p90'] as const;
export type SellInBand = typeof sellInBands[number];
export const sellInWithheldReasons = [
  'SOURCING_SNAPSHOT_MISALIGNED', 'SOURCING_ROW_ABSENT', 'LEAD_TIME_UNAVAILABLE',
  'LEAD_TIME_BEYOND_HORIZON', 'ON_HAND_UNAVAILABLE', 'OPEN_PO_UNAVAILABLE',
] as const;
export type SellInWithheld = typeof sellInWithheldReasons[number];
export const productWithheldReasons = ['AMAZON_WEEKS_INVALID', 'AMAZON_BAND_INVALID'] as const;
export type ProductWithheld = typeof productWithheldReasons[number];
export const lastAttemptOutcomes = ['published', 'no_op_same_input', 'no_forecast_input', 'roster_too_large', 'failed'] as const;
export type LastAttemptOutcome = typeof lastAttemptOutcomes[number];
const freshnessCauses = ['age_over_limit', 'last_run_failed'] as const;
export type AmazonFreshnessCause = typeof freshnessCauses[number];

export interface AmazonFigure { readonly value: string; readonly display: string; readonly stream: Stream }
export interface AmazonSnapshot {
  readonly marketplace_key: string; readonly query_period_start: string; readonly query_period_end: string; readonly observed_day: string;
}
export interface AmazonGeneration {
  readonly generation_id: string; readonly published_at: string; readonly forecast_snapshot: AmazonSnapshot;
  readonly sourcing_snapshot: AmazonSnapshot | null; readonly aligned: boolean;
}
export interface AmazonFreshness {
  readonly state: 'fresh' | 'stale' | 'unavailable'; readonly age_days: number | null;
  readonly stale_after_days: number; readonly causes: readonly AmazonFreshnessCause[];
}
export type BandFigures = Readonly<Record<Band, AmazonFigure>>;
export interface AmazonWeek extends BandFigures { readonly week_number: number; readonly week_start: string; readonly week_end: string }
export interface AmazonTotal extends BandFigures { readonly window_weeks: number }
export interface AmazonSellIn {
  readonly band: SellInBand; readonly estimate: AmazonFigure | null; readonly band_sum: AmazonFigure | null;
  readonly lead_time_weeks: number | null; readonly withheld: SellInWithheld | null;
}
export const sellInInputKeys = [
  'sellable_on_hand_units', 'open_purchase_order_units', 'vendor_lead_time_days', 'sellable_in_transit_units',
  'confirmed_units', 'most_recent_submitted_units', 'net_received_units',
] as const;
export type SellInInput = typeof sellInInputKeys[number];
export type AmazonSellInInputs = Readonly<Record<SellInInput, AmazonFigure | null>>;
export interface AmazonListRow {
  readonly rank: number; readonly asin: string; readonly title: string | null; readonly release_date: string | null;
  readonly totals: readonly AmazonTotal[];
}
export interface AmazonProduct extends AmazonListRow {
  readonly weeks: readonly AmazonWeek[]; readonly sell_in: readonly AmazonSellIn[]; readonly sell_in_inputs: AmazonSellInInputs | null;
}
interface Served {
  readonly generation: AmazonGeneration | null; readonly freshness: AmazonFreshness;
  readonly accuracy: 'not_yet_measured'; readonly chronos_available: boolean;
}
interface Serving {
  readonly views: readonly number[]; readonly default_view_weeks: number;
  readonly sell_in_bands: readonly SellInBand[]; readonly default_band: SellInBand;
}
export interface AmazonForecastList extends Served, Serving {
  readonly outcome: 'complete' | 'no_generation'; readonly page: number; readonly page_count: number;
  readonly product_count: number; readonly withheld_count: number; readonly rows: readonly AmazonListRow[];
}
export interface AmazonForecastDetail extends Served, Serving {
  readonly outcome: 'found' | 'withheld' | 'not_in_forecast' | 'no_generation'; readonly asin: string;
  readonly product: AmazonProduct | null; readonly withheld_reason: ProductWithheld | null;
}
export interface AmazonForecastStatus extends Served {
  readonly outcome: 'published' | 'no_generation';
  readonly last_attempt: { readonly outcome: LastAttemptOutcome; readonly at: string; readonly code: string | null } | null;
  readonly next_check_at: string | null;
}

// --- Decoding -------------------------------------------------------------------------------

type Json = Record<string, unknown>;
const INSTANT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const DISPLAY = /^-?[0-9]+(\.[0-9])?$/;
const VALUE = /^-?[0-9]+(\.[0-9]+)?$/;
const ASIN = /^[A-Z0-9]{10}$/;

function fail(where: string): never {
  throw new TypeError(`Amazon forecast response: ${where} is not valid.`);
}
function record(value: unknown, keys: readonly string[], where: string): Json {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) fail(where);
  if (Object.keys(value).sort().join('|') !== [...keys].sort().join('|')) fail(where);
  return value as Json;
}
function oneOf<T extends string>(value: unknown, allowed: readonly T[], where: string): T {
  if (typeof value !== 'string' || !(allowed as readonly string[]).includes(value)) fail(where);
  return value as T;
}
function text(value: unknown, where: string, pattern?: RegExp): string {
  if (typeof value !== 'string' || value === '' || (pattern !== undefined && !pattern.test(value))) fail(where);
  return value;
}
function count(value: unknown, where: string): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) fail(where);
  return value;
}
function bool(value: unknown, where: string): boolean {
  if (typeof value !== 'boolean') fail(where);
  return value;
}
function nullable<T>(value: unknown, read: (inner: unknown) => T): T | null {
  return value === null ? null : read(value);
}
function list<T>(value: unknown, where: string, read: (inner: unknown, at: string) => T): T[] {
  if (!Array.isArray(value)) fail(where);
  return value.map((inner, index) => read(inner, `${where}[${index}]`));
}

function figure(value: unknown, where: string): AmazonFigure {
  const raw = record(value, ['display', 'stream', 'value'], where);
  return {
    value: text(raw.value, `${where}.value`, VALUE),
    display: text(raw.display, `${where}.display`, DISPLAY),
    stream: oneOf(raw.stream, streams, `${where}.stream`),
  };
}
function bandFigures(raw: Json, where: string): BandFigures {
  return {
    mean: figure(raw.mean, `${where}.mean`), p70: figure(raw.p70, `${where}.p70`),
    p80: figure(raw.p80, `${where}.p80`), p90: figure(raw.p90, `${where}.p90`),
  };
}
function snapshot(value: unknown, where: string): AmazonSnapshot {
  const raw = record(value, ['marketplace_key', 'observed_day', 'query_period_end', 'query_period_start'], where);
  return {
    marketplace_key: text(raw.marketplace_key, `${where}.marketplace_key`),
    query_period_start: text(raw.query_period_start, `${where}.query_period_start`, DATE),
    query_period_end: text(raw.query_period_end, `${where}.query_period_end`, DATE),
    observed_day: text(raw.observed_day, `${where}.observed_day`, DATE),
  };
}
function generation(value: unknown): AmazonGeneration {
  const raw = record(value, ['aligned', 'forecast_snapshot', 'generation_id', 'published_at', 'sourcing_snapshot'], 'generation');
  return {
    generation_id: text(raw.generation_id, 'generation_id'),
    published_at: text(raw.published_at, 'published_at', INSTANT),
    forecast_snapshot: snapshot(raw.forecast_snapshot, 'forecast_snapshot'),
    sourcing_snapshot: nullable(raw.sourcing_snapshot, (inner) => snapshot(inner, 'sourcing_snapshot')),
    aligned: bool(raw.aligned, 'aligned'),
  };
}
function freshness(value: unknown): AmazonFreshness {
  const raw = record(value, ['age_days', 'causes', 'stale_after_days', 'state'], 'freshness');
  return {
    state: oneOf(raw.state, ['fresh', 'stale', 'unavailable'] as const, 'freshness.state'),
    age_days: nullable(raw.age_days, (inner) => count(inner, 'age_days')),
    stale_after_days: count(raw.stale_after_days, 'stale_after_days'),
    causes: list(raw.causes, 'causes', (inner, at) => oneOf(inner, freshnessCauses, at)),
  };
}
const SERVED_KEYS = ['accuracy', 'chronos_available', 'freshness', 'generation', 'schema_version', 'source'] as const;
const SERVING_KEYS = ['default_band', 'default_view_weeks', 'sell_in_bands', 'views'] as const;
function served(raw: Json): Served {
  if (raw.schema_version !== 1) fail('schema_version');
  oneOf(raw.source, ['amazon_data_kiosk'] as const, 'source');
  return {
    generation: nullable(raw.generation, generation),
    freshness: freshness(raw.freshness),
    accuracy: oneOf(raw.accuracy, ['not_yet_measured'] as const, 'accuracy'),
    chronos_available: bool(raw.chronos_available, 'chronos_available'),
  };
}
function serving(raw: Json): Serving {
  const parsed = {
    views: list(raw.views, 'views', (inner, at) => count(inner, at)),
    default_view_weeks: count(raw.default_view_weeks, 'default_view_weeks'),
    sell_in_bands: list(raw.sell_in_bands, 'sell_in_bands', (inner, at) => oneOf(inner, sellInBands, at)),
    default_band: oneOf(raw.default_band, sellInBands, 'default_band'),
  };
  if (!parsed.views.includes(parsed.default_view_weeks)) fail('default_view_weeks');
  if (!parsed.sell_in_bands.includes(parsed.default_band)) fail('default_band');
  return parsed;
}
function total(value: unknown, where: string): AmazonTotal {
  const raw = record(value, ['mean', 'p70', 'p80', 'p90', 'window_weeks'], where);
  return { window_weeks: count(raw.window_weeks, `${where}.window_weeks`), ...bandFigures(raw, where) };
}
const ROW_KEYS = ['asin', 'rank', 'release_date', 'title', 'totals'] as const;
function rowFields(raw: Json, where: string): AmazonListRow {
  return {
    rank: count(raw.rank, `${where}.rank`),
    asin: text(raw.asin, `${where}.asin`, ASIN),
    title: nullable(raw.title, (inner) => text(inner, `${where}.title`)),
    release_date: nullable(raw.release_date, (inner) => text(inner, `${where}.release_date`, DATE)),
    totals: list(raw.totals, `${where}.totals`, total),
  };
}
function week(value: unknown, where: string): AmazonWeek {
  const raw = record(value, ['mean', 'p70', 'p80', 'p90', 'week_end', 'week_number', 'week_start'], where);
  return {
    week_number: count(raw.week_number, `${where}.week_number`),
    week_start: text(raw.week_start, `${where}.week_start`, DATE),
    week_end: text(raw.week_end, `${where}.week_end`, DATE),
    ...bandFigures(raw, where),
  };
}
function sellIn(value: unknown, where: string): AmazonSellIn {
  const raw = record(value, ['band', 'band_sum', 'estimate', 'lead_time_weeks', 'withheld'], where);
  const parsed = {
    band: oneOf(raw.band, sellInBands, `${where}.band`),
    estimate: nullable(raw.estimate, (inner) => figure(inner, `${where}.estimate`)),
    band_sum: nullable(raw.band_sum, (inner) => figure(inner, `${where}.band_sum`)),
    lead_time_weeks: nullable(raw.lead_time_weeks, (inner) => count(inner, `${where}.lead_time_weeks`)),
    withheld: nullable(raw.withheld, (inner) => oneOf(inner, sellInWithheldReasons, `${where}.withheld`)),
  };
  if ((parsed.estimate === null) === (parsed.withheld === null)) fail(`${where}.estimate`);
  return parsed;
}
function inputs(value: unknown): AmazonSellInInputs {
  const raw = record(value, sellInInputKeys, 'sell_in_inputs');
  return Object.fromEntries(sellInInputKeys.map((key) => [key, nullable(raw[key], (inner) => figure(inner, `sell_in_inputs.${key}`))])) as Record<SellInInput, AmazonFigure | null>;
}
function product(value: unknown): AmazonProduct {
  const raw = record(value, [...ROW_KEYS, 'sell_in', 'sell_in_inputs', 'weeks'], 'product');
  return {
    ...rowFields(raw, 'product'),
    weeks: list(raw.weeks, 'weeks', week),
    sell_in: list(raw.sell_in, 'sell_in', sellIn),
    sell_in_inputs: nullable(raw.sell_in_inputs, inputs),
  };
}

export function parseAmazonForecastList(value: unknown): AmazonForecastList {
  const raw = record(value, [
    ...SERVED_KEYS, ...SERVING_KEYS, 'outcome', 'page', 'page_count', 'product_count', 'rows', 'withheld_count',
  ], 'list');
  return {
    ...served(raw),
    ...serving(raw),
    outcome: oneOf(raw.outcome, ['complete', 'no_generation'] as const, 'outcome'),
    page: count(raw.page, 'page'),
    page_count: count(raw.page_count, 'page_count'),
    product_count: count(raw.product_count, 'product_count'),
    withheld_count: count(raw.withheld_count, 'withheld_count'),
    rows: list(raw.rows, 'rows', (inner, at) => rowFields(record(inner, ROW_KEYS, at), at)),
  };
}

export function parseAmazonForecastDetail(value: unknown): AmazonForecastDetail {
  const raw = record(value, [...SERVED_KEYS, ...SERVING_KEYS, 'asin', 'outcome', 'product', 'withheld_reason'], 'detail');
  const parsed = {
    ...served(raw),
    ...serving(raw),
    outcome: oneOf(raw.outcome, ['found', 'withheld', 'not_in_forecast', 'no_generation'] as const, 'outcome'),
    asin: text(raw.asin, 'asin', ASIN),
    product: nullable(raw.product, product),
    withheld_reason: nullable(raw.withheld_reason, (inner) => oneOf(inner, productWithheldReasons, 'withheld_reason')),
  };
  if ((parsed.outcome === 'found') !== (parsed.product !== null)) fail('product');
  if ((parsed.outcome === 'withheld') !== (parsed.withheld_reason !== null)) fail('withheld_reason');
  return parsed;
}

export function parseAmazonForecastStatus(value: unknown): AmazonForecastStatus {
  const raw = record(value, [...SERVED_KEYS, 'last_attempt', 'next_check_at', 'outcome'], 'status');
  return {
    ...served(raw),
    outcome: oneOf(raw.outcome, ['published', 'no_generation'] as const, 'outcome'),
    last_attempt: nullable(raw.last_attempt, (inner) => {
      const attempt = record(inner, ['at', 'code', 'outcome'], 'last_attempt');
      return {
        outcome: oneOf(attempt.outcome, lastAttemptOutcomes, 'last_attempt.outcome'),
        at: text(attempt.at, 'last_attempt.at', INSTANT),
        code: nullable(attempt.code, (shown) => text(shown, 'last_attempt.code')),
      };
    }),
    next_check_at: nullable(raw.next_check_at, (inner) => text(inner, 'next_check_at', INSTANT)),
  };
}

// --- Fetching -------------------------------------------------------------------------------

export function fetchAmazonForecastList(page: number, signal?: AbortSignal): Promise<FetchResult<AmazonForecastList>> {
  return fetchDecoded(`/api/amazon-forecast${page === 1 ? '' : `?page=${page}`}`, parseAmazonForecastList, signal);
}
export function fetchAmazonForecastDetail(asin: string, signal?: AbortSignal): Promise<FetchResult<AmazonForecastDetail>> {
  return fetchDecoded(`/api/amazon-forecast?asin=${encodeURIComponent(asin)}`, parseAmazonForecastDetail, signal);
}
export function fetchAmazonForecastStatus(signal?: AbortSignal): Promise<FetchResult<AmazonForecastStatus>> {
  return fetchDecoded('/api/amazon-forecast/status', parseAmazonForecastStatus, signal);
}

// --- Selection (served fields only) ---------------------------------------------------------

/** The served total for one view, or null when the generation doesn't serve that view. */
export function totalFor(totals: readonly AmazonTotal[], viewWeeks: number): AmazonTotal | null {
  return totals.find((shown) => shown.window_weeks === viewWeeks) ?? null;
}
/** The served sell-in estimate at one band, or null when the product carries none for it. */
export function sellInFor(item: AmazonProduct, band: SellInBand): AmazonSellIn | null {
  return item.sell_in.find((shown) => shown.band === band) ?? null;
}
/** A unit figure as the page shows it: the stored display, digit-grouped. */
export function units(shown: AmazonFigure): string {
  return formatCount(shown.display);
}

// --- Copy -----------------------------------------------------------------------------------

/** The source pill (D5) and the source control's labels. */
export const sourceCopy = {
  amazon: 'Amazon forecast (Vendor Central)',
  chronos: 'Adlytics model (Chronos-2)',
  control: 'Forecast source',
} as const;
/** The chip each figure carries: the stream it measures (D5). */
export const streamCopy: Readonly<Record<Stream, string>> = {
  '1p_sell_through': '1P sell-through',
  '1p_sell_in': '1P sell-in',
  amazon_inventory: 'Amazon inventory',
};
export const streamInfo: Readonly<Record<Stream, string>> = {
  '1p_sell_through': "Amazon's forecast is of customer demand on Amazon for your products, in units.",
  '1p_sell_in': 'Open purchase orders, lead time and the sell-in estimate are about what Amazon buys from you.',
  amazon_inventory: "On-hand and in-transit units are Amazon's stock position on the day Amazon's data was retrieved.",
};
export const bandCopy: Readonly<Record<Band, string>> = { mean: 'Mean', p70: 'P70', p80: 'P80', p90: 'P90' };
export const accuracyCopy = {
  pill: 'Accuracy not yet measured',
  title: "About Amazon's forecast accuracy",
  text: "This forecast comes from Amazon. Adlytics hasn't measured its accuracy yet: that needs a run of its weekly forecasts to compare with the sales that followed.",
} as const;
/** BAND_SUM (R6): what a P70, P80 or P90 total sums. */
export const bandSumCopy = {
  title: 'About percentile totals',
  text: 'A P70, P80 or P90 total adds up that percentile week by week: an upper sum, not the percentile of the total. Only the mean adds across weeks.',
} as const;
/** BAND_SUM for a sell-in estimate at one band (R6). */
export function sellInBandSumText(band: SellInBand): string {
  const name = bandCopy[band];
  return `The estimate uses the sum of weekly ${name} forecasts over the lead time: an upper sum, not the ${name} of lead-time demand.`;
}
export const sellInCopy = {
  title: 'Estimated 1P sell-in',
  estimate: 'An estimate, not what Amazon will order.',
  method: "Forecast over the lead time, less Amazon's sellable on-hand and open purchase-order units. In-transit units are shown, not subtracted.",
  accuracy: "It's based on Amazon's forecast, whose accuracy isn't measured yet.",
  negative: "On-hand and open orders already exceed Amazon's forecast over the lead time.",
  bandControl: 'Forecast band',
} as const;
export const sellInInputCopy: Readonly<Record<SellInInput, string>> = {
  sellable_on_hand_units: 'Sellable on hand',
  open_purchase_order_units: 'Open purchase-order units',
  vendor_lead_time_days: 'Vendor lead time',
  sellable_in_transit_units: 'Sellable in transit',
  confirmed_units: 'Confirmed units',
  most_recent_submitted_units: 'Most recently submitted units',
  net_received_units: 'Net received units',
};
/** An input's served display with its unit word, or "Not available" (never zero). */
export function inputText(key: SellInInput, shown: AmazonFigure | null): string {
  if (shown === null) return 'Not available';
  return key === 'vendor_lead_time_days' ? `${shown.display} days` : `${units(shown)} units`;
}
export const sellInWithheldCopy: Readonly<Record<SellInWithheld, string>> = {
  SOURCING_SNAPSHOT_MISALIGNED: "Amazon's forecast and sourcing data for this week were retrieved on different days, so they can't be combined. The next weekly retrieval tries again.",
  SOURCING_ROW_ABSENT: "This product isn't in Amazon's sourcing data for you, so there's no on-hand stock or open orders to estimate from.",
  LEAD_TIME_UNAVAILABLE: "Amazon hasn't reported a vendor lead time for this product, so the estimate has no lead time to cover.",
  LEAD_TIME_BEYOND_HORIZON: "This product's lead time is longer than Amazon's forecast reaches, so the estimate can't cover it.",
  ON_HAND_UNAVAILABLE: "Amazon hasn't reported this product's sellable on-hand units, so the estimate can't subtract them.",
  OPEN_PO_UNAVAILABLE: "Amazon hasn't reported this product's open purchase-order units, so the estimate can't subtract them.",
};
export const productWithheldCopy: Readonly<Record<ProductWithheld, string>> = {
  AMAZON_WEEKS_INVALID: "Amazon's forecast for this product is missing weeks, so it isn't shown.",
  AMAZON_BAND_INVALID: "Amazon's forecast for this product failed a check (a negative value or its percentiles out of order), so it isn't shown.",
};
export const amazonFreshnessCopy: Readonly<Record<AmazonFreshnessCause, string>> = {
  age_over_limit: "Amazon's newest weekly forecast is older than expected. The page shows the last one received.",
  last_run_failed: "The last update of Amazon's forecast failed. The page shows the last one published.",
};
/** The freshness pill: when Amazon's data was retrieved. */
export function amazonFreshPill(state: 'fresh' | 'stale', observedDay: string): string {
  return state === 'fresh' ? `Retrieved ${formatIsoDate(observedDay)}` : `Out of date · retrieved ${formatIsoDate(observedDay)}`;
}
/** The window a view shows: "13 weeks starting Dec 6, 2026". */
export function amazonWindowText(viewWeeks: number, firstWeek: string): string {
  return `${viewWeeks} weeks starting ${formatIsoDate(firstWeek)}`;
}

/** ABS-DF-4: no Amazon generation. */
export const AMAZON_NO_FORECAST_TEXT = "Amazon hasn't published a demand forecast for this vendor. Amazon forecasts only products a vendor manufactures.";
/** ABS-DF-5's title: a product not in Amazon's forecast. */
export function amazonNotInTitle(asin: string): string {
  return `${asin} isn't in Amazon's forecast`;
}
/** ABS-DF-5. */
export const AMAZON_NOT_IN_TEXT = "Amazon's forecast doesn't cover this ASIN. Check the ASIN, or choose a product from the list.";
/** ABS-DF-6: the read failed. */
export const AMAZON_READ_FAILED_TEXT = "Amazon's forecast can't be loaded right now. Try again in a minute. If it keeps failing, tell your administrator.";

/** Questions the page seeds into the assistant. */
export const amazonAskQuestions = {
  product: (asin: string, viewWeeks: number) => `What is Amazon's ${viewWeeks}-week demand forecast for ${asin}?`,
  sellIn: (asin: string, band: SellInBand) => `What is the estimated 1P sell-in for ${asin} at ${bandCopy[band]}?`,
} as const;
