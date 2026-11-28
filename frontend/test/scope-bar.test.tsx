// SPDX-License-Identifier: MIT-0
// The scope bar (R2-3, R2-4): one bar per page with a window, its text built only from served windows.
import assert from 'node:assert/strict';
import { render, screen } from '@testing-library/react';
import { test } from 'vitest';

import { controlScope, SCOPE_CURRENT_PERIOD, ScopeBar, scopeWindowText } from '@/components/ScopeBar';
import type { TemporalControlV1, VintageControlV2 } from '@/lib/presentation-v2';

const control: TemporalControlV1 = {
  comparison: { policy: 'required_equal_prior', reason_code: null, status: 'available' },
  custom: { availability: 'unavailable', bounds: null, reason_code: 'custom_disabled' },
  mode: 'selectable',
  presets: [{ availability: 'available', id: '7d', label: '7D', reason_code: null }],
  resolved: { display_grain: 'period', reporting_window_status: 'preferred_default', selection: { kind: 'default', preset_id: null }, window: { end: '2026-11-12', start: '2026-11-06' } },
  version: 1,
};

test('the window text reads "{range} · {n} days · compared with {prior}" from served windows', () => {
  assert.equal(
    scopeWindowText({ end: '2026-11-12', start: '2026-11-06' }, { end: '2026-11-05', start: '2026-10-30' }),
    'Nov 6–12, 2026 · 7 days · compared with Oct 30–Nov 5, 2026',
  );
  // No served comparison window: the text ends after the day count; one day reads singular.
  assert.equal(scopeWindowText({ end: '2026-11-12', start: '2026-11-12' }, null), 'Nov 12, 2026 · 1 day');
});

test('a v1 served default reads "Current period" with its resolved window; a vintage reads its served label', () => {
  assert.deepEqual(controlScope(control, { end: '2026-11-05', start: '2026-10-30' }), {
    label: SCOPE_CURRENT_PERIOD,
    windowText: 'Nov 6–12, 2026 · 7 days · compared with Oct 30–Nov 5, 2026',
  });
  const vintage: VintageControlV2 = {
    mode: 'fixed',
    resolved: { as_of_month: '2026-09', label_text: 'Cohorts through September 2026', period_label: 'September 2026', window: { end: '2026-09-30', start: '2025-09-01' } },
    version: 2,
  };
  assert.deepEqual(controlScope(vintage, null), { label: undefined, windowText: 'Cohorts through September 2026' });
  // Control: an unavailable vintage names nothing.
  assert.deepEqual(controlScope({ ...vintage, resolved: null }, null), { label: undefined, windowText: null });
});

test('the bar renders the label, text, pills, control and filters in one labelled region', () => {
  const view = render(<ScopeBar
    control={<button type="button">Window</button>}
    filters={<button type="button">Channel</button>}
    freshness={<span className="pill good">Loaded Nov 12, 2026</span>}
    label={SCOPE_CURRENT_PERIOD}
    live
    pills={<span className="pill">59 products</span>}
    windowText="Nov 6–12, 2026 · 7 days · compared with Oct 30–Nov 5, 2026"
  />);
  const bar = screen.getByRole('region', { name: 'Period and scope' });
  assert.equal(bar.querySelector('.scope-win')?.textContent, 'Current periodNov 6–12, 2026 · 7 days · compared with Oct 30–Nov 5, 2026');
  assert.equal(bar.querySelector('.scope-win')?.getAttribute('aria-live'), 'polite');
  // Pills sit in one wrapping row; the stylesheet lets them wrap below 560 px.
  assert.deepEqual([...bar.querySelectorAll('.scope-pills .pill')].map((pill) => pill.textContent), ['59 products', 'Loaded Nov 12, 2026']);
  assert.deepEqual([...bar.querySelectorAll('.scope-right button')].map((button) => button.textContent), ['Window', 'Channel']);
  view.unmount();
  // Loading: an undefined window text reserves its line as a hidden skeleton; null draws none.
  const loading = render(<ScopeBar control={<span />} />);
  assert.ok(loading.container.querySelector('.scope-win.scope-skel[aria-hidden="true"]'));
  loading.unmount();
  const none = render(<ScopeBar control={<span />} windowText={null} />);
  assert.equal(none.container.querySelector('.scope-win'), null);
});
