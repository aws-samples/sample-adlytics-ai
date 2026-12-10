// SPDX-License-Identifier: MIT-0
'use client';
import type { MouseEvent, ReactNode } from 'react';
import {
  bandCopy,
  bands,
  bandSumCopy,
  totalFor,
  units,
  type AmazonForecastList,
  type AmazonListRow,
} from '@/lib/amazon-forecast';
import { DataTable, DtBody, DtCell, DtColumn, DtHead, DtRow, DtRowHeader } from './DataTable';
import { StartCard } from './DemandForecastStart';
import { InfoTip } from './InfoTip';
import { StreamChip } from './AmazonForecastProduct';

/**
 * The Amazon forecast opening view and its ranked tables (ADR-165): "Check these first" is
 * ranks 1 to 10 of the stored page 1, in served order, then the one search box and Browse all.
 * Rows keep the publisher's rank by 13-week mean; the week control changes only the totals.
 */

/** How many ranks "Check these first" shows (OD-H2 A). */
const SHORTLIST_RANKS = 10;

function inPlace(event: MouseEvent<HTMLAnchorElement>): boolean {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return false;
  event.preventDefault();
  return true;
}

/** Ranked rows with every band's total for the view; a product's name opens it. */
export function AmazonTotalsTable({ captionHidden = false, defaultViewWeeks, onOpen, rows, title, viewWeeks }: {
  readonly captionHidden?: boolean;
  readonly defaultViewWeeks: number;
  readonly onOpen: (asin: string) => void;
  readonly rows: readonly AmazonListRow[];
  readonly title: string;
  readonly viewWeeks: number;
}) {
  const stream = rows[0]?.totals[0]?.mean.stream ?? null;
  return <>
    <p className="df-table-tips">
      <span>Totals<InfoTip title={bandSumCopy.title}>{bandSumCopy.text}</InfoTip></span>
      {stream === null ? null : <StreamChip stream={stream}/>}
    </p>
    <DataTable
      className="df-list"
      captionHidden={captionHidden}
      title={title}
      note={viewWeeks === defaultViewWeeks ? undefined : `Rows stay ordered by ${defaultViewWeeks}-week mean.`}
    >
      <DtHead>
        <DtRow>
          <DtColumn basis={`${defaultViewWeeks}-week mean`}>Rank</DtColumn>
          <DtColumn className="l">Product</DtColumn>
          {bands.map((key) => <DtColumn key={key} basis={`${viewWeeks} weeks`}>{bandCopy[key]}</DtColumn>)}
        </DtRow>
      </DtHead>
      <DtBody>
        {rows.map((row) => {
          const total = totalFor(row.totals, viewWeeks);
          return (
            <DtRow key={row.asin}>
              <DtCell label={`Rank, ${defaultViewWeeks}-week mean`} className="l">{row.rank}</DtCell>
              <DtRowHeader className="row-pick">
                <button type="button" data-forecast-row={row.asin} onClick={() => onOpen(row.asin)}>{row.title ?? 'Untitled product'}</button>
                <span className="sub">{row.asin}</span>
              </DtRowHeader>
              {bands.map((key) => (
                <DtCell key={key} label={`${bandCopy[key]}, ${viewWeeks} weeks`}>{total === null ? 'Not served' : units(total[key])}</DtCell>
              ))}
            </DtRow>
          );
        })}
      </DtBody>
    </DataTable>
  </>;
}

export function AmazonForecastStart({ list, onBrowse, onOpen, outcome, search, viewWeeks }: {
  readonly list: AmazonForecastList;
  readonly onBrowse: () => void;
  readonly onOpen: (asin: string) => void;
  readonly outcome: ReactNode;
  readonly search: ReactNode;
  readonly viewWeeks: number;
}) {
  const rows = list.page === 1 ? list.rows.filter((row) => row.rank <= SHORTLIST_RANKS) : [];
  const basis = <p className="df-basis">Largest forecast demand, ordered by Amazon&apos;s {list.default_view_weeks}-week mean</p>;
  return (
    <StartCard basis={rows.length === 0 ? null : basis} outcome={outcome} search={search}>
      {rows.length === 0 ? <p className="df-short-empty">Amazon&apos;s forecast has no products to rank in this update.</p> : (
        <div className="df-shortlist">
          <AmazonTotalsTable
            captionHidden
            defaultViewWeeks={list.default_view_weeks}
            onOpen={onOpen}
            rows={rows}
            title={`Check these first: largest forecast demand, ${viewWeeks} weeks of Amazon's forecast`}
            viewWeeks={viewWeeks}
          />
        </div>
      )}
      <p className="df-browse">
        <a href="?view=all" data-forecast-browse="" onClick={(event) => { if (inPlace(event)) onBrowse(); }}>
          {`Browse all ${list.product_count === 1 ? '1 product' : `${list.product_count} products`}`}<span aria-hidden="true"> ›</span>
        </a>
      </p>
    </StartCard>
  );
}
