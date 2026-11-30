// SPDX-License-Identifier: MIT-0
/** Display formatting by the dictionary's unit and ratio scale (plan D4). */
import assert from 'node:assert/strict';
import { test } from 'vitest';
import { displayFigure, formatCompactTick, formatMoneyWhole, formatMultiplier, headlineMoney, PER_UNIT_MONEY } from '../lib/exact-format';
import { metricDisplay } from '../lib/page-bindings';

test('a rate reads as a 2-place percentage, with the exact percentage kept for the disclosure', () => {
  assert.deepEqual(displayFigure('ctr', '0.078262885787', 'ratio', null), { exact: '7.8262885787%', text: '7.83%' });
  assert.deepEqual(displayFigure('viewable_rate', '0.636363636364', 'ratio', null), { exact: '63.6363636364%', text: '63.64%' });
  assert.deepEqual(displayFigure('ctr', '0.0004', 'ratio', null), { exact: '0.04%', text: '0.04%' });
  assert.deepEqual(displayFigure('ctr', '1', 'ratio', null), { exact: '100%', text: '100.00%' });
});

test('a multiplier reads as a 2-place times sign, rounded half up for display only', () => {
  assert.deepEqual(displayFigure('roas_attributed_14d', '2.2437', 'ratio', null), { exact: '2.2437×', text: '2.24×' });
  assert.equal(formatMultiplier('1.755', 2), '1.76×');
  assert.equal(formatMultiplier('3', 2), '3.00×');
  assert.equal(formatMultiplier('-0.004', 2), '0.00×');
  assert.equal(formatMultiplier('1234.5', 2), '1,234.50×');
});

test('a count is grouped and money shows the served display value with its ISO code', () => {
  assert.deepEqual(displayFigure('impressions', '438444', 'count', null), { exact: '438,444', text: '438,444' });
  assert.deepEqual(displayFigure('ad_spend', '240337.5612', 'currency', 'USD', '240337.56'), { exact: '240,337.5612 USD', text: '240,337.56 USD' });
});

test('a money total reads in whole units, half up from the exact served value; a per-unit price keeps 2 places (S5)', () => {
  assert.equal(formatMoneyWhole('272428.07', 'USD'), '272,428 USD');
  assert.equal(formatMoneyWhole('1177588.5', 'USD'), '1,177,589 USD');
  assert.equal(formatMoneyWhole('0.4999', 'USD'), '0 USD');
  assert.equal(formatMoneyWhole('-12.5', 'USD'), '-13 USD');
  assert.equal(formatMoneyWhole('-0.4', 'USD'), '0 USD');
  // One rounding from the exact value, never through the 2-place display (2.495 -> "2.50" -> 3).
  assert.equal(formatMoneyWhole('2.495', 'USD'), '2 USD');
  // Past float precision the digits stay exact (BigInt, no coercion).
  assert.equal(formatMoneyWhole('9007199254740993.5', 'USD'), '9,007,199,254,740,994 USD');
  // A served JSON number reads as its own decimal text.
  assert.equal(formatMoneyWhole(30, 'USD'), '30 USD');
  assert.throws(() => formatMoneyWhole('1', 'usd'), /ISO 4217/);
  assert.equal(headlineMoney('ad_spend', '240337.5612', 'USD', '240337.56'), '240,338 USD');
  assert.equal(headlineMoney('cpc', '1.2345', 'USD', '1.23'), '1.23 USD');
  assert.equal(headlineMoney('cost_per_new_to_brand_buyer_12mo', '21.3', 'USD'), '21.3 USD');
  // Every per-unit metric is a governed currency metric.
  for (const metric of PER_UNIT_MONEY) assert.equal(metricDisplay.get(metric)?.units, 'currency', metric);
});
test('an unknown metric, a unit mismatch or money without a code is refused, never guessed', () => {
  assert.throws(() => displayFigure('not_a_metric', '1', 'count', null), /No governed display rule/);
  assert.throws(() => displayFigure('ctr', '1', 'count', null), /served as count/);
  assert.throws(() => displayFigure('ad_spend', '1.00', 'currency', null), /without a currency code/);
});

test('the generated projection carries every dictionary ratio with its scale', () => {
  assert.deepEqual(metricDisplay.get('ctr'), { ratio_scale: 'rate', units: 'ratio' });
  assert.deepEqual(metricDisplay.get('segment_index'), { ratio_scale: 'multiplier', units: 'ratio' });
  assert.deepEqual(metricDisplay.get('ad_spend'), { ratio_scale: null, units: 'currency' });
});
test('a chart tick reads in compact form, half up from its decimal text; a non-finite tick keeps its own text (design-system §5.6)', () => {
  assert.equal(formatCompactTick(42000, 'currency', 'USD'), '42K USD');
  assert.equal(formatCompactTick('41500.5', 'currency', 'USD'), '42K USD');
  assert.equal(formatCompactTick(1234567, 'currency', 'USD'), '1.2M USD');
  assert.equal(formatCompactTick(2000000, 'count', null), '2M');
  assert.equal(formatCompactTick(999999, 'count', null), '1M');
  assert.equal(formatCompactTick(999.996, 'count', null), '1K');
  assert.equal(formatCompactTick(0, 'currency', 'USD'), '0');
  assert.equal(formatCompactTick(12.5, 'count', null), '12.5');
  assert.equal(formatCompactTick(3.456, 'ratio', null), '3.46×');
  assert.equal(formatCompactTick(-42000, 'currency', 'USD'), '-42K USD');
  assert.equal(formatCompactTick(Number.NaN, 'count', null), 'NaN');
  assert.equal(formatCompactTick(Number.POSITIVE_INFINITY, 'currency', 'USD'), 'Infinity');
  assert.equal(formatCompactTick('not served', 'count', null), 'not served');
});
