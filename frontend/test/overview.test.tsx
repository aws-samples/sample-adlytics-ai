// SPDX-License-Identifier: MIT-0
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, test } from 'vitest';

import { VisibleTabsContext } from '@/components/NextStepContext';
import { overviewRouteAdapter } from '@/components/OverviewRouteAdapter';
import { PresentationV2RouteController } from '@/components/PresentationV2RouteController';
import { OverviewView, sourceIssueText, type OverviewSources } from '@/components/OverviewView';
import { bandWindowText, overviewAnswer, throughLines } from '@/lib/overview';
import {
  campaignPresentationV2,
  newCustomersPresentationV2,
  parsePresentationResultCalendarV2,
  parsePresentationResultV2,
  retailHealthPresentationV2,
  scorecardPresentationV2,
  type CampaignParentPresentation,
} from '@/lib/presentation-v2';
import { routeManifest } from '@/lib/route-manifest';

type Json = Record<string, unknown>;
const FIXTURES = join(__dirname, 'fixtures');
const fixture = (name: string): Json => JSON.parse(readFileSync(join(FIXTURES, name), 'utf8')) as Json;
const BODIES: Record<string, string> = {
  campaigns: 'campaigns-all-v2.json',
  'new-customers': 'new-customers-7d-v2.json',
  'retail-health': 'retail-health-v2.json',
  scorecard: 'scorecard-7d-v2.json',
};
const TABS = routeManifest.hubs.flatMap((hub) => hub.tabs);

function served(): OverviewSources {
  const scorecard = scorecardPresentationV2(parsePresentationResultCalendarV2(fixture(BODIES.scorecard!), 'scorecard'));
  const retail = retailHealthPresentationV2(parsePresentationResultV2(fixture(BODIES['retail-health']!), 'retail-health'));
  const newCustomers = newCustomersPresentationV2(parsePresentationResultCalendarV2(fixture(BODIES['new-customers']!), 'new-customers'));
  const campaigns = campaignPresentationV2(parsePresentationResultV2(fixture(BODIES.campaigns!), 'campaigns')) as CampaignParentPresentation;
  return {
    campaigns: { kind: 'served', presentation: campaigns },
    newCustomers: { kind: 'served', presentation: newCustomers },
    retail: { kind: 'served', presentation: retail },
    scorecard: { kind: 'served', presentation: scorecard },
  };
}

function view(sources: OverviewSources) {
  return render(<VisibleTabsContext.Provider value={TABS}><OverviewView sources={sources} /></VisibleTabsContext.Provider>);
}

afterEach(() => {
  cleanup();
  document.cookie = 'adl_csrf=; Max-Age=0; path=/';
});

test('every band renders its own served source, with the answer from served strings only', () => {
  const { container } = view(served());
  // Scorecard 7d fixture: 3.96 vs 4.40, spend +11.1%; Retail health fixture: +100.0% on Aug 13–19.
  assert.equal(
    container.querySelector('[data-slot="answer"]')?.textContent,
    'Amazon Ads returned 3.96 USD for every 1 USD spent in Sep 9–15, 2026, compared with 4.40 USD in Sep 2–8, 2026. '
      + 'Shipped retail sales rose 100.0% in Aug 13–19, 2026. Ad spend rose 11.1% in Sep 9–15, 2026.',
  );
  const tiles = container.querySelector('.ov-tiles') as HTMLElement;
  // S5: tile money totals read in whole units; the multiplier keeps its served places.
  assert.ok(within(tiles).getByText('1,000 USD'));
  assert.ok(within(tiles).getByText('3.96×'));
  assert.ok(within(tiles).getByText('30 USD'));
  assert.ok(within(tiles).getByText('Ad spend as a share of shipped sales'));
  assert.ok(container.querySelector('[data-slot="ov-chart-spend"] svg'));
  assert.ok(container.querySelector('[data-slot="ov-chart-retail"] svg'));
  // Design §6.1: each chart keeps "Show exact values", every cell a served value in its currency.
  const spendValues = within(container.querySelector('[data-slot="ov-chart-spend"]') as HTMLElement).getByRole('table', { name: 'Daily ad spend, exact values' });
  const spendCells = [...spendValues.querySelectorAll('tbody td')].map((cell) => cell.textContent ?? '');
  assert.ok(spendCells.length > 0 && spendCells.every((text) => text.endsWith(' USD')), spendCells.join('|'));
  // New customers by channel: each served share, never a total row.
  const ntb = [...container.querySelectorAll('.ov-ntb tbody tr')].map((row) => row.textContent);
  assert.equal(ntb.length, 4);
  assert.ok(ntb[0]?.startsWith('Amazon DSP41.00%'));
  // The served cost per first-time purchase sits beside each share (UX sweep fix 5).
  assert.ok(ntb[0]?.endsWith('35.08 USD'));
  assert.ok(ntb.every((row) => !/total/i.test(row ?? '')));
  // What changed: the served Scorecard headlines and the served retail movers text.
  assert.ok(screen.getByText('Sponsored Products ROAS rose 0.50×'));
  assert.ok(screen.getByText('Fictional Product FICTA changed by 10.00 USD.'));
  // Trust: reconciliation and one "Data through" line per served end date.
  assert.ok(screen.getByText('Retail matches Vendor Central totals · loaded Aug 19, 2026'));
  assert.ok(screen.getByText('Ad data through Sep 15, 2026'));
  assert.ok(screen.getByText('Retail data through Aug 19, 2026'));
  assert.ok(screen.getByRole('link', { name: 'See new customers ›' }).getAttribute('href')?.endsWith('?preset=7d'));
});

test('each band shows its own absence when its source is rejected, and the others still render', () => {
  const cases: Array<[keyof OverviewSources, string]> = [
    ['scorecard', sourceIssueText('the Scorecard')],
    ['retail', sourceIssueText('Retail health')],
    ['newCustomers', sourceIssueText('New customers')],
    ['campaigns', sourceIssueText('Campaigns')],
  ];
  for (const [key, text] of cases) {
    const sources = { ...served(), [key]: { issue: 'dependency', kind: 'rejected' } } as OverviewSources;
    const { container, unmount } = view(sources);
    assert.ok(screen.getAllByText(text).length >= 1, key);
    // Every other band still shows its served figures.
    if (key !== 'scorecard') assert.ok(within(container.querySelector('.ov-tiles') as HTMLElement).getByText('1,000 USD'), key);
    if (key !== 'retail') assert.ok(screen.getByText('Fictional Product FICTA changed by 10.00 USD.'), key);
    if (key !== 'newCustomers') assert.equal(container.querySelectorAll('.ov-ntb tbody tr').length, 4, key);
    if (key !== 'campaigns') assert.ok(container.querySelector('[data-slot="ov-chart-spend"] svg'), key);
    unmount();
  }
});

test('a band whose served window is not the labelled Scorecard window names its own window', () => {
  // Fixtures: Scorecard Sep 9–15, Retail health Aug 13–19, New customers Sep 14–20 (each its own 7d anchor).
  const { container, unmount } = view(served());
  assert.equal(container.querySelector('[data-slot="ov-tile-retail-window"]')?.textContent, 'Aug 13–19, 2026');
  assert.equal(container.querySelector('[data-slot="ov-ntb-window"]')?.textContent, 'Sep 14–20, 2026');
  unmount();
  // Without a served Scorecard there is no window label, so each band names its own.
  const { container: unlabelled, unmount: unmountUnlabelled } = view({ ...served(), scorecard: { issue: 'dependency', kind: 'rejected' } });
  assert.equal(unlabelled.querySelector('[data-slot="ov-tile-retail-window"]')?.textContent, 'Aug 13–19, 2026');
  assert.equal(unlabelled.querySelector('[data-slot="ov-ntb-window"]')?.textContent, 'Sep 14–20, 2026');
  unmountUnlabelled();
  // A band that measures the labelled days repeats no window.
  const sources = served();
  const scorecard = sources.scorecard.kind === 'served' && sources.scorecard.presentation.kind === 'parent' ? sources.scorecard.presentation : null;
  const retail = sources.retail.kind === 'served' && sources.retail.presentation.kind === 'parent' ? sources.retail.presentation : null;
  const newCustomers = sources.newCustomers.kind === 'served' && sources.newCustomers.presentation.kind === 'parent' ? sources.newCustomers.presentation : null;
  assert.ok(scorecard !== null && retail !== null && newCustomers !== null);
  const period = scorecard.artifact.period;
  const aligned: OverviewSources = {
    ...sources,
    newCustomers: { kind: 'served', presentation: { ...newCustomers, artifact: { ...newCustomers.artifact, period } } },
    retail: { kind: 'served', presentation: { ...retail, artifact: { ...retail.artifact, period } } },
  };
  const { container: same } = view(aligned);
  // Same days: one sentence pairs the two changes with "while" and names no second window.
  assert.equal(
    same.querySelector('[data-slot="answer"]')?.textContent,
    'Amazon Ads returned 3.96 USD for every 1 USD spent in Sep 9–15, 2026, compared with 4.40 USD in Sep 2–8, 2026. '
      + 'Shipped retail sales rose 100.0% while ad spend rose 11.1%.',
  );
  assert.equal(same.querySelector('[data-slot="ov-tile-retail-window"]'), null);
  assert.equal(same.querySelector('[data-slot="ov-ntb-window"]'), null);
  assert.equal(bandWindowText(period, period), null);
  assert.equal(bandWindowText(period, null), 'Sep 9–15, 2026');
});
test('the answer drops each clause on its own and names the absent return', () => {
  const sources = served();
  const scorecard = sources.scorecard.kind === 'served' && sources.scorecard.presentation.kind === 'parent' ? sources.scorecard.presentation.artifact : null;
  assert.ok(scorecard !== null);
  // No retail source: the ROAS clause and the spend clause alone.
  assert.equal(
    overviewAnswer(scorecard, null)?.text,
    'Amazon Ads returned 3.96 USD for every 1 USD spent in Sep 9–15, 2026, compared with 4.40 USD in Sep 2–8, 2026. Ad spend rose 11.1%.',
  );
  // No Scorecard: the retail clause alone, which needs no window name beside nothing.
  const retail = sources.retail.kind === 'served' && sources.retail.presentation.kind === 'parent' ? sources.retail.presentation.artifact : null;
  assert.deepEqual(overviewAnswer(null, retail), { kind: 'fallback', text: 'Shipped retail sales rose 100.0%.' });
  assert.equal(overviewAnswer(null, null), null);
  assert.deepEqual(throughLines([{ end: '2026-10-06', name: 'a' }, { end: '2026-10-06', name: 'b' }, { end: '2026-10-04', name: 'c' }]), [
    { end: '2026-10-06', names: ['a', 'b'] },
    { end: '2026-10-04', names: ['c'] },
  ]);
});

test('the adapter asks every source for 7 days and settles each on its own', async () => {
  const bodies: Array<{ path: string; body: Json }> = [];
  document.cookie = 'adl_csrf=csrf; path=/';
  Object.defineProperty(globalThis, 'fetch', { configurable: true, value: async (input: unknown, init?: RequestInit) => {
    const path = new URL(String(input), 'http://localhost').pathname;
    const body = JSON.parse(String(init?.body)) as Json;
    bodies.push({ body, path });
    const id = path.split('/').filter(Boolean).pop() ?? '';
    if (id === 'retail-health') return new Response('{}', { status: 503 });
    return new Response(JSON.stringify({ ...fixture(BODIES[id]!), session_id: body.session_id }), { status: 200 });
  } });
  const parent = await overviewRouteAdapter.loadParent('conversation-fictional', undefined, new AbortController().signal, undefined);
  assert.deepEqual(bodies.map((entry) => entry.path.split('/').pop()).sort(), ['campaigns', 'new-customers', 'retail-health', 'scorecard']);
  assert.ok(bodies.every((entry) => JSON.stringify(entry.body.temporal_selection) === JSON.stringify({ kind: 'preset', preset_id: '7d' })));
  assert.equal(parent.retail.kind, 'rejected');
  assert.equal(parent.scorecard.kind, 'served');
  assert.equal(parent.newCustomers.kind, 'served');
  assert.equal(parent.campaigns.kind, 'served');
  // The assistant reads the Scorecard's served page context.
  assert.equal(overviewRouteAdapter.pageContext(parent, null)?.label, parent.scorecard.kind === 'served' && parent.scorecard.presentation.kind === 'parent' ? parent.scorecard.presentation.page_context.label : null);
  assert.equal(overviewRouteAdapter.renderTemporalControl, false);
});
/* ---------- Design §5.11, R2-2: each source renders as it settles ---------- */
type Held = { resolve: (response: Response) => void };
/** Hold each source's request until the test settles it; returns the four held responses. */
function holdSources(): Map<string, Held & { session: string }> {
  const held = new Map<string, Held & { session: string }>();
  document.cookie = 'adl_csrf=csrf; path=/';
  Object.defineProperty(globalThis, 'fetch', { configurable: true, value: (input: unknown, init?: RequestInit) => {
    const id = new URL(String(input), 'http://localhost').pathname.split('/').filter(Boolean).pop() ?? '';
    const session = String((JSON.parse(String(init?.body)) as Json).session_id);
    return new Promise<Response>((resolve) => { held.set(id, { resolve, session }); });
  } });
  return held;
}
async function serve(held: Map<string, Held & { session: string }>, id: string) {
  const request = held.get(id)!;
  await act(async () => request.resolve(new Response(JSON.stringify({ ...fixture(BODIES[id]!), session_id: request.session }), { status: 200 })));
}
async function fail(held: Map<string, Held & { session: string }>, id: string) {
  await act(async () => held.get(id)!.resolve(new Response('{}', { status: 503 })));
}
function page() {
  return render(<VisibleTabsContext.Provider value={TABS}>
    <PresentationV2RouteController adapter={overviewRouteAdapter} sessionId="conversation-fictional" />
  </VisibleTabsContext.Provider>);
}
const busy = (container: HTMLElement, selector: string) => container.querySelector(selector)?.getAttribute('aria-busy') === 'true';
test('Retail health settling first renders its band while the other three keep their busy skeletons', async () => {
  const main = document.createElement('main');
  main.id = 'main-content';
  document.body.append(main);
  const held = holdSources();
  const { container } = page();
  await waitFor(() => assert.equal(held.size, 4));
  assert.equal(main.getAttribute('aria-busy'), 'true');
  assert.equal(container.querySelector('[data-slot="ov-tile-retail"]') === null, true);
  await serve(held, 'retail-health');
  await waitFor(() => assert.ok(container.querySelector('[data-slot="ov-tile-retail"]') !== null));
  // Design §5.11: the page stays busy while any source is still loading.
  assert.equal(main.getAttribute('aria-busy'), 'true');
  assert.ok(container.querySelector('[data-slot="ov-chart-retail"] svg') !== null);
  assert.ok(within(container.querySelector('[data-slot="ov-chart-retail"]') as HTMLElement).getByRole('table', { name: 'Daily shipped sales, exact values' }));
  assert.equal(busy(container, '[data-slot="ov-chart-retail"]'), false);
  // Scorecard (three tiles), Campaigns (the spend chart) and New customers keep their skeletons.
  assert.equal(container.querySelectorAll('.ov-tiles > .tile[aria-busy="true"]').length, 3);
  assert.equal(busy(container, '[data-slot="ov-chart-spend"]'), true);
  assert.equal(container.querySelector('[data-slot="ov-chart-spend"] svg') === null, true);
  const ntb = screen.getByRole('heading', { level: 2, name: 'New customers by channel' }).closest('section');
  assert.equal(ntb?.getAttribute('aria-busy'), 'true');
  // One rejection shows that band's part error; no page error.
  await fail(held, 'campaigns');
  await waitFor(() => assert.ok(screen.getByText(sourceIssueText('Campaigns'))));
  assert.equal(busy(container, '[data-slot="ov-chart-spend"]'), false);
  assert.equal(screen.queryByRole('alert') === null, true);
  await serve(held, 'scorecard');
  assert.equal(main.getAttribute('aria-busy'), 'true');
  await serve(held, 'new-customers');
  await waitFor(() => assert.equal(container.querySelectorAll('[aria-busy="true"]').length, 0));
  await waitFor(() => assert.equal(main.hasAttribute('aria-busy'), false));
  main.remove();
  assert.ok(within(container.querySelector('.ov-tiles') as HTMLElement).getByText('3.96×'));
  assert.equal(container.querySelectorAll('.ov-ntb tbody tr').length, 4);
});
test('the page error shows only once all four sources are rejected', async () => {
  const held = holdSources();
  const { container } = page();
  await waitFor(() => assert.equal(held.size, 4));
  await fail(held, 'scorecard');
  await fail(held, 'retail-health');
  await fail(held, 'new-customers');
  await waitFor(() => assert.ok(screen.getByText(sourceIssueText('New customers'))));
  assert.equal(screen.queryByRole('alert') === null, true);
  assert.equal(busy(container, '[data-slot="ov-chart-spend"]'), true);
  await fail(held, 'campaigns');
  const alert = await screen.findByRole('alert');
  assert.equal(alert.querySelector('h2')?.textContent, "We couldn't load Growth check");
  assert.equal(alert.querySelector('p')?.textContent, 'Try again in a moment.');
  assert.equal(container.querySelector('.ov-tiles') === null, true);
});
