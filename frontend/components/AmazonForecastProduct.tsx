// SPDX-License-Identifier: MIT-0
'use client';
import { useState } from 'react';
import { formatIsoDate, formatIsoDateRange, formatIsoInstantShort } from '@/lib/exact-format';
import {
  accuracyCopy,
  AMAZON_NOT_IN_TEXT,
  amazonAskQuestions,
  amazonFreshnessCopy,
  amazonFreshPill,
  amazonNotInTitle,
  amazonWindowText,
  bandCopy,
  bands,
  bandSumCopy,
  inputText,
  productWithheldCopy,
  sellInBandSumText,
  sellInCopy,
  sellInFor,
  sellInInputCopy,
  sellInInputKeys,
  sellInWithheldCopy,
  sourceCopy,
  streamCopy,
  streamInfo,
  units,
  type AmazonForecastDetail,
  type AmazonForecastStatus,
  type AmazonFreshness,
  type AmazonGeneration,
  type AmazonProduct,
  type SellInBand,
  type Stream,
} from '@/lib/amazon-forecast';
import { ForecastBandChart } from './ChartPrimitives';
import { seedAssistantQuestion } from './ChatPanel';
import { DataTable, DtBody, DtCell, DtColumn, DtHead, DtRow, DtRowHeader } from './DataTable';
import type { Loaded } from './DemandForecastScope';
import { InfoTip } from './InfoTip';
import { ScopeBar } from './ScopeBar';
import { StateCallout } from './StatePanels';

/**
 * Amazon's forecast for one product (ADR-165): the scope bar, a chart of the mean with its P70 to
 * P90 envelope, the weekly and total tables with every band, and the 1P sell-in panel. Every
 * figure is the stored display and carries its stream; nothing here computes a figure.
 */

/** A figure's stream as a chip, with what that stream measures in its pop-up (D5). */
export function StreamChip({ stream }: { readonly stream: Stream }) {
  return <span className="df-stream">
    <span className="pill">{streamCopy[stream]}</span>
    <InfoTip title={streamCopy[stream]} label={`About ${streamCopy[stream]}`}>{streamInfo[stream]}</InfoTip>
  </span>;
}

/** The source and accuracy pills every Amazon view shows (D5, R2). */
export function AmazonPills({ productCount }: { readonly productCount: number | null }) {
  return <>
    {productCount === null ? null : <span className="pill">{productCount === 1 ? '1 product' : `${productCount} products`}</span>}
    <span className="pill">{sourceCopy.amazon}</span>
    <span className="df-fresh">
      <span className="pill pending">{accuracyCopy.pill}</span>
      <InfoTip title={accuracyCopy.title} label={accuracyCopy.title}>{accuracyCopy.text}</InfoTip>
    </span>
  </>;
}

/** The freshness pill and its pop-up: when Amazon's data was retrieved and the next check. */
export function AmazonFreshnessPill({ freshness, generation, onRetryStatus, status }: {
  readonly freshness: AmazonFreshness;
  readonly generation: AmazonGeneration;
  readonly onRetryStatus: () => void;
  readonly status: Loaded<AmazonForecastStatus>;
}) {
  if (freshness.state === 'unavailable') return null;
  const sourcing = generation.sourcing_snapshot;
  const next = status.state === 'ready' ? status.value.next_check_at : null;
  return <span className="df-fresh">
    <span className={freshness.state === 'fresh' ? 'pill good' : 'pill warn'}>{amazonFreshPill(freshness.state, generation.forecast_snapshot.observed_day)}</span>
    <InfoTip title="About this forecast" label="About this forecast">
      <span className="line">Amazon&apos;s forecast was retrieved from Vendor Central on {formatIsoDate(generation.forecast_snapshot.observed_day)} and published here {formatIsoInstantShort(generation.published_at)}.</span>
      {sourcing === null ? null : <span className="line">Sourcing and inventory were retrieved on {formatIsoDate(sourcing.observed_day)}.</span>}
      {status.state === 'loading' ? <span className="skel h-line" aria-hidden="true"/> : null}
      {status.state === 'failed' ? (
        <span className="line">
          The update schedule can&apos;t be loaded right now.{' '}
          <button type="button" className="btn link" onClick={onRetryStatus}>Try again</button>
        </span>
      ) : null}
      {next === null ? null : <span className="line">The next check for a new weekly forecast is {formatIsoInstantShort(next)}.</span>}
      <span className="line">It counts as out of date once Amazon&apos;s newest forecast is more than {freshness.stale_after_days} days old.</span>
    </InfoTip>
  </span>;
}

/** The week control: the views the generation serves. */
export function AmazonWeekControl({ onViewWeeks, viewWeeks, views }: {
  readonly onViewWeeks: (weeks: number) => void;
  readonly viewWeeks: number;
  readonly views: readonly number[];
}) {
  return <div className="df-weeks">
    <div className="seg" role="group" aria-label="Weeks to show">
      {views.map((view) => <button key={view} type="button" aria-pressed={view === viewWeeks} onClick={() => onViewWeeks(view)}>{view} weeks</button>)}
    </div>
  </div>;
}

/** The out-of-date banner: one line per served cause. */
export function AmazonStaleBanner({ freshness }: { readonly freshness: AmazonFreshness }) {
  return <StateCallout tone="warn" title="This forecast is out of date">
    {freshness.causes.map((cause) => <span className="df-line" data-cause={cause} key={cause}>{amazonFreshnessCopy[cause]}</span>)}
  </StateCallout>;
}

export function AmazonForecastProduct({ detail, onBack, onRetryStatus, onViewWeeks, status, viewWeeks }: {
  readonly detail: AmazonForecastDetail;
  readonly onBack: () => void;
  readonly onRetryStatus: () => void;
  readonly onViewWeeks: (weeks: number) => void;
  readonly status: Loaded<AmazonForecastStatus>;
  readonly viewWeeks: number;
}) {
  const [band, setBand] = useState<SellInBand>(detail.default_band);
  const back = <button type="button" className="btn" onClick={onBack}>Back to Demand forecast</button>;
  if (detail.outcome === 'not_in_forecast' || detail.outcome === 'no_generation') {
    return <StateCallout title={amazonNotInTitle(detail.asin)} actions={back}>{AMAZON_NOT_IN_TEXT}</StateCallout>;
  }
  if (detail.outcome === 'withheld') {
    return <StateCallout title="No forecast shown for this product" actions={back}>
      {detail.withheld_reason === null ? null : productWithheldCopy[detail.withheld_reason]}
    </StateCallout>;
  }
  const { generation, product } = detail;
  const first = product?.weeks[0];
  if (product === null || generation === null || first === undefined) return null;
  return (
    <div className="df-product">
      <p className="df-asin">ASIN {product.asin}{product.release_date === null ? null : ` · released ${formatIsoDate(product.release_date)}`}</p>
      <ScopeBar
        ariaLabel="Forecast scope"
        control={<AmazonWeekControl views={detail.views} viewWeeks={viewWeeks} onViewWeeks={onViewWeeks}/>}
        controlLabel="Weeks"
        freshness={<AmazonFreshnessPill freshness={detail.freshness} generation={generation} status={status} onRetryStatus={onRetryStatus}/>}
        label="Forecast"
        pills={<AmazonPills productCount={null}/>}
        windowText={amazonWindowText(viewWeeks, first.week_start)}
      />
      {detail.freshness.state === 'stale' ? <AmazonStaleBanner freshness={detail.freshness}/> : null}
      <Forecast product={product} viewWeeks={viewWeeks}/>
      <SellInPanel band={band} bandsServed={detail.sell_in_bands} generation={generation} onBand={setBand} product={product}/>
      <p className="df-ask">
        <button type="button" className="ask-chip" onClick={() => seedAssistantQuestion(amazonAskQuestions.product(product.asin, viewWeeks))}>Ask about this product</button>
        <button type="button" className="ask-chip" onClick={() => seedAssistantQuestion(amazonAskQuestions.sellIn(product.asin, band))}>Ask about the sell-in estimate</button>
      </p>
      <details className="df-method">
        <summary>About Amazon&apos;s forecast</summary>
        <p>Amazon publishes this forecast in Vendor Central for products you manufacture. It forecasts customer demand on Amazon (1P sell-through), week by week, as a mean and P70, P80 and P90 percentiles.</p>
        <p>{accuracyCopy.text}</p>
        <p>{bandSumCopy.text}</p>
      </details>
    </div>
  );
}

/** The chart, the weekly table and the totals for the chosen view. */
function Forecast({ product, viewWeeks }: { readonly product: AmazonProduct; readonly viewWeeks: number }) {
  const weeks = product.weeks.filter((week) => week.week_number < viewWeeks);
  const first = weeks[0];
  const last = weeks[weeks.length - 1];
  if (first === undefined || last === undefined) return null;
  const name = product.title ?? product.asin;
  return <>
    <section className="df-chart-block" aria-labelledby="adf-chart-title">
      <h2 id="adf-chart-title" className="df-h">Amazon&apos;s forecast by week: mean and P70 to P90</h2>
      <p className="legend df-legend">
        <span><i className="df-likely" aria-hidden="true"/>Mean</span>
        <span><i className="df-range" aria-hidden="true"/>P70 to P90</span>
        <StreamChip stream={first.mean.stream}/>
      </p>
      <ForecastBandChart
        ariaLabel={`Amazon's weekly forecast for ${name}, ${formatIsoDateRange(first.week_start, last.week_start)}`}
        dividerLabel=""
        recent={[]}
        forecast={{
          weeks: weeks.map((week) => week.week_start),
          low: weeks.map((week) => week.p70.value),
          likely: weeks.map((week) => week.mean.value),
          high: weeks.map((week) => week.p90.value),
        }}
      />
    </section>
    <DataTable title={`Amazon's forecast, ${amazonWindowText(viewWeeks, first.week_start)}, units`}>
      <DtHead><DtRow><DtColumn>Week starting</DtColumn>{bands.map((key) => <DtColumn key={key}>{bandCopy[key]}</DtColumn>)}</DtRow></DtHead>
      <DtBody>
        {weeks.map((week) => (
          <DtRow key={week.week_start}>
            <DtRowHeader>{formatIsoDate(week.week_start)}</DtRowHeader>
            {bands.map((key) => <DtCell key={key} label={bandCopy[key]}>{units(week[key])}</DtCell>)}
          </DtRow>
        ))}
      </DtBody>
    </DataTable>
    <p className="df-table-tips"><span>Totals<InfoTip title={bandSumCopy.title}>{bandSumCopy.text}</InfoTip></span></p>
    <DataTable title="Totals of Amazon's weekly forecasts, units">
      <DtHead><DtRow><DtColumn>Weeks</DtColumn>{bands.map((key) => <DtColumn key={key}>{bandCopy[key]}</DtColumn>)}</DtRow></DtHead>
      <DtBody>
        {product.totals.map((shown) => (
          <DtRow key={shown.window_weeks}>
            <DtRowHeader>{`First ${shown.window_weeks} weeks`}</DtRowHeader>
            {bands.map((key) => <DtCell key={key} label={bandCopy[key]}>{units(shown[key])}</DtCell>)}
          </DtRow>
        ))}
      </DtBody>
    </DataTable>
  </>;
}

/** The 1P sell-in estimate at the chosen band, with every input and its stream (D5, R6). */
function SellInPanel({ band, bandsServed, generation, onBand, product }: {
  readonly band: SellInBand;
  readonly bandsServed: readonly SellInBand[];
  readonly generation: AmazonGeneration;
  readonly onBand: (band: SellInBand) => void;
  readonly product: AmazonProduct;
}) {
  const shown = sellInFor(product, band);
  const inputs = product.sell_in_inputs;
  const sourcing = generation.sourcing_snapshot;
  return (
    <section className="card df-sellin" aria-labelledby="adf-sellin-title">
      <h2 id="adf-sellin-title" className="df-h">{sellInCopy.title}</h2>
      <div className="df-sellin-control">
        <div className="seg" role="group" aria-label={sellInCopy.bandControl}>
          {bandsServed.map((key) => <button key={key} type="button" aria-pressed={key === band} onClick={() => onBand(key)}>{bandCopy[key]}</button>)}
        </div>
        <p className="df-basis">{sellInBandSumText(band)}</p>
      </div>
      {shown === null ? null : shown.estimate === null ? (
        <p className="df-line">{shown.withheld === null ? null : sellInWithheldCopy[shown.withheld]}</p>
      ) : (
        <>
          <p className="df-sellin-figure">
            <strong>{units(shown.estimate)} units</strong> at {bandCopy[band]} <StreamChip stream={shown.estimate.stream}/>
          </p>
          <p className="df-line">{sellInCopy.estimate} {sellInCopy.accuracy}</p>
          {shown.estimate.value.startsWith('-') ? <p className="df-line">{sellInCopy.negative}</p> : null}
          {shown.band_sum === null || shown.lead_time_weeks === null ? null : (
            <p className="df-line">
              {`Sum of weekly ${bandCopy[band]} forecasts over the ${shown.lead_time_weeks}-week lead time: ${units(shown.band_sum)} units`}{' '}
              <StreamChip stream={shown.band_sum.stream}/>
            </p>
          )}
          <p className="df-line">{sellInCopy.method}</p>
        </>
      )}
      {inputs === null ? null : (
        <>
          <h3 className="df-h3">{sourcing === null ? 'Inputs from Amazon' : `Inputs from Amazon, retrieved ${formatIsoDate(sourcing.observed_day)}`}</h3>
          <dl className="df-inputs">
            {sellInInputKeys.map((key) => {
              const value = inputs[key];
              return (
                <div key={key}>
                  <dt>{sellInInputCopy[key]}</dt>
                  <dd>{inputText(key, value)}{value === null ? null : <>{' '}<StreamChip stream={value.stream}/></>}</dd>
                </div>
              );
            })}
          </dl>
        </>
      )}
    </section>
  );
}
