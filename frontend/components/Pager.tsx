// SPDX-License-Identifier: MIT-0
'use client';
/**
 * The shared table pager (design-system §5.5 "Paging"). `Pager` turns a server-paged table
 * (Audiences) with the server's paging text verbatim. `useRowPage` and `RowPager` page a table
 * whose rows all arrived with the page (Retail health, Products and ads): 25 rows a page, 10 when
 * the shell is narrow and rows stack (OD-S11). The state is the index of the first visible row,
 * so a layout change keeps that row in view, and an index past the rows lands on the last page.
 */
import { useState } from 'react';

import { formatCount } from '@/lib/exact-format';

/** Rows a client page shows in table layout, and when rows stack on a narrow shell. */
export const ROW_PAGE_SIZE = 25;
export const ROW_PAGE_SIZE_NARROW = 10;

/** Previous/Next for one paged table, with the server's paging text verbatim. */
export function Pager({ label, page, pageCount, pagingText, onPage }: {
  readonly label: string;
  readonly page: number;
  readonly pageCount: number;
  readonly pagingText: string | null;
  readonly onPage: (page: number) => void;
}) {
  if (pageCount < 2) return null;
  return <div className="pager">
    <button type="button" aria-label={`Previous segments, ${label}`} disabled={page === 0} onClick={() => onPage(page - 1)}>Previous</button>
    {pagingText === null ? null : <span>{pagingText}</span>}
    <button type="button" aria-label={`Next segments, ${label}`} disabled={page + 1 >= pageCount} onClick={() => onPage(page + 1)}>Next</button>
  </div>;
}

export interface RowPage {
  /** Index of the first row this page shows. */
  readonly first: number;
  /** Zero-based page number. */
  readonly page: number;
  readonly pageCount: number;
  readonly rowCount: number;
  readonly setPage: (page: number) => void;
  readonly size: number;
}

/** The page of a client-paged table: 25 rows, or 10 when `narrow`, clamped to the rows there are. */
export function useRowPage(rowCount: number, narrow: boolean): RowPage {
  const [anchor, setAnchor] = useState(0);
  const size = narrow ? ROW_PAGE_SIZE_NARROW : ROW_PAGE_SIZE;
  const pageCount = Math.max(1, Math.ceil(rowCount / size));
  // The page holding the remembered first row; past the last row, the last page (§8.1).
  const page = Math.min(Math.floor(Math.max(0, anchor) / size), pageCount - 1);
  return {
    first: page * size,
    page,
    pageCount,
    rowCount,
    setPage: (next) => setAnchor(Math.min(Math.max(0, next), pageCount - 1) * size),
    size,
  };
}

/** Previous/Next for a client-paged table; nothing when every row fits one page. */
export function RowPager({ label, pager }: { readonly label: string; readonly pager: RowPage }) {
  if (pager.pageCount < 2) return null;
  const last = Math.min(pager.first + pager.size, pager.rowCount);
  return <nav className="pager" aria-label={`${label} paging`}>
    <span className="pager-pos">Rows {formatCount(String(pager.first + 1))}–{formatCount(String(last))} of {formatCount(String(pager.rowCount))}</span>
    <span className="pager-controls">
      <button type="button" aria-label={`Previous page, ${label}`} disabled={pager.page === 0} onClick={() => pager.setPage(pager.page - 1)}>‹ Prev</button>
      <span className="pager-page">Page {pager.page + 1} of {pager.pageCount}</span>
      <button type="button" aria-label={`Next page, ${label}`} disabled={pager.page + 1 >= pager.pageCount} onClick={() => pager.setPage(pager.page + 1)}>Next ›</button>
    </span>
  </nav>;
}
