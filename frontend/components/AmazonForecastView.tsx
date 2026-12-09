// SPDX-License-Identifier: MIT-0
'use client';
import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore, type FormEvent, type ReactNode } from 'react';
import {
  AMAZON_NO_FORECAST_TEXT,
  AMAZON_READ_FAILED_TEXT,
  amazonNotInTitle,
  fetchAmazonForecastDetail,
  fetchAmazonForecastList,
  fetchAmazonForecastStatus,
  sourceCopy,
  type AmazonForecastDetail,
  type AmazonForecastList,
  type AmazonForecastStatus,
} from '@/lib/amazon-forecast';
import {
  FORECAST_START,
  forecastHistoryState,
  forecastSearch,
  isAsin,
  normalizedAsin,
  readForecastEntry,
  readForecastLink,
  startCopy,
  type FetchResult,
  type ForecastEntry,
} from '@/lib/demand-forecast';
import { AmazonForecastProduct, AmazonFreshnessPill, AmazonPills, AmazonStaleBanner, AmazonWeekControl } from './AmazonForecastProduct';
import { AmazonForecastStart, AmazonTotalsTable } from './AmazonForecastStart';
import { useOpenEntity } from './AppShell';
import { DEMAND_FORECAST_NO_FORECAST_TITLE, type Loaded } from './DemandForecastScope';
import { SearchBox, StartSkeleton } from './DemandForecastStart';
import { DemandForecastView } from './DemandForecastView';
import { PAGE_HEADING_ID } from './Dialog';
import { PageAbsence } from './PageAbsence';
import { ScopeBar } from './ScopeBar';
import { PageError, StateCallout } from './StatePanels';

/**
 * The Demand forecast page's default source, Amazon's forecast from Vendor Central (ADR-165).
 * The opening view, Browse all and a product each have their own URL (`?view=all`, `?asin=`)
 * and history entry, as the Chronos-2 view's do. Every figure is the stored display.
 */

interface Keyed<T> { readonly key: string; readonly loaded: Loaded<T> }
type SearchOutcome =
  | { readonly kind: 'asin' }
  | { readonly kind: 'notin'; readonly asin: string }
  | { readonly kind: 'failed' }
  | { readonly kind: 'link' };

const MIXED_TEXT = 'A newer forecast was published while this page loaded.';

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}
function settle<T>(result: FetchResult<T>): Loaded<T> {
  return result.kind === 'ok' ? { state: 'ready', value: result.value } : { state: 'failed' };
}
/**
 * One GET per key: a result answers only the key it was fetched for, so a newer key reads as
 * loading until its own result lands. `load` is a module-level function, so it never changes.
 */
function useKeyedFetch<A, T>(key: string | null, arg: A, load: (arg: A, signal: AbortSignal) => Promise<FetchResult<T>>): Loaded<T> | null {
  const [result, setResult] = useState<Keyed<T> | null>(null);
  useEffect(() => {
    if (key === null) return undefined;
    const controller = new AbortController();
    load(arg, controller.signal)
      .then((value) => setResult({ key, loaded: settle(value) }))
      .catch((error: unknown) => { if (!isAbort(error)) setResult({ key, loaded: { state: 'failed' } }); });
    return () => controller.abort();
  }, [arg, key, load]);
  if (key === null) return null;
  return result?.key === key ? result.loaded : { state: 'loading' };
}
const loadStatus = (_arg: null, signal: AbortSignal) => fetchAmazonForecastStatus(signal);
const loadPage = (page: number, signal: AbortSignal) => fetchAmazonForecastList(page, signal);
const loadDetail = (asin: string, signal: AbortSignal) => fetchAmazonForecastDetail(asin, signal);
function bootEntry(): { readonly entry: ForecastEntry; readonly invalid: boolean } {
  const link = readForecastLink(window.location.search);
  if (link === 'invalid') return { entry: FORECAST_START, invalid: true };
  const saved = readForecastEntry(window.history.state);
  return { entry: saved !== null && saved.view === link.view && saved.asin === link.asin ? saved : link, invalid: false };
}
function focusHeading(): void {
  window.requestAnimationFrame(() => document.getElementById(PAGE_HEADING_ID)?.focus());
}

export function AmazonForecastView({ onChronosAvailable, sourceControl = null }: {
  readonly onChronosAvailable: (available: boolean) => void;
  /** The page's forecast source switch, shown above the view when the Adlytics model is served. */
  readonly sourceControl?: ReactNode;
}) {
  const [boot] = useState(() => (typeof window === 'undefined' ? null : bootEntry()));
  const [entry, setEntry] = useState<ForecastEntry>(boot?.entry ?? FORECAST_START);
  const [attempt, setAttempt] = useState(0);
  const [statusAttempt, setStatusAttempt] = useState(0);
  const [browsePage, setBrowsePage] = useState(1);
  const [viewWeeks, setViewWeeks] = useState<number | null>(null);
  const [search, setSearch] = useState('');
  const [outcome, setOutcome] = useState<SearchOutcome | null>(boot?.invalid === true ? { kind: 'link' } : null);
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<Keyed<AmazonForecastDetail> | null>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const searchId = useId();
  const outcomeId = `${searchId}-outcome`;

  const status = useKeyedFetch(`${attempt}|${statusAttempt}`, null, loadStatus) ?? { state: 'loading' };
  const start = useKeyedFetch(`${attempt}`, 1, loadPage) ?? { state: 'loading' };
  const browseKey = entry.view === 'all' && browsePage !== 1 ? `${browsePage}|${attempt}` : null;
  const browseLater = useKeyedFetch(browseKey, browsePage, loadPage);
  const detailKey = entry.view === 'product' && entry.asin !== null ? `${entry.asin}|${attempt}` : null;
  const fetchedDetail = useKeyedFetch(found?.key === detailKey ? null : detailKey, entry.asin ?? '', loadDetail);
  const detail: Loaded<AmazonForecastDetail> | null = detailKey === null ? null : found?.key === detailKey ? found.loaded : fetchedDetail;
  const browse = browseLater ?? start;

  const startReady = start.state === 'ready' ? start.value : null;
  const statusReady = status.state === 'ready' ? status.value : null;
  const chronosAvailable = startReady?.chronos_available ?? statusReady?.chronos_available ?? null;
  useEffect(() => { if (chronosAvailable !== null) onChronosAvailable(chronosAvailable); }, [chronosAvailable, onChronosAvailable]);

  useEffect(() => {
    // A link opens its view over a seeded opening-view entry, so closing it never leaves the app;
    // an invalid link is replaced by the bare URL.
    if (boot === null) return;
    const bare = window.location.pathname;
    if (boot.invalid) {
      if (window.location.search !== '') window.history.replaceState(forecastHistoryState(window.history.state, FORECAST_START), '', bare);
      return;
    }
    const current = readForecastEntry(window.history.state);
    if (boot.entry.view === 'start' || (current?.view === boot.entry.view && current.asin === boot.entry.asin)) return;
    window.history.replaceState(forecastHistoryState(window.history.state, FORECAST_START), '', bare);
    window.history.pushState(forecastHistoryState(window.history.state, boot.entry), '', `${bare}${forecastSearch(boot.entry)}`);
  }, [boot]);

  useEffect(() => {
    const onPopState = (event: PopStateEvent) => {
      const link = readForecastLink(window.location.search);
      setEntry(readForecastEntry(event.state) ?? (link === 'invalid' ? FORECAST_START : link));
      focusHeading();
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  const navigate = useCallback((next: ForecastEntry) => {
    window.history.pushState(forecastHistoryState(window.history.state, next), '', `${window.location.pathname}${forecastSearch(next)}`);
    setOutcome((current) => (current?.kind === 'link' ? null : current));
    setEntry(next);
    focusHeading();
  }, []);
  const close = useCallback(() => window.history.back(), []);
  const onTab = useCallback(() => { if (entry.depth > 0) window.history.go(-entry.depth); }, [entry.depth]);
  const retry = useCallback(() => {
    setOutcome(null);
    setFound(null);
    setBrowsePage(1);
    setAttempt((value) => value + 1);
  }, []);
  const retryStatus = useCallback(() => setStatusAttempt((value) => value + 1), []);
  const openProduct = (asin: string, from: 'start' | 'all') => navigate({ view: 'product', asin, from, depth: from === 'all' ? 2 : 1 });

  const onSearch = (event: FormEvent) => {
    event.preventDefault();
    const typed = search.trim();
    if (!isAsin(typed)) {
      setOutcome({ kind: 'asin' });
      return;
    }
    const asin = normalizedAsin(typed);
    setBusy(true);
    setOutcome(null);
    fetchAmazonForecastDetail(asin)
      .then((result) => {
        setBusy(false);
        if (result.kind !== 'ok') setOutcome({ kind: 'failed' });
        else if (result.value.outcome === 'not_in_forecast' || result.value.outcome === 'no_generation') setOutcome({ kind: 'notin', asin });
        else {
          setFound({ key: `${asin}|${attempt}`, loaded: { state: 'ready', value: result.value } });
          openProduct(asin, 'start');
        }
      })
      .catch(() => {
        setBusy(false);
        setOutcome({ kind: 'failed' });
      });
  };

  const weeks = viewWeeks ?? startReady?.default_view_weeks ?? null;
  const outcomeLine = (() => {
    switch (outcome?.kind) {
      case undefined: return null;
      case 'asin': return <p id={outcomeId} className="df-outcome df-error" role="alert">Search finds a product by its ASIN, 10 letters or digits.</p>;
      case 'notin': return <p id={outcomeId} className="df-outcome" role="status">{amazonNotInTitle(outcome.asin)}. Check the ASIN, or pick a product below.</p>;
      case 'failed': return <p id={outcomeId} className="df-outcome" role="status">{AMAZON_READ_FAILED_TEXT}</p>;
      case 'link': return <p id={outcomeId} className="df-outcome" role="status">{startCopy.linkInvalid}</p>;
    }
  })();
  const searchBox = <SearchBox
    busy={busy}
    describedBy={outcomeLine === null ? null : outcomeId}
    id={searchId}
    input={searchInput}
    invalid={outcome?.kind === 'asin'}
    onChange={setSearch}
    onSubmit={onSearch}
    value={search}
  />;

  const generations = new Set<string | null>();
  for (const loaded of [start, browse, status, ...(detail === null ? [] : [detail])]) {
    if (loaded.state === 'ready') generations.add(loaded.value.generation?.generation_id ?? null);
  }
  let body;
  if (generations.size > 1) {
    body = <StateCallout live="alert" title="Demand forecast" actions={<button type="button" className="btn" onClick={retry}>Show the latest forecast</button>}>{MIXED_TEXT}</StateCallout>;
  } else if (start.state === 'failed') {
    body = <PageError message={AMAZON_READ_FAILED_TEXT} onRetry={retry}/>;
  } else if (startReady !== null && (startReady.outcome === 'no_generation' || startReady.generation === null)) {
    body = <PageAbsence title={DEMAND_FORECAST_NO_FORECAST_TITLE} message={AMAZON_NO_FORECAST_TEXT}/>;
  } else if (entry.view === 'product' && entry.asin !== null) {
    body = <ProductRegion
      asin={entry.asin}
      backLabel={entry.from === 'all' ? startCopy.backToAll : startCopy.backToStart}
      detail={detail ?? { state: 'loading' }}
      key={entry.asin}
      onBack={close}
      onRetry={retry}
      onRetryStatus={retryStatus}
      onTab={onTab}
      onViewWeeks={setViewWeeks}
      status={status}
      viewWeeks={weeks}
    />;
  } else if (entry.view === 'all') {
    body = <BrowseAll
      list={browse}
      onBack={close}
      onOpen={(asin) => openProduct(asin, 'all')}
      onPage={setBrowsePage}
      onRetry={retry}
      onRetryStatus={retryStatus}
      onTab={onTab}
      onViewWeeks={setViewWeeks}
      status={status}
      viewWeeks={weeks}
    />;
  } else if (startReady === null || weeks === null) {
    body = <StartSkeleton outcome={outcomeLine} search={searchBox}/>;
  } else {
    body = <>
      <ListScope list={startReady} onRetryStatus={retryStatus} onViewWeeks={setViewWeeks} status={status} viewWeeks={weeks}/>
      <AmazonForecastStart
        list={startReady}
        onBrowse={() => navigate({ view: 'all', asin: null, from: 'start', depth: 1 })}
        onOpen={(asin) => openProduct(asin, 'start')}
        outcome={outcomeLine}
        search={searchBox}
        viewWeeks={weeks}
      />
      <ListMethod list={startReady}/>
    </>;
  }
  return <div className="page demand-forecast">{sourceControl}{body}</div>;
}

function ListScope({ list, onRetryStatus, onViewWeeks, status, viewWeeks }: {
  readonly list: AmazonForecastList;
  readonly onRetryStatus: () => void;
  readonly onViewWeeks: (weeks: number) => void;
  readonly status: Loaded<AmazonForecastStatus>;
  readonly viewWeeks: number;
}) {
  const generation = list.generation;
  if (generation === null) return null;
  return <>
    <ScopeBar
      ariaLabel="Forecast scope"
      control={<AmazonWeekControl views={list.views} viewWeeks={viewWeeks} onViewWeeks={onViewWeeks}/>}
      controlLabel="Weeks"
      freshness={<AmazonFreshnessPill freshness={list.freshness} generation={generation} status={status} onRetryStatus={onRetryStatus}/>}
      label="Forecast"
      pills={<AmazonPills productCount={list.product_count}/>}
      windowText={`${viewWeeks} weeks of Amazon's forecast`}
    />
    {list.freshness.state === 'stale' ? <AmazonStaleBanner freshness={list.freshness}/> : null}
  </>;
}

function BrowseAll({ list, onBack, onOpen, onPage, onRetry, onRetryStatus, onTab, onViewWeeks, status, viewWeeks }: {
  readonly list: Loaded<AmazonForecastList>;
  readonly onBack: () => void;
  readonly onOpen: (asin: string) => void;
  readonly onPage: (page: number) => void;
  readonly onRetry: () => void;
  readonly onRetryStatus: () => void;
  readonly onTab: () => void;
  readonly onViewWeeks: (weeks: number) => void;
  readonly status: Loaded<AmazonForecastStatus>;
  readonly viewWeeks: number | null;
}) {
  useOpenEntity(startCopy.browseTitle, onBack, startCopy.backToStart, onTab);
  if (list.state === 'loading' || viewWeeks === null) return <section className="df-skeleton" aria-busy="true" aria-label="Loading the forecast"><span className="skel h-line"/><span className="skel table"/></section>;
  if (list.state === 'failed') return <PageError message={AMAZON_READ_FAILED_TEXT} onRetry={onRetry}/>;
  const ready = list.value;
  return <>
    <ListScope list={ready} onRetryStatus={onRetryStatus} onViewWeeks={onViewWeeks} status={status} viewWeeks={viewWeeks}/>
    <AmazonTotalsTable
      defaultViewWeeks={ready.default_view_weeks}
      onOpen={onOpen}
      rows={ready.rows}
      title={`Totals, ${viewWeeks} weeks of Amazon's forecast`}
      viewWeeks={viewWeeks}
    />
    {ready.rows.length === 0 ? null : (
      <nav aria-label="Forecast pages" className="df-pager">
        <button type="button" className="btn" disabled={ready.page <= 1} onClick={() => onPage(ready.page - 1)}><span aria-hidden="true">‹ </span>Previous</button>
        <span>Page {ready.page} of {ready.page_count}</span>
        <button type="button" className="btn" disabled={ready.page >= ready.page_count} onClick={() => onPage(ready.page + 1)}>Next<span aria-hidden="true"> ›</span></button>
      </nav>
    )}
    <ListMethod list={ready}/>
  </>;
}

function ProductRegion({ asin, backLabel, detail, onBack, onRetry, onRetryStatus, onTab, onViewWeeks, status, viewWeeks }: {
  readonly asin: string;
  readonly backLabel: string;
  readonly detail: Loaded<AmazonForecastDetail>;
  readonly onBack: () => void;
  readonly onRetry: () => void;
  readonly onRetryStatus: () => void;
  readonly onTab: () => void;
  readonly onViewWeeks: (weeks: number) => void;
  readonly status: Loaded<AmazonForecastStatus>;
  readonly viewWeeks: number | null;
}) {
  const shown = detail.state === 'ready' ? detail.value : null;
  const name = shown === null ? asin : shown.product === null ? null : shown.product.title ?? 'Untitled product';
  useOpenEntity(name, onBack, backLabel, onTab);
  if (detail.state === 'failed') return <PageError message={AMAZON_READ_FAILED_TEXT} onRetry={onRetry}/>;
  if (shown === null) {
    return <section className="df-skeleton" aria-busy="true" aria-label="Loading the product forecast"><span className="skel h-chart"/><span className="skel table"/></section>;
  }
  return <AmazonForecastProduct
    detail={shown}
    onBack={onBack}
    onRetryStatus={onRetryStatus}
    onViewWeeks={onViewWeeks}
    status={status}
    viewWeeks={viewWeeks ?? shown.default_view_weeks}
  />;
}

function ListMethod({ list }: { readonly list: AmazonForecastList }) {
  return <details className="df-method">
    <summary>About Amazon&apos;s forecast</summary>
    <p>Amazon publishes this forecast in Vendor Central for products you manufacture. It forecasts customer demand on Amazon (1P sell-through), week by week, as a mean and P70, P80 and P90 percentiles. Open a product for its sell-in estimate.</p>
    {list.withheld_count === 0 ? null : <p>{list.withheld_count === 1 ? "1 product in Amazon's forecast isn't shown because its forecast failed a check." : `${list.withheld_count} products in Amazon's forecast aren't shown because their forecasts failed a check.`}</p>}
  </details>;
}

// --- Source --------------------------------------------------------------------------------

type Source = 'amazon' | 'chronos';
const SOURCE_KEY = 'adlytics.forecast-source';

function storedSource(): Source {
  try {
    return window.localStorage.getItem(SOURCE_KEY) === 'chronos' ? 'chronos' : 'amazon';
  } catch {
    return 'amazon';
  }
}
/** The kept choice changes in another tab only through the `storage` event. */
function subscribeStorage(onChange: () => void): () => void {
  window.addEventListener('storage', onChange);
  return () => window.removeEventListener('storage', onChange);
}
function storeSource(source: Source): void {
  try {
    window.localStorage.setItem(SOURCE_KEY, source);
  } catch {
    // A blocked store keeps the choice for this page only.
  }
}

/**
 * The Demand forecast page (ADR-165): Amazon's forecast by default. The source control appears
 * only when the deployment serves the Adlytics model (`chronos_available`); the choice is kept in
 * this browser and falls back to Amazon's forecast when the model isn't served.
 */
export function DemandForecastSources() {
  // Null while the static export hydrates, so the first render matches the prerendered skeleton.
  const stored = useSyncExternalStore(subscribeStorage, storedSource, () => null);
  const [chosen, setChosen] = useState<Source | null>(null);
  const source = chosen ?? stored;
  const [chronos, setChronos] = useState<boolean | null>(null);
  useEffect(() => {
    if (source !== 'chronos' || chronos !== null) return undefined;
    const controller = new AbortController();
    fetchAmazonForecastStatus(controller.signal)
      .then((result) => setChronos(result.kind === 'ok' && result.value.chronos_available))
      .catch((error: unknown) => { if (!isAbort(error)) setChronos(false); });
    return () => controller.abort();
  }, [chronos, source]);
  const onChronosAvailable = useCallback((available: boolean) => setChronos(available), []);
  const choose = (next: Source) => {
    if (next === source) return;
    storeSource(next);
    window.history.replaceState(forecastHistoryState(window.history.state, FORECAST_START), '', window.location.pathname);
    setChosen(next);
  };
  const shown: Source | null = source === 'chronos' ? (chronos === null ? null : chronos ? 'chronos' : 'amazon') : source;
  if (shown === null) {
    return <div className="page demand-forecast"><section className="df-skeleton" aria-busy="true" aria-label="Loading the forecast"><span className="skel h-line"/><span className="skel table"/></section></div>;
  }
  const control = chronos === true ? (
    <div className="df-sources">
      <span className="df-sources-label" id="df-source-label">{sourceCopy.control}</span>
      <div className="seg" role="group" aria-labelledby="df-source-label">
        <button type="button" aria-pressed={shown === 'amazon'} onClick={() => choose('amazon')}>{sourceCopy.amazon}</button>
        <button type="button" aria-pressed={shown === 'chronos'} onClick={() => choose('chronos')}>{sourceCopy.chronos}</button>
      </div>
    </div>
  ) : null;
  return shown === 'chronos'
    ? <DemandForecastView key="chronos" sourceControl={control}/>
    : <AmazonForecastView key="amazon" onChronosAvailable={onChronosAvailable} sourceControl={control}/>;
}
