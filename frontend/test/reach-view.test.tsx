// SPDX-License-Identifier: MIT-0
/** Reach visual states: served text only, caveat placement, semantics, focus, layouts, and axe. */
import assert from 'node:assert/strict';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, test } from 'vitest';

import { FREQUENCY_HEADING, FUNNEL_HEADING, frequencyLead, ReachAndFunnelView, reachChangeText, reachDisplayText, reachFigureText, SHOW_COUNTS } from '../components/ReachAndFunnelView';
import { reachAnswer } from '../lib/reach';
import { parseReachAndFunnelArtifact } from '../lib/reach';
import { CUSTOMER_METRIC_LABELS, INSIGHT_TAG_LABELS } from '../lib/glossary';
import {
  cloneReachFixture,
  reachChangeUnavailableFixture,
  reachCompleteCoarseFixture,
  reachCompleteFineFixture,
  reachCurrencyMismatchFixture,
  reachEmptyFixture,
  reachInsufficientFixture,
  reachNeedsCampaignsFixture,
  reachNeedsDspFixture,
  reachNoPriorFixture,
  reachNoSalesFixture,
  reachNoShoppersFixture,
  reachNoSpendFixture,
  reachNotReturnedFixture,
  reachPackVariantMismatchFixture,
  reachPendingFixture,
  reachQuarterFixture,
  reachWeekFixture,
} from './fixtures/reach-v1-fixtures';

afterEach(cleanup);

const view = (fixture: unknown = reachCompleteFineFixture) => render(<ReachAndFunnelView artifact={parseReachAndFunnelArtifact(fixture)} />);

const FUNNEL_CAVEAT = [
  'This shows association, not cause. Shoppers were not randomly assigned to groups.',
  'Shoppers can see an ad after they buy, so groups that include DSP retargeting may look stronger.',
  'Sponsored ads appear when shoppers search, so sponsored groups start closer to buying.',
] as const;
const FREQUENCY_CAVEAT = [
  ...FUNNEL_CAVEAT,
  'Shoppers can see more ads after they buy, so higher buckets may look stronger.',
] as const;

function assertInOrder(text: string, values: readonly string[]) {
  let previous = -1;
  for (const value of values) {
    const index = text.indexOf(value);
    assert.ok(index > previous, `${value} should follow the preceding text`);
    previous = index;
  }
}

test('renders the complete surface in section order using only served display text', () => {
  const { container } = view();
  const headings = Array.from(container.querySelectorAll('.reach-view > .reach-section > h2')).map((node) => node.textContent);
  // UI refresh 3.3 (readout A.5): the funnel and frequency sections read as the mockup's questions.
  assert.deepEqual(headings, ['Overlap between DSP and sponsored ads', FUNNEL_HEADING, 'Insights', FREQUENCY_HEADING]);
  assert.ok(container.textContent?.includes('30.00%'));
  assert.ok(container.textContent?.includes('2000 served'));
  // C6: without a served prior label every served prior is named as the previous period.
  const priors = [...container.querySelectorAll('.reach-prior')].map((node) => node.textContent);
  // Three group count tiles, three share tiles and three account cells (design §6.4).
  assert.equal(priors.length, 9);
  assert.ok(priors.every((text) => text?.startsWith('Previous month: ')), priors.join(' | '));
  assert.ok(priors.includes('Previous month: 29.00%'));
  assert.ok(priors.includes('Previous month: 2900 served'));
  assert.ok(container.textContent?.includes('2.50 USD'));
  // Plan D4: the served "2.50x" reads in the shared multiplier style; its rounding is the server's.
  assert.ok(container.textContent?.includes('2.50×'));
  assert.equal(container.textContent?.includes('2.50x'), false);
  assert.ok(container.textContent?.includes('4.00%'));
  assert.equal(container.textContent?.includes('0.9876'), false);
  assert.equal(container.textContent?.includes('9.8765'), false);
  assert.equal(container.textContent?.includes('$'), false);

  const notes = container.querySelectorAll('.reach-caveat');
  assert.equal(notes.length, 2);
  assertInOrder(notes[0]?.textContent ?? '', FUNNEL_CAVEAT);
  assertInOrder(notes[1]?.textContent ?? '', FREQUENCY_CAVEAT);
  assert.ok(notes[0]?.nextElementSibling?.classList.contains('dt-wrap'));
  assert.ok(notes[1]?.nextElementSibling?.textContent?.includes('Ads seen within 14 days'));
  // OD-UX-7: one visible line per visual; the disclosure holds every served caveat string.
  for (const [note, lines] of [[notes[0], FUNNEL_CAVEAT], [notes[1], FREQUENCY_CAVEAT]] as const) {
    assert.deepEqual([...(note?.children ?? [])].filter((child) => child.tagName === 'P').map((child) => child.textContent), [lines[0]]);
    const disclosure = note?.querySelector('details');
    assert.equal(disclosure?.open, false);
    assert.deepEqual([...(disclosure?.querySelectorAll('.precision-evidence__body p') ?? [])].map((line) => line.textContent), [...lines]);
  }
});

test('a served count change reads with grouped digits; any other change text stays as served (T1L-4)', () => {
  assert.equal(reachChangeText('+155963'), '+155,963');
  assert.equal(reachChangeText('\u221216310'), '\u221216,310');
  assert.equal(reachChangeText('+1.5 pts'), '+1.5 pts');
  assert.equal(reachChangeText('No change'), 'No change');
});

test('every served prior carries the served prior period label in the tiles and the account cells (C6)', () => {
  const { container } = render(<ReachAndFunnelView artifact={parseReachAndFunnelArtifact(reachCompleteFineFixture)} priorPeriodLabel="August 2026" />);
  const priors = [...container.querySelectorAll('.reach-prior')].map((node) => node.textContent);
  assert.deepEqual(priors, [
    'August 2026: 2900 served', 'August 2026: 3900 served', 'August 2026: 4900 served',
    'August 2026: 29.00%', 'August 2026: 25.00%', 'August 2026: 21.00%',
    'August 2026: 2900 served', 'August 2026: 3900 served', 'August 2026: 4900 served',
  ]);
});

test('the overlap table gives every value its group and server-owned identity-space heading', () => {
  view();
  const region = screen.getByRole('region', { name: 'Signed-in shoppers' });
  assert.ok(within(region).getByRole('columnheader', { name: 'All shoppers incl. devices' }));
  assert.ok(screen.getByText('Saw both within 14 days of their first ad · all ID types · overlap is understated'));
  assert.equal(screen.getAllByText('Shoppers reached in September 2026, grouped by the ads they saw within 14 days of their first ad in that month.').length, 1);

  for (const row of within(region).getAllByRole('row').slice(1)) {
    const rowHeader = within(row).getByRole('rowheader');
    const cells = within(row).getAllByRole('cell');
    for (const [index, cell] of cells.entries()) {
      const headings = (cell.getAttribute('headers') ?? '')
        .split(' ')
        .map((id) => document.getElementById(id)?.textContent);
      assert.deepEqual(headings, [rowHeader.textContent, index === 0 ? 'Signed-in shoppers' : 'All shoppers incl. devices']);
    }
  }
});

test('renders fine and coarse server bucket rosters without browser-composed bands or totals', () => {
  const fine = view();
  assert.equal(fine.container.querySelectorAll('.reach-chart-item').length, 10);
  // The per-channel grid is all one served absence here, so it reads as one line per channel (E3).
  // The platform return reads under each bar and in the values table beside the purchaser rate.
  assert.equal(fine.container.querySelectorAll('[data-slot="rf-freq-return"] > span').length, 10);
  assert.equal(within(screen.getByRole('region', { name: 'Purchaser rate by number of ads seen' })).getAllByRole('rowheader').length, 10);
  assert.equal(fine.container.querySelectorAll('.reach-channel-absent li').length, 2);
  assert.equal(screen.queryByText(/total/i), null);
  fine.unmount();

  const coarse = view(reachCompleteCoarseFixture);
  assert.equal(coarse.container.querySelectorAll('.reach-chart-item').length, 6);
  assert.ok(coarse.container.textContent?.includes('4 to 6'));
  assert.ok(coarse.container.textContent?.includes('7 to 9'));
  assert.equal(coarse.container.textContent?.includes('4 ads'), false);
  assert.equal(screen.queryByText(/total/i), null);
});

test('not-returned buckets leave a chart gap and state the exact absence in chart and tables', () => {
  const { container } = view(reachNotReturnedFixture);
  const gap = container.querySelector('.reach-chart-item.gap');
  assert.ok(gap);
  assert.equal(gap.querySelector('.reach-bar'), null);
  assert.ok(gap.textContent?.includes('Not available'));
  assert.ok(gap.textContent?.includes('too few shoppers, or none'));
  assert.ok(screen.getAllByText('too few shoppers, or none').length >= 3);
});

test('keeps no-credit channel rows separate and places each served platform return beside them', () => {
  const { container } = view();
  // UX sweep fix 8: the served platform return sits under its bucket and in the values table.
  const values = screen.getByRole('region', { name: 'Purchaser rate by number of ads seen' });
  assert.ok(within(values).getByRole('columnheader', { name: 'Return on ad spend, all Amazon ads' }));
  assert.equal(within(values).getAllByRole('rowheader').length, 10);
  assert.ok(screen.getByRole('group', { name: 'Return on ad spend, all Amazon ads' }));
  // E3: every channel cell carries the same served absence, so the grid is one line per channel,
  // and (T2L-5) the served reason completes the served cell text as one sentence.
  const channelGroup = screen.getByRole('group', { name: 'Return per channel by frequency' });
  assert.deepEqual([...channelGroup.querySelectorAll('li')].map((item) => item.textContent), ['Sponsored Products', 'Amazon DSP']);
  assert.ok(within(channelGroup).getByText(/^Not available per channel: one purchase can follow ads on several channels/));
  assert.equal(container.querySelector('.reach-frequency-tables')?.children.length, 2);
  assert.equal(screen.queryByText(/total/i), null);
  assert.ok(container.textContent?.includes("Attributed sales aren't added across channels, because one purchase can be credited to more than one channel."));
});

test('renders every page and section absence without leaking a machine key', () => {
  const cases: readonly [unknown, readonly string[]][] = [
    [reachEmptyFixture, ['Not available']],
    [reachInsufficientFixture, ['Not available', 'too few shoppers, or none']],
    [reachNeedsDspFixture, ['Needs DSP and sponsored ads on one AMC instance']],
    [reachNeedsCampaignsFixture, ['Needs at least 4 active campaigns']],
    [reachPendingFixture, ['Figures for September 2026 are expected after 16 Oct 2026.']],
    [reachQuarterFixture, ['Overlap is measured for complete weeks and months. Choose Latest measured month to see it.', 'Full funnel is measured for complete weeks and months. Choose Latest measured month to see it.']],
    [reachWeekFixture, ['Frequency is measured for complete months and quarters. Choose Latest measured month to see it.']],
    [reachNoShoppersFixture, ['No shoppers were reached in this group.', "No change is shown, because a figure isn't available."]],
    [reachNoSalesFixture, ['No sales were recorded for this group.']],
    [reachNoSpendFixture, ['No spend was recorded for these shoppers.']],
    [reachCurrencyMismatchFixture, ["Spend and sales are in different currencies, so return isn't shown."]],
    [reachNoPriorFixture, ["The previous month isn't available."]],
    [reachChangeUnavailableFixture, ["No change is shown, because a figure isn't available."]],
    [reachPackVariantMismatchFixture, ["No change is shown, because a figure isn't available."]],
  ];
  for (const [fixture, lines] of cases) {
    const rendered = view(fixture);
    for (const line of lines) assert.ok(rendered.container.textContent?.includes(line), line);
    assert.equal(rendered.container.textContent?.includes('fictional_market'), false);
    rendered.unmount();
  }
});

test('matching insight dialogs lead with all served caveats and restore keyboard focus', async () => {
  const user = userEvent.setup();
  view();
  assert.ok(screen.getByRole('button', { name: 'Read more about overlap between DSP and sponsored ads' }));
  const funnelOpener = screen.getByRole('button', { name: 'Read more about association, not cause' });
  await user.click(funnelOpener);
  let dialog = screen.getByRole('dialog');
  const body = dialog.querySelector('.dialog-body');
  assert.ok(body?.firstElementChild?.classList.contains('reach-caveat'));
  assertInOrder(body?.firstElementChild?.textContent ?? '', FUNNEL_CAVEAT);
  await user.keyboard('{Escape}');
  assert.equal(document.activeElement, funnelOpener);

  const frequencyOpener = screen.getByRole('button', { name: 'Read more about frequency' });
  await user.click(frequencyOpener);
  dialog = screen.getByRole('dialog');
  assertInOrder(dialog.querySelector('.dialog-body')?.firstElementChild?.textContent ?? '', FREQUENCY_CAVEAT);
});

test('the values disclosure and boundary remain keyboard operable', () => {
  view();
  const values = screen.getByText('Show values').closest('summary');
  const about = screen.getByText('About these figures').closest('summary');
  assert.ok(values);
  assert.ok(about);
  values.focus();
  assert.equal(document.activeElement, values);
  fireEvent.click(values);
  assert.equal(values.parentElement?.hasAttribute('open'), true);
  about.focus();
  assert.equal(document.activeElement, about);
  fireEvent.click(about);
  assert.equal(about.parentElement?.hasAttribute('open'), true);
});

function responseStrings(value: unknown, into = new Set<string>()): Set<string> {
  if (typeof value === 'string') into.add(value);
  else if (Array.isArray(value)) value.forEach((entry) => responseStrings(entry, into));
  else if (value !== null && typeof value === 'object') Object.values(value).forEach((entry) => responseStrings(entry, into));
  return into;
}

const BROWSER_COPY = new Set([
  'Overlap between DSP and sponsored ads', 'Signed-in shoppers', 'All shoppers incl. devices', 'Full funnel by exposure group',
  'Insights', 'Frequency', 'About these figures', 'Association, not cause', 'Not available',
  // R2-1: each insight's visible Read more and its decorative chevron.
  'Read more', '›', 'Show values', 'Purchaser rate by number of ads seen', 'Ads seen',
  'Purchaser rate', 'Return per channel by frequency', 'Channel', 'Return on ad spend, all Amazon ads',
  'Previous month:', 'Purchase rate compared with sponsored-only shoppers',
  // OD-UX-7: the caveat disclosure's summary (ADR-102 amendment).
  'Why this is association, not cause',
  // UI refresh 3.3 and UX sweep fix 8.
  FUNNEL_HEADING, FREQUENCY_HEADING, SHOW_COUNTS, 'shoppers', 'Bars: share who bought. Axis starts at 0%.',
]);

test('a same-response copy walk refuses invented or borrowed visible text', () => {
  const fixture = cloneReachFixture(reachCompleteFineFixture);
  const allowed = responseStrings(fixture);
  // The served text in the shared figure style (plan D4) is the same served string, regrouped.
  for (const line of [...allowed]) for (const unit of ['count', 'multiplier'] as const) allowed.add(reachDisplayText(line, unit));
  for (const line of [...allowed]) allowed.add(reachChangeText(line));
  for (const line of BROWSER_COPY) allowed.add(line);
  // The glossary's customer labels and the insight badges are browser-owned copy (UI refresh D5, design §5.14).
  for (const line of CUSTOMER_METRIC_LABELS) allowed.add(line);
  for (const line of Object.values(INSIGHT_TAG_LABELS)) allowed.add(line);
  // The answer sentence is a fixed template over served values (UI refresh 1.5), pinned by its builder's tests.
  allowed.add(reachAnswer(parseReachAndFunnelArtifact(fixture), reachFigureText).text);
  // Fixed lines over served strings: the frequency lead, the return row's bucket names, the
  // platform basis and the per-channel reason with its served cell text.
  const parsed = parseReachAndFunnelArtifact(fixture).markets[0]!.frequency;
  allowed.add(frequencyLead(parsed) ?? '');
  for (const bucket of parsed.buckets) allowed.add(`${bucket.label}:`);
  if (parsed.per_channel !== null) {
    allowed.add(`Return on ad spend, all Amazon ads: ${parsed.per_channel.platform_label}`);
    allowed.add(`Not available per channel: ${parsed.per_channel.unavailable_reason}`);
  }
  const { container } = view(fixture);
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
  const unexpected: string[] = [];
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
    const text = node.textContent?.trim() ?? '';
    if (text !== '' && !allowed.has(text)) unexpected.push(text);
  }
  assert.deepEqual(unexpected, []);
});

test('complete and absence surfaces are axe-clean in narrow and wide containers under both themes', async () => {
  const axe = await import('axe-core');
  for (const theme of ['dark', 'light'] as const) {
    for (const width of ['420px', '1100px'] as const) {
      for (const fixture of [reachCompleteFineFixture, reachNotReturnedFixture]) {
        document.documentElement.dataset.theme = theme;
        const rendered = render(<div style={{ width }}><ReachAndFunnelView artifact={parseReachAndFunnelArtifact(fixture)} /></div>);
        const results = await axe.default.run(rendered.container, { rules: { 'color-contrast': { enabled: false } } });
        assert.deepEqual(results.violations.map((violation) => violation.id), [], `${theme} ${width}`);
        rendered.unmount();
      }
    }
  }
  delete document.documentElement.dataset.theme;
  // Eight full-page axe runs exceed vitest's 5 s default when the gates share the machine.
}, 20_000);

test('the frequency section opens with the served return at its first and last bucket (UX sweep fix 8)', () => {
  const { container } = view();
  const parsed = parseReachAndFunnelArtifact(cloneReachFixture(reachCompleteFineFixture)).markets[0]!.frequency;
  const first = parsed.buckets[0]!;
  const last = parsed.buckets[parsed.buckets.length - 1]!;
  assert.equal(container.querySelector('[data-slot="rf-freq-lead"]')?.textContent, `Sales per ad dollar, all Amazon ads: ${reachFigureText(first.platform_return)} at ${first.label}, ${reachFigureText(last.platform_return)} at ${last.label}.`);
  // Each overlap segment is named with its served count in a group tile (not colour only), and the counts table folds.
  assert.equal(container.querySelectorAll('[data-slot^="rf-group-"]').length, 3);
  assert.equal(container.querySelector('[data-slot="rf-counts"] summary')?.textContent, SHOW_COUNTS);
  // T2L-2: the tallest served rate fills the bar space (zero-based, scaled to the served maximum).
  const heights = [...container.querySelectorAll('.reach-bar')].map((bar) => (bar as HTMLElement).style.height);
  assert.ok(heights.includes('100%'));
});
test('served counts read grouped and served multipliers with a times sign, nothing recomputed (plan D4)', () => {
  assert.equal(reachDisplayText('438444', 'count'), '438,444');
  assert.equal(reachDisplayText('1.75x', 'multiplier'), '1.75×');
  // Anything else stays exactly as served.
  assert.equal(reachDisplayText('2000 served', 'count'), '2000 served');
  assert.equal(reachDisplayText('25.93%', 'share'), '25.93%');
  assert.equal(reachDisplayText('2.50 USD', 'currency'), '2.50 USD');
});

