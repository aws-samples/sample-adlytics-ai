// SPDX-License-Identifier: MIT-0
/**
 * The Demand forecast page's default source, Amazon's forecast (ADR-165), over the shared wire
 * fixtures: the source and accuracy pills, the ranked totals with every band, the product's
 * weekly table and sell-in panel, the absence states and the source control. A wrong state shows
 * a planner an unlabelled figure, a sell-in estimate read as an order, a forecast as measured, or
 * the Adlytics model's figures beside Amazon's.
 */
import assert from 'node:assert/strict';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, test } from 'vitest';
import { DemandForecastSources } from '@/components/AmazonForecastView';
import {
  AMAZON_NO_FORECAST_TEXT,
  AMAZON_READ_FAILED_TEXT,
  sellInCopy,
  sellInWithheldCopy,
} from '@/lib/amazon-forecast';
import chronosList from './fixtures/demand-forecast-list.json';
import chronosStatus from './fixtures/demand-forecast-status-stale.json';
import detail from './fixtures/amazon-forecast-detail.json';
import notIn from './fixtures/amazon-forecast-detail-not-in.json';
import leadTime from './fixtures/amazon-forecast-detail-withheld-lead-time.json';
import listed from './fixtures/amazon-forecast-list.json';
import listNone from './fixtures/amazon-forecast-list-no-generation.json';
import status from './fixtures/amazon-forecast-status.json';
import statusNone from './fixtures/amazon-forecast-status-no-generation.json';
import statusStale from './fixtures/amazon-forecast-status-stale-chronos.json';

const originalFetch = globalThis.fetch;
beforeEach(() => {
  window.history.replaceState(null, '', '/demand-forecast/');
  window.localStorage.clear();
});
afterEach(() => { globalThis.fetch = originalFetch; });

type Answer = [number, unknown];
function serve(route: (url: string) => Answer): string[] {
  const seen: string[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const url = String(input);
    seen.push(url);
    const [code, body] = route(url);
    return new Response(JSON.stringify(body), { status: code, headers: { 'content-type': 'application/json' } });
  }) as typeof fetch;
  return seen;
}
const amazonRoutes = (product: unknown = detail, list: unknown = listed, served: unknown = status) => (url: string): Answer => {
  if (url.endsWith('/status')) return [200, served];
  if (url.includes('asin=B0FIXTUR92')) return [200, notIn];
  return url.includes('asin=') ? [200, product] : [200, list];
};

test("the page opens on Amazon's forecast with its source and accuracy pills, every band's total and no source control", async () => {
  const seen = serve(amazonRoutes());
  render(<DemandForecastSources/>);
  const table = await screen.findByRole('table', { name: /^Check these first: largest forecast demand, 13 weeks of Amazon's forecast/ });
  assert.ok(screen.getByText('Amazon forecast (Vendor Central)'));
  assert.ok(screen.getByText('Accuracy not yet measured'));
  const first = within(table).getAllByRole('row')[1];
  assert.ok(first);
  // B0FIXTUR01: 13 weekly means of 20 units, P70/P80/P90 one, two and four above: 260, 273, 286, 312 units.
  assert.deepEqual(within(first).getAllByRole('cell').slice(1).map((cell) => cell.textContent), ['260', '273', '286', '312']);
  assert.equal(screen.queryByRole('group', { name: 'Forecast source' }), null);
  assert.ok(seen.every((url) => url.startsWith('/api/amazon-forecast')));
});

test('the 4-week view shows each band summed over the first 4 weeks, ranks unchanged', async () => {
  serve(amazonRoutes());
  render(<DemandForecastSources/>);
  await screen.findByRole('table', { name: /^Check these first/ });
  await userEvent.click(screen.getByRole('button', { name: '4 weeks' }));
  const table = screen.getByRole('table', { name: /^Check these first: largest forecast demand, 4 weeks/ });
  const first = within(table).getAllByRole('row')[1];
  assert.ok(first);
  assert.deepEqual(within(first).getAllByRole('cell').map((cell) => cell.textContent), ['1', '80', '84', '88', '96']);
});

test("no Amazon generation shows ABS-DF-4, and a failed read ABS-DF-6, never a code", async () => {
  serve(amazonRoutes(detail, listNone, statusNone));
  const { unmount } = render(<DemandForecastSources/>);
  assert.ok(await screen.findByText(AMAZON_NO_FORECAST_TEXT));
  unmount();
  serve((url) => (url.endsWith('/status') ? [200, status] : [503, { schema_version: 1, refused: 'FORECAST_STORE_UNAVAILABLE', code: 'ADLY-FORECAST_READ-0009', detail: 'x' }]));
  render(<DemandForecastSources/>);
  assert.ok(await screen.findByText(AMAZON_READ_FAILED_TEXT));
  assert.equal(screen.queryByText(/FORECAST_STORE_UNAVAILABLE|ADLY-/), null);
});

test('a product link shows every band per week, the P80 sell-in by default with its band sum, and P90 on request', async () => {
  window.history.replaceState(null, '', '/demand-forecast/?asin=B0FIXTUR01');
  serve(amazonRoutes());
  render(<DemandForecastSources/>);
  const weekly = await screen.findByRole('table', { name: "Amazon's forecast, 13 weeks starting Dec 6, 2026, units" });
  assert.deepEqual(within(weekly).getAllByRole('columnheader').map((cell) => cell.textContent), ['Week starting', 'Mean', 'P70', 'P80', 'P90']);
  assert.equal(within(weekly).getAllByRole('row').length, 14);
  // R10: every window's total in every band, as stored (13 weeks: 260 mean, 286 at P80).
  const totals = screen.getByRole('table', { name: "Totals of Amazon's weekly forecasts, units" });
  assert.deepEqual(within(totals).getAllByRole('row').slice(1).map((row) => row.textContent), [
    'First 4 weeks80848896', 'First 8 weeks160168176192', 'First 13 weeks260273286312',
  ]);
  const panel = screen.getByRole('region', { name: sellInCopy.title });
  assert.ok(within(panel).getByText('36 units'));
  assert.ok(within(panel).getByText(/An estimate, not what Amazon will order\./));
  assert.ok(within(panel).getByText('The estimate uses the sum of weekly P80 forecasts over the lead time: an upper sum, not the P80 of lead-time demand.'));
  assert.ok(within(panel).getByText(/Sum of weekly P80 forecasts over the 2-week lead time: 44 units/));
  assert.ok(within(panel).getAllByText('1P sell-in').length > 0);
  // In-transit is shown as an input with its stream, never subtracted (100 units, Amazon inventory).
  assert.ok(within(panel).getByRole('heading', { name: 'Inputs from Amazon, retrieved Dec 7, 2026' }));
  const transit = within(panel).getByText('Sellable in transit').closest('div');
  assert.ok(transit);
  assert.ok(transit.querySelector('dd')?.textContent?.startsWith('100 units'));
  assert.equal(transit.querySelector('dd .pill')?.textContent, 'Amazon inventory');
  await userEvent.click(within(panel).getByRole('button', { name: 'P90' }));
  assert.ok(within(panel).getByText('40 units'));
  assert.ok(within(panel).getByText('The estimate uses the sum of weekly P90 forecasts over the lead time: an upper sum, not the P90 of lead-time demand.'));
});

test('a product without a lead time shows why its sell-in is withheld, with no estimate', async () => {
  window.history.replaceState(null, '', '/demand-forecast/?asin=B0FIXTUR07');
  serve(amazonRoutes(leadTime));
  render(<DemandForecastSources/>);
  const panel = await screen.findByRole('region', { name: sellInCopy.title });
  assert.ok(within(panel).getByText(sellInWithheldCopy.LEAD_TIME_UNAVAILABLE));
  assert.equal(within(panel).queryByText(/An estimate, not what Amazon will order/), null);
});

test("an ASIN Amazon doesn't forecast answers on the search line, and the list stays", async () => {
  serve(amazonRoutes());
  render(<DemandForecastSources/>);
  await screen.findByRole('table', { name: /^Check these first/ });
  await userEvent.type(screen.getByRole('textbox', { name: 'Find any product by ASIN' }), 'b0fixtur92{Enter}');
  assert.ok(await screen.findByText("B0FIXTUR92 isn't in Amazon's forecast. Check the ASIN, or pick a product below."));
  assert.ok(screen.getByRole('table', { name: /^Check these first/ }));
});

test('the source control appears only when the Adlytics model is served, and choosing it shows that forecast alone', async () => {
  const seen = serve((url) => {
    if (url.startsWith('/api/demand-forecast')) return url.endsWith('/status') ? [200, chronosStatus] : [200, chronosList];
    return amazonRoutes(detail, { ...structuredClone(listed), chronos_available: true }, statusStale)(url);
  });
  render(<DemandForecastSources/>);
  const control = await screen.findByRole('group', { name: 'Forecast source' });
  await userEvent.click(within(control).getByRole('button', { name: 'Adlytics model (Chronos-2)' }));
  assert.ok(await screen.findByRole('table', { name: /^Check these first: largest forecast demand, 13 weeks starting Nov 8, 2026/ }));
  assert.equal(screen.queryByText('Amazon forecast (Vendor Central)', { selector: '.pill' }), null);
  assert.ok(seen.some((url) => url.startsWith('/api/demand-forecast')));
  assert.equal(window.localStorage.getItem('adlytics.forecast-source'), 'chronos');
});

test('a kept Adlytics-model choice falls back to Amazon when the deployment no longer serves the model', async () => {
  window.localStorage.setItem('adlytics.forecast-source', 'chronos');
  const seen = serve(amazonRoutes());
  render(<DemandForecastSources/>);
  assert.ok(await screen.findByRole('table', { name: /^Check these first: largest forecast demand, 13 weeks of Amazon's forecast/ }));
  assert.ok(seen.every((url) => url.startsWith('/api/amazon-forecast')));
});
