// SPDX-License-Identifier: MIT-0
'use client';

import type { ScopeParts } from './ScopeBar';
import { RETAIL_HEALTH_EMPTY_TEXT, RETAIL_HEALTH_EMPTY_TITLE, RETAIL_HEALTH_INSUFFICIENT_TEXT, RETAIL_HEALTH_INSUFFICIENT_TITLE } from './RetailHealthRouteAdapter';
import { retailHealthAnswer } from '@/lib/retail-health';
import { AnswerSentence } from './AnswerSentence';
import { PAID_FEATURE_NEXT_STEP } from './PageAbsence';
import { useRef, useState } from 'react';

import { formatCanonicalDecimal, formatIsoDate, formatIsoDateRange } from '@/lib/exact-format';
import type { InsightNextStepHandlers } from '@/lib/insight-next-step';
import type { MetricFocusV4 } from '@/lib/metric-focus';
import { fetchInsightDeepDive, fetchRetailMetricFocus, type TemporalSelectionV1 } from '@/lib/presentation-v2';
import type { Metric, RetailComparison, RetailHealthArtifact } from '@/lib/retail-health';
import { SeriesChart, type ValueKind } from './ChartPrimitives';
import { CoverageProvider, FigureChange, SeeWhy, useCoverageText } from './Coverage';
import { DataTable, DtBody, DtCell, DtColumn, DtHead, DtRow, DtRowHeader } from './DataTable';
import { InsightCard } from './InsightCard';
import { RowPager, useRowPage } from './Pager';
import { NARROW_SHELL_QUERY, useMediaQuery } from './useMediaQuery';
import { InsightFocusDialog, type InsightFocusSurface } from './InsightFocusDialog';
import { MetricFocusDialog, type MetricFocusSurface } from './MetricFocusDialog';
import { useVisibleTabs } from './NextStepContext';
import { RetailLeakTiles, RetailTileGroups, retailMetricLabel, retailValue } from './RetailTiles';
import { ScorecardTile } from './ScorecardView';
import { EvenGrid } from './EvenGrid';
import { ProductNameTip } from './ProductNameTip';
import { PRODUCT_NAME_PENDING, productName } from '@/lib/retail-health-product';
import { windowText } from '@/lib/answer';
import { sourceIssueText, type OverviewSource } from '@/lib/overview';
import type { ScorecardPresentation } from '@/lib/presentation-v2';

type TotalMetric = Metric;
type InsightSlot = RetailHealthArtifact['insights'][number];
type ProductRow = RetailHealthArtifact['rows'][number];

/** Metric identifiers whose values chart in the trend panel, in the mockup's switcher order. */
const TREND_SWITCHER = ['retail_revenue_shipped', 'units_shipped', 'glance_views', 'customer_returns'] as const;
/** Position of each chartable metric inside a trend point's value arrays (artifact column order). */
const TREND_COLUMNS = ['retail_revenue_shipped', 'units_shipped', 'customer_returns', 'glance_views'] as const;
/** The insight cards in the mockup's order: the movers first, then the shipping, demand and returns reads. */
const INSIGHT_ORDER: readonly InsightSlot['id'][] = ['retail-movers', 'ordered-vs-shipped', 'demand-shape', 'returns-pressure'];

function metricLabel(metric: TotalMetric): string {
  return retailMetricLabel(metric);
}

function switcherLabel(metric: typeof TREND_SWITCHER[number]): string {
  return metric === 'customer_returns' ? 'Returns' : metricLabel(metric);
}

export function insightTitle(id: InsightSlot['id']): string {
  return {
    'demand-shape': 'Demand',
    'ordered-vs-shipped': 'Ordered vs shipped',
    'retail-movers': 'Largest movers',
    'returns-pressure': 'Returns pressure',
  }[id];
}

/** A link to another tab only when this session's manifest lists it, never a dead link. */
export function ManifestPointer({ lead, tabId, text }: { readonly lead: string; readonly tabId: string; readonly text: string }) {
  const tab = useVisibleTabs().find((candidate) => candidate.tab_id === tabId);
  if (tab === undefined) return null;
  return <p className="pointer">{lead} <a href={tab.route}>{text}</a></p>;
}

/** T2L-1: the page's one freshness chip over the rows' served qualifiers (Retail health LLD). */
export const RETAIL_FRESHNESS_CHIP = 'Data notes for these products';

/** The paid-feature section both retail pages show, in the server's words (ia §8.4). */
export function AmcRetailPurchases({ headingId, text }: { readonly headingId: string; readonly text: string }) {
  return <section className="metric-section" aria-labelledby={headingId}>
    <div className="sec-head"><h2 id={headingId}>Retail purchases from Amazon Marketing Cloud</h2></div>
    <div className="state-note paid">
      <span className="badge">Paid feature</span>
      <strong>Available with the paid feature</strong>
      <span>{text}</span>
      <span>{PAID_FEATURE_NEXT_STEP}</span>
    </div>
  </section>;
}

/* ---------- ads beside retail (OD-UX-13, plan 2.5) ---------- */

/** The strip's browser-owned words (Retail health LLD "Ads beside retail"). */
export const ADS_BESIDE_RETAIL_COPY = {
  heading: 'Ads beside retail',
  link: 'Open Scorecard ›',
  products: 'Each product beside its ad credit ›',
  sevenDaysOnly: 'Ad spend beside retail sales is shown for 7 days.',
} as const;

/**
 * Ad spend and ad spend as a share of shipped sales from the served 7-day Scorecard, beside
 * retail. Neither is attributed sales or a return, so the page's served boundary stays true (D7).
 */
export function AdsBesideRetail({ ads }: { readonly ads: OverviewSource<ScorecardPresentation> | null }) {
  const tabs = useVisibleTabs();
  const scorecardTab = tabs.find((tab) => tab.tab_id === 'scorecard');
  const productsTab = tabs.find((tab) => tab.tab_id === 'products-and-ads');
  // R2-6: the two link buttons sit below the tiles, as under "Where sales leak".
  const link = scorecardTab === undefined && productsTab === undefined ? null : <div className="btn-row">
    {scorecardTab === undefined ? null : <a className="btn" href={scorecardTab.route}>{ADS_BESIDE_RETAIL_COPY.link}</a>}
    {/* Readout A.9: the strip points to Products and ads, the one place ad credit meets each product. */}
    {productsTab === undefined ? null : <a className="btn" href={productsTab.route}>{ADS_BESIDE_RETAIL_COPY.products}</a>}
  </div>;
  const body = ads !== null && ads.kind === 'served' && ads.presentation.kind === 'parent' && ads.presentation.artifact.outcome === 'complete'
    ? ads.presentation.artifact
    : null;
  const card = body !== null && body.cards.length === 1 ? body.cards[0] ?? null : null;
  const tacos = body === null || card === null ? null : body.tacos.find((row) => row.card_id === card.card_id) ?? null;
  let line: string | null = null;
  if (ads === null) line = ADS_BESIDE_RETAIL_COPY.sevenDaysOnly;
  else if (ads.kind !== 'served') line = sourceIssueText('the Scorecard');
  else if (ads.presentation.kind === 'window_unavailable') line = ads.presentation.message;
  else if (card === null) line = ads.presentation.artifact.outcome_text ?? ads.presentation.artifact.scope_text;
  // R2-6: an h2 with the served window as its caption, the tiles on the page grid (no wrapping
  // card), then the links, as "Where sales leak".
  const served = line === null && body !== null && card !== null;
  return <section className="metric-section rh-ads" aria-labelledby="retail-ads-heading" data-slot="rh-ads">
    <div className="sec-head">
      <h2 id="retail-ads-heading">{ADS_BESIDE_RETAIL_COPY.heading}</h2>
      {served ? <span className="sec-cap">{windowText(body.period)}</span> : null}
    </div>
    {served
      ? <CoverageProvider status={body.evidence_status} subject="Scorecard">
        <EvenGrid kind="tiles">
          <ScorecardTile figure={card.spend} notAvailable={body.not_available_text} slot={`spend:${card.card_id}`} />
          {tacos === null ? null : <ScorecardTile figure={tacos.figure} notAvailable={body.not_available_text} slot={tacos.coverage_slot} />}
        </EvenGrid>
      </CoverageProvider>
      : <p className="footnote">{line}</p>}
    {link}
  </section>;
}

/* ---------- scope bar ---------- */
/**
 * Retail health's scope-bar parts (R2-3): the served comparison window, the scope pills and the
 * reconciliation as freshness. An open product shares the parent's window and freshness (ADR-125).
 */
export function retailHealthScope(artifact: RetailHealthArtifact | null, product: string | null = null): ScopeParts {
  const productPill = product === null ? null : <span className="pill accent wrap">{product}</span>;
  if (artifact === null || artifact.outcome !== 'complete') {
    return {
      pills: <>{productPill}<span className="pill">Retail actuals · shipped basis</span><span className="pill">Reporting window unavailable</span></>,
      windowText: null,
    };
  }
  return {
    freshness: artifact.reconciliation === null ? null : artifact.reconciliation.outcome === 'reconciled'
      ? <span className="pill good">Matches Vendor Central totals · loaded {formatIsoDate(artifact.reconciliation.as_of)}</span>
      : <span className="pill warn">Totals differ from reported · loaded {formatIsoDate(artifact.reconciliation.as_of)}</span>,
    pills: <>
      {productPill}
      <span className="pill">{artifact.total_count} {artifact.total_count === 1 ? 'product' : 'products'}</span>
      <span className="pill">Retail actuals · shipped basis</span>
      <span className="pill">{artifact.distributor_view === 'MANUFACTURING' ? 'Ordered and shipped figures' : 'Shipped figures only'}</span>
    </>,
    prior: artifact.prior_period,
  };
}
/** The scope bar's loading parts: one pill-row skeleton beside the control's own. */
export function retailHealthScopeLoading(): ScopeParts {
  return { pills: <span className="skel h-line short" /> };
}

/** The page's skeleton; a loading product names itself, as its h1 and crumb already do. */
export function RetailHealthSkeleton({ subject = 'retail health' }: { readonly subject?: string }) {
  return <div role="status" aria-label={`Loading ${subject}`}>
    {[0, 1].map((section) => <div className="metric-section" aria-hidden="true" key={section}>
      <span className="skel h-label" />
      <EvenGrid kind="tiles">
        {[0, 1, 2, 3].map((item) => <div className="tile static" key={item}><span className="skel h-label" /><span className="skel h-value" /><span className="skel h-line short" /></div>)}
      </EvenGrid>
    </div>)}
    <div className="panel" aria-hidden="true">
      <span className="skel h-label" />
      <span className="skel h-chart" />
    </div>
    <p className="loading-note"><span className="spin" aria-hidden="true" />Loading {subject}…</p>
  </div>;
}

/* ---------- trend panel ---------- */

/** One chartable metric's served daily values, current or prior (the Overview reuses it). */
export function trendSeries(artifact: RetailHealthArtifact, metric: typeof TREND_SWITCHER[number], series: 'current' | 'prior'): readonly (number | string)[] {
  const column = TREND_COLUMNS.indexOf(metric);
  return artifact.trend.map((point) => point[series][column]?.value ?? '');
}

function RetailTrend({ artifact }: { readonly artifact: RetailHealthArtifact }) {
  const [selected, setSelected] = useState<typeof TREND_SWITCHER[number]>('retail_revenue_shipped');
  const kind: ValueKind = selected === 'retail_revenue_shipped' ? 'currency' : 'count';
  const currencyCode = artifact.trend[0]?.current[TREND_COLUMNS.indexOf(selected)]?.units.currency_code ?? null;
  return <section className="panel" aria-label="Retail trend">
    <div className="panel-head">
      <div>
        <h2>{metricLabel(selected)}</h2>
        <p className="footnote">{formatIsoDateRange(artifact.period.start, artifact.period.end)} · daily</p>
      </div>
      <div className="controls">
        <div className="seg" role="group" aria-label="Retail trend metric">
          {TREND_SWITCHER.map((name) => <button key={name} type="button" aria-pressed={selected === name} onClick={() => setSelected(name)}>{switcherLabel(name)}</button>)}
        </div>
        <div className="seg" role="group" aria-label="Available chart grain">
          <button type="button" aria-pressed="true">day</button>
        </div>
      </div>
    </div>
    <SeriesChart
      ariaLabel={`${metricLabel(selected)} across the returned daily reporting values`}
      currencyCode={currencyCode}
      current={trendSeries(artifact, selected, 'current')}
      dates={artifact.trend.map((point) => point.date)}
      kind={kind}
      prior={trendSeries(artifact, selected, 'prior')}
      valuesTable={false}
      zeroBased
    />
  </section>;
}

/* ---------- reconciliation ---------- */

function Reconciliation({ reconciliation }: { readonly reconciliation: NonNullable<RetailHealthArtifact['reconciliation']> }) {
  if (reconciliation.outcome === 'reconciled') {
    return <div className="state-note good" role="status">
      <span className="badge">Reconciled</span>
      <strong>By-product rows reconcile to the vendor&apos;s reported totals for this window.</strong>
      <span>Shipped revenue and units sum exactly to the separately delivered control totals; a mismatch renders here as a dated discrepancy, never a silent blend.</span>
    </div>;
  }
  const figure = (value: number | string | null): string => value === null ? 'not reported' : formatCanonicalDecimal(typeof value === 'number' ? String(value) : value);
  return <div className="state-note bad" role="status">
    <span className="badge">Discrepancy</span>
    <strong>By-product rows differ from the vendor&apos;s reported totals for this window.</strong>
    <span>
      Reported on {formatIsoDate(reconciliation.as_of)}: shipped revenue {figure(reconciliation.reported_revenue)} against {figure(reconciliation.product_revenue)} from product rows; units {figure(reconciliation.reported_units)} against {figure(reconciliation.product_units)}.
    </span>
  </div>;
}

/* ---------- product table ---------- */

function rowComparison(row: ProductRow, metric: TotalMetric): RetailComparison | null {
  return row.comparisons.find((comparison) => comparison.metric === metric) ?? null;
}

function rowCell(row: ProductRow, metric: TotalMetric): string {
  const comparison = rowComparison(row, metric);
  return comparison === null ? 'Not available' : retailValue(metric, comparison.current);
}

function ProductTable({ artifact, loadingReference, onOpenProduct }: {
  readonly artifact: RetailHealthArtifact;
  readonly loadingReference: string | null;
  readonly onOpenProduct: ((row: ProductRow) => void) | undefined;
}) {
  // A partly reported column names its covered days on the header and on each stacked cell
  // (ADR-118 decision 5, contract §2.4), as on Campaigns.
  const coverageText = useCoverageText();
  const cellBasis = (metric: TotalMetric) => ({ coverage: coverageText(metric), text: null });
  const windowText = formatIsoDateRange(artifact.period.start, artifact.period.end);
  const priorText = formatIsoDateRange(artifact.prior_period.start, artifact.prior_period.end);
  // UX sweep fix 2: one page-level freshness line, each served qualifier once, opening Coverage,
  // instead of a status pill on every row.
  const qualifiers = [...new Set(artifact.rows.flatMap((row) => row.freshness_qualifiers))];
  // OD-S11: 25 rows a page, 10 when the shell is narrow and rows stack (design-system §5.5).
  const pager = useRowPage(artifact.rows.length, useMediaQuery(NARROW_SHELL_QUERY));
  return <section className="metric-section" aria-labelledby="retail-products-heading">
    <div className="sec-head"><h2 id="retail-products-heading">Products</h2></div>
    {/* T2L-1: one chip in place of every row's qualifier; the served qualifiers, each once, open beneath it. */}
    {qualifiers.length === 0 ? null : <details className="rh-fresh" data-slot="rh-fresh">
      <summary><span className="pill warn">{RETAIL_FRESHNESS_CHIP}</span></summary>
      <ul className="footnote">{qualifiers.map((line) => <li key={line}>{line}</li>)}</ul>
      <SeeWhy figure="product freshness" />
    </details>}
    <DataTable
      className="camp-table retail-products"
      title="Shipped revenue per product"
      note={`Vendor Central · shipped revenue · ${windowText} compared with ${priorText}`}
    >
      <DtHead>
        <DtRow>
          <DtColumn>Product</DtColumn>
          <DtColumn className="num" basis={coverageText('retail_revenue_shipped')}>Shipped revenue</DtColumn>
          <DtColumn className="num">Change</DtColumn>
          <DtColumn className="num" basis={coverageText('units_shipped')}>Shipped units</DtColumn>
          <DtColumn className="num" basis={coverageText('return_rate')}>Return rate</DtColumn>
        </DtRow>
      </DtHead>
      <DtBody>
        {artifact.rows.slice(pager.first, pager.first + pager.size).map((row) => {
          const revenue = rowComparison(row, 'retail_revenue_shipped');
          const reference = row.selection_reference;
          const shown = productName(row.title, row.child_asin);
          return <DtRow key={row.child_asin}>
            <DtRowHeader className="name">
              {reference === null || onOpenProduct === undefined
                ? <><strong>{shown.name}</strong><span className="sub">{shown.caption}</span></>
                : <button
                  type="button"
                  data-product-row={row.child_asin}
                  aria-busy={loadingReference === reference ? true : undefined}
                  disabled={loadingReference !== null}
                  onClick={() => onOpenProduct(row)}
                >
                  <span className="link-text">{shown.name}</span>
                  <span className="sub">{shown.caption}</span>
                </button>}
            </DtRowHeader>
            <DtCell className="num" label="Shipped revenue" basis={cellBasis('retail_revenue_shipped')}><strong>{revenue === null ? 'Not available' : retailValue('retail_revenue_shipped', revenue.current)}</strong></DtCell>
            <DtCell className="num" label="Change"><FigureChange change={revenue?.change ?? null} figure={`Shipped revenue, ${shown.name ?? row.title}`} slot="retail_revenue_shipped" /></DtCell>
            <DtCell className="num" label="Shipped units" basis={cellBasis('units_shipped')}>{rowCell(row, 'units_shipped')}</DtCell>
            <DtCell className="num" label="Return rate" basis={cellBasis('return_rate')}>{rowCell(row, 'return_rate')}</DtCell>
          </DtRow>;
        })}
      </DtBody>
    </DataTable>
    {/* F-04 P1: one pop-up explains the unnamed products' caption, outside the table so the
        table's caption holds text only (WCAG 1.3.1). */}
    {artifact.rows.some((row) => productName(row.title, row.child_asin).unnamed) ? <p className="footnote name-note" data-slot="rh-name-note">{PRODUCT_NAME_PENDING} <ProductNameTip /></p> : null}
    <RowPager label="Shipped revenue per product" pager={pager} />
    <p className="footnote">
      {artifact.truncation === null ? '' : `Showing the first ${artifact.truncation} of ${artifact.total_count} products, by shipped revenue. `}
      {onOpenProduct === undefined || artifact.rows.every((row) => row.selection_reference === null)
        ? 'Product detail opens once this window is baked again.'
        : 'Choose a product to see its detail for this window.'}
    </p>
  </section>;
}

/* ---------- page ---------- */

export function RetailHealthView({ ads, artifact, closedProduct = null, loadingReference = null, onOpenProduct, sessionId = '', temporalSelection }: {
  /** The served 7-day Scorecard for the strip, null on another preset; undefined renders no strip. */
  readonly ads?: OverviewSource<ScorecardPresentation> | null;
  readonly artifact: RetailHealthArtifact;
  /** The product a window change closed because no single row matched it (ADR-125). */
  readonly closedProduct?: { readonly title: string } | null;
  readonly loadingReference?: string | null;
  readonly onOpenProduct?: (row: ProductRow, origin?: HTMLButtonElement) => void;
  readonly sessionId?: string;
  readonly temporalSelection?: TemporalSelectionV1 | undefined;
}) {
  const [focusMetric, setFocusMetric] = useState<TotalMetric | null>(null);
  const [focusCache] = useState(() => new Map<string, MetricFocusV4>());
  const [focusInsight, setFocusInsight] = useState<InsightSlot['id'] | null>(null);
  const origin = useRef<HTMLButtonElement | null>(null);
  const insightOrigin = useRef<HTMLButtonElement | null>(null);
  if (artifact.outcome !== 'complete') {
    // E1 (OD-UX-9): empty and insufficient each say what is missing, why, and who acts.
    const empty = artifact.outcome === 'empty';
    return <section className="state-note" role="status">
      <span className="badge">{empty ? 'No movement' : 'Not enough data'}</span>
      <strong>{empty ? RETAIL_HEALTH_EMPTY_TITLE : RETAIL_HEALTH_INSUFFICIENT_TITLE}</strong>
      <span>{empty ? RETAIL_HEALTH_EMPTY_TEXT : RETAIL_HEALTH_INSUFFICIENT_TEXT}</span>
    </section>;
  }
  const windowText = formatIsoDateRange(artifact.period.start, artifact.period.end);
  const neighbors = artifact.totals.map((comparison) => comparison.metric);
  const surface: MetricFocusSurface = {
    cache: focusCache,
    pageId: 'retail-health',
    cacheScope: artifact.insights[0]?.artifact_revision ?? `window:${windowText}`,
    askSeed: (focus) => `Ask about ${focus.metric.label} for retail health from ${windowText}.`,
    fetch: (metricId, signal) => fetchRetailMetricFocus(sessionId, metricId, temporalSelection, signal),
    deepFor: (focus) => ({
      cacheKey: `retail-health:metric-focus:${focus.metric.id}:${focus.insight.artifact_revision}:${focus.period.start}:${focus.period.end}`,
      expectedArtifactRevision: focus.insight.artifact_revision,
      fetch: (signal) => fetchInsightDeepDive({
        session_id: sessionId,
        slot_id: 'retail-metric-focus',
        metric: focus.metric.id,
        ...(temporalSelection === undefined ? {} : { temporal_selection: temporalSelection }),
      }, signal),
      window: focus.period,
    }),
    labelFor: (metricId) => metricLabel(metricId as TotalMetric),
    neighbors,
    window: artifact.period,
  };
  const openFocus = (metric: TotalMetric, source: HTMLButtonElement) => {
    origin.current = source;
    setFocusMetric(metric);
  };
  const closeFocus = () => setFocusMetric(null);
  const rowsByReference = new Map(artifact.rows.flatMap((row) => row.selection_reference === null ? [] : [[row.selection_reference, row] as const]));
  // A card's metric step opens the same focus dialog as that metric's tile (ADR-122), and the
  // movers card's product step opens that product in place (ADR-125 decision 5).
  const nextStepHandlers: InsightNextStepHandlers = {
    open_metric_focus: (target, source) => {
      const metric = neighbors.find((item) => item === target.metric);
      if (metric !== undefined) openFocus(metric, source);
    },
    ...(onOpenProduct === undefined ? {} : {
      open_product_detail: (target: { readonly selection_reference: string }, source: HTMLButtonElement) => {
        const row = rowsByReference.get(target.selection_reference);
        if (row !== undefined) {
          setFocusInsight(null);
          onOpenProduct(row, source);
        }
      },
    }),
    focusableMetrics: neighbors,
  };
  const openInsight = (id: InsightSlot['id'], source: HTMLButtonElement) => {
    insightOrigin.current = source;
    setFocusInsight(id);
  };
  const closeInsight = () => setFocusInsight(null);
  const insightSlots = INSIGHT_ORDER.map((id) => artifact.insights.find((slot) => slot.id === id)).filter((slot) => slot !== undefined);
  const insightSurface: InsightFocusSurface = {
    labelFor: (slotId) => insightTitle(slotId as InsightSlot['id']),
    deepFor: (slot) => slot.id === 'retail-movers' ? null : ({
      cacheKey: `retail-health:${slot.id}:${slot.artifact_revision}:${artifact.period.start}:${artifact.period.end}`,
      expectedArtifactRevision: slot.artifact_revision,
      fetch: (signal) => fetchInsightDeepDive({
        session_id: sessionId,
        slot_id: slot.id,
        ...(temporalSelection === undefined ? {} : { temporal_selection: temporalSelection }),
      }, signal),
      window: artifact.period,
    }),
    nextStepHandlers,
    pageId: 'retail-health',
    slots: insightSlots,
    window: artifact.period,
  };
  const statuses = artifact.fixed_statuses;
  return <CoverageProvider status={artifact.evidence_status} subject="Retail health"><div className="retail-health">
    {closedProduct === null ? null : <div className="state-note" role="status">
      <span className="badge">Product closed</span>
      <strong>{closedProduct.title} isn&apos;t in the product list for {windowText}.</strong>
      <span>Product detail closed. Choose a product from the list to open its detail for this window.</span>
    </div>}
    <AnswerSentence answer={retailHealthAnswer(artifact, '')} />
    <RetailLeakTiles onOpen={openFocus} totals={artifact.totals} />
    {ads === undefined ? null : <AdsBesideRetail ads={ads} />}
    <RetailTrend artifact={artifact} />
    <ProductTable
      artifact={artifact}
      loadingReference={loadingReference}
      onOpenProduct={onOpenProduct === undefined ? undefined : (row) => onOpenProduct(row)}
    />
    {/* UI refresh 3.6 (readout A.9): the reads, then every other figure, after the products. */}
    <section className="metric-section" aria-labelledby="retail-insights-heading">
      <div className="sec-head"><h2 id="retail-insights-heading">Insights</h2></div>
      <EvenGrid kind="cards">
        {insightSlots.map((slot) => <InsightCard
          key={slot.id}
          nextStepHandlers={nextStepHandlers}
          onOpen={(source) => openInsight(slot.id as InsightSlot['id'], source)}
          pageId="retail-health"
          slot={slot}
          title={insightTitle(slot.id as InsightSlot['id'])}
        />)}
      </EvenGrid>
    </section>
    {/* UX sweep fix 4: every other figure, under the same shared groups, in one disclosure. */}
    <details className="about more-figures" data-slot="rh-more">
      <summary>More figures</summary>
      <RetailTileGroups
        absences={artifact.absences}
        idPrefix="retail-section"
        onOpen={openFocus}
        returnReasons={statuses.return_reasons.reason}
        scope="page"
        totals={artifact.totals}
      />
    </details>
    {artifact.reconciliation === null ? null : <Reconciliation reconciliation={artifact.reconciliation} />}
    <AmcRetailPurchases headingId="retail-amc-heading" text={statuses.amc_retail_purchases.text} />
    <ManifestPointer
      lead="Repeat purchases per product, from Amazon Brand Analytics:"
      tabId="repeat-purchase-by-product"
      text="Repeat purchase by product"
    />
    <div className="state-note">
      <span className="badge">About these figures</span>
      <strong>Retail actuals are not campaign outcomes.</strong>
      <span>{artifact.boundary}</span>
    </div>
    {focusMetric !== null ? <MetricFocusDialog
      key={`retail-${windowText}`}
      metricId={focusMetric}
      onClose={closeFocus}
      opener={origin}
      onMetricChange={(metricId) => setFocusMetric(metricId as TotalMetric)}
      surface={surface}
      surfaceKey="retail-health"
    /> : null}
    {focusInsight !== null ? <InsightFocusDialog
      onClose={closeInsight}
      opener={insightOrigin}
      onSlotChange={(slotId) => setFocusInsight(slotId as InsightSlot['id'])}
      slotId={focusInsight}
      surface={insightSurface}
      surfaceKey="retail-health"
    /> : null}
  </div></CoverageProvider>;
}
