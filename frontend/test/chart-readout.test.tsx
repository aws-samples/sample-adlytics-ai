// SPDX-License-Identifier: MIT-0
/**
 * The series chart's point read-out (design-system §5.6, W7): the plot is one tab stop named by
 * the chart title; Left, Right, Home and End move a guide and a read-out of each series' served
 * value, mirrored one line per move in a polite live region; an absent point reads "Not
 * available"; Escape hides it. Axis ticks read in compact form; with a prior the line ends carry
 * labels beside the legend the stylesheet swaps them for (R2-11).
 */
import assert from 'node:assert/strict';
import { fireEvent, render, screen } from '@testing-library/react';
import { test } from 'vitest';
import { CHART_READOUT_HELP, CHART_TABLE_HELP, SeriesChart } from '../components/ChartPrimitives';

const DATES = ['2026-11-09', '2026-11-10', '2026-11-11'];

function chart(prior = true, valuesTable = true) {
  return render(<SeriesChart
    ariaLabel="Fictional daily sales"
    currencyCode="USD"
    current={['38912.00', null, '42000.50']}
    dates={DATES}
    kind="currency"
    {...(prior ? { prior: ['36104.00', '30000.00', '1250000.00'] } : {})}
    valuesTable={valuesTable}
    zeroBased
  />);
}

const live = (plot: HTMLElement) => plot.querySelector('[aria-live="polite"]')?.textContent ?? '';

test('the plot is one named group described by its instructions', () => {
  chart();
  const plot = screen.getByRole('group', { name: 'Fictional daily sales' });
  assert.equal(plot.getAttribute('tabindex'), '0');
  const help = document.getElementById(plot.getAttribute('aria-describedby') ?? '');
  assert.equal(help?.textContent, `${CHART_READOUT_HELP} ${CHART_TABLE_HELP}`);
  assert.equal(live(plot), '');
  assert.equal(plot.querySelector('.readout') === null, true);
});

test('a chart with no exact values table on its page does not point at one', () => {
  chart(true, false);
  const plot = screen.getByRole('group', { name: 'Fictional daily sales' });
  assert.equal(document.getElementById(plot.getAttribute('aria-describedby') ?? '')?.textContent, CHART_READOUT_HELP);
});

test('arrow keys, Home and End move one point at a time, clamped, one live line per move', () => {
  chart();
  const plot = screen.getByRole('group', { name: 'Fictional daily sales' });
  fireEvent.keyDown(plot, { key: 'ArrowRight' });
  assert.equal(live(plot), 'Nov 9, 2026: Current window 38,912.00 USD, Aligned prior window 36,104.00 USD');
  assert.equal(plot.querySelector('line.guide')?.getAttribute('x1'), '6');
  fireEvent.keyDown(plot, { key: 'ArrowLeft' });
  assert.match(live(plot), /^Nov 9, 2026:/);
  fireEvent.keyDown(plot, { key: 'End' });
  assert.equal(live(plot), 'Nov 11, 2026: Current window 42,000.50 USD, Aligned prior window 1,250,000.00 USD');
  fireEvent.keyDown(plot, { key: 'ArrowRight' });
  assert.match(live(plot), /^Nov 11, 2026:/);
  fireEvent.keyDown(plot, { key: 'Home' });
  assert.match(live(plot), /^Nov 9, 2026:/);
});

test('an absent point reads "Not available" and Escape hides the read-out', () => {
  chart();
  const plot = screen.getByRole('group', { name: 'Fictional daily sales' });
  fireEvent.keyDown(plot, { key: 'Home' });
  fireEvent.keyDown(plot, { key: 'ArrowRight' });
  assert.equal(live(plot), 'Nov 10, 2026: Current window Not available, Aligned prior window 30,000.00 USD');
  assert.match(plot.querySelector('.readout')?.textContent ?? '', /Current window: Not available/);
  fireEvent.keyDown(plot, { key: 'Escape' });
  assert.equal(plot.querySelector('.readout') === null, true);
  assert.equal(plot.querySelector('line.guide') === null, true);
  assert.equal(live(plot), '');
});

test('ticks read in compact form, and a prior adds end labels beside the legend', () => {
  const view = chart();
  const ticks = [...view.container.querySelectorAll('.y-axis .axis-label')].map((tick) => tick.textContent);
  assert.deepEqual(ticks, ['1.3M USD', '625K USD', '0']);
  assert.equal(view.container.querySelector('.series-chart')?.classList.contains('has-end'), true);
  assert.deepEqual([...view.container.querySelectorAll('.end-labels text')].map((label) => label.textContent).sort(), ['Aligned prior window', 'Current window']);
  assert.ok(view.container.querySelector('.chart-box > .legend'));
  // Positions are SVG attributes, never a style attribute (CSP style-src 'self').
  assert.equal(view.container.querySelector('[style]') === null, true);
  view.unmount();
  const single = chart(false);
  assert.equal(single.container.querySelector('.end-labels') === null, true);
  assert.equal(single.container.querySelector('.series-chart')?.classList.contains('has-end'), false);
});
