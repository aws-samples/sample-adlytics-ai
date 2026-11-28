// SPDX-License-Identifier: MIT-0
/**
 * The shared pager (design-system §5.5, OD-S11): client-paged tables show 25 rows a page, 10 when
 * the shell is narrow; the page state is the first visible row, so a size change keeps it in
 * view; an index past the rows lands on the last page; one page shows no pager. The server-paged
 * Audiences pager keeps its props and labels.
 */
import assert from 'node:assert/strict';
import { fireEvent, render, screen } from '@testing-library/react';
import { test, vi } from 'vitest';
import { Pager as AudiencesPager } from '../components/AudiencesParts';
import { Pager, RowPager, useRowPage } from '../components/Pager';

const ROWS = Array.from({ length: 50 }, (_, index) => `Fictional product ${index + 1}`);

function Table({ narrow, rows = ROWS }: { readonly narrow: boolean; readonly rows?: readonly string[] }) {
  const pager = useRowPage(rows.length, narrow);
  return <>
    <ul>{rows.slice(pager.first, pager.first + pager.size).map((row) => <li key={row}>{row}</li>)}</ul>
    <RowPager label="Fictional products" pager={pager} />
  </>;
}

const shown = () => screen.getAllByRole('listitem').map((item) => item.textContent);

test('25 rows a page in table layout and 10 when narrow', () => {
  const wide = render(<Table narrow={false} />);
  assert.equal(shown().length, 25);
  assert.ok(screen.getByText('Rows 1–25 of 50'));
  assert.ok(screen.getByText('Page 1 of 2'));
  fireEvent.click(screen.getByRole('button', { name: 'Next page, Fictional products' }));
  assert.equal(shown()[0], 'Fictional product 26');
  assert.equal((screen.getByRole('button', { name: 'Next page, Fictional products' }) as HTMLButtonElement).disabled, true);
  wide.unmount();
  render(<Table narrow />);
  assert.equal(shown().length, 10);
  assert.ok(screen.getByText('Page 1 of 5'));
});

test('a size change keeps the first visible row in view', () => {
  const view = render(<Table narrow={false} />);
  fireEvent.click(screen.getByRole('button', { name: 'Next page, Fictional products' }));
  assert.equal(shown()[0], 'Fictional product 26');
  view.rerender(<Table narrow />);
  // Row 26 sits on the narrow page of rows 21–30.
  assert.ok(shown().includes('Fictional product 26'));
  assert.ok(screen.getByText('Page 3 of 5'));
  view.rerender(<Table narrow={false} />);
  assert.equal(shown()[0], 'Fictional product 26');
});

test('a first row past the rows lands on the page holding the last row', () => {
  const view = render(<Table narrow />);
  for (let turn = 0; turn < 4; turn += 1) fireEvent.click(screen.getByRole('button', { name: 'Next page, Fictional products' }));
  assert.equal(shown()[0], 'Fictional product 41');
  view.rerender(<Table narrow rows={ROWS.slice(0, 32)} />);
  assert.deepEqual(shown(), ['Fictional product 31', 'Fictional product 32']);
  assert.ok(screen.getByText('Page 4 of 4'));
});

test('no pager when every row fits one page', () => {
  render(<Table narrow={false} rows={ROWS.slice(0, 25)} />);
  assert.equal(shown().length, 25);
  assert.equal(screen.queryByRole('navigation') === null, true);
});

test('the server-paged pager keeps its props and labels, and is the one Audiences imports', () => {
  assert.equal(AudiencesPager, Pager);
  const onPage = vi.fn();
  render(<Pager label="Fictional campaign" page={0} pageCount={2} pagingText="Segments 1–50 of 60" onPage={onPage} />);
  assert.ok(screen.getByText('Segments 1–50 of 60'));
  assert.equal((screen.getByRole('button', { name: 'Previous segments, Fictional campaign' }) as HTMLButtonElement).disabled, true);
  fireEvent.click(screen.getByRole('button', { name: 'Next segments, Fictional campaign' }));
  assert.deepEqual(onPage.mock.calls, [[1]]);
});
