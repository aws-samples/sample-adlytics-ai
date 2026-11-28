// SPDX-License-Identifier: MIT-0
'use client';
/**
 * Overview › Growth check (ADR-151, `docs/ui/overview/README.md`): one screen over the served
 * 7-day Scorecard, Retail health, New customers and Campaigns presentations. Each band reads one
 * source and shows that source's own absence when it isn't served, so no band waits on another.
 * Every figure is the served value its drill-down tab shows; nothing here adds or recomputes one.
 */
import { useId, type ReactNode } from 'react';

import { SCOPE_CURRENT_PERIOD, scopeWindowText, type ScopeParts } from './ScopeBar';
import { AnswerSentence } from './AnswerSentence';
import { ChangeChip, numberText, SeriesChart, type ChartValue } from './ChartPrimitives';
import { CoverageProvider, TileAbsence, TileChange } from './Coverage';
import { useVisibleTabs } from './NextStepContext';
import { CAMPAIGN_ABSENCE_TITLE } from './CampaignRouteAdapter';
import {
  RETAIL_HEALTH_ABSENCE_TITLE,
  RETAIL_HEALTH_EMPTY_TEXT,
  RETAIL_HEALTH_INSUFFICIENT_TEXT,
} from './RetailHealthRouteAdapter';
import { trendSeries } from './RetailHealthView';
import { retailHeadline, retailHeadlineExact, retailMetricLabel } from './RetailTiles';
import { ScorecardTile } from './ScorecardView';
import { EvenGrid } from './EvenGrid';
import { StatTile } from './StatTile';
import { DataTable, DtBody, DtCell, DtColumn, DtHead, DtRow, DtRowHeader } from './DataTable';
import { Icon } from './Icon';
import { INSIGHT_TAG_LABELS } from '@/lib/glossary';
import { formatCurrency, formatIsoDate } from '@/lib/exact-format';
import { windowText } from '@/lib/answer';
import { bandWindowText, overviewAnswer, overviewCard, OVERVIEW_PRESET, sourceIssueText, throughLines, type OverviewSource } from '@/lib/overview';
import type {
  CampaignParentPresentation,
  NewCustomersPresentation,
  RetailHealthPresentation,
  ScorecardPresentation,
} from '@/lib/presentation-v2';
import type { NewCustomersFigure } from '@/lib/new-customers';
import type { RetailHealthArtifact } from '@/lib/retail-health';
import type { NetworkScorecardArtifact } from '@/lib/scorecard';

/** The four served sources, each settled on its own (plan 2.2). */
export interface OverviewSources {
  readonly campaigns: OverviewSource<CampaignParentPresentation>;
  readonly newCustomers: OverviewSource<NewCustomersPresentation>;
  readonly retail: OverviewSource<RetailHealthPresentation>;
  readonly scorecard: OverviewSource<ScorecardPresentation>;
}

export { sourceIssueText } from '@/lib/overview';

/** ABS-OV-2: a served Campaigns body with no portfolio trend. */
export const OVERVIEW_NO_SPEND_TREND = 'This window has no daily ad spend to draw.';

/** A band's absence: the source's served or catalog words, and the tab that owns it. */
function BandAbsence({ children, link }: { readonly children: ReactNode; readonly link: ReactNode }) {
  return <div className="insight quiet ov-absence" role="status"><p>{children}</p>{link}</div>;
}

/** A source still loading keeps its band's skeleton, busy on its own (design §5.11). */
function PendingTile() {
  return <div className="tile static" aria-busy="true"><span className="skel h-label" aria-hidden="true" /><span className="skel h-value" aria-hidden="true" /><span className="skel h-line short" aria-hidden="true" /></div>;
}

function PendingLines() {
  return <div className="ov-pending" aria-hidden="true"><span className="skel h-line" /><span className="skel h-line short" /></div>;
}

/** A link to a tab this session's manifest lists, with an optional query; never a dead link. */
function TabLink({ children, query = '', tabId }: { readonly children: ReactNode; readonly query?: string; readonly tabId: string }) {
  const tab = useVisibleTabs().find((candidate) => candidate.tab_id === tabId);
  return tab === undefined ? null : <a className="ov-link" href={`${tab.route}${query}`}>{children}</a>;
}

/** The served 7-day query the Overview's links carry, so each drill-down shows the same window. */
const PRESET_QUERY = `?preset=${OVERVIEW_PRESET}`;

type ServedScorecard = Extract<ScorecardPresentation, { readonly kind: 'parent' }>;

function scorecardBody(source: OverviewSource<ScorecardPresentation>): NetworkScorecardArtifact | null {
  return source.kind === 'served' && source.presentation.kind === 'parent' && source.presentation.artifact.outcome === 'complete'
    ? source.presentation.artifact
    : null;
}

function retailBody(source: OverviewSource<RetailHealthPresentation>): RetailHealthArtifact | null {
  return source.kind === 'served' && source.presentation.kind === 'parent' && source.presentation.artifact.outcome === 'complete'
    ? source.presentation.artifact
    : null;
}

/** Why the Scorecard band is empty: the served window message, the served outcome, or ABS-OV-1. */
function scorecardAbsence(source: Exclude<OverviewSource<ScorecardPresentation>, { readonly kind: 'pending' }>): string {
  if (source.kind === 'rejected') return sourceIssueText('the Scorecard');
  const presentation = source.presentation;
  if (presentation.kind === 'window_unavailable') return presentation.message;
  return presentation.artifact.outcome_text ?? presentation.artifact.not_available_text;
}

function retailAbsence(source: Exclude<OverviewSource<RetailHealthPresentation>, { readonly kind: 'pending' }>): string {
  if (source.kind === 'rejected') return sourceIssueText('Retail health');
  const presentation: RetailHealthPresentation = source.presentation;
  if (presentation.kind === 'window_unavailable') return `${RETAIL_HEALTH_ABSENCE_TITLE}.`;
  return presentation.artifact.outcome === 'empty' ? RETAIL_HEALTH_EMPTY_TEXT : RETAIL_HEALTH_INSUFFICIENT_TEXT;
}

/** The window the page label names: the served Scorecard window, or none without its body. */
type LabelledWindow = NetworkScorecardArtifact['period'] | null;

/**
 * The shipped-revenue tile: the served total, its prior under the prior window, its change. Its
 * own served window is named when the page label's window isn't the same days.
 */
function RetailRevenueTile({ artifact, labelled }: { readonly artifact: RetailHealthArtifact; readonly labelled: LabelledWindow }) {
  const revenue = artifact.totals.find((entry) => entry.metric === 'retail_revenue_shipped');
  const label = retailMetricLabel('retail_revenue_shipped');
  const own = bandWindowText(artifact.period, labelled);
  // A complete body always serves shipped revenue (it is never a declared absence).
  if (revenue === undefined) return null;
  return <StatTile
    basis="Vendor Central · shipped revenue"
    change={<TileChange change={revenue.change} slot="retail_revenue_shipped" />}
    comparison={<>
      {own === null ? null : <><span data-slot="ov-tile-retail-window">{own}</span>{' · '}</>}
      Prior: {retailHeadline('retail_revenue_shipped', revenue.prior)}
    </>}
    exact={retailHeadlineExact('retail_revenue_shipped', revenue.current)}
    label={label}
    slot="ov-tile-retail"
    value={retailHeadline('retail_revenue_shipped', revenue.current)}
  >
    <TileAbsence figure={label} slot="retail_revenue_shipped" />
  </StatTile>;
}

function Tiles({ retail, scorecard }: { readonly retail: OverviewSources['retail']; readonly scorecard: OverviewSources['scorecard'] }) {
  const sc = scorecardBody(scorecard);
  const card = sc === null ? null : overviewCard(sc);
  const rh = retailBody(retail);
  const model = card?.headline.models.find((entry) => entry.model === card.headline.default_model) ?? null;
  const tacos = sc === null || card === null ? null : sc.tacos.find((row) => row.card_id === card.card_id) ?? null;
  return <EvenGrid kind="tiles" className="ov-tiles">
    {scorecard.kind === 'pending' ? [0, 1, 2].map((item) => <PendingTile key={item} />) : sc === null || card === null
      ? <BandAbsence link={<TabLink tabId="scorecard" query={PRESET_QUERY}>Open Scorecard ›</TabLink>}>{sc === null ? scorecardAbsence(scorecard) : sc.scope_text}</BandAbsence>
      : <CoverageProvider status={sc.evidence_status} subject="Scorecard">
        <ScorecardTile figure={card.spend} notAvailable={sc.not_available_text} slot={`spend:${card.card_id}`} />
        {model === null ? null : <ScorecardTile figure={model.figure} notAvailable={sc.not_available_text} slot={`headline:${card.card_id}`} />}
      </CoverageProvider>}
    {retail.kind === 'pending' ? <PendingTile /> : rh === null
      ? <BandAbsence link={<TabLink tabId="retail-health">Open Retail health ›</TabLink>}>{retailAbsence(retail)}</BandAbsence>
      : <CoverageProvider status={rh.evidence_status} subject="Retail health"><RetailRevenueTile artifact={rh} labelled={sc?.period ?? null} /></CoverageProvider>}
    {sc === null || tacos === null ? null : <CoverageProvider status={sc.evidence_status} subject="Scorecard">
      <ScorecardTile figure={tacos.figure} notAvailable={sc.not_available_text} slot={tacos.coverage_slot} />
    </CoverageProvider>}
  </EvenGrid>;
}

/**
 * Design §5.6 and §6.1: a chart's "Show exact values", one row a served date, each cell the served value
 * at its exact scale. Nothing is totalled or rounded here.
 */
function ExactValues({ columns, currencyCode, dates, series, title }: {
  readonly columns: readonly string[];
  readonly currencyCode: string | null;
  readonly dates: readonly string[];
  readonly series: readonly (readonly ChartValue[])[];
  readonly title: string;
}) {
  return <details className="exact">
    <summary>Show exact values</summary>
    <div className="scroll" tabIndex={0}>
      <table>
        <caption className="sr-only">{title}, exact values</caption>
        <thead><tr><th scope="col">Date</th>{columns.map((column, index) => <th scope="col" key={index}>{column}</th>)}</tr></thead>
        <tbody>{dates.map((date, index) => <tr key={date}>
          <th scope="row">{formatIsoDate(date)}</th>
          {series.map((values, column) => {
            const value = values[index];
            return <td key={column}>{value === null || value === undefined || value === '' ? '—' : numberText(value, 'currency', currencyCode)}</td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
  </details>;
}
function SpendChart({ source }: { readonly source: OverviewSources['campaigns'] }) {
  const headingId = useId();
  const served = source.kind === 'served' && source.presentation.kind === 'parent' ? source.presentation.artifact : null;
  const trend = served?.trend ?? null;
  return <section className="panel ov-chart" aria-labelledby={headingId} data-slot="ov-chart-spend" aria-busy={source.kind === 'pending' ? true : undefined}>
    <h3 id={headingId}>Daily ad spend</h3>
    {source.kind === 'pending' ? <span className="skel h-chart" aria-hidden="true" /> : trend === null
      ? <p className="small dim">{source.kind === 'rejected'
        ? sourceIssueText('Campaigns')
        : served === null ? `${CAMPAIGN_ABSENCE_TITLE}.` : OVERVIEW_NO_SPEND_TREND}</p>
      : <>
        <p className="footnote">{windowText(trend.period)} · all channels</p>
        <SeriesChart
          ariaLabel="Daily ad spend, all channels"
          currencyCode={trend.units.spend.currency_code}
          current={trend.points.map((point) => point.spend)}
          dates={trend.points.map((point) => point.date)}
          kind="currency"
          zeroBased
        />
        <ExactValues
          columns={[windowText(trend.period)]}
          currencyCode={trend.units.spend.currency_code}
          dates={trend.points.map((point) => point.date)}
          series={[trend.points.map((point) => point.spend)]}
          title="Daily ad spend"
        />
      </>}
  </section>;
}

function RetailChart({ source }: { readonly source: OverviewSources['retail'] }) {
  const headingId = useId();
  const rh = retailBody(source);
  return <section className="panel ov-chart" aria-labelledby={headingId} data-slot="ov-chart-retail" aria-busy={source.kind === 'pending' ? true : undefined}>
    <h3 id={headingId}>Daily shipped sales</h3>
    {source.kind === 'pending' ? <span className="skel h-chart" aria-hidden="true" /> : rh === null || rh.trend.length === 0
      ? <p className="small dim">{retailAbsence(source)}</p>
      : <>
        <p className="footnote">{windowText(rh.period)} · prior {windowText(rh.prior_period)} dashed</p>
        <SeriesChart
          ariaLabel="Daily shipped sales, with the prior window"
          currencyCode={rh.trend[0]?.current[0]?.units.currency_code ?? null}
          current={trendSeries(rh, 'retail_revenue_shipped', 'current')}
          dates={rh.trend.map((point) => point.date)}
          kind="currency"
          prior={trendSeries(rh, 'retail_revenue_shipped', 'prior')}
          zeroBased
        />
        <ExactValues
          columns={[windowText(rh.period), `Prior ${windowText(rh.prior_period)}`]}
          currencyCode={rh.trend[0]?.current[0]?.units.currency_code ?? null}
          dates={rh.trend.map((point) => point.date)}
          series={[trendSeries(rh, 'retail_revenue_shipped', 'current'), trendSeries(rh, 'retail_revenue_shipped', 'prior')]}
          title="Daily shipped sales"
        />
      </>}
  </section>;
}

/** A band's own served window as a footnote, as the charts name theirs, when the label differs. */
function OwnWindow({ labelled, period, slot }: { readonly labelled: LabelledWindow; readonly period: NetworkScorecardArtifact['period']; readonly slot: string }) {
  const own = bandWindowText(period, labelled);
  return own === null ? null : <p className="footnote" data-slot={slot}>{own}</p>;
}

/** "16.62 USD" from the served cost per first-time purchase, or its served absence. */
export function costText(cost: NewCustomersFigure, notAvailable: string): string {
  if (cost.display_value !== null && cost.currency_code !== null) return formatCurrency(cost.display_value, cost.currency_code);
  return cost.absence?.text ?? notAvailable;
}
/** The New customers table's browser-owned column names (design §6.1). */
export const OVERVIEW_NTB_COLUMNS = { channel: 'Channel', cost: 'Cost per first-time purchase', share: 'First-time buyer share' } as const;

function NewCustomersBand({ labelled, source }: { readonly labelled: LabelledWindow; readonly source: OverviewSources['newCustomers'] }) {
  const headingId = useId();
  const served = source.kind === 'served' && source.presentation.kind === 'parent' ? source.presentation.artifact : null;
  const market = served !== null && served.outcome === 'complete' && served.markets.length === 1 ? served.markets[0] ?? null : null;
  let absence: string | null = null;
  if (source.kind === 'pending') absence = null;
  else if (source.kind === 'rejected') absence = sourceIssueText('New customers');
  else if (source.presentation.kind === 'window_unavailable') absence = source.presentation.message;
  else if (market === null) absence = source.presentation.artifact.outcome_text ?? source.presentation.artifact.scope_text;
  return <section className="card section ov-ntb-card" aria-labelledby={headingId} aria-busy={source.kind === 'pending' ? true : undefined}>
    <h2 id={headingId}>New customers by channel</h2>
    {source.kind === 'pending' ? <PendingLines /> : market === null
      ? <p className="small dim" role="status">{absence}</p>
      : <>
        {served === null ? null : <OwnWindow period={served.period} labelled={labelled} slot="ov-ntb-window" />}
        <DataTable
          captionHidden
          className="ov-ntb"
          title="First-time buyer share and cost per channel"
        >
          <DtHead><DtRow>
            <DtColumn>{OVERVIEW_NTB_COLUMNS.channel}</DtColumn>
            <DtColumn className="num">{OVERVIEW_NTB_COLUMNS.share}</DtColumn>
            <DtColumn className="num">{OVERVIEW_NTB_COLUMNS.cost}</DtColumn>
          </DtRow></DtHead>
          <DtBody>{market.new_to_brand.rows.map((row, index) => <DtRow key={row.ad_product_key} data-slot={`ov-ntb-${row.ad_product_key}`}>
            <DtRowHeader><span className={`ch-dot d${(index % 5) + 1}`} aria-hidden="true" />{row.ad_product_label}</DtRowHeader>
            <DtCell className="num" label={OVERVIEW_NTB_COLUMNS.share}>
              <span className="cell2">
                <strong className="num">{row.ntb_revenue_share.display_text ?? row.ntb_revenue_share.absence?.text ?? served?.page_text.not_available_text}</strong>
                {row.ntb_revenue_share_change.change === null ? null : <ChangeChip change={row.ntb_revenue_share_change.change} />}
              </span>
            </DtCell>
            <DtCell className="num" label={OVERVIEW_NTB_COLUMNS.cost} data-slot={`ov-ntb-${row.ad_product_key}-cost`}>{costText(row.cost_per_ntb_purchase, served?.page_text.not_available_text ?? '')}</DtCell>
          </DtRow>)}</DtBody>
        </DataTable>
        <p className="small dim">Share of ad-credited sales from first-time buyers ({market.new_to_brand.share_basis}). Not added across channels.</p>
      </>}
    <p className="ov-links">
      <TabLink tabId="new-customers" query={PRESET_QUERY}>See new customers ›</TabLink>
      <TabLink tabId="scorecard" query={PRESET_QUERY}>See each channel ›</TabLink>
    </p>
  </section>;
}

function WhatChanged({ retail, scorecard }: { readonly retail: OverviewSources['retail']; readonly scorecard: OverviewSources['scorecard'] }) {
  const headingId = useId();
  const sc = scorecardBody(scorecard);
  const rh = retailBody(retail);
  // Served findings only, in served order: up to two Scorecard cards and the retail movers card.
  // T2L-4: one card per source, as the mockup draws it: the Scorecard's first served finding.
  const cards = (sc?.insight_cards ?? []).slice(0, 1);
  const movers = rh?.insights.find((slot) => slot.id === 'retail-movers' && slot.state === 'filled') ?? null;
  const pending = scorecard.kind === 'pending' || retail.kind === 'pending';
  if (cards.length === 0 && movers === null && !pending) return null;
  // F-17: the cards sit on the page grid under an h2, with no card around them; each carries its
  // sentence-case badge (design §5.14): a Scorecard finding is a ranked fact.
  return <section className="section" aria-labelledby={headingId} aria-busy={pending ? true : undefined}>
    <h2 id={headingId}>What changed</h2>
    {cards.length === 0 && movers === null ? <PendingLines /> : null}
    <EvenGrid kind="cards" className="insights">
      {cards.map((card) => <article key={`${card.finding_id}:${card.channel}`} className="narr-card fact" data-slot="ov-changed">
        <div className="purpose"><h3>{card.kind_label} · Scorecard</h3><span className="tag observed">{INSIGHT_TAG_LABELS.observed}</span></div>
        <p>{card.headline}</p>
        <TabLink tabId="scorecard" query={PRESET_QUERY}>Open Scorecard ›</TabLink>
      </article>)}
      {movers === null ? null : <article className={movers.output_class === 'observed' ? 'narr-card fact' : 'narr-card reading'} data-slot="ov-changed">
        <div className="purpose"><h3>Largest product changes · Retail health</h3><span className={`tag ${movers.output_class}`}>{INSIGHT_TAG_LABELS[movers.output_class]}</span></div>
        <p>{movers.text}</p>
        <TabLink tabId="retail-health">Open Retail health ›</TabLink>
      </article>}
    </EvenGrid>
  </section>;
}

/** "Look next" (design §6.1): link cards to the tabs this session lists, each under its question. */
const LOOK_NEXT: readonly { readonly tabId: string; readonly title: string }[] = [
  { tabId: 'reach', title: 'Who your ads reached' },
  { tabId: 'retention', title: 'Do new customers come back?' },
  { tabId: 'demand-forecast', title: 'What demand to plan for' },
];
function LookNext() {
  const headingId = useId();
  const tabs = useVisibleTabs();
  const shown = LOOK_NEXT.flatMap((entry) => {
    const tab = tabs.find((candidate) => candidate.tab_id === entry.tabId);
    return tab === undefined ? [] : [{ ...entry, route: tab.route, question: tab.question ?? tab.description }];
  });
  if (shown.length === 0) return null;
  return <nav className="section ov-pointers" aria-labelledby={headingId}>
    <h2 id={headingId}>Look next</h2>
    <EvenGrid kind="cards" className="links">
      {shown.map((entry) => <a className="lcard" href={entry.route} key={entry.tabId}>
        <span className="lcard-t"><strong>{entry.title}</strong>{entry.question === null ? null : <span className="lcard-s">{entry.question}</span>}</span>
        <Icon name="open" />
      </a>)}
    </EvenGrid>
  </nav>;
}
function Trust({ sources }: { readonly sources: OverviewSources }) {
  const headingId = useId();
  const sc = sources.scorecard.kind === 'served' && sources.scorecard.presentation.kind === 'parent' ? sources.scorecard.presentation : null;
  const rh = sources.retail.kind === 'served' && sources.retail.presentation.kind === 'parent' ? sources.retail.presentation : null;
  const nc = sources.newCustomers.kind === 'served' && sources.newCustomers.presentation.kind === 'parent' ? sources.newCustomers.presentation : null;
  const cp = sources.campaigns.kind === 'served' && sources.campaigns.presentation.kind === 'parent' ? sources.campaigns.presentation : null;
  // Each source's own served window end; sources that end on the same day share one line.
  const lines = throughLines([
    ...(sc === null ? [] : [{ end: sc.artifact.period.end, name: 'ad' }]),
    ...(cp === null ? [] : [{ end: cp.artifact.period.end, name: 'campaign' }]),
    ...(rh === null ? [] : [{ end: rh.artifact.period.end, name: 'retail' }]),
    ...(nc === null ? [] : [{ end: nc.artifact.period.end, name: 'new-customer' }]),
  ]);
  const reconciliation = rh?.artifact.reconciliation ?? null;
  const boundary = [...(sc?.artifact.boundary ?? []), ...(rh === null ? [] : [rh.artifact.boundary])];
  const pending = Object.values(sources).some((source) => source.kind === 'pending');
  return <section className="card section" aria-labelledby={headingId} aria-busy={pending ? true : undefined}>
    <h2 id={headingId}>Can you rely on these?</h2>
    <ul className="ov-trust">
      {reconciliation === null ? null : <li className={reconciliation.outcome === 'reconciled' ? 'ok' : undefined} data-slot="ov-trust-reconciled">{reconciliation.outcome === 'reconciled'
        ? `Retail matches Vendor Central totals · loaded ${formatIsoDate(reconciliation.as_of)}`
        : `Retail totals differ from reported · loaded ${formatIsoDate(reconciliation.as_of)}`}</li>}
      {lines.map((line) => <li key={line.end} className="ok" data-slot="ov-trust-through">{capitalised(listed(line.names))} data through {formatIsoDate(line.end)}</li>)}
    </ul>
    {boundary.length === 0 ? null : <details className="about">
      <summary>About these figures</summary>
      <div className="body">{boundary.map((line) => <p key={line}>{line}</p>)}</div>
    </details>}
  </section>;
}

function listed(names: readonly string[]): string {
  if (names.length < 2) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

/** The served basis of the Scorecard headline's default model, or null without one card. */
function headlineBasis(sc: NetworkScorecardArtifact | null): string | null {
  const card = sc === null ? null : overviewCard(sc);
  if (card === null) return null;
  return card.headline.models.find((model) => model.model === card.headline.default_model)?.figure.basis ?? null;
}

function capitalised(text: string): string {
  return text.length === 0 ? text : `${text[0]?.toUpperCase()}${text.slice(1)}`;
}

export function OverviewView({ sources }: { readonly sources: OverviewSources }) {
  const answerHeadingId = useId();
  const sc = scorecardBody(sources.scorecard);
  const rh = retailBody(sources.retail);
  // The answer names the Scorecard and Retail health figures, so it waits for both to settle.
  const answerPending = sources.scorecard.kind === 'pending' || sources.retail.kind === 'pending';
  return <div className="scorecard overview">
    {/* UI refresh 3.8: the tab's question leads the page from navigation, so the band doesn't repeat it.
        F-17: the answer, tiles and charts sit on the page grid, with no card around them. */}
    <section className="section ov-answer" aria-labelledby={answerHeadingId}>
      {/* F-21: the band's charts are card titles (h3) under a section title (h2), visually hidden
          because the tab's question already leads the page. */}
      <h2 className="sr-only" id={answerHeadingId}>Answer</h2>
      {answerPending ? <div aria-busy="true"><PendingLines /></div> : <AnswerSentence answer={overviewAnswer(sc, rh)} />}
      {/* Readout A.1 ov-basis: the headline return's served basis, under the answer. */}
      {headlineBasis(sc) === null ? null : <p className="answer-basis" data-slot="ov-basis">{headlineBasis(sc)}</p>}
      <Tiles retail={sources.retail} scorecard={sources.scorecard} />
      <div className="ov-charts">
        <SpendChart source={sources.campaigns} />
        <RetailChart source={sources.retail} />
      </div>
      {sc === null || rh === null ? null : <p className="small dim">Ad days are UTC and retail days are Pacific, so compare the shape, not single days.</p>}
    </section>
    <NewCustomersBand labelled={sc?.period ?? null} source={sources.newCustomers} />
    <WhatChanged retail={sources.retail} scorecard={sources.scorecard} />
    <LookNext />
    <Trust sources={sources} />
  </div>;
}

/** The scope bar's fixed window: the Scorecard's served window and prior (R2-3), or none. */
export function overviewScope(scorecard: ServedScorecard | null): ScopeParts | null {
  if (scorecard === null) return null;
  return { label: SCOPE_CURRENT_PERIOD, windowText: scopeWindowText(scorecard.artifact.period, scorecard.artifact.prior_period) };
}

export function OverviewSkeleton() {
  return <div role="status" aria-label="Loading Growth check">
    <div className="section" aria-hidden="true">
      <span className="skel h-label" />
      <EvenGrid kind="tiles">{[0, 1, 2, 3].map((item) => <div className="tile static" key={item}><span className="skel h-label" /><span className="skel h-value" /></div>)}</EvenGrid>
      <div className="panel"><span className="skel h-label" /><span className="skel h-chart" /></div>
    </div>
    <p className="loading-note"><span className="spin" aria-hidden="true" />Loading Growth check…</p>
  </div>;
}
