// SPDX-License-Identifier: MIT-0
/**
 * The spend response dialog (ADR-164), on the server's own page and answers. If the header
 * dialog rendered a reason code, a reader would see an internal token; if the campaign dialog
 * projected without asking the route, or added the two lines of a move into one sales total, the
 * page would show a figure no stored curve supports (Q2).
 */
import assert from 'node:assert/strict';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, test } from 'vitest';
import { CampaignPortfolioV2View } from '../components/CampaignPortfolioV2View';
import { SpendResponseDialog, type SpendResponseSource } from '../components/SpendResponseDialog';
import { parseCampaignPortfolioArtifact, type SpendResponseBlock } from '../lib/campaign-attribution';
import everything from './fixtures/campaigns-all-v2.json';
import served from './fixtures/campaigns-spend-response-v2.json';

const SESSION = served.readout.session_id;
const artifact = parseCampaignPortfolioArtifact(served.page.page.artifact);
const block = artifact.spend_response as SpendResponseBlock;
const rows = artifact.rows;
const source = rows.find((row) => row.signature.effective_name === 'Fictional DSP Retargeting')!;
const target = rows.find((row) => row.signature.effective_name === 'Fictional SP Exact')!;
const launch = rows.find((row) => row.signature.effective_name === 'Fictional SB Launch')!;
const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });

/** Answer each route request with the next served answer, recording the bodies sent. */
function answers(...queue: unknown[]): unknown[] {
  const bodies: unknown[] = [];
  globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
    bodies.push(JSON.parse(String(init?.body)));
    const next = queue.shift();
    return new Response(JSON.stringify(next), { status: 200, headers: { 'content-type': 'application/json' } });
  }) as typeof fetch;
  return bodies;
}
function campaignSource(reference = source.capability.selection_reference, name = 'Fictional DSP Retargeting'): SpendResponseSource {
  return {
    block,
    kind: 'campaign',
    name,
    reference,
    sessionId: SESSION,
    targets: [
      { name: 'Fictional SP Exact', reference: target.capability.selection_reference },
      { name: 'Fictional SB Launch', reference: launch.capability.selection_reference },
    ],
  };
}

test('the Campaigns header opens the filter block: coverage, published curves and each reason once', () => {
  render(<CampaignPortfolioV2View child={null} onClear={() => undefined} onSelect={() => undefined} parent={artifact} selection={{ choice: null, kind: 'idle' }} />);
  fireEvent.click(screen.getByRole('button', { name: 'Spend response' }));
  const dialog = screen.getByRole('dialog', { name: 'Spend response' });
  assert.ok(within(dialog).getByText('All channels · Fitted on settled weeks 21 Jul 2025–19 Jul 2026'));
  assert.ok(within(dialog).getByText('Attributed, not incremental'));
  assert.ok(within(dialog).getByText('Projection'));
  assert.ok(within(dialog).getByText("80% range of the fitted curve's uncertainty"));
  // Two tiles: a balanced row.
  assert.equal(dialog.querySelectorAll('.eg-grid.tiles > .tile').length, 2);
  const table = within(dialog).getByRole('region', { name: 'Published curves' });
  assert.equal(within(table).getAllByRole('row').length, 3);
  assert.ok(within(table).getByText('Fictional DSP Retargeting'));
  assert.equal(within(table).getAllByText('Flattening').length, 2);
  assert.ok(within(dialog).getByText(/There aren't enough settled weeks/));
  assert.ok(within(dialog).getByText('Open a campaign to simulate a change.'));
  // No code renders, and the header dialog asks nothing of the route.
  assert.equal(dialog.textContent?.includes('too_few_settled_weeks'), false);
});

test('a body the bake made no block for offers no spend response action', () => {
  const plain = parseCampaignPortfolioArtifact((everything as { page: { artifact: unknown } }).page.artifact);
  assert.equal(plain.spend_response, null);
  render(<CampaignPortfolioV2View child={null} onClear={() => undefined} onSelect={() => undefined} parent={plain} selection={{ choice: null, kind: 'idle' }} />);
  assert.equal(screen.queryByRole('button', { name: 'Spend response' }), null);
});

test('campaign detail reads the readout, then projects an add week by week with the server labels', async () => {
  const bodies = answers(served.readout, served.add);
  render(<SpendResponseDialog onClose={() => undefined} source={campaignSource()} />);
  const dialog = screen.getByRole('dialog', { name: 'Spend response' });
  await waitFor(() => assert.ok(within(dialog).getByText('Next-dollar ROAS')));
  assert.equal(dialog.querySelectorAll('.eg-grid.tiles > .tile').length, 4);
  assert.ok(within(dialog).getByText(/^Fitted on weekly spend of 588.48 USD/));
  fireEvent.change(within(dialog).getByLabelText('Weekly amount (USD)'), { target: { value: '50.00' } });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Project' }));
  await waitFor(() => assert.ok(within(dialog).getByRole('region', { name: 'Week by week' })));
  const weeks = within(dialog).getByRole('region', { name: 'Week by week' });
  // Four horizon weeks and the horizon total, as served.
  assert.equal(within(weeks).getAllByRole('row').length, 6);
  assert.ok(within(weeks).getByText('4 weeks'));
  assert.ok(within(dialog).getByText('No carryover between weeks is modelled, so each week shows the same projection'));
  assert.ok(within(dialog).getByText('Weekly spend change'));
  assert.equal(within(dialog).getAllByText('50.00 USD').length > 0, true);
  assert.deepEqual(bodies, [
    { selection_reference: source.capability.selection_reference, session_id: SESSION },
    { move: { horizon_weeks: 4, to_reference: source.capability.selection_reference, weekly_amount: '50.00' }, session_id: SESSION },
  ]);
});

test('the observed and the modelled ROAS carry their own served captions, never one "Average ROAS"', async () => {
  answers(served.readout, served.add);
  render(<SpendResponseDialog onClose={() => undefined} source={campaignSource()} />);
  const dialog = screen.getByRole('dialog', { name: 'Spend response' });
  await waitFor(() => assert.ok(within(dialog).getByText('Average ROAS, fitted weeks (observed)')));
  fireEvent.change(within(dialog).getByLabelText('Weekly amount (USD)'), { target: { value: '50.00' } });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Project' }));
  await waitFor(() => assert.ok(within(dialog).getByText('Modelled ROAS at weekly spend (projection)')));
  assert.equal(within(dialog).queryByText('Average ROAS'), null);
  // Captions name tiles; they are never repeated as a note.
  assert.equal(dialog.querySelectorAll('.sr-notes li').length > 0, true);
  for (const note of dialog.querySelectorAll('.sr-notes li')) assert.doesNotMatch(note.textContent ?? '', /ROAS/);
});
test('a move shows each campaign on its own line and the net spend, never a sales total across them', async () => {
  const bodies = answers(served.readout, served.move);
  render(<SpendResponseDialog onClose={() => undefined} source={campaignSource()} />);
  const dialog = screen.getByRole('dialog', { name: 'Spend response' });
  await waitFor(() => assert.ok(within(dialog).getByText('Move spend')));
  fireEvent.click(within(dialog).getByLabelText('Move spend'));
  fireEvent.click(within(dialog).getByLabelText('8 weeks'));
  assert.equal((within(dialog).getByLabelText('Move to') as HTMLSelectElement).value, target.capability.selection_reference);
  fireEvent.change(within(dialog).getByLabelText('Weekly amount (USD)'), { target: { value: '25.50' } });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Project' }));
  await waitFor(() => assert.ok(within(dialog).getByRole('region', { name: 'Fictional SP Exact' })));
  assert.ok(within(dialog).getByRole('region', { name: 'Fictional DSP Retargeting' }));
  // Review finding F2: each line's modelled ROAS, now and after, carries its range.
  for (const name of ['Fictional SP Exact', 'Fictional DSP Retargeting']) {
    assert.match(within(dialog).getByRole('region', { name }).textContent ?? '', /Now \S+ to \S+; after \S+ to \S+/);
  }
  assert.ok(within(dialog).getByText('Net spend change, weekly'));
  // Three tiles and two line cards: balanced rows.
  assert.equal(dialog.querySelectorAll('.eg-grid.tiles > .tile').length, 7);
  assert.equal(dialog.querySelectorAll('.eg-grid.cards > .sr-line').length, 2);
  assert.ok(within(dialog).getByText("Each campaign's change is on its own line; attributed sales aren't added across the two campaigns"));
  assert.deepEqual(bodies[1], {
    move: {
      from_reference: source.capability.selection_reference,
      horizon_weeks: 8,
      to_reference: target.capability.selection_reference,
      weekly_amount: '25.50',
    },
    session_id: SESSION,
  });
});

test('a withheld campaign states its reason and next step and offers no simulator', async () => {
  answers(served.withheld);
  render(<SpendResponseDialog onClose={() => undefined} source={campaignSource(launch.capability.selection_reference, 'Fictional SB Launch')} />);
  const dialog = screen.getByRole('dialog', { name: 'Spend response' });
  await waitFor(() => assert.ok(within(dialog).getByText(/There aren't enough settled weeks/)));
  assert.ok(within(dialog).getByText(/Check back as more weeks settle\./));
  assert.equal(within(dialog).queryByRole('button', { name: 'Project' }), null);
  assert.equal(dialog.textContent?.includes('too_few_settled_weeks'), false);
});

test('an amount outside the route grammar is refused in place and nothing is sent', async () => {
  const bodies = answers(served.readout);
  render(<SpendResponseDialog onClose={() => undefined} source={campaignSource()} />);
  const dialog = screen.getByRole('dialog', { name: 'Spend response' });
  await waitFor(() => assert.ok(within(dialog).getByRole('button', { name: 'Project' })));
  fireEvent.change(within(dialog).getByLabelText('Weekly amount (USD)'), { target: { value: '10.001' } });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Project' }));
  assert.ok(within(dialog).getByRole('alert'));
  assert.equal(bodies.length, 1);
});

test('a move refused for its target names that campaign before the server text', async () => {
  answers(served.readout, served.move_refused);
  render(<SpendResponseDialog onClose={() => undefined} source={campaignSource()} />);
  const dialog = screen.getByRole('dialog', { name: 'Spend response' });
  await waitFor(() => assert.ok(within(dialog).getByText('Move spend')));
  fireEvent.click(within(dialog).getByLabelText('Move spend'));
  fireEvent.change(within(dialog).getByLabelText('Move to'), { target: { value: launch.capability.selection_reference } });
  fireEvent.change(within(dialog).getByLabelText('Weekly amount (USD)'), { target: { value: '25.50' } });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Project' }));
  await waitFor(() => assert.ok(within(dialog).getByText('Not projected')));
  assert.ok(within(dialog).getByText('Fictional SB Launch:'));
});
