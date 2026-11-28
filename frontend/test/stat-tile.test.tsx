// SPDX-License-Identifier: MIT-0
// The shared stat tile (design-system §5.3): its slots, absent state, opener and exact-value pop-up.
import assert from 'node:assert/strict';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { test } from 'vitest';

import { StatTile } from '@/components/StatTile';

test('the slots render in order: label, value, change on its own line, comparison, basis', () => {
  const view = render(<StatTile
    basis="Vendor Central · shipped revenue"
    change={<span className="chg">Up 6.0%</span>}
    comparison="Oct 30–Nov 5, 2026: 1,110,912 USD"
    label="Shipped revenue"
    value="1,177,588 USD"
  />);
  const tile = view.container.querySelector('.tile.stat-tile') as HTMLElement;
  assert.deepEqual([...tile.children].map((node) => node.className), ['k', 'v num', 't-chg', 'prior', 'basis']);
  assert.equal(tile.querySelector('.k .t-l')?.textContent, 'Shipped revenue');
  assert.equal(tile.querySelector('.v')?.textContent, '1,177,588 USD');
  assert.equal(tile.querySelector('.t-chg')?.textContent, 'Up 6.0%');
  assert.equal(tile.classList.contains('static'), true);
});

test('a whole-unit value carries its exact value and its full basis in the info pop-up', () => {
  const view = render(<StatTile basis="Amazon Ads · all channels" exact="240,337.56 USD" label="Ad spend" value="240,338 USD" />);
  fireEvent.click(screen.getByRole('button', { name: 'About ad spend' }));
  const panel = view.container.querySelector('.k .infotip-panel') as HTMLElement;
  assert.equal(panel.hidden, false);
  assert.ok(within(panel).getByText('Exact value: 240,337.56 USD'));
  assert.ok(within(panel).getByText('Amazon Ads · all channels'));
  // With a pop-up the basis is clamped to two lines on the tile.
  assert.equal(view.container.querySelector('.basis')?.classList.contains('clamp'), true);
});

test('an opener tile is one dialog button with a chevron, no pop-up, and its basis in full', () => {
  const opened: string[] = [];
  const view = render(<StatTile
    basis="Shipped units ÷ ordered units"
    exact="ignored on an opener"
    label="Fulfilment rate"
    onOpen={(origin) => { opened.push(origin.textContent ?? ''); }}
    value="94.59%"
  />);
  const opener = screen.getByRole('button', { name: 'Open the focus view for fulfilment rate' });
  assert.equal(opener.getAttribute('aria-haspopup'), 'dialog');
  assert.equal(screen.queryByRole('button', { name: /^About/ }) === null, true);
  assert.equal(view.container.querySelector('.tile.opener .chev svg[aria-hidden="true"]') !== null, true);
  assert.equal(view.container.querySelector('.basis')?.classList.contains('clamp'), false);
  fireEvent.click(opener);
  assert.deepEqual(opened, ['Open the focus view for fulfilment rate']);
});

test('an absent tile reads "Not available" with the served reason in the basis slot, and never opens', () => {
  const view = render(<StatTile
    absent="No new buyers in Week of 14–20 Sep 2026."
    change={<span>never shown</span>}
    label="Cost per new buyer"
    onOpen={() => undefined}
    value="never shown"
  />);
  const tile = view.container.querySelector('.tile') as HTMLElement;
  assert.equal(tile.classList.contains('na'), true);
  assert.equal(tile.querySelector('.v')?.textContent, 'Not available');
  assert.equal(tile.querySelector('.basis.reason')?.textContent, 'No new buyers in Week of 14–20 Sep 2026.');
  assert.equal(tile.textContent?.includes('never shown'), false);
  assert.equal(screen.queryByRole('button') === null, true);
});
