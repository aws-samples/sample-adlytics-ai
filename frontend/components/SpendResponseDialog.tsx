// SPDX-License-Identifier: MIT-0
'use client';
/**
 * The spend response dialog (ADR-164). It states its own fitted span, so no figure here sits
 * beside the page's window-scoped tiles (frontend-ui-standards, one window per view).
 *
 * - From the Campaigns header it shows the filter's served block: the coverage, the published
 *   readouts and each withheld reason once. It is display only.
 * - From campaign detail it asks the route for the open campaign's readout on its row
 *   capability, then projects a cut, an add or a move to another campaign of the held segment.
 *
 * Every figure, label, reason and next step is served; the dialog only formats them.
 */
import { useEffect, useId, useState, type FormEvent, type ReactNode, type RefObject } from 'react';
import type {
  SpendResponseBand,
  SpendResponseBlock,
  SpendResponseLabel,
  SpendResponseReadout,
  SpendResponseValue,
} from '@/lib/campaign-attribution';
import { SPEND_RESPONSE_CAPTIONS, spendResponseCaption } from '@/lib/campaign-attribution';
import { formatCount, formatCurrency, formatMultiplier, formatRatePercent, formatServedDayRange } from '@/lib/exact-format';
import {
  curveStateText,
  fetchSpendResponse,
  isWeeklyAmount,
  spendResponseHorizons,
  type SpendChange,
  type SpendMove,
  type SpendResponseAnswer,
  type SpendResponseHorizon,
  type SpendResponseRefusal,
  type SpendResponseRequest,
} from '@/lib/spend-response';
import { DataTable, DtBody, DtCell, DtColumn, DtHead, DtRow, DtRowHeader } from './DataTable';
import { Dialog } from './Dialog';
import { EvenGrid } from './EvenGrid';
import { StatTile } from './StatTile';

/** A campaign of the held segment a move can go to: its name and row capability. */
export interface SpendResponseTarget {
  readonly name: string;
  readonly reference: string;
}
export type SpendResponseSource =
  | { readonly kind: 'estate'; readonly block: SpendResponseBlock; readonly filterLabel: string }
  | {
    readonly kind: 'campaign';
    readonly block: SpendResponseBlock;
    readonly name: string;
    readonly reference: string;
    readonly sessionId: string;
    readonly targets: readonly SpendResponseTarget[];
  };

/** Labels shown as pills beside the title; the rest read as notes under the figures. */
const PILL_LABELS = new Set(['attributed', 'projection']);
/** Figure captions name a tile or column; they are never a pill or a note. */
const CAPTIONS: ReadonlySet<string> = new Set(SPEND_RESPONSE_CAPTIONS);

function money(value: SpendResponseValue, currency: string): string {
  return formatCurrency(value.display ?? value.value, currency);
}
function ratio(value: SpendResponseValue): string {
  return formatMultiplier(value.value, 2);
}
function bandText(band: SpendResponseBand, format: (value: SpendResponseValue) => string): string {
  return `${format(band.p10)} to ${format(band.p90)}`;
}
function weeksText(horizon: number): string {
  return `${formatCount(String(horizon))} weeks`;
}
function campaignsText(count: number): string {
  return `${formatCount(String(count))} ${count === 1 ? 'campaign' : 'campaigns'}`;
}
// The served fitted-range labels state their dates as the server does, so the header matches them.
function spanText(span: { readonly end: string; readonly start: string } | null): string | null {
  return span === null ? null : `Fitted on settled weeks ${formatServedDayRange(span.start, span.end)}`;
}

function LabelPills({ labels, stale }: { readonly labels: readonly SpendResponseLabel[]; readonly stale: boolean }) {
  return <p className="sr-pills">
    {labels.filter((label) => PILL_LABELS.has(label.name)).map((label) => <span className="pill" key={label.name}>{label.text}</span>)}
    {stale ? <span className="pill warn">Stale data</span> : null}
  </p>;
}
function LabelNotes({ labels }: { readonly labels: readonly SpendResponseLabel[] }) {
  const notes = labels.filter((label) => !PILL_LABELS.has(label.name) && !CAPTIONS.has(label.name));
  if (notes.length === 0) return null;
  return <ul className="sr-notes">{notes.map((label) => <li key={label.name}>{label.text}</li>)}</ul>;
}
function Refusal({ lead = null, refusal }: { readonly lead?: string | null; readonly refusal: { readonly next_step: string | null; readonly text: string } }) {
  return <div className="state-note" role="status">
    <span className="badge">Not projected</span>
    <span>{lead === null ? null : <strong>{lead}: </strong>}{refusal.text}{refusal.next_step === null ? null : ` ${refusal.next_step}`}</span>
  </div>;
}

/* ---------- from the Campaigns header: the filter's block ---------- */

function EstateBody({ block }: { readonly block: SpendResponseBlock }) {
  if (block.status === 'unavailable' || block.unavailable !== null) {
    return block.unavailable === null ? null : <Refusal refusal={block.unavailable} />;
  }
  const currency = block.currency;
  const share = block.spend_share_with_curve;
  const observed = block.readouts.length === 0 ? null : spendResponseCaption(block.labels, 'average_roas_observed');
  return <>
    <EvenGrid kind="tiles">
      <StatTile label="Campaigns with a curve" value={formatCount(String(block.published_count))} slot="sr-published" />
      <StatTile
        absent={share === null ? 'No spend in the fitted weeks.' : null}
        label="Fitted spend with a curve"
        slot="sr-share"
        value={share === null ? null : formatRatePercent(share.value, 0)}
      />
    </EvenGrid>
    {block.omitted_published_count > 0
      ? <p className="footnote">Showing {formatCount(String(block.shown_count))} of {formatCount(String(block.published_count))} published curves.</p>
      : null}
    {block.readouts.length === 0 || currency === null ? null : <DataTable title="Published curves">
      <DtHead><DtRow>
        <DtColumn>Campaign</DtColumn>
        <DtColumn>Next-dollar ROAS</DtColumn>
        <DtColumn>{observed}</DtColumn>
        <DtColumn>Recent weekly spend</DtColumn>
      </DtRow></DtHead>
      <DtBody>{block.readouts.map((readout, index) => <DtRow key={index}>
        <DtRowHeader>
          <span className="sr-name">{readout.signature.effective_name ?? 'Name unavailable'}</span>
          <span className="pill">{curveStateText(readout.state)}</span>
          <span className="sr-sub">{readout.fitted_range_label}</span>
        </DtRowHeader>
        <DtCell label="Next-dollar ROAS">{ratio(readout.next_dollar_roas.p50)}<span className="sr-sub">{bandText(readout.next_dollar_roas, ratio)}</span></DtCell>
        <DtCell label={observed ?? ''}>{ratio(readout.average_roas)}</DtCell>
        <DtCell label="Recent weekly spend">{money(readout.reference_spend, currency)}</DtCell>
      </DtRow>)}</DtBody>
    </DataTable>}
    {block.reasons.length === 0 ? null : <section className="sr-withheld" aria-labelledby="sr-withheld-heading">
      <h3 id="sr-withheld-heading">Not shown</h3>
      <ul>{block.reasons.map((reason) => <li key={reason.code}>
        <strong>{campaignsText(reason.count)}.</strong> {reason.text} {reason.next_step}
      </li>)}</ul>
    </section>}
    <p className="footnote">Open a campaign to simulate a change.</p>
  </>;
}

/* ---------- from campaign detail: readout and simulator ---------- */

type Load<T> = { readonly kind: 'loading' } | { readonly kind: 'failed' } | { readonly kind: 'ready'; readonly value: T };

function ReadoutTiles({ currency, labels, readout }: { readonly currency: string; readonly labels: readonly SpendResponseLabel[]; readonly readout: SpendResponseReadout }) {
  return <>
    <EvenGrid kind="tiles">
      <StatTile label="Next-dollar ROAS" value={ratio(readout.next_dollar_roas.p50)} basis={bandText(readout.next_dollar_roas, ratio)} slot="sr-next-dollar" />
      <StatTile label={spendResponseCaption(labels, 'average_roas_observed')} value={ratio(readout.average_roas)} slot="sr-average" />
      <StatTile label="Recent weekly spend" value={money(readout.reference_spend, currency)} slot="sr-reference" />
      <StatTile label="Curve" value={curveStateText(readout.state)} slot="sr-state" />
    </EvenGrid>
    <p className="footnote">{readout.fitted_range_label}</p>
  </>;
}
function TilesSkeleton() {
  return <div aria-hidden="true"><EvenGrid kind="tiles">
    {[0, 1, 2, 3].map((item) => <div className="tile static" key={item}><span className="skel h-label" /><span className="skel h-value" /><span className="skel h-line short" /></div>)}
  </EvenGrid></div>;
}

function ChangeResult({ change, labels }: { readonly change: SpendChange; readonly labels: readonly SpendResponseLabel[] }) {
  const currency = change.currency;
  const sales = change.horizon_total.sales_change;
  const asMoney = (value: SpendResponseValue) => money(value, currency);
  return <>
    <EvenGrid kind="tiles">
      <StatTile label="Weekly spend change" value={asMoney(change.spend_change)} basis={`From ${asMoney(change.reference_spend)} to ${asMoney(change.new_spend)} a week`} slot="sr-spend-change" />
      <StatTile label="Not projected, weekly" value={asMoney(change.not_projected)} basis="Outside the fitted spend range" slot="sr-not-projected" />
      <StatTile label={`Attributed sales change over ${weeksText(change.horizon_weeks)}`} value={asMoney(sales.p50)} basis={bandText(sales, asMoney)} slot="sr-sales-change" />
      <StatTile label={spendResponseCaption(labels, 'roas_modelled')} value={`${ratio(change.roas_current.p50)} to ${ratio(change.roas_new.p50)}`} basis={`Now ${bandText(change.roas_current, ratio)}; after ${bandText(change.roas_new, ratio)}`} slot="sr-roas" />
    </EvenGrid>
    <DataTable title="Week by week">
      <DtHead><DtRow>
        <DtColumn>Week</DtColumn>
        <DtColumn>Spend change</DtColumn>
        <DtColumn>Not projected</DtColumn>
        <DtColumn>Attributed sales change</DtColumn>
      </DtRow></DtHead>
      <DtBody>
        {change.weeks.map((week) => <DtRow key={week.week_index}>
          <DtRowHeader>Week {formatCount(String(week.week_index))}</DtRowHeader>
          <DtCell label="Spend change">{asMoney(week.spend_change)}</DtCell>
          <DtCell label="Not projected">{asMoney(week.not_projected)}</DtCell>
          <DtCell label="Attributed sales change">{asMoney(week.sales_change.p50)}<span className="sr-sub">{bandText(week.sales_change, asMoney)}</span></DtCell>
        </DtRow>)}
        <DtRow className="total">
          <DtRowHeader>{weeksText(change.horizon_weeks)}</DtRowHeader>
          <DtCell label="Spend change">{asMoney(change.horizon_total.spend_change)}</DtCell>
          <DtCell label="Not projected">{asMoney(change.horizon_total.not_projected)}</DtCell>
          <DtCell label="Attributed sales change">{asMoney(sales.p50)}<span className="sr-sub">{bandText(sales, asMoney)}</span></DtCell>
        </DtRow>
      </DtBody>
    </DataTable>
  </>;
}

function MoveResult({ labels, move }: { readonly labels: readonly SpendResponseLabel[]; readonly move: SpendMove }) {
  const currency = move.currency;
  const modelled = spendResponseCaption(labels, 'roas_modelled');
  const asMoney = (value: SpendResponseValue) => money(value, currency);
  const horizon = weeksText(move.horizon_weeks);
  return <>
    <EvenGrid kind="tiles">
      <StatTile label="Moved, weekly" value={asMoney(move.moved)} basis={`Of ${asMoney(move.weekly_amount)} asked`} slot="sr-moved" />
      <StatTile label="Not projected, weekly" value={asMoney(move.not_projected)} basis={`${asMoney(move.horizon_not_projected)} over ${horizon}`} slot="sr-not-projected" />
      <StatTile label="Net spend change, weekly" value={asMoney(move.net_spend_change)} basis={`${asMoney(move.horizon_net_spend_change)} over ${horizon}`} slot="sr-net" />
    </EvenGrid>
    {/* Q2: each campaign's change on its own line, and no attributed-sales total across them. */}
    <EvenGrid kind="cards">
      {move.lines.map((line) => {
        const sales = line.change.horizon_total.sales_change;
        return <section className="card sr-line" key={line.side} aria-label={line.signature.effective_name ?? 'Name unavailable'}>
          <h3>{line.signature.effective_name ?? 'Name unavailable'}</h3>
          <p className="sr-line-dir">{line.side === 'from' ? 'Spend moves from this campaign' : 'Spend moves to this campaign'}</p>
          <dl>
            <dt>Weekly spend change</dt><dd>{asMoney(line.change.spend_change)}</dd>
            <dt>Attributed sales change over {horizon}</dt><dd>{asMoney(sales.p50)} <span className="sr-sub">{bandText(sales, asMoney)}</span></dd>
            <dt>{modelled}</dt><dd>{ratio(line.change.roas_current.p50)} to {ratio(line.change.roas_new.p50)} <span className="sr-sub">Now {bandText(line.change.roas_current, ratio)}; after {bandText(line.change.roas_new, ratio)}</span></dd>
          </dl>
          <p className="footnote">{line.readout.fitted_range_label}</p>
        </section>;
      })}
    </EvenGrid>
  </>;
}

type Direction = 'add' | 'cut' | 'move';
const DIRECTION_LABELS: Readonly<Record<Direction, string>> = { add: 'Add spend', cut: 'Cut spend', move: 'Move spend' };

function Simulator({ currency, name, reference, sessionId, targets }: {
  readonly currency: string;
  readonly name: string;
  readonly reference: string;
  readonly sessionId: string;
  readonly targets: readonly SpendResponseTarget[];
}) {
  const formId = useId();
  const [direction, setDirection] = useState<Direction>('add');
  const [amount, setAmount] = useState('');
  const [horizon, setHorizon] = useState<SpendResponseHorizon>(4);
  const [target, setTarget] = useState(targets[0]?.reference ?? '');
  const [invalid, setInvalid] = useState(false);
  const [result, setResult] = useState<Load<SpendResponseAnswer> | null>(null);
  const [asked, setAsked] = useState<SpendResponseRequest | null>(null);
  useEffect(() => {
    if (asked === null) return undefined;
    const controller = new AbortController();
    fetchSpendResponse(sessionId, asked, controller.signal).then(
      (value) => setResult({ kind: 'ready', value }),
      (error: unknown) => {
        if (!(error instanceof DOMException && error.name === 'AbortError')) setResult({ kind: 'failed' });
      },
    );
    return () => controller.abort();
  }, [asked, sessionId]);
  const targetName = targets.find((item) => item.reference === target)?.name ?? null;
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const weeklyAmount = amount.trim();
    if (!isWeeklyAmount(weeklyAmount) || (direction === 'move' && targetName === null)) { setInvalid(true); return; }
    setInvalid(false);
    setResult({ kind: 'loading' });
    setAsked(direction === 'move'
      ? { from: reference, horizon, kind: 'move', to: target, weeklyAmount }
      : { direction, horizon, kind: 'change', reference, weeklyAmount });
  };
  const directions: readonly Direction[] = targets.length === 0 ? ['add', 'cut'] : ['add', 'cut', 'move'];
  const refusalLead = (refusal: SpendResponseRefusal): string | null =>
    refusal.side === null ? null : refusal.side === 'from' ? name : targetName;
  return <section className="sr-sim" aria-labelledby={`${formId}-heading`}>
    <h3 id={`${formId}-heading`}>Simulate a change in delivered spend</h3>
    <form className="sr-form" onSubmit={submit} noValidate>
      <fieldset className="datectl"><legend>Change</legend><div className="seg compact">
        {directions.map((item) => <label className="seg-opt" key={item}>
          <input type="radio" name={`${formId}-direction`} checked={direction === item} onChange={() => setDirection(item)} />
          <span className="l">{DIRECTION_LABELS[item]}</span>
        </label>)}
      </div></fieldset>
      {direction === 'move' ? <div className="select-wrap">
        <label htmlFor={`${formId}-target`}>Move to</label>
        <select id={`${formId}-target`} value={target} onChange={(event) => setTarget(event.target.value)}>
          {targets.map((item) => <option key={item.reference} value={item.reference}>{item.name}</option>)}
        </select>
      </div> : null}
      <div className="select-wrap">
        <label htmlFor={`${formId}-amount`}>Weekly amount ({currency})</label>
        <input
          id={`${formId}-amount`}
          className="text-input"
          inputMode="decimal"
          autoComplete="off"
          value={amount}
          onChange={(event) => setAmount(event.target.value)}
          aria-invalid={invalid}
          aria-describedby={invalid ? `${formId}-error` : undefined}
        />
      </div>
      <fieldset className="datectl"><legend>Horizon</legend><div className="seg compact">
        {spendResponseHorizons.map((item) => <label className="seg-opt" key={item}>
          <input type="radio" name={`${formId}-horizon`} checked={horizon === item} onChange={() => setHorizon(item)} />
          <span className="l">{weeksText(item)}</span>
        </label>)}
      </div></fieldset>
      <button type="submit" className="btn primary">Project</button>
    </form>
    {invalid ? <p className="sr-error" id={`${formId}-error`} role="alert">Enter a weekly amount above 0 with at most two decimal places.</p> : null}
    <div aria-live="polite" aria-busy={result?.kind === 'loading'}>
      {result === null ? null
        : result.kind === 'loading' ? <TilesSkeleton />
          : result.kind === 'failed' ? <p className="state-note bad" role="alert"><span className="badge">Unavailable</span>The projection couldn&apos;t be loaded. Try again in a moment.</p>
            : <AnswerResult answer={result.value} lead={refusalLead} />}
    </div>
  </section>;
}

function AnswerResult({ answer, lead }: { readonly answer: SpendResponseAnswer; readonly lead: (refusal: SpendResponseRefusal) => string | null }) {
  return <>
    {answer.refusal === null ? null : <Refusal lead={lead(answer.refusal)} refusal={answer.refusal} />}
    {answer.change === null ? null : <ChangeResult change={answer.change} labels={answer.labels} />}
    {answer.move === null ? null : <MoveResult labels={answer.labels} move={answer.move} />}
    {answer.outcome === 'simulated' ? <LabelNotes labels={answer.labels} /> : null}
  </>;
}

function CampaignBody({ source }: { readonly source: Extract<SpendResponseSource, { readonly kind: 'campaign' }> }) {
  const [readout, setReadout] = useState<Load<SpendResponseAnswer>>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const { reference, sessionId } = source;
  useEffect(() => {
    const controller = new AbortController();
    fetchSpendResponse(sessionId, { kind: 'readout', reference }, controller.signal).then(
      (value) => setReadout({ kind: 'ready', value }),
      (error: unknown) => {
        if (!(error instanceof DOMException && error.name === 'AbortError')) setReadout({ kind: 'failed' });
      },
    );
    return () => controller.abort();
  }, [attempt, reference, sessionId]);
  if (readout.kind === 'loading') {
    return <div role="status" aria-label="Loading the spend response"><TilesSkeleton /></div>;
  }
  if (readout.kind === 'failed') {
    return <div className="state-note bad" role="alert">
      <span className="badge">Unavailable</span>
      <span>The spend response couldn&apos;t be loaded. Try again in a moment.</span>
      <button type="button" className="btn sm" onClick={() => { setReadout({ kind: 'loading' }); setAttempt((value) => value + 1); }}>Try again</button>
    </div>;
  }
  const answer = readout.value;
  const currency = source.block.currency;
  return <>
    <LabelPills labels={answer.labels} stale={answer.freshness === 'stale'} />
    {answer.refusal === null ? null : <Refusal refusal={answer.refusal} />}
    {answer.readout === null || currency === null ? null : <>
      <ReadoutTiles currency={currency} labels={answer.labels} readout={answer.readout} />
      <LabelNotes labels={answer.labels} />
      <Simulator currency={currency} name={source.name} reference={reference} sessionId={sessionId} targets={source.targets} />
    </>}
  </>;
}

function ContextLine({ children }: { readonly children: ReactNode }) {
  return <p className="dialog-ctx">{children}</p>;
}

export function SpendResponseDialog({ onClose, opener, source }: {
  readonly onClose: () => void;
  readonly opener?: RefObject<HTMLElement | null>;
  readonly source: SpendResponseSource;
}) {
  const headingId = useId();
  const span = spanText(source.block.span);
  const lead = source.kind === 'estate' ? source.filterLabel : source.name;
  return <Dialog
    className="spend-response-dialog"
    closeLabel="Close spend response"
    labelledBy={headingId}
    onClose={onClose}
    opener={opener}
    surface="spend-response"
    header={<>
      <h2 id={headingId}>Spend response</h2>
      <ContextLine>{span === null ? lead : `${lead} · ${span}`}</ContextLine>
    </>}
  >
    {source.kind === 'estate'
      ? <>
        <LabelPills labels={source.block.labels} stale={source.block.freshness === 'stale'} />
        <EstateBody block={source.block} />
        <LabelNotes labels={source.block.labels} />
      </>
      : <CampaignBody source={source} />}
  </Dialog>;
}
