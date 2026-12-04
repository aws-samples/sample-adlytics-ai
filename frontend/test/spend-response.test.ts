// SPDX-License-Identifier: MIT-0
/**
 * The spend response block and route answers in the browser (ADR-164), decoded from the server's
 * own bytes (`fixtures/campaigns-spend-response-v2.json`, pinned by
 * `tests/unit/test_campaign_spend_response_route.py`). A decoder that accepted an unknown code
 * would render it as text; one that accepted money without its display or a ratio with one would
 * show a figure at the wrong scale; a request outside the route's grammar would be refused.
 */
import assert from 'node:assert/strict';
import { afterEach, test } from 'vitest';
import {
  CampaignAttributionContractError,
  parseCampaignPortfolioArtifact,
  parseSpendResponseBlock,
} from '../lib/campaign-attribution';
import { PresentationResponseError } from '../lib/presentation';
import { fetchSpendResponse, isWeeklyAmount, parseSpendResponseAnswer } from '../lib/spend-response';
import served from './fixtures/campaigns-spend-response-v2.json';

const SESSION = served.readout.session_id;
const block = served.page.page.artifact.spend_response;
const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });

function clone<T>(value: T): T {
  return structuredClone(value);
}

test('the served page carries its filter block, and every served answer decodes', () => {
  const artifact = parseCampaignPortfolioArtifact(served.page.page.artifact);
  const decoded = artifact.spend_response;
  assert.ok(decoded !== null);
  assert.equal(decoded.status, 'available');
  assert.equal(decoded.published_count, 2);
  assert.deepEqual(decoded.reasons.map((reason) => [reason.code, reason.count]), [['too_few_settled_weeks', 2]]);
  assert.deepEqual(decoded.labels.map((label) => label.name), ['attributed', 'projection', 'readout_range', 'average_roas_observed']);
  const readout = parseSpendResponseAnswer(served.readout, SESSION);
  assert.equal(readout.outcome, 'readout');
  // The route's readout is the block's own, figure for figure.
  assert.deepEqual(readout.readout, decoded.readouts.find((item) => item.signature.effective_name === 'Fictional DSP Retargeting'));
  const added = parseSpendResponseAnswer(served.add, SESSION);
  assert.deepEqual(added.change?.weeks.map((week) => week.week_index), [1, 2, 3, 4]);
  const cut = parseSpendResponseAnswer(served.cut, SESSION);
  assert.equal(cut.change?.weeks.length, 8);
  const moved = parseSpendResponseAnswer(served.move, SESSION);
  assert.deepEqual(moved.move?.lines.map((line) => line.side), ['from', 'to']);
  assert.equal(moved.readout, null);
  const withheld = parseSpendResponseAnswer(served.withheld, SESSION);
  assert.deepEqual([withheld.outcome, withheld.refusal?.code, withheld.labels.length], ['refused', 'too_few_settled_weeks', 0]);
  assert.equal(parseSpendResponseAnswer(served.move_refused, SESSION).refusal?.side, 'to');
});

test('the block decoder refuses drift: extra keys, unknown codes, broken counts and ratio displays', () => {
  const extra = { ...clone(block), extra: 1 };
  assert.throws(() => parseSpendResponseBlock(extra), CampaignAttributionContractError);
  const code = clone(block);
  code.reasons[0]!.code = 'some_new_reason';
  assert.throws(() => parseSpendResponseBlock(code), CampaignAttributionContractError);
  const counts = clone(block);
  counts.published_count = 3;
  assert.throws(() => parseSpendResponseBlock(counts), CampaignAttributionContractError);
  const ratio = clone(block) as unknown as { readouts: { average_roas: { display: string | null } }[] };
  ratio.readouts[0]!.average_roas.display = '0.19';
  assert.throws(() => parseSpendResponseBlock(ratio), CampaignAttributionContractError);
  const money = clone(block) as unknown as { readouts: { reference_spend: { display: string | null } }[] };
  money.readouts[0]!.reference_spend.display = null;
  assert.throws(() => parseSpendResponseBlock(money), CampaignAttributionContractError);
  // An unavailable block states its reason and holds no figure.
  const unavailable = {
    ...clone(block),
    omitted_published_count: 0, published_count: 0, readouts: [], reasons: [], shards: 0, shown_count: 0, span: null,
    spend_share_with_curve: null, status: 'unavailable',
    unavailable: { code: 'read_refused', next_step: 'Check back after the next data refresh.', text: 'No curves.' },
  };
  assert.equal(parseSpendResponseBlock(unavailable)?.unavailable?.code, 'read_refused');
  assert.throws(() => parseSpendResponseBlock({ ...unavailable, shards: 1 }), CampaignAttributionContractError);
  assert.equal(parseSpendResponseBlock(null), null);
});

test('the answer decoder refuses another session, a short horizon, an unknown refusal and a stray figure', () => {
  assert.throws(() => parseSpendResponseAnswer(served.readout, 'another-session'), PresentationResponseError);
  const short = clone(served.add);
  short.change.weeks.pop();
  assert.throws(() => parseSpendResponseAnswer(short, SESSION), PresentationResponseError);
  const refusal = clone(served.withheld) as unknown as { refusal: { code: string } };
  refusal.refusal.code = 'raw_internal_code';
  assert.throws(() => parseSpendResponseAnswer(refusal, SESSION), PresentationResponseError);
  // An answer with no span (an unavailable store) holds no readout.
  const stray = { ...clone(served.readout), fitted_span: null, labels: [] };
  assert.throws(() => parseSpendResponseAnswer(stray, SESSION), PresentationResponseError);
  const both = { ...clone(served.move), change: clone(served.add.change) };
  assert.throws(() => parseSpendResponseAnswer(both, SESSION), PresentationResponseError);
});

test('requests follow the route grammar: a readout, a cut or add on one endpoint, a move on two', async () => {
  const bodies: unknown[] = [];
  globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
    bodies.push(JSON.parse(String(init?.body)));
    return new Response(JSON.stringify(served.readout), { status: 200, headers: { 'content-type': 'application/json' } });
  }) as typeof fetch;
  const source = served.page.page.artifact.rows[0]!.capability.selection_reference;
  const target = served.page.page.artifact.rows[3]!.capability.selection_reference;
  await fetchSpendResponse(SESSION, { kind: 'readout', reference: source });
  await fetchSpendResponse(SESSION, { direction: 'cut', horizon: 8, kind: 'change', reference: source, weeklyAmount: '25.5' });
  await fetchSpendResponse(SESSION, { direction: 'add', horizon: 4, kind: 'change', reference: source, weeklyAmount: '50' });
  await fetchSpendResponse(SESSION, { from: source, horizon: 4, kind: 'move', to: target, weeklyAmount: '10.25' });
  assert.deepEqual(bodies, [
    { selection_reference: source, session_id: SESSION },
    { move: { from_reference: source, horizon_weeks: 8, weekly_amount: '25.5' }, session_id: SESSION },
    { move: { horizon_weeks: 4, to_reference: source, weekly_amount: '50' }, session_id: SESSION },
    { move: { from_reference: source, horizon_weeks: 4, to_reference: target, weekly_amount: '10.25' }, session_id: SESSION },
  ]);
  // Nothing outside the grammar is sent.
  await assert.rejects(fetchSpendResponse(SESSION, { from: source, horizon: 4, kind: 'move', to: source, weeklyAmount: '1' }), PresentationResponseError);
  await assert.rejects(fetchSpendResponse(SESSION, { direction: 'add', horizon: 4, kind: 'change', reference: 'campaign:raw-key', weeklyAmount: '1' }), PresentationResponseError);
  assert.equal(bodies.length, 4);
  for (const amount of ['10', '10.5', '10.25']) assert.equal(isWeeklyAmount(amount), true, amount);
  for (const amount of ['0', '0.00', '-5', '10.001', '1e3', '', ' 5']) assert.equal(isWeeklyAmount(amount), false, amount);
});
