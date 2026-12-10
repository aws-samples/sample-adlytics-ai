// SPDX-License-Identifier: MIT-0
import { join } from 'node:path';

import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

import audiencesFixture from '../test/fixtures/audiences-complete-v2.json';
import audiencesInRosterUnavailableFixture from '../test/fixtures/audiences-in-roster-unavailable-v2.json';
import audiencesNotObservedFixture from '../test/fixtures/audiences-not-observed-v2.json';
import audiencesCampaignPage from '../test/fixtures/audiences-campaign-page-v1.json';
import newCustomersRolling from '../test/fixtures/new-customers-7d-v2.json';
import newCustomersPending from '../test/fixtures/new-customers-pending-v2.json';
import {
  cloneReachFixture,
  reachCompleteFineFixture,
  reachNoArtifactPendingEnvelope,
  reachNotReturnedFixture,
} from '../test/fixtures/reach-v1-fixtures';
import { cloneRetention, retentionFixture, retentionTwoMarketFixture, RETENTION_REVISION } from '../test/fixtures/retention-v1-fixtures';
import scorecardWeekly from '../test/fixtures/scorecard-7d-v2.json';
import scorecardPending from '../test/fixtures/scorecard-pending-v2.json';
import campaignsAll from '../test/fixtures/campaigns-all-v2.json';
import retailHealth from '../test/fixtures/retail-health-v2.json';
import forecastList from '../test/fixtures/demand-forecast-list.json';
import forecastDetail from '../test/fixtures/demand-forecast-detail.json';
import forecastNotForecast from '../test/fixtures/demand-forecast-detail-not-forecast.json';
import forecastStatus from '../test/fixtures/demand-forecast-status-stale.json';
import amazonDetail from '../test/fixtures/amazon-forecast-detail.json';
import amazonNotIn from '../test/fixtures/amazon-forecast-detail-not-in.json';
import amazonList from '../test/fixtures/amazon-forecast-list.json';
import amazonListNone from '../test/fixtures/amazon-forecast-list-no-generation.json';
import amazonStatus from '../test/fixtures/amazon-forecast-status.json';
import amazonStatusChronos from '../test/fixtures/amazon-forecast-status-stale-chronos.json';
import amazonStatusNone from '../test/fixtures/amazon-forecast-status-no-generation.json';

const canonicalRoutes = ['/campaigns/'] as const;

const window = { end: '2026-08-16', start: '2026-08-10' };
const reachContextExpiry = '2099-10-16T12:00:00+00:00';

function reachEnvelope(sessionId: string, fixture: Record<string, unknown> = reachCompleteFineFixture) {
  const artifact = cloneReachFixture(fixture);
  const market = (artifact.markets as Record<string, unknown>[])[0];
  const frequency = market?.frequency as Record<string, unknown> | undefined;
  const firstBucket = (frequency?.buckets as Record<string, unknown>[] | undefined)?.[0];
  const firstRate = firstBucket?.purchaser_rate as Record<string, unknown> | undefined;
  if (firstRate?.display_text === '4.00%') firstRate.value = '0.0400';
  artifact.page_context_expires_at = reachContextExpiry;
  return {
    envelope_version: 2,
    kind: 'page',
    page: {
      actions: [],
      artifact,
      artifact_id: 'reach',
      artifact_revision: 'r'.repeat(43),
      artifact_type: 'ReachAndFunnelArtifact',
      artifact_version: 1,
      kind: 'reach',
      page_context_expires_at: reachContextExpiry,
      page_context_label: artifact.page_context_label,
      page_id: 'reach',
      route: '/reach/',
      starter_questions: artifact.starter_questions,
    },
    session_id: sessionId,
    temporal: {
      comparison: { policy: 'prior_calendar_period', prior_period_label: 'August 2026', status: 'available' },
      custom: { availability: 'unavailable', bounds: null, reason_code: 'custom_disabled' },
      mode: 'selectable',
      presets: [
        { availability: 'available', id: 'last_complete_week', label: 'Latest measured week', period_label: 'Week of 14–20 Sep 2026', reason_code: null, reason_text: null, window: { end: '2026-09-20', start: '2026-09-14' } },
        { availability: 'available', id: 'last_complete_month', label: 'Latest measured month', period_label: 'September 2026', reason_code: null, reason_text: null, window: { end: '2026-09-30', start: '2026-09-01' } },
        { availability: 'available', id: 'last_complete_quarter', label: 'Latest measured quarter', period_label: 'Q3 2026', reason_code: null, reason_text: null, window: { end: '2026-09-30', start: '2026-07-01' } },
      ],
      resolved: {
        as_of_month: null,
        display_grain: 'month',
        period_label: 'September 2026',
        reporting_window_status: 'preferred_default',
        selection: { kind: 'default', preset_id: null },
        window: { end: '2026-09-30', start: '2026-09-01' },
      },
      version: 2,
    },
  };
}

function audiencesEnvelope(sessionId: string, fixture: Record<string, unknown>) {
  return {
    envelope_version: 2,
    kind: 'page',
    page: {
      actions: [], artifact: fixture, artifact_id: 'audiences', artifact_revision: 'r'.repeat(43),
      artifact_type: 'AudienceProfileArtifact', artifact_version: 2, kind: 'audiences',
      page_context_expires_at: fixture.page_context_expires_at,
      page_context_label: fixture.page_context_label,
      page_id: 'audiences', route: '/audiences/', starter_questions: fixture.starter_questions,
    },
    session_id: sessionId,
    temporal: {
      comparison: { policy: 'prior_calendar_period', prior_period_label: 'August 2026', status: 'unavailable' },
      custom: { availability: 'unavailable', bounds: null, reason_code: 'custom_disabled' },
      mode: 'selectable',
      presets: [{ availability: 'available', id: 'last_complete_month', label: 'Latest measured month', period_label: 'September 2026', reason_code: null, reason_text: null, window: { end: '2026-09-30', start: '2026-09-01' } }],
      resolved: { as_of_month: null, display_grain: 'month', period_label: 'September 2026', reporting_window_status: 'preferred_default', selection: { kind: 'default', preset_id: null }, window: { end: '2026-09-30', start: '2026-09-01' } },
      version: 2,
    },
  };
}

function retentionEnvelope(sessionId: string, fixture: Record<string, unknown>) {
  return {
    envelope_version: 2,
    kind: 'page',
    page: {
      actions: [], artifact: fixture, artifact_id: 'retention', artifact_revision: RETENTION_REVISION,
      artifact_type: 'RetentionCohortArtifact', artifact_version: 1, kind: 'retention',
      page_context_expires_at: fixture.page_context_expires_at,
      page_context_label: fixture.page_context_label,
      page_id: 'retention', route: '/retention/', starter_questions: fixture.starter_questions,
    },
    session_id: sessionId,
    temporal: {
      mode: 'fixed',
      resolved: { as_of_month: '2026-09', label_text: 'Cohorts through September 2026', period_label: 'September 2026', window: { end: '2026-09-30', start: '2025-09-01' } },
      version: 2,
    },
  };
}

function v2WindowUnavailable(sessionId: string) {
  return {
    envelope_version: 2,
    kind: 'window_unavailable',
    reason_code: 'fictional_window_unavailable',
    recovery: { action_id: 'choose_covered_period', no_self_service_reason: null },
    session_id: sessionId,
    temporal: {
      comparison: { policy: 'optional_equal_prior', reason_code: null, status: 'not_requested' },
      custom: {
        availability: 'available',
        bounds: { earliest_start: '2026-08-01', latest_end: '2026-08-21', max_duration_days: 90, min_duration_days: 1 },
        reason_code: null,
      },
      mode: 'selectable',
      presets: [
        { availability: 'available', id: '1d', label: '1D', reason_code: null },
        { availability: 'available', id: '7d', label: '7D', reason_code: null },
        { availability: 'available', id: '14d', label: '14D', reason_code: null },
        { availability: 'available', id: '30d', label: '30D', reason_code: null },
      ],
      resolved: {
        display_grain: 'day',
        reporting_window_status: 'preferred_default',
        selection: { kind: 'default', preset_id: null },
        window,
      },
      version: 1,
    },
  };
}

async function mockAuthenticatedV2(page: Page): Promise<string[]> {
  const accepts: string[] = [];
  await page.route('**/api/me', (route) => route.fulfill({
    body: JSON.stringify({
      can_manage_prompts: false,
      can_read_operational_status: false,
      operational_status_provisioned: false,
      subject: 'fictional-subject',
    }),
    contentType: 'application/json',
    status: 200,
  }));
  await page.route('**/api/presentation/**', (route) => {
    accepts.push(route.request().headers().accept ?? '');
    const payload: unknown = route.request().postDataJSON();
    const sessionId = typeof payload === 'object' && payload !== null &&
      'session_id' in payload && typeof payload.session_id === 'string'
      ? payload.session_id
      : 'conversation-fictional';
    return route.fulfill({
      body: JSON.stringify(v2WindowUnavailable(sessionId)),
      contentType: 'application/json',
      status: 200,
    });
  });
  return accepts;
}

for (const route of canonicalRoutes) {
  test(`${route} accepts only a V2 presentation response`, async ({ page }) => {
    const accepts = await mockAuthenticatedV2(page);
    const response = await page.goto(route);

    expect(response?.ok()).toBe(true);
    await expect(page.locator('main')).toBeVisible();
    expect(await page.locator('script:not([src])').count()).toBe(0);
    await expect(page.locator('main [role="alert"], main [role="status"]').first()).toBeVisible();
    await expect.poll(() => accepts.length).toBe(1);
    expect(accepts).toEqual(['application/vnd.adlytics.presentation-v2+json']);
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  });
}

test('the exported not-found page needs no inline style CSP allowance', async ({ page }) => {
  // The page CloudFront serves every path outside the manifest (ADR-123); the 404 status is set
  // at the edge, so this static server answers 200. No /api/me answer: the signed-out shell.
  const response = await page.goto('/404.html');
  expect(response?.ok()).toBe(true);
  await expect(page.getByRole('heading', { level: 1, name: 'Page not found' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
  // The served markup is what `style-src 'self'` judges; styles set later through the CSSOM, such
  // as Next's route announcer, need no allowance.
  const html = await response!.text();
  expect(html).not.toMatch(/<style|\sstyle=/);
  expect(await page.locator('script:not([src])').count()).toBe(0);
  expect(await page.locator('style').count()).toBe(0);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});


test('/scorecard/ renders a version-2 calendar presentation from the static export', async ({ page }) => {
  const accepts = await mockAuthenticatedV2(page);
  // Registered after the catch-all, so Playwright tries it first for the Scorecard parent read.
  const bodies: unknown[] = [];
  await page.route('**/api/presentation/scorecard', (route) => {
    accepts.push(route.request().headers().accept ?? '');
    const payload: unknown = route.request().postDataJSON();
    bodies.push(payload);
    const sessionId = typeof payload === 'object' && payload !== null &&
      'session_id' in payload && typeof payload.session_id === 'string'
      ? payload.session_id
      : 'conversation-fictional';
    return route.fulfill({
      body: JSON.stringify({ ...scorecardWeekly, session_id: sessionId }),
      contentType: 'application/json',
      status: 200,
    });
  });
  const response = await page.goto('/scorecard/');

  expect(response?.ok()).toBe(true);
  await expect(page.getByRole('heading', { level: 1, name: 'Scorecard' })).toBeVisible();
  await expect(page.getByRole('radio', { name: /7 days/ })).toBeChecked();
  // A heading only the complete served body carries: the strict decoder accepted the fixture.
  await expect(page.getByRole('heading', { level: 2, name: 'Amazon · US marketplace · USD' })).toBeVisible();
  expect(await page.locator('script:not([src])').count()).toBe(0);
  // The Scorecard reads its own page and, for the same preset, New customers (its first-time
  // buyers card); both are V2 reads, and the Scorecard route is read once.
  await expect.poll(() => accepts.length).toBe(2);
  expect(accepts).toEqual(['application/vnd.adlytics.presentation-v2+json', 'application/vnd.adlytics.presentation-v2+json']);
  expect(bodies).toHaveLength(1);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test('/new-customers/ renders a version-2 calendar presentation from the static export', async ({ page }) => {
  const accepts = await mockAuthenticatedV2(page);
  // Registered after the catch-all, so Playwright tries it first for the New customers read.
  const bodies: unknown[] = [];
  await page.route('**/api/presentation/new-customers', (route) => {
    accepts.push(route.request().headers().accept ?? '');
    const payload: unknown = route.request().postDataJSON();
    bodies.push(payload);
    const sessionId = typeof payload === 'object' && payload !== null &&
      'session_id' in payload && typeof payload.session_id === 'string'
      ? payload.session_id
      : 'conversation-fictional';
    return route.fulfill({
      body: JSON.stringify({ ...newCustomersRolling, session_id: sessionId }),
      contentType: 'application/json',
      status: 200,
    });
  });
  const response = await page.goto('/new-customers/');

  expect(response?.ok()).toBe(true);
  await expect(page.getByRole('heading', { level: 1, name: 'New customers' })).toBeVisible();
  await expect(page.getByRole('radio', { name: /7 days/ })).toBeChecked();
  // A table only the complete served body carries: the strict decoder accepted the fixture.
  await expect(page.getByRole('region', { name: 'New-to-brand purchases per channel' })).toBeVisible();
  expect(await page.locator('script:not([src])').count()).toBe(0);
  await expect.poll(() => accepts.length).toBe(1);
  expect(accepts).toEqual(['application/vnd.adlytics.presentation-v2+json']);
  expect(bodies).toHaveLength(1);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test('/reach/ renders the manifest-owned calendar page, proves narrow overflow accessibility and captures visual states', async ({ page }) => {
  const accepts = await mockAuthenticatedV2(page);
  const bodies: unknown[] = [];
  let fixture: Record<string, unknown> = reachCompleteFineFixture;
  await page.route('**/api/presentation/reach', (route) => {
    accepts.push(route.request().headers().accept ?? '');
    const payload: unknown = route.request().postDataJSON();
    bodies.push(payload);
    const sessionId = typeof payload === 'object' && payload !== null &&
      'session_id' in payload && typeof payload.session_id === 'string'
      ? payload.session_id
      : 'conversation-fictional';
    return route.fulfill({
      body: JSON.stringify(reachEnvelope(sessionId, fixture)),
      contentType: 'application/json',
      status: 200,
    });
  });
  await page.setViewportSize({ height: 900, width: 1280 });
  const response = await page.goto('/reach/');

  expect(response?.ok()).toBe(true);
  await expect(page.getByRole('heading', { level: 1, name: 'Reach and funnel' })).toBeVisible();
  // The header leads with the manifest-owned tab question (AppShell `lead-q`).
  await expect(page.locator('main p.desc.lead-q')).toHaveText('Who do my ads reach?');
  await expect(page.getByRole('radio', { name: /Latest measured month/ })).toBeChecked();
  await expect(page.getByRole('heading', { level: 2, name: 'Overlap between DSP and sponsored ads' })).toBeVisible();
  await expect.poll(() => accepts.length).toBe(1);
  expect(accepts).toEqual(['application/vnd.adlytics.presentation-v2+json']);
  expect(bodies).toHaveLength(1);
  expect(bodies[0]).toEqual({ session_id: expect.any(String) });
  const html = await response!.text();
  expect(html).not.toMatch(/<style|\sstyle=/);
  expect(await page.locator('script:not([src])').count()).toBe(0);

  const screenshotDir = process.env.REACH_SCREENSHOT_DIR;
  const expectAxeClean = async () => {
    const results = await new AxeBuilder({ page })
      .options({ rules: { 'color-contrast': { enabled: true } } })
      .analyze();
    expect(results.violations).toEqual([]);
  };
  const capture = async (
    state: 'complete' | 'not-returned',
    size: 'wide' | 'narrow',
    width: number,
    theme: 'light' | 'dark',
  ) => {
    await page.setViewportSize({ height: 900, width });
    await page.locator('html').evaluate((element, nextTheme) => { element.dataset.theme = nextTheme; }, theme);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    if (screenshotDir !== undefined) {
      await page.screenshot({
        animations: 'disabled',
        fullPage: true,
        path: join(screenshotDir, `reach-${state}-${size}-${theme}.png`),
      });
    }
  };

  for (const theme of ['light', 'dark'] as const) {
    await capture('complete', 'wide', 1280, theme);
    await expectAxeClean();
  }
  for (const theme of ['light', 'dark'] as const) {
    await capture('complete', 'narrow', 768, theme);
    await expectAxeClean();
  }

  const chart = page.getByRole('img', { name: 'Purchaser rate by number of ads seen' });
  expect(await chart.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
  await chart.focus();
  await expect(chart).toBeFocused();
  const focusOutline = await chart.evaluate((element) => {
    const style = getComputedStyle(element);
    return { style: style.outlineStyle, width: style.outlineWidth };
  });
  expect(focusOutline.style).not.toBe('none');
  expect(focusOutline.width).not.toBe('0px');

  await chart.evaluate((element) => { element.blur(); element.removeAttribute('tabindex'); });
  const focusControl = await new AxeBuilder({ page }).withRules(['scrollable-region-focusable']).analyze();
  expect(focusControl.violations.map((violation) => violation.id)).toContain('scrollable-region-focusable');
  await chart.evaluate((element) => element.setAttribute('tabindex', '0'));

  await page.evaluate(() => {
    const control = document.createElement('p');
    control.id = 'reach-contrast-control';
    control.textContent = 'Contrast control';
    control.style.cssText = 'background-color:#fff!important;color:#fff!important;font-size:16px!important;padding:8px';
    document.querySelector('main')?.prepend(control);
  });
  await expect(page.locator('#reach-contrast-control')).toBeVisible();
  const contrastControl = await new AxeBuilder({ page })
    .include('#reach-contrast-control')
    .withRules(['color-contrast'])
    .options({ rules: { 'color-contrast': { enabled: true } } })
    .analyze();
  const contrastResult = [
    ...contrastControl.violations,
    ...contrastControl.incomplete,
  ].find((result) => result.id === 'color-contrast');
  expect(contrastResult?.nodes.some((node) => node.target.includes('#reach-contrast-control'))).toBe(true);
  await page.locator('#reach-contrast-control').evaluate((element) => element.remove());

  fixture = reachNotReturnedFixture;
  await page.reload();
  await expect(page.locator('.reach-chart-item.gap')).toBeVisible();
  for (const theme of ['light', 'dark'] as const) {
    await capture('not-returned', 'wide', 1280, theme);
    await capture('not-returned', 'narrow', 768, theme);
  }
});

test('/retention/ renders monthly, quarterly and status states with blocking accessibility evidence', async ({ page }) => {
  const accepts = await mockAuthenticatedV2(page);
  const bodies: unknown[] = [];
  let fixture = retentionFixture();
  await page.route('**/api/presentation/retention', (route) => {
    accepts.push(route.request().headers().accept ?? '');
    const body: unknown = route.request().postDataJSON();
    bodies.push(body);
    const sessionId = typeof body === 'object' && body !== null && 'session_id' in body && typeof body.session_id === 'string'
      ? body.session_id : 'conversation-fictional';
    return route.fulfill({ body: JSON.stringify(retentionEnvelope(sessionId, fixture)), contentType: 'application/json', status: 200 });
  });
  await page.setViewportSize({ height: 900, width: 1280 });
  const response = await page.goto('/retention/');
  expect(response?.ok()).toBe(true);
  await expect(page.getByRole('heading', { level: 1, name: 'Retention' })).toBeVisible();
  await expect(page.getByText('Cohorts through September 2026', { exact: true })).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Cohorts as of' })).toHaveCount(0);
  await expect(page.locator('.retention-cell.not_returned > .retention-status')).toBeVisible();
  await expect(page.locator('.retention-cell.not_yet > .retention-status').first()).toBeVisible();
  expect(bodies[0]).toEqual({ session_id: expect.any(String) });
  expect(accepts[0]).toBe('application/vnd.adlytics.presentation-v2+json');
  // R2-11: at 1440 px the three served end labels show and none runs past the curve's card.
  await page.setViewportSize({ height: 900, width: 1440 });
  const ends = await page.locator('.retention-curve').first().evaluate((card) => {
    const edge = card.getBoundingClientRect().right;
    return [...card.querySelectorAll('.end-labels .end-label')].map((label) => label.getBoundingClientRect()).filter((box) => box.width > 0).map((box) => box.right <= edge);
  });
  expect(ends).toEqual([true, true, true]);

  const screenshotDir = process.env.UI_SCREENSHOT_DIR;
  const axeClean = async () => {
    const results = await new AxeBuilder({ page }).include('.retention-view').options({ rules: { 'color-contrast': { enabled: true } } }).analyze();
    expect(results.violations).toEqual([]);
    expect(results.incomplete).toEqual([]);
  };
  const capture = async (state: 'complete-monthly' | 'quarterly' | 'not-returned' | 'all-absent' | 'two-market', size: 'wide' | 'narrow', width: number, theme: 'light' | 'dark') => {
    await page.setViewportSize({ height: 900, width });
    await page.locator('html').evaluate((element, next) => { element.dataset.theme = next; }, theme);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    await axeClean();
    if (screenshotDir !== undefined) await page.screenshot({ animations: 'disabled', fullPage: true, path: join(screenshotDir, `retention-${state}-${size}-${theme}.png`) });
  };
  const captureState = async (state: 'complete-monthly' | 'quarterly' | 'not-returned' | 'all-absent' | 'two-market') => {
    for (const [size, width] of [['wide', 1280], ['narrow', 768]] as const) {
      for (const theme of ['light', 'dark'] as const) await capture(state, size, width, theme);
    }
  };

  await captureState('complete-monthly');
  const region = page.getByRole('region', { name: /Share of each cohort/ });
  await page.setViewportSize({ height: 900, width: 768 });
  expect(await region.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
  await region.focus();
  await expect(region).toBeFocused();

  await page.evaluate(() => {
    const control = document.createElement('p');
    control.id = 'retention-contrast-control'; control.textContent = 'Contrast control';
    control.style.cssText = 'background-color:#fff!important;color:#fff!important;font-size:16px!important;padding:8px';
    document.querySelector('main')?.prepend(control);
  });
  const contrast = await new AxeBuilder({ page }).include('#retention-contrast-control').withRules(['color-contrast']).analyze();
  const finding = [...contrast.violations, ...contrast.incomplete].find((item) => item.id === 'color-contrast');
  expect(finding?.nodes.some((node) => node.target.includes('#retention-contrast-control'))).toBe(true);
  await page.locator('#retention-contrast-control').evaluate((element) => element.remove());

  fixture = cloneRetention(retentionFixture());
  const quarterlyMarket = (fixture.markets as Record<string, unknown>[])[0]!;
  quarterlyMarket.cohort_grain = 'quarter';
  quarterlyMarket.scope_band = 'Cohorts as of September 2026, grouped by quarter: acquired Q4 2025 to Q2 2026, with repeat quarters through Q3 2026.';
  quarterlyMarket.grain_note = 'Cohorts are grouped by quarter from Q4 2026, because too many monthly cells had too few shoppers.';
  const quarterlyTriangle = quarterlyMarket.triangle as Record<string, unknown>;
  for (const grid of quarterlyTriangle.standard as Record<string, unknown>[]) {
    for (const row of grid.rows as Record<string, unknown>[]) {
      row.label = 'Q2 2026';
      const cells = row.cells as Record<string, unknown>[];
      row.cells = cells.slice(0, 3);
      for (const cell of row.cells as Record<string, unknown>[]) cell.column_label = `Quarter ${cell.offset}`;
    }
  }
  const quarterlyCurve = quarterlyMarket.curve as Record<string, unknown>;
  for (const line of quarterlyCurve.lines as Record<string, unknown>[]) {
    for (const point of line.points as Record<string, unknown>[]) point.label = `Quarter ${point.offset}`;
    line.points = (line.points as Record<string, unknown>[]).slice(0, 3);
  }
  await page.reload();
  await expect(page.getByText(/grouped by quarter from Q4 2026/)).toBeVisible();
  await captureState('quarterly');

  fixture = cloneRetention(retentionFixture());
  const firstCell = (((((fixture.markets as Record<string, unknown>[])[0]!.triangle as Record<string, unknown>).standard as Record<string, unknown>[])[1]!.rows as Record<string, unknown>[])[0]!.cells as Record<string, unknown>[])[0]!;
  Object.assign(firstCell, { cohort_size: null, rate: null, state: 'not_returned', text: 'Not available' });
  await page.reload();
  await expect(page.locator('.retention-cell.not_returned > .retention-status').first()).toBeVisible();
  await captureState('not-returned');

  fixture = cloneRetention(retentionFixture());
  const allAbsent = (((fixture.markets as Record<string, unknown>[])[0]!.triangle as Record<string, unknown>).standard as Record<string, unknown>[])[1]!;
  for (const row of allAbsent.rows as Record<string, unknown>[]) {
    row.cells = [];
    row.absent_text = 'No cohort was measured for this acquisition group.';
  }
  await page.reload();
  await expect(page.getByRole('columnheader', { name: 'Status' })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: 'Month 1' })).toHaveCount(0);
  await captureState('all-absent');

  // Two marketplaces: each leads with its server-named heading, and axe's landmark-unique and
  // heading rules run against the supported multi-market shape.
  fixture = retentionTwoMarketFixture();
  await page.reload();
  for (const market of ['US', 'UK'] as const) {
    await expect(page.getByRole('heading', { level: 2, name: `${market} marketplace` })).toBeVisible();
    await expect(page.getByRole('region', { exact: true, name: `${market} marketplace By cohort` })).toBeVisible();
  }
  await captureState('two-market');
});

test('/audiences/ renders paid-unavailable, paid, DSP and campaign-reason states with blocking accessibility evidence', async ({ page }) => {
  const accepts = await mockAuthenticatedV2(page);
  const bodies: unknown[] = [];
  let fixture = structuredClone(audiencesNotObservedFixture) as Record<string, unknown>;
  let campaignPart = structuredClone(audiencesCampaignPage) as Record<string, unknown>;
  await page.route('**/api/presentation/audiences', (route) => {
    accepts.push(route.request().headers().accept ?? '');
    const body: unknown = route.request().postDataJSON(); bodies.push(body);
    const sessionId = typeof body === 'object' && body !== null && 'session_id' in body && typeof body.session_id === 'string' ? body.session_id : 'conversation-fictional';
    // A chosen campaign's page is its own part, under the parent's revision.
    if (typeof body === 'object' && body !== null && 'campaign' in body) {
      const part = { ...campaignPart, parent_revision: fixture.revision };
      return route.fulfill({ body: JSON.stringify({ kind: 'audiences_part', parent_revision: part.parent_revision, part, session_id: sessionId }), contentType: 'application/json', status: 200 });
    }
    return route.fulfill({ body: JSON.stringify(audiencesEnvelope(sessionId, fixture)), contentType: 'application/json', status: 200 });
  });
  const openCampaign = async () => {
    await page.locator('[data-slot="au-campaigns"] > summary').click();
    await page.getByRole('combobox', { name: 'Campaign' }).click();
    await page.getByRole('option', { name: 'Fall prospecting' }).click();
  };
  await page.setViewportSize({ height: 900, width: 1280 });
  const response = await page.goto('/audiences/');
  expect(response?.ok()).toBe(true);
  await expect(page.getByRole('heading', { level: 1, name: 'Audiences' })).toBeVisible();
  // The page's one scope bar names the month (R2-3); the view no longer repeats it.
  const monthScope = page.getByRole('region', { name: 'Period and scope' }).locator('.scope-win');
  await expect(monthScope.locator('.scope-label')).toHaveText('Latest measured month');
  await expect(monthScope.locator('.scope-text')).toHaveText('September 2026');
  await expect(page.getByRole('radio', { name: 'DSP-exposed buyers only' })).toBeChecked();
  await expect(page.getByRole('radio', { name: 'New-to-brand buyers' })).toBeVisible();
  await expect(page.getByRole('group', { name: 'Window' })).toHaveCount(0);
  expect(bodies[0]).toEqual({ session_id: expect.any(String) });
  expect(accepts[0]).toBe('application/vnd.adlytics.presentation-v2+json');

  const screenshotDir = process.env.UI_SCREENSHOT_DIR;
  const axeClean = async () => {
    const result = await new AxeBuilder({ page }).include('.audiences-view').options({ rules: { 'color-contrast': { enabled: true } } }).analyze();
    expect(result.violations).toEqual([]); expect(result.incomplete).toEqual([]);
  };
  const captureState = async (state: 'paid-unavailable' | 'complete-paid' | 'DSP-default' | 'campaign-reasons' | 'insufficient-campaigns' | 'in-roster-unavailable' | 'in-roster-unavailable-new-to-brand') => {
    for (const [size, width] of [['wide', 1280], ['narrow', 768]] as const) for (const theme of ['light', 'dark'] as const) {
      await page.setViewportSize({ height: 900, width });
      await page.locator('html').evaluate((element, next) => { element.dataset.theme = next; }, theme);
      await axeClean();
      if (screenshotDir !== undefined) await page.screenshot({ animations: 'disabled', fullPage: true, path: join(screenshotDir, `audiences-${state}-${size}-${theme}.png`) });
    }
  };
  await expect(page.getByRole('note')).toContainText('Available with the paid feature');
  await page.getByRole('radio', { name: 'Amazon audience segments (paid)' }).click();
  await expect(page.locator('.audience-profile').getByRole('status')).toContainText('Needs the Amazon Insights paid feature');
  await captureState('paid-unavailable');

  fixture = structuredClone(audiencesFixture) as Record<string, unknown>;
  await page.reload();
  await expect(page.getByRole('radio', { name: 'DSP-exposed buyers only' })).toBeChecked();
  await captureState('DSP-default');

  await page.evaluate(() => {
    const control = document.createElement('p'); control.id = 'audiences-contrast-control'; control.textContent = 'Contrast control';
    control.style.cssText = 'background-color:#fff!important;color:#fff!important;font-size:16px!important;padding:8px'; document.querySelector('main')?.prepend(control);
  });
  const contrast = await new AxeBuilder({ page }).include('#audiences-contrast-control').withRules(['color-contrast']).analyze();
  const finding = [...contrast.violations, ...contrast.incomplete].find((item) => item.id === 'color-contrast');
  expect(finding?.nodes.some((node) => node.target.includes('#audiences-contrast-control'))).toBe(true);
  await page.locator('#audiences-contrast-control').evaluate((element) => element.remove());

  fixture = structuredClone(audiencesFixture) as Record<string, unknown>;
  const market = (fixture.markets as Record<string, unknown>[])[0]!;
  const [paid, dsp] = market.views as Record<string, unknown>[];
  market.default_view = 'asi_all_exposed'; paid!.paid_state = 'observed'; paid!.callout = null;
  const dspDelivery = ((dsp!.deliveries as Record<string, unknown>[])[0])!;
  for (const delivery of paid!.deliveries as Record<string, unknown>[]) {
    delivery.returned = true; delivery.total_returned = true; delivery.total_text = null;
    delivery.profiled_buyers_total = 120; delivery.profiled_buyers_total_text = '120'; delivery.profiled_exposed_total = 2400; delivery.profiled_exposed_total_text = '2400'; delivery.period_text = null;
    delivery.paid_state = { expected_after: '2026-10-16', feature_observed: true, latest_available_period: { end: '2026-09-30', start: '2026-09-01' }, period_published: true };
    delivery.insights = structuredClone(dspDelivery.insights);
    // A returned delivery serves at least one page (scale limits v3 paging).
    delivery.page_count = dspDelivery.page_count; delivery.paging_text = dspDelivery.paging_text;
  }
  paid!.rows = (paid!.deliveries as Record<string, unknown>[]).flatMap((delivery) => (dsp!.rows as Record<string, unknown>[]).map((row) => ({ ...structuredClone(row), profile_path: delivery.profile_path })));
  await page.reload();
  await expect(page.getByRole('radio', { name: 'Amazon audience segments (paid)' })).toBeChecked();
  await expect(page.locator('.audience-insights .kind').filter({ hasText: 'In-market' })).toBeVisible();
  await expect(page.locator('.audience-insights .kind').filter({ hasText: 'Lifestyle' })).toBeVisible();
  await page.getByRole('radio', { name: 'New-to-brand buyers' }).click();
  await expect(page.getByRole('radio', { name: 'New-to-brand buyers' })).toBeChecked();
  await expect(page.getByRole('columnheader', { name: 'New-to-brand buyers' })).toHaveCount(2);
  await captureState('complete-paid');

  fixture = structuredClone(audiencesFixture) as Record<string, unknown>;
  await page.reload();
  await openCampaign();
  await expect(page.getByText('7.00 USD')).toBeVisible();
  campaignPart = structuredClone(audiencesCampaignPage) as Record<string, unknown>;
  const campaign = (campaignPart.rows as Record<string, unknown>[])[0]!;
  campaign.segment_cpm = null; campaign.cpm_text = 'Not available: no impressions came back for this segment.';
  campaign.segment_roas_attributed = null; campaign.segment_roas_attributed_text = null; campaign.roas_text = "Not available: attributed sales didn't come back for this segment.";
  await page.reload();
  await openCampaign();
  await expect(page.getByText('Not available: no impressions came back for this segment.')).toBeVisible();
  await captureState('campaign-reasons');

  fixture = structuredClone(audiencesInRosterUnavailableFixture) as Record<string, unknown>;
  fixture.outcome = 'insufficient';
  fixture.starter_questions = [];
  ((fixture.markets as Record<string, unknown>[])[0]!).outcome = 'insufficient';
  await page.reload();
  const campaignSection = page.getByRole('heading', { name: 'DSP campaigns by segment' }).locator('..');
  await expect(monthScope).toBeVisible();
  // The campaigns card folds into its closed disclosure (audiences LLD); opening it puts the card under axe.
  await page.locator('[data-slot="au-campaigns"] > summary').click();
  await expect(campaignSection).toBeVisible();
  expect(await monthScope.evaluate((scope) => {
    const section = document.querySelector('.audience-campaigns');
    return section !== null && Boolean(scope.compareDocumentPosition(section) & Node.DOCUMENT_POSITION_FOLLOWING);
  })).toBe(true);
  await captureState('insufficient-campaigns');

  fixture = structuredClone(audiencesInRosterUnavailableFixture) as Record<string, unknown>;
  await page.reload();
  await expect(page.getByRole('radio', { name: 'Amazon audience segments (paid)' })).toBeChecked();
  const totalReason = "Not available: this month's profiled total didn't come back, so no share or index is computed.";
  const inMarketRow = page.getByRole('table', { name: /In-market/ }).getByRole('row', { name: /Segment 41001/ });
  // Every other cell reads "Not available", described by the one reason (design-system §5.5): the
  // all-buyers view's bars column included, so its header has a data cell (axe th-has-data-cells).
  const expectOneReason = async (others: number) => {
    await expect(inMarketRow.getByText(totalReason, { exact: true })).toHaveCount(1);
    await expect(inMarketRow.locator('td[aria-describedby] > span.reason')).toHaveText(Array<string>(others).fill('Not available'));
  };
  await expectOneReason(3);
  await captureState('in-roster-unavailable');
  await page.getByRole('radio', { name: 'New-to-brand buyers' }).click();
  await expect(page.getByRole('columnheader', { name: 'New-to-brand buyers' })).toHaveCount(2);
  await expectOneReason(2);
  await expect(inMarketRow).not.toContainText('16');
  await captureState('in-roster-unavailable-new-to-brand');
});

test('/audiences/ rejects every query string before fetching', async ({ page }) => {
  const accepts = await mockAuthenticatedV2(page);
  const response = await page.goto('/audiences/?preset=last_complete_month&extra=1');
  expect(response?.ok()).toBe(true);
  await expect(page.locator('main [role="alert"]')).toContainText('This page request is no longer available.');
  expect(accepts).toEqual([]);
});

for (const query of ['asof=2026-09', 'as_of_month=2026-09', 'asof=2026-9&extra=1']) {
  test(`/retention/ gives ?${query} an explicit zero-fetch validation error`, async ({ page }) => {
    const accepts = await mockAuthenticatedV2(page);
    const response = await page.goto(`/retention/?${query}`);
    expect(response?.ok()).toBe(true);
    await expect(page.locator('main [role="alert"]')).toContainText('This page request is no longer available.');
    expect(accepts).toEqual([]);
  });
}

test('/reach/ renders an explicit validation error for an unsupported URL preset', async ({ page }) => {
  const accepts = await mockAuthenticatedV2(page);
  const response = await page.goto('/reach/?preset=7d');

  expect(response?.ok()).toBe(true);
  await expect(page.locator('main [role="alert"]')).toContainText('This page request is no longer available. Refresh the page before selecting again.');
  expect(accepts).toEqual([]);
  expect(new URL(page.url()).searchParams.get('preset')).toBe('7d');
});

test('campaign window recovery keeps internal response codes out of the command surface', async ({ page }) => {
  await mockAuthenticatedV2(page);
  await page.goto('/campaigns/');
  // The absence callout's paragraph; the persistent status region repeats it for announcement.
  await expect(page.locator('main section.callout p').getByText('No campaign results are published for this period.')).toBeVisible();
  await expect(page.locator('body')).not.toContainText('fictional_window_unavailable');
  await expect(page.locator('body')).not.toContainText('reason_code');
});

/* ---------- ADR-139: page-level absence states (catalog `docs/ui/page-absence-copy.md`) ---------- */

const PAGE_STATUS = 'main p.sr-only[role="status"]';
const WAIT_FOR_SOURCE = { action_id: null, no_self_service_reason: 'wait_for_source_coverage' };

const REACH_ABSENCE = "Reach for September 2026 isn't ready to show yet. It's built from your Amazon Marketing Cloud sponsored ads data, plus Amazon DSP where you run it. When it's ready, you'll see the reach, frequency and full-funnel figures your data supports for this period. Other windows above are ready to view.";
const AUDIENCES_ABSENCE = "Audiences for September 2026 isn't ready to show yet. It's built from your Amazon Marketing Cloud audience segment data. When it's ready, you'll see which audience segments your buyers belong to, where there are enough shoppers to show them.";
const RETENTION_ABSENCE = "Retention isn't ready to show yet. It's built from your Amazon Marketing Cloud new-to-brand data. When it's ready, you'll see how many of the new customers your ads won come back to buy again, where there's enough evidence to show it.";

function reachAbsence(sessionId: string) {
  const temporal = structuredClone(reachNoArtifactPendingEnvelope.temporal) as Record<string, unknown>;
  const month = (temporal.presets as Record<string, unknown>[])[1]!;
  Object.assign(month, { reason_code: 'preset_unavailable', reason_text: 'Not available yet' });
  // The page's first request names no preset, so the server resolves its default.
  Object.assign(temporal.resolved as Record<string, unknown>, {
    reporting_window_status: 'preferred_default',
    selection: { kind: 'default', preset_id: null },
  });
  return {
    ...structuredClone(reachNoArtifactPendingEnvelope),
    message: REACH_ABSENCE,
    reason_code: 'preset_unavailable',
    recovery: WAIT_FOR_SOURCE,
    session_id: sessionId,
    temporal,
  };
}

function audiencesAbsence(sessionId: string) {
  const temporal = structuredClone(audiencesEnvelope(sessionId, audiencesFixture as Record<string, unknown>).temporal);
  Object.assign(temporal.presets[0]!, { availability: 'unavailable', reason_code: 'preset_unavailable', reason_text: 'Not available yet' });
  return {
    envelope_version: 2, expected_after: null, kind: 'window_unavailable', message: AUDIENCES_ABSENCE,
    reason_code: 'preset_unavailable', recovery: WAIT_FOR_SOURCE, session_id: sessionId, temporal,
  };
}

function retentionAbsence(sessionId: string) {
  return {
    envelope_version: 2, expected_after: null, kind: 'window_unavailable', message: RETENTION_ABSENCE,
    reason_code: 'vintage_unavailable', recovery: WAIT_FOR_SOURCE, session_id: sessionId,
    temporal: { mode: 'fixed', resolved: null, version: 2 },
  };
}

function sessionOf(payload: unknown): string {
  return typeof payload === 'object' && payload !== null && 'session_id' in payload && typeof payload.session_id === 'string'
    ? payload.session_id
    : 'conversation-fictional';
}

const ABSENCES = [
  { envelope: reachAbsence, message: REACH_ABSENCE, path: '/reach/', route: 'reach', title: 'Reach and funnel' },
  { envelope: audiencesAbsence, message: AUDIENCES_ABSENCE, path: '/audiences/', route: 'audiences', title: 'Audiences' },
  { envelope: retentionAbsence, message: RETENTION_ABSENCE, path: '/retention/', route: 'retention', title: 'Retention' },
  {
    envelope: (sessionId: string) => ({ ...scorecardPending, session_id: sessionId }),
    message: scorecardPending.message, path: '/scorecard/', route: 'scorecard', title: 'Scorecard',
  },
  {
    envelope: (sessionId: string) => ({ ...newCustomersPending, session_id: sessionId }),
    message: newCustomersPending.message, path: '/new-customers/', route: 'new-customers', title: 'New customers',
  },
] as const;

for (const absence of ABSENCES) {
  test(`${absence.path} renders its catalog absence in light and dark, axe-clean with contrast, announced by the one status region`, async ({ page }) => {
    await mockAuthenticatedV2(page);
    // Hold the parent response until the status region is captured, so its identity is observed
    // from the loading state through the absence (temporal contract §6, WCAG 4.1.3).
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => { release = resolve; });
    await page.route(`**/api/presentation/${absence.route}`, async (route) => {
      await held;
      const sessionId = sessionOf(route.request().postDataJSON());
      return route.fulfill({ body: JSON.stringify(absence.envelope(sessionId)), contentType: 'application/json', status: 200 });
    });
    await page.setViewportSize({ height: 900, width: 1280 });
    const response = await page.goto(absence.path);
    expect(response?.ok()).toBe(true);
    const region = page.locator(PAGE_STATUS);
    await expect(region).toHaveCount(1);
    await expect(region).toHaveText('');
    await expect(region).toHaveAttribute('aria-atomic', 'true');
    await page.evaluate((selector) => {
      (window as unknown as { adlyticsStatusRegion?: Element | null }).adlyticsStatusRegion = document.querySelector(selector);
    }, PAGE_STATUS);
    release();

    const callout = page.locator('main section.callout').filter({ has: page.getByRole('heading', { level: 2, name: absence.title }) });
    await expect(callout).toBeVisible();
    await expect(callout.locator('p')).toHaveText(absence.message);
    // No live role on the callout and no nested paragraph: the persistent region announces it.
    await expect(callout).not.toHaveAttribute('role', /.+/);
    await expect(callout.locator('p p')).toHaveCount(0);
    await expect(region).toHaveText(`${absence.title}. ${absence.message}`);
    // Same element instance from loading to absence: React never remounted the live region.
    expect(await page.evaluate((selector) => (
      (window as unknown as { adlyticsStatusRegion?: Element | null }).adlyticsStatusRegion === document.querySelector(selector)
    ), PAGE_STATUS)).toBe(true);

    const screenshotDir = process.env.UI_SCREENSHOT_DIR;
    for (const theme of ['light', 'dark'] as const) {
      await page.locator('html').evaluate((element, next) => { element.dataset.theme = next; }, theme);
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
      const results = await new AxeBuilder({ page }).options({ rules: { 'color-contrast': { enabled: true } } }).analyze();
      expect(results.violations).toEqual([]);
      if (screenshotDir !== undefined) {
        await page.screenshot({ animations: 'disabled', fullPage: true, path: join(screenshotDir, `${absence.route}-absence-${theme}.png`) });
      }
    }
  });
}

test('/campaigns/ renders its catalog browser absence copy in light and dark, axe-clean with contrast', async ({ page }) => {
  await mockAuthenticatedV2(page);
  await page.goto('/campaigns/');
  // Catalog ABS-CAMP-1 (`docs/ui/page-absence-copy.md`): the served control has available presets.
  const callout = page.locator('main section.callout').filter({ has: page.getByRole('heading', { level: 2, name: 'No campaign results for this period' }) });
  await expect(callout).toBeVisible();
  await expect(callout.locator('p')).toHaveText('No campaign results are published for this period. Choose another period above.');
  await expect(page.locator('main .state-note')).toHaveCount(0);
  await expect(page.locator(PAGE_STATUS)).toHaveText('No campaign results for this period. No campaign results are published for this period. Choose another period above.');
  for (const theme of ['light', 'dark'] as const) {
    await page.locator('html').evaluate((element, next) => { element.dataset.theme = next; }, theme);
    const results = await new AxeBuilder({ page }).options({ rules: { 'color-contrast': { enabled: true } } }).analyze();
    expect(results.violations).toEqual([]);
  }
});

test('a serving refusal shows the server\'s own text, and the status region keeps its instance into the page issue', async ({ page }) => {
  await mockAuthenticatedV2(page);
  const served = "This page's latest data is still being checked before it's shown. Try again later.";
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route('**/api/presentation/reach', async (route) => {
    await held;
    return route.fulfill({
      body: JSON.stringify({ code: 'ADLY-PRESENTATION-0002', error: served, error_class: 'domain' }),
      contentType: 'application/json',
      status: 409,
    });
  });
  await page.goto('/reach/');
  await expect(page.locator(PAGE_STATUS)).toHaveCount(1);
  await page.evaluate((selector) => {
    (window as unknown as { adlyticsStatusRegion?: Element | null }).adlyticsStatusRegion = document.querySelector(selector);
  }, PAGE_STATUS);
  release();
  await expect(page.locator('main [role="alert"]')).toContainText(served);
  await expect(page.locator(PAGE_STATUS)).toHaveText('');
  expect(await page.evaluate((selector) => (
    (window as unknown as { adlyticsStatusRegion?: Element | null }).adlyticsStatusRegion === document.querySelector(selector)
  ), PAGE_STATUS)).toBe(true);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

/**
 * The Adlytics model's forecast read routes from the shared wire fixtures; B0FIXTUR01 reads its
 * forecast, any other product the no-forecast one. The page keeps the Adlytics model as its chosen
 * source, and Amazon's status says the deployment serves it (ADR-165).
 */
async function mockForecast(page: Page, { detail = forecastDetail, list = forecastList }: {
  readonly detail?: typeof forecastDetail;
  readonly list?: typeof forecastList;
} = {}): Promise<void> {
  await page.addInitScript(() => { localStorage.setItem('adlytics.forecast-source', 'chronos'); });
  await page.route('**/api/amazon-forecast**', (route) => route.fulfill({ body: JSON.stringify(amazonStatusChronos), contentType: 'application/json', status: 200 }));
  await page.route('**/api/demand-forecast**', (route) => {
    const url = new URL(route.request().url());
    const asin = url.searchParams.get('asin');
    const body = url.pathname.endsWith('/status')
      ? forecastStatus
      : asin === null ? list : asin === 'B0FIXTUR01' ? detail : forecastNotForecast;
    return route.fulfill({ body: JSON.stringify(body), contentType: 'application/json', status: 200 });
  });
}
/** Amazon's forecast read routes (ADR-165): B0FIXTUR01 reads its stored item, any other ASIN `not_in_forecast`. */
async function mockAmazonForecast(page: Page, { none = false }: { readonly none?: boolean } = {}): Promise<void> {
  await page.route('**/api/amazon-forecast**', (route) => {
    const url = new URL(route.request().url());
    const asin = url.searchParams.get('asin');
    const body = url.pathname.endsWith('/status')
      ? (none ? amazonStatusNone : amazonStatus)
      : asin === null ? (none ? amazonListNone : amazonList) : asin === 'B0FIXTUR01' ? amazonDetail : amazonNotIn;
    return route.fulfill({ body: JSON.stringify(body), contentType: 'application/json', status: 200 });
  });
}
test("/demand-forecast/ opens on Amazon's forecast, its product and sell-in panel fit at 390 px, and no generation shows ABS-DF-4 (M1)", async ({ page }) => {
  await mockAuthenticatedV2(page);
  await mockAmazonForecast(page);
  await page.setViewportSize({ height: 1000, width: 1440 });
  expect((await page.goto('/demand-forecast/'))?.ok()).toBe(true);
  await expect(page.getByRole('table', { name: /^Check these first: largest forecast demand, 13 weeks of Amazon's forecast/ })).toBeVisible();
  await expect(page.getByText('Accuracy not yet measured')).toBeVisible();
  await expect(page.getByRole('group', { name: 'Forecast source' })).toHaveCount(0);
  await axeClean(page);
  await page.setViewportSize({ height: 844, width: 390 });
  await page.goto('/demand-forecast/?asin=B0FIXTUR01');
  await expect(page.getByRole('region', { name: 'Estimated 1P sell-in' })).toContainText('36 units');
  await noSidewaysOverflow(page);
  await axeClean(page);
  await page.unrouteAll({ behavior: 'ignoreErrors' });
  await mockAuthenticatedV2(page);
  await mockAmazonForecast(page, { none: true });
  await page.goto('/demand-forecast/');
  await expect(page.getByText("Amazon hasn't published a demand forecast for this vendor. Amazon forecasts only products a vendor manufactures.")).toBeVisible();
});
/** Tab forward until the focused element is the one named, or give up after `limit` presses. */
async function tabTo(page: Page, within: string, label: string, limit = 80): Promise<boolean> {
  for (let press = 0; press < limit; press += 1) {
    await page.keyboard.press('Tab');
    const reached = await page.evaluate(([scope, name]) => {
      const active = document.activeElement;
      return active !== null && active.getAttribute('aria-label') === name && active.closest(scope ?? '') !== null;
    }, [within, label]);
    if (reached) return true;
  }
  return false;
}
async function noSidewaysOverflow(page: Page): Promise<void> {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  // No cell's right edge passes the table's own border.
  expect(await page.evaluate(() => [...document.querySelectorAll('.demand-forecast .dt-wrap')].flatMap((wrap) => {
    const edge = wrap.getBoundingClientRect().right + 0.5;
    // A stacked table's header row is clipped to 1 px and never painted, so only painted cells count.
    const head = wrap.querySelector('thead');
    const headPainted = head !== null && head.getBoundingClientRect().height > 1;
    return [...wrap.querySelectorAll(headPainted ? 'td, th' : 'tbody td, tbody th')]
      .filter((cell) => cell.getBoundingClientRect().right > edge)
      .map((cell) => `${cell.textContent ?? ''} ${Math.round(cell.getBoundingClientRect().right)} > ${Math.round(edge)}`);
  }))).toEqual([]);
}
async function axeClean(page: Page): Promise<void> {
  for (const theme of ['light', 'dark'] as const) {
    await page.locator('html').evaluate((element, next) => { element.dataset.theme = next; }, theme);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    const results = await new AxeBuilder({ page }).include('.demand-forecast').options({ rules: { 'color-contrast': { enabled: true } } }).analyze();
    expect(results.violations).toEqual([]);
  }
}

test('/demand-forecast/ Check these first stays a table with the assistant docked and stacks at 390 px', async ({ page }) => {
  await mockAuthenticatedV2(page);
  await mockForecast(page);
  await page.addInitScript(() => { if (sessionStorage.getItem('df-e2e') === null) { localStorage.setItem('adlytics.chat-open', 'true'); sessionStorage.setItem('df-e2e', '1'); } });
  await page.setViewportSize({ height: 1000, width: 1440 });
  expect((await page.goto('/demand-forecast/'))?.ok()).toBe(true);
  const short = page.getByRole('table', { name: /^Check these first: largest forecast demand, 13 weeks starting Nov 8, 2026/ });
  await expect(short).toBeVisible();
  await expect(page.locator('h1')).toHaveCount(1);
  // With the assistant docked: four columns in a painted header row, its pop-ups there.
  await expect(page.locator('.df-short thead button[aria-label="About rank"]')).toBeVisible();
  await expect(page.locator('.df-short-tips')).toBeHidden();
  // The rows themselves stay a table: the 912 px Browse all stacking leaves the shortlist out (G-03).
  const rowDisplay = () => page.evaluate(() => { const row = document.querySelector('.df-short tbody tr'); return row === null ? null : getComputedStyle(row).display; });
  expect(await page.evaluate(() => document.querySelector('.demand-forecast')?.clientWidth ?? 0)).toBeLessThan(912);
  expect(await rowDisplay()).toBe('table-row');
  // The first viewport shows the answer, the search and the first row.
  const fold = await page.evaluate(() => ['[data-slot="answer"]', '.df-search', '.df-short tbody tr'].map((selector) => {
    const box = document.querySelector(selector)?.getBoundingClientRect();
    return box !== undefined && box.bottom <= globalThis.innerHeight;
  }));
  expect(fold).toEqual([true, true, true]);
  await noSidewaysOverflow(page);
  await axeClean(page);
  await page.locator('html').evaluate((element) => { element.dataset.theme = 'light'; });
  await page.getByRole('button', { name: 'Assistant', exact: true }).click();
  await page.setViewportSize({ height: 844, width: 390 });
  await page.reload();
  await expect(short).toBeVisible();
  // Stacked: the header row is clipped, its pop-ups move to the tips line, keyboard-reachable (G-04).
  await expect(page.locator('.df-short-tips')).toBeVisible();
  await expect(page.locator('.df-short thead button[aria-label="About rank"]')).toBeHidden();
  expect(await rowDisplay()).toBe('block');
  await page.locator('h1').focus();
  expect(await tabTo(page, '.df-short-tips', 'About rank')).toBe(true);
  // Search first, above the card title; the advice line is hidden (O-11).
  expect(await page.evaluate(() => (document.querySelector('.df-search')?.getBoundingClientRect().top ?? 0)
    < (document.querySelector('.df-start h2')?.getBoundingClientRect().top ?? 0))).toBe(true);
  await expect(page.locator('.df-short-hint')).toBeHidden();
  await noSidewaysOverflow(page);
  await axeClean(page);
});

test('/demand-forecast/ Browse all lays out wide, stacks with the assistant open and never overflows at 390 px (G-03, G-04)', async ({ page }) => {
  await mockAuthenticatedV2(page);
  await mockForecast(page);
  await page.addInitScript(() => { if (sessionStorage.getItem('df-e2e') === null) { localStorage.setItem('adlytics.chat-open', 'false'); sessionStorage.setItem('df-e2e', '1'); } });
  await page.setViewportSize({ height: 900, width: 1440 });
  const response = await page.goto('/demand-forecast/');
  expect(response?.ok()).toBe(true);
  await page.getByRole('link', { name: 'Browse all 3 products' }).click();
  await expect(page.locator('h1')).toHaveText('All products');
  const table = page.getByRole('table', { name: /^Likely totals, 13 weeks starting Nov 8, 2026/ });
  await expect(table).toBeVisible();
  await expect(page.locator('h1')).toHaveCount(1);
  // Wide: the header row shows its pop-ups, the caption's stacked-form copies are hidden.
  expect(await page.evaluate(() => document.querySelector('.demand-forecast')?.clientWidth ?? 0)).toBeGreaterThanOrEqual(912);
  await expect(page.locator('.df-list thead button[aria-label="About rank"]')).toBeVisible();
  await expect(page.locator('.df-table-tips .stack-tips')).toBeHidden();
  const rowDisplay = () => page.evaluate(() => { const row = document.querySelector('.df-list tbody tr'); return row === null ? null : getComputedStyle(row).display; });
  expect(await rowDisplay()).toBe('table-row');
  // The tips line leads into the table 6 px above it in every form, never the stacked wrap's 16 px.
  const tipsGap = () => page.evaluate(() => { const wrap = document.querySelector('.df-list')?.parentElement; return wrap === null || wrap === undefined ? null : getComputedStyle(wrap).marginTop; });
  expect(await tipsGap()).toBe('6px');
  await page.locator('h1').focus();
  expect(await tabTo(page, '.df-list thead', 'About rank')).toBe(true);
  await noSidewaysOverflow(page);
  await axeClean(page);
  // The assistant open at its default width narrows the forecast container below 912 px: the rows stack.
  await page.locator('html').evaluate((element) => { element.dataset.theme = 'light'; });
  await page.getByRole('button', { name: 'Assistant', exact: true }).click();
  await expect.poll(() => page.evaluate(() => document.querySelector('.demand-forecast')?.clientWidth ?? 0)).toBeLessThan(912);
  // The rows themselves stack, not only the header pop-ups (Browse all is a direct child of the container).
  await expect.poll(rowDisplay).toBe('block');
  expect(await tipsGap()).toBe('6px');
  // The page's stacked form keeps all of DataTable's: a cell with a basis is a grid, and a selected
  // row is outlined in the accent with untinted cells. No forecast row uses either yet, so mark one.
  expect(await page.evaluate(() => {
    const row = document.querySelector('.df-list tbody tr');
    const cell = row?.querySelector('td');
    const host = document.querySelector('.demand-forecast');
    if (row === null || row === undefined || cell === null || cell === undefined || host === null) return null;
    const probe = document.createElement('span');
    probe.style.color = 'var(--accent)';
    host.append(probe);
    row.setAttribute('aria-selected', 'true');
    cell.classList.add('has-basis');
    const seen = [getComputedStyle(cell).display, getComputedStyle(row).borderTopColor === getComputedStyle(probe).color, getComputedStyle(cell).backgroundColor];
    cell.classList.remove('has-basis');
    row.removeAttribute('aria-selected');
    probe.remove();
    return seen;
  })).toEqual(['grid', true, 'rgba(0, 0, 0, 0)']);
  await expect(page.locator('.df-table-tips .stack-tips')).toBeVisible();
  await expect(page.locator('.df-list thead button[aria-label="About rank"]')).toBeHidden();
  await page.locator('h1').focus();
  expect(await tabTo(page, '.df-table-tips .stack-tips', 'About rank')).toBe(true);
  await noSidewaysOverflow(page);
  await axeClean(page);
  // 390 px: nothing scrolls sideways on the list or on the product without a forecast. A reload
  // on ?view=all stays on Browse all.
  await page.getByRole('button', { name: 'Assistant', exact: true }).click();
  await expect.poll(() => page.evaluate(() => document.querySelector('.demand-forecast')?.clientWidth ?? 0)).toBeGreaterThanOrEqual(912);
  await page.setViewportSize({ height: 844, width: 390 });
  await page.reload();
  await expect(table).toBeVisible();
  await expect(page.locator('h1')).toHaveText('All products');
  await expect(page.locator('h1')).toHaveCount(1);
  expect(await rowDisplay()).toBe('block');
  expect(await tipsGap()).toBe('6px');
  // A product without a forecast reads as one unlabelled line across its card, as in phase 1.
  expect(await page.evaluate(() => {
    const cell = document.querySelector('.df-list td.df-merged');
    return cell === null ? null : [getComputedStyle(cell).display, getComputedStyle(cell, '::before').content];
  })).toEqual(['block', 'none']);
  await noSidewaysOverflow(page);
  await page.getByRole('button', { name: 'Fictional product 3' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'No forecast for this product' })).toBeVisible();
  await expect(page.locator('h1')).toHaveText('Fictional product 3');
  await expect(page.locator('h1')).toHaveCount(1);
  await noSidewaysOverflow(page);
  await axeClean(page);
});

test('/demand-forecast/ at 390 px wraps the longest allowed unbroken product name in both lists, the product h1 and its answer', async ({ page }) => {
  // title_max_bytes is 400 (contracts/forecasting/demand-forecast.yaml): one 400-byte word, no break.
  const name = `Fictional${'X'.repeat(391)}`;
  const list = structuredClone(forecastList);
  const entry = list.entries.find((candidate) => candidate.asin === 'B0FIXTUR01');
  expect(entry).toBeTruthy();
  if (entry === undefined) return;
  entry.title = name;
  await mockAuthenticatedV2(page);
  await mockForecast(page, { detail: { ...structuredClone(forecastDetail), title: name }, list });
  await page.addInitScript(() => { localStorage.setItem('adlytics.chat-open', 'false'); });
  await page.setViewportSize({ height: 844, width: 390 });
  await page.goto('/demand-forecast/');
  await expect(page.getByRole('table', { name: /^Check these first/ })).toBeVisible();
  const row = page.getByRole('button', { name });
  await expect(row).toBeVisible();
  await noSidewaysOverflow(page);
  // Every match sits inside the viewport: a page that clips its overflow would hide it from the check above.
  const fits = (selector: string) => page.evaluate((target) => {
    const boxes = [...document.querySelectorAll(target)].map((element) => element.getBoundingClientRect());
    return boxes.length > 0 && boxes.every((box) => box.right <= document.documentElement.clientWidth);
  }, selector);
  expect(await fits('.df-short tbody th.row-pick button')).toBe(true);
  await row.click();
  await expect(page.getByText('ASIN B0FIXTUR01')).toBeVisible();
  await expect(page.locator('h1')).toHaveText(name);
  await noSidewaysOverflow(page);
  expect(await fits('h1')).toBe(true);
  // The same name in the full list.
  await page.goBack();
  await page.getByRole('link', { name: 'Browse all 3 products' }).click();
  await expect(page.getByRole('table', { name: /^Likely totals/ })).toBeVisible();
  await noSidewaysOverflow(page);
  expect(await fits('.df-list tbody th.row-pick button')).toBe(true);
});
test('/demand-forecast/ at 390 px opens a pop-up on its own line under its term, never squeezing it', async ({ page }) => {
  await mockAuthenticatedV2(page);
  await mockForecast(page);
  await page.addInitScript(() => { localStorage.setItem('adlytics.chat-open', 'false'); });
  await page.setViewportSize({ height: 844, width: 390 });
  await page.goto('/demand-forecast/');
  const pill = page.locator('.df-fresh > .pill');
  await expect(pill).toBeVisible();
  const closed = await pill.boundingBox();
  const button = page.getByRole('button', { name: 'About this forecast', exact: true });
  await button.click();
  const panel = page.locator('.df-fresh .infotip-panel');
  await expect(panel).toBeVisible();
  const [open, buttonBox, panelBox] = await Promise.all([pill.boundingBox(), button.boundingBox(), panel.boundingBox()]);
  expect(closed && open && buttonBox && panelBox).toBeTruthy();
  if (closed === null || open === null || buttonBox === null || panelBox === null) return;
  // The term keeps its width and the button stays beside it; the panel starts below both.
  expect(Math.abs(open.width - closed.width)).toBeLessThanOrEqual(1);
  expect(Math.abs(buttonBox.y + buttonBox.height / 2 - (open.y + open.height / 2))).toBeLessThanOrEqual(4);
  expect(panelBox.y).toBeGreaterThanOrEqual(Math.max(open.y + open.height, buttonBox.y + buttonBox.height) - 1);
  expect(await page.evaluate(() => {
    const main = document.querySelector('.main')?.getBoundingClientRect();
    const box = document.querySelector('.df-fresh .infotip-panel')?.getBoundingClientRect();
    return main !== undefined && box !== undefined && box.left >= main.left - 1 && box.right <= main.right + 1;
  })).toBe(true);
  await noSidewaysOverflow(page);
  await page.keyboard.press('Escape');
  await expect(panel).toBeHidden();
  await expect(button).toBeFocused();
});
test('/demand-forecast/ a pop-up shifted at a wide width and left open stays inside the column after a resize to 390 px (GPT-R2-02)', async ({ page }) => {
  await mockAuthenticatedV2(page);
  await mockForecast(page);
  await page.addInitScript(() => { localStorage.setItem('adlytics.chat-open', 'false'); });
  await page.setViewportSize({ height: 900, width: 1440 });
  await page.goto('/demand-forecast/?asin=B0FIXTUR01');
  await expect(page.locator('h1')).toHaveText('Fictional product 1');
  // The last of the four tiles on the even grid: its term sits nearest the column's right edge.
  const panel = page.locator('.tile .k .infotip-panel').last();
  await page.locator('.tile .k .infotip-btn').last().click();
  await expect(panel).toBeVisible();
  // The precondition: at this width the panel had to shift to stay inside the column.
  expect(await panel.evaluate((node) => (node as HTMLElement).style.transform)).not.toBe('');
  await page.setViewportSize({ height: 844, width: 390 });
  await expect(panel).toBeVisible();
  // Inline below 560 px, it sits on its own line under its term: the wide-width shift is gone.
  await expect.poll(() => panel.evaluate((node) => (node as HTMLElement).style.transform)).toBe('');
  await expect.poll(() => page.evaluate(() => {
    const main = document.querySelector('.main')?.getBoundingClientRect();
    const box = document.querySelector('.tile .k .infotip-panel:not([hidden])')?.getBoundingClientRect();
    return main !== undefined && box !== undefined && box.left >= main.left - 1 && box.right <= main.right + 1;
  })).toBe(true);
  await noSidewaysOverflow(page);
});

/** True when the open pop-up matching `selector` lies inside the page column. */
function panelInsideColumn(page: Page, selector: string): Promise<boolean> {
  return page.evaluate((target) => {
    const main = document.querySelector('.main')?.getBoundingClientRect();
    const box = document.querySelector(target)?.getBoundingClientRect();
    return main !== undefined && box !== undefined && box.left >= main.left - 1 && box.right <= main.right + 1;
  }, selector);
}
test('/demand-forecast/ an open pop-up whose own size changes is placed again against the column edge', async ({ page }) => {
  await mockAuthenticatedV2(page);
  await mockForecast(page);
  await page.addInitScript(() => { localStorage.setItem('adlytics.chat-open', 'false'); });
  await page.setViewportSize({ height: 900, width: 700 });
  await page.goto('/demand-forecast/');
  await page.getByRole('button', { name: 'About this forecast', exact: true }).click();
  const panel = page.locator('.df-fresh .infotip-panel');
  await expect(panel).toBeVisible();
  const gap = () => page.evaluate(() => {
    const main = document.querySelector('.main')?.getBoundingClientRect();
    const box = document.querySelector('.df-fresh .infotip-panel')?.getBoundingClientRect();
    return main === undefined || box === undefined ? null : Math.round(main.right - box.right);
  });
  // The precondition: at 700 px the 320 px panel shifts left to keep 8 px from the column's right edge.
  expect(await panel.evaluate((node) => (node as HTMLElement).style.transform)).not.toBe('');
  expect(await gap()).toBe(8);
  // The panel narrows while it stays open, as when its content changes: it is placed again 8 px
  // from the edge, not left where the wider panel needed it.
  await panel.evaluate((node) => { (node as HTMLElement).style.maxWidth = '200px'; });
  await expect.poll(gap).toBe(8);
  await noSidewaysOverflow(page);
});
test('/demand-forecast/ an open pop-up is placed again by the next render after its term moves sideways', async ({ page }) => {
  await mockAuthenticatedV2(page);
  await mockForecast(page);
  await page.addInitScript(() => { localStorage.setItem('adlytics.chat-open', 'false'); });
  await page.setViewportSize({ height: 900, width: 1440 });
  await page.goto('/demand-forecast/?asin=B0FIXTUR01');
  await expect(page.locator('h1')).toHaveText('Fictional product 1');
  // The last of the four tiles on the even grid, whose panel is already shifted against the column's right edge.
  const panel = page.locator('.tile .k .infotip-panel').last();
  await page.locator('.tile .k .infotip-btn').last().click();
  await expect(panel).toBeVisible();
  expect(await panelInsideColumn(page, '.tile .k .infotip-panel:not([hidden])')).toBe(true);
  // A reflow moves the term 150 px right without resizing the column or the panel, which no
  // observer reports (a re-measured table column does this to a header's term). The column's
  // height is held, so the shorter 4-week view below doesn't resize it either.
  await page.evaluate(() => {
    const main = document.querySelector('.main');
    if (main instanceof HTMLElement) main.style.height = getComputedStyle(main).height;
  });
  await page.evaluate(() => new Promise((resolve) => { requestAnimationFrame(() => requestAnimationFrame(resolve)); }));
  await page.evaluate(() => {
    const tile = [...document.querySelectorAll('.tile')].at(-1);
    if (tile instanceof HTMLElement) { tile.style.position = 'relative'; tile.style.left = '150px'; }
  });
  expect(await panelInsideColumn(page, '.tile .k .infotip-panel:not([hidden])')).toBe(false);
  // The next render, a week view chosen by keyboard so the pop-up stays open, places it again.
  await page.getByRole('button', { name: '4 weeks' }).press('Enter');
  await expect(panel).toBeVisible();
  await expect.poll(() => panelInsideColumn(page, '.tile .k .infotip-panel:not([hidden])')).toBe(true);
});
test('/demand-forecast/ Back, Forward, a fresh link, a reload and the tab link keep the page and other history keys (B-02)', async ({ page }) => {
  await mockAuthenticatedV2(page);
  await mockForecast(page);
  await page.addInitScript(() => { localStorage.setItem('adlytics.chat-open', 'false'); });
  await page.setViewportSize({ height: 900, width: 1440 });
  const h1 = page.locator('h1');
  const short = page.getByRole('table', { name: /^Check these first/ });
  const all = page.getByRole('table', { name: /^Likely totals/ });
  const search = () => page.evaluate(() => globalThis.location.search);
  // A page marker that a full reload would drop, and an unrelated state key on the first entry.
  const marker = () => page.evaluate(() => (globalThis as unknown as { dfMarker?: number }).dfMarker === 1);
  const keys = () => page.evaluate(() => ({
    next: (globalThis.history.state as { __NA?: boolean } | null)?.__NA === true,
    sentinel: (globalThis.history.state as { sentinel?: string } | null)?.sentinel ?? null,
  }));
  const focusedRow = () => page.evaluate(() => (document.activeElement as HTMLElement | null)?.dataset.forecastRow ?? document.activeElement?.tagName ?? null);

  await page.goto('/demand-forecast/');
  await expect(short).toBeVisible();
  await page.evaluate(() => {
    globalThis.history.replaceState({ ...(globalThis.history.state as object), sentinel: 'kept' }, '');
    (globalThis as unknown as { dfMarker?: number }).dfMarker = 1;
  });
  // Row, then the browser's Back and Forward.
  await short.getByRole('button', { name: 'Fictional product 1' }).click();
  await expect(h1).toHaveText('Fictional product 1');
  expect(await search()).toBe('?asin=B0FIXTUR01');
  expect(await keys()).toEqual({ next: true, sentinel: 'kept' });
  await page.goBack();
  await expect(short).toBeVisible();
  await expect(h1).toHaveText('Demand forecast');
  expect(await search()).toBe('');
  await expect.poll(focusedRow).toBe('B0FIXTUR01');
  await page.goForward();
  await expect(h1).toHaveText('Fictional product 1');
  await expect(h1).toBeFocused();
  expect(await marker()).toBe(true);
  expect(await keys()).toEqual({ next: true, sentinel: 'kept' });
  // Back after Forward returns to the same row: the opener is known in this visit (G-09).
  await page.goBack();
  await expect(short).toBeVisible();
  await expect.poll(focusedRow).toBe('B0FIXTUR01');

  // A fresh link, then the shell's Back: the seeded entry under it keeps the app's own keys.
  await page.goto('/demand-forecast/?asin=B0FIXTUR01');
  await expect(h1).toHaveText('Fictional product 1');
  await expect(h1).toBeFocused();
  await page.evaluate(() => { (globalThis as unknown as { dfMarker?: number }).dfMarker = 1; });
  await page.getByRole('button', { name: 'Back to Demand forecast' }).click();
  await expect(short).toBeVisible();
  // No opener is known for a link, so focus goes to the opening view's h1 (G-09).
  await expect(h1).toBeFocused();
  expect(await search()).toBe('');
  expect(await page.evaluate(() => globalThis.location.pathname)).toBe('/demand-forecast/');
  expect(await marker()).toBe(true);
  expect((await keys()).next).toBe(true);

  // Browse all, a product from it, a reload, then Back returns to Browse all.
  await page.evaluate(() => { globalThis.history.replaceState({ ...(globalThis.history.state as object), sentinel: 'kept' }, ''); });
  const browseAll = page.getByRole('link', { name: 'Browse all 3 products' });
  await browseAll.click();
  await expect(h1).toHaveText('All products');
  expect(await search()).toBe('?view=all');
  // Back, Forward, then Back again: focus returns to the Browse all link both times (G-09).
  for (let pass = 0; pass < 2; pass += 1) {
    await page.goBack();
    await expect(short).toBeVisible();
    await expect(browseAll).toBeFocused();
    await page.goForward();
    await expect(h1).toHaveText('All products');
    await expect(h1).toBeFocused();
  }
  await all.getByRole('button', { name: 'Fictional product 1' }).click();
  await expect(h1).toHaveText('Fictional product 1');
  // The same for a product opened from Browse all: Back, Forward, Back return to its row.
  for (let pass = 0; pass < 2; pass += 1) {
    await page.goBack();
    await expect(all).toBeVisible();
    await expect.poll(focusedRow).toBe('B0FIXTUR01');
    await page.goForward();
    await expect(h1).toHaveText('Fictional product 1');
  }
  await page.reload();
  await expect(h1).toHaveText('Fictional product 1');
  expect(await keys()).toEqual({ next: true, sentinel: 'kept' });
  await page.evaluate(() => { (globalThis as unknown as { dfMarker?: number }).dfMarker = 1; });
  await page.getByRole('button', { name: 'Back to all products' }).click();
  await expect(all).toBeVisible();
  await expect(h1).toHaveText('All products');
  expect(await search()).toBe('?view=all');
  await expect.poll(focusedRow).toBe('B0FIXTUR01');

  // The active tab link from a product opened in Browse all opens the opening view (B-01).
  await all.getByRole('button', { name: 'Fictional product 1' }).click();
  await expect(h1).toHaveText('Fictional product 1');
  await page.getByRole('navigation', { name: 'Sections of Retail health' }).getByRole('link', { name: 'Demand forecast', exact: true }).click();
  await expect(short).toBeVisible();
  await expect(h1).toHaveText('Demand forecast');
  await expect(h1).toBeFocused();
  expect(await search()).toBe('');
  expect(await marker()).toBe(true);
  expect(await keys()).toEqual({ next: true, sentinel: 'kept' });

  // An invalid link opens H1 on the bare URL and says so (B-04).
  await page.goto('/demand-forecast/?asin=B0FIXTUR01&view=all');
  await expect(page.getByText("This forecast link isn't valid.")).toBeVisible();
  expect(await search()).toBe('');
});

/* ---------- Redesign gate (design-system 390 px gate, R2-10) ---------- */

const REDESIGN_PAGES = [
  { h1: 'Growth check', path: '/' },
  { h1: 'Campaigns', path: '/campaigns/' },
  { h1: 'Retail health', path: '/retail-health/' },
  { h1: 'Demand forecast', path: '/demand-forecast/' },
] as const;
/**
 * Retail health with one unnamed product (its served title equals its ASIN, as dev serves it), so
 * the product table's name pop-up renders and the axe run covers it (B9).
 */
function retailHealthWithUnnamedProduct(): Record<string, unknown> {
  const fixture = structuredClone(retailHealth) as unknown as { page: { artifact: { rows: { child_asin: string; title: string }[] } } };
  const row = fixture.page.artifact.rows[1]!;
  row.title = row.child_asin;
  return fixture as unknown as Record<string, unknown>;
}
const REDESIGN_SOURCES: Record<string, Record<string, unknown>> = {
  campaigns: campaignsAll,
  'new-customers': newCustomersRolling,
  'retail-health': retailHealthWithUnnamedProduct(),
  scorecard: scorecardWeekly,
};
/** Route each redesign page's presentation request to its served fixture. */
async function mockRedesignSources(page: Page): Promise<void> {
  await mockAuthenticatedV2(page);
  // Registered after the catch-all, so Playwright tries it first: each page reads its served fixture.
  await page.route('**/api/presentation/*', (route) => {
    const source = REDESIGN_SOURCES[new URL(route.request().url()).pathname.split('/').at(-1) ?? ''];
    if (source === undefined) return route.fallback();
    const sessionId = sessionOf(route.request().postDataJSON());
    return route.fulfill({ body: JSON.stringify({ ...source, session_id: sessionId }), contentType: 'application/json', status: 200 });
  });
  await mockForecast(page);
}

test('redesign shell reflows at 390 px and is axe-clean', async ({ page }) => {
  test.setTimeout(120_000);
  await mockRedesignSources(page);
  await page.addInitScript(() => { localStorage.setItem('adlytics.chat-open', 'false'); });
  for (const { h1, path } of REDESIGN_PAGES) {
    await page.setViewportSize({ height: 900, width: 1440 });
    expect((await page.goto(path))?.ok()).toBe(true);
    await expect(page.getByRole('heading', { level: 1, name: h1 })).toBeVisible();
    // Served content, not a loading or error state: no busy region, no skeleton window text, no alert.
    await expect(page.locator('.scope-bar')).toHaveCount(1);
    await expect(page.locator('.scope-bar .scope-skel')).toHaveCount(0);
    await expect(page.locator('main [aria-busy="true"]')).toHaveCount(0);
    await expect(page.locator('main [role="alert"]')).toHaveCount(0);
    for (const width of [1440, 390] as const) {
      await page.setViewportSize({ height: 900, width });
      for (const theme of ['light', 'dark'] as const) {
        await page.locator('html').evaluate((element, next) => { element.dataset.theme = next; }, theme);
        await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
        const results = await new AxeBuilder({ page }).options({ rules: { 'color-contrast': { enabled: true } } }).analyze();
        expect(results.violations, `${path} ${width} px ${theme}`).toEqual([]);
      }
      const overflow = await page.evaluate(() => {
        const root = document.documentElement;
        const content = document.querySelector('.content');
        const bar = document.querySelector('.scope-bar');
        const box = bar?.getBoundingClientRect();
        // Pop-up panels and visually hidden text are out of flow; every painted in-flow child stays in the bar.
        const outside = bar === null || box === undefined ? ['no scope bar'] : [...bar.querySelectorAll('*')].filter((child) => {
          const rect = child.getBoundingClientRect();
          if (rect.width === 0 && rect.height === 0) return false;
          if (getComputedStyle(child).position === 'absolute') return false;
          return rect.left < box.left - 0.5 || rect.right > box.right + 0.5;
        }).map((child) => `${child.tagName.toLowerCase()}.${[...child.classList].join('.')}`);
        // B9: a stacked bar and its left part are no taller than their children, their gaps and
        // padding, so no flex basis turns into a blank band (the 390 px gap the live proof found).
        const slack = (element: Element | null): number => {
          if (element === null) return 0;
          const style = getComputedStyle(element);
          if (style.flexDirection !== 'column') return 0;
          const kids = [...element.children].filter((child) => {
            const rect = child.getBoundingClientRect();
            return rect.height > 0 && getComputedStyle(child).position !== 'absolute';
          });
          const gap = Number.parseFloat(style.rowGap) || 0;
          const inner = kids.reduce((sum, child) => sum + child.getBoundingClientRect().height, 0) + gap * Math.max(0, kids.length - 1);
          const frame = ['paddingTop', 'paddingBottom', 'borderTopWidth', 'borderBottomWidth'].reduce((sum, key) => sum + (Number.parseFloat(style[key as 'paddingTop']) || 0), 0);
          return Math.round(element.getBoundingClientRect().height - inner - frame);
        };
        return {
          content: content === null ? null : content.scrollWidth <= content.clientWidth,
          document: root.scrollWidth <= root.clientWidth,
          outside,
          slack: Math.max(slack(bar), slack(bar?.querySelector('.scope-left') ?? null)) <= 4,
        };
      });
      expect(overflow, `${path} ${width} px`).toEqual({ content: true, document: true, outside: [], slack: true });
    }
  }
});

/**
 * R2-10 keyboard reach (B8): Tab walks the shell, the page actions, the scope bar and a chart plot,
 * and every stop shows a visible focus indicator; the account menu opens from the keyboard and
 * Escape returns focus; a chart plot reads its points with the arrow keys; an insight dialog
 * opens with Enter and Escape returns focus to its opener.
 */
test('redesign keyboard walk reaches the shell, scope bar, menu, chart and dialog with visible focus', async ({ page }) => {
  test.setTimeout(120_000);
  await mockRedesignSources(page);
  await page.addInitScript(() => { localStorage.setItem('adlytics.chat-open', 'false'); });
  await page.setViewportSize({ height: 900, width: 1440 });
  expect((await page.goto('/'))?.ok()).toBe(true);
  await expect(page.getByRole('heading', { level: 1, name: 'Growth check' })).toBeVisible();
  await expect(page.locator('main [aria-busy="true"]')).toHaveCount(0);
  const stops: { readonly name: string; readonly visible: boolean }[] = [];
  for (let index = 0; index < 60; index += 1) {
    await page.keyboard.press('Tab');
    const stop = await page.evaluate(() => {
      const active = document.activeElement as HTMLElement | null;
      if (active === null || active === document.body) return null;
      const style = getComputedStyle(active);
      // The browser's own ring (outline-style auto) or a styled outline or shadow.
      const ring = style.outlineStyle === 'auto' || (style.outlineStyle !== 'none' && Number.parseFloat(style.outlineWidth) > 0) || style.boxShadow !== 'none';
      const name = active.getAttribute('aria-label') ?? active.textContent?.trim().slice(0, 40) ?? active.tagName;
      return { name: `${active.tagName.toLowerCase()}${active.className === '' ? '' : `.${String(active.className).split(' ')[0]}`} ${name}`, visible: ring };
    });
    if (stop !== null) stops.push(stop);
  }
  const names = stops.map((stop) => stop.name);
  // The walk reaches the shell, the page actions, the scope bar and a chart plot.
  for (const reach of [/Skip to main content/, /Account/, /Copy reference/, /Ask about this page/, /^div\.plot /]) {
    expect(names.some((name) => reach.test(name)), `Tab reaches ${reach}`).toBe(true);
  }
  expect(stops.filter((stop) => !stop.visible).map((stop) => stop.name), 'every focus stop shows a focus indicator').toEqual([]);
  // The account menu: Enter opens it with focus inside, Escape closes it and returns focus.
  const account = page.getByRole('button', { name: 'Account' });
  await account.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('menu', { name: 'Account' })).toBeVisible();
  expect(await page.evaluate(() => document.activeElement?.getAttribute('role'))).toBe('menuitem');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menu', { name: 'Account' })).toHaveCount(0);
  await expect(account).toBeFocused();
  // A chart plot is one tab stop whose arrow keys move a read-out; Escape hides it.
  const plot = page.locator('.plot[role="group"]').first();
  await plot.focus();
  await page.keyboard.press('ArrowRight');
  await expect(plot.locator('.readout')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(plot.locator('.readout')).toHaveCount(0);
  // The scope bar's window control: Tab reaches the checked option, and its ring is drawn on the
  // option itself, because the radio inside it is transparent.
  expect((await page.goto('/new-customers/'))?.ok()).toBe(true);
  await expect(page.getByRole('heading', { level: 1, name: 'New customers' })).toBeVisible();
  await page.getByRole('button', { name: 'Ask about this page' }).focus();
  let onRadio = false;
  for (let index = 0; index < 20 && !onRadio; index += 1) {
    await page.keyboard.press('Tab');
    onRadio = await page.evaluate(() => (document.activeElement as HTMLInputElement | null)?.type === 'radio');
  }
  expect(onRadio, 'Tab reaches the window control').toBe(true);
  expect(await page.evaluate(() => {
    const option = document.activeElement?.closest('.seg-opt');
    if (option === null || option === undefined || !option.matches(':has(input:focus-visible)')) return false;
    const style = getComputedStyle(option);
    return style.outlineStyle !== 'none' && Number.parseFloat(style.outlineWidth) > 0;
  }), 'the focused window option shows its ring').toBe(true);
  // An insight dialog opens from the keyboard and returns focus to its opener on Escape.
  expect((await page.goto('/retail-health/'))?.ok()).toBe(true);
  await expect(page.getByRole('heading', { level: 1, name: 'Retail health' })).toBeVisible();
  const opener = page.getByRole('button', { name: /^Read more/ }).first();
  await opener.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('dialog')).toBeVisible();
  expect(await page.evaluate(() => document.activeElement?.closest('[role="dialog"]') !== null)).toBe(true);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(opener).toBeFocused();
});
