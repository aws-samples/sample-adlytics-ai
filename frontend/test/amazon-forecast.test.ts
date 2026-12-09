// SPDX-License-Identifier: MIT-0
/**
 * The Amazon forecast decoders over the shared wire fixtures (ADR-165). A decoder that drifted
 * from the generated enums would render a new code as raw text; one that accepted a figure
 * without its stream, or a sell-in with both a value and a withheld reason, would show a planner
 * a number unlabelled or contradicted.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'vitest';
import {
  bands,
  lastAttemptOutcomes,
  parseAmazonForecastDetail,
  parseAmazonForecastList,
  parseAmazonForecastStatus,
  productWithheldReasons,
  sellInBands,
  sellInWithheldReasons,
  sellInWithheldCopy,
  streamCopy,
  streams,
} from '@/lib/amazon-forecast';
import detail from './fixtures/amazon-forecast-detail.json';
import notIn from './fixtures/amazon-forecast-detail-not-in.json';
import leadTime from './fixtures/amazon-forecast-detail-withheld-lead-time.json';
import listed from './fixtures/amazon-forecast-list.json';
import listNone from './fixtures/amazon-forecast-list-no-generation.json';
import status from './fixtures/amazon-forecast-status.json';
import statusNone from './fixtures/amazon-forecast-status-no-generation.json';
import statusStale from './fixtures/amazon-forecast-status-stale-chronos.json';

const generated = JSON.parse(readFileSync(join(__dirname, '..', '..', 'contracts', 'generated', 'amazon-forecast-api.json'), 'utf8')) as {
  readonly enums: Readonly<Record<string, readonly string[]>>;
};

test('every decoder enum equals the generated Amazon forecast API enums', () => {
  assert.deepEqual(
    { stream: [...streams], band: [...bands], sell_in_band: [...sellInBands], sell_in_withheld: [...sellInWithheldReasons], product_withheld: [...productWithheldReasons], last_attempt: [...lastAttemptOutcomes] },
    generated.enums,
  );
  // Every closed code has plain words, so none renders as its token.
  assert.deepEqual(Object.keys(streamCopy).sort(), [...streams].sort());
  assert.deepEqual(Object.keys(sellInWithheldCopy).sort(), [...sellInWithheldReasons].sort());
});

test('every Amazon wire fixture decodes, with each figure keeping its stored display and stream', () => {
  const list = parseAmazonForecastList(listed);
  assert.equal(list.rows[0]?.totals.find((total) => total.window_weeks === 13)?.mean.display, '260');
  assert.equal(list.rows[0]?.totals[0]?.mean.stream, '1p_sell_through');
  assert.equal(parseAmazonForecastList(listNone).outcome, 'no_generation');
  const found = parseAmazonForecastDetail(detail);
  const p80 = found.product?.sell_in.find((shown) => shown.band === 'p80');
  // P80 sell-in: 44 units of P80 over a 2-week lead time less 3 on hand and 5 on order: 36 units of 1P sell-in.
  assert.deepEqual([p80?.estimate?.display, p80?.estimate?.stream, p80?.band_sum?.display, p80?.lead_time_weeks], ['36', '1p_sell_in', '44', 2]);
  assert.equal(found.product?.sell_in_inputs?.sellable_on_hand_units?.stream, 'amazon_inventory');
  assert.equal(parseAmazonForecastDetail(leadTime).product?.sell_in[0]?.withheld, 'LEAD_TIME_UNAVAILABLE');
  assert.equal(parseAmazonForecastDetail(notIn).outcome, 'not_in_forecast');
  assert.equal(parseAmazonForecastStatus(status).chronos_available, false);
  assert.equal(parseAmazonForecastStatus(statusStale).chronos_available, true);
  assert.equal(parseAmazonForecastStatus(statusNone).generation, null);
});

test('a figure without its stream, an unknown stream or a computed decimal fails decoding', () => {
  const dropStream = structuredClone(listed) as { rows: { totals: { mean: Record<string, unknown> }[] }[] };
  delete dropStream.rows[0]?.totals[0]?.mean.stream;
  assert.throws(() => parseAmazonForecastList(dropStream), TypeError);
  const unknown = structuredClone(listed);
  const firstTotal = unknown.rows[0]?.totals[0];
  assert.ok(firstTotal);
  firstTotal.mean.stream = '3p_sell_through';
  assert.throws(() => parseAmazonForecastList(unknown), TypeError);
  const decimal = structuredClone(listed);
  const decimalTotal = decimal.rows[0]?.totals[0];
  assert.ok(decimalTotal);
  decimalTotal.mean.display = '260.25';
  assert.throws(() => parseAmazonForecastList(decimal), TypeError);
});

test('a sell-in with both an estimate and a withheld reason, or a found product without its item, fails decoding', () => {
  const both = structuredClone(detail);
  const first = both.product.sell_in[0];
  assert.ok(first);
  (first as { withheld: string | null }).withheld = 'LEAD_TIME_UNAVAILABLE';
  assert.throws(() => parseAmazonForecastDetail(both), TypeError);
  assert.throws(() => parseAmazonForecastDetail({ ...structuredClone(detail), product: null }), TypeError);
});
