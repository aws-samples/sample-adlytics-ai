// SPDX-License-Identifier: MIT-0
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen } from '@testing-library/react';
import { createContext } from 'react';
import { test } from 'vitest';
import { EvenGrid } from '@/components/EvenGrid';

const Provider = createContext(null).Provider;

test('EvenGrid renders its size container around a tiles or cards grid', () => {
  const { container } = render(<EvenGrid kind="tiles" className="ov-tiles">
    <Provider value={null}><div>Fictional spend</div><div>Fictional return</div></Provider>
    <div>Fictional sales</div>
  </EvenGrid>);
  const wrapper = container.firstElementChild as HTMLElement;
  assert.equal(wrapper.className, 'eg');
  const grid = wrapper.firstElementChild as HTMLElement;
  assert.equal(grid.className, 'eg-grid tiles ov-tiles');
  // A provider renders no element, so the grid's rendered children are the tiles the CSS counts.
  assert.equal(grid.children.length, 3);
  assert.equal(screen.getByText('Fictional sales').parentElement, grid);
});

test('a cards grid with no extra class carries only the grid classes', () => {
  const { container } = render(<EvenGrid kind="cards"><article>Fictional card</article></EvenGrid>);
  assert.equal(container.querySelector('.eg > .eg-grid')?.className, 'eg-grid cards');
});

/**
 * The stylesheet's even-grid rules, read as data: each `@container eg (min-width: Npx)` rule's
 * kind, the child counts it matches and its column count. jsdom has no container queries, so the
 * test evaluates the rules itself: the last matching rule wins, as in the cascade.
 */
const css = readFileSync(join(__dirname, '..', 'app', 'globals.css'), 'utf8');
const rules = [...css.matchAll(/@container eg \(min-width: (\d+)px\) \{ \.eg-grid\.(tiles|cards):is\(([^{]+)\) \{ grid-template-columns: repeat\((\d), minmax\(0, 1fr\)\); \} \}/g)]
  .map((match) => ({
    columns: Number(match[4]),
    counts: new Set([...match[3]!.matchAll(/nth-child\((\d+)\)/g)].map((count) => Number(count[1]))),
    kind: match[2]!,
    minWidth: Number(match[1]),
  }));

function columns(kind: 'tiles' | 'cards', count: number, width: number): number {
  let result = 1;
  for (const rule of rules) if (rule.kind === kind && width >= rule.minWidth && rule.counts.has(count)) result = rule.columns;
  return result;
}

test('the stylesheet gives the column count that fits and divides the item count', () => {
  assert.equal(rules.length, 6);
  assert.equal(columns('tiles', 4, 419), 1);
  assert.equal(columns('tiles', 4, 420), 2);
  assert.equal(columns('tiles', 4, 899), 2);
  assert.equal(columns('tiles', 4, 900), 4);
  assert.equal(columns('tiles', 3, 639), 1);
  assert.equal(columns('tiles', 3, 640), 3);
  assert.equal(columns('tiles', 6, 1180), 3);
  assert.equal(columns('tiles', 8, 1180), 4);
  assert.equal(columns('tiles', 2, 1180), 2);
  for (const odd of [5, 7, 11, 13]) {
    assert.equal(columns('tiles', odd, 1180), 1, `${odd} tiles stack`);
    assert.equal(columns('cards', odd, 1180), 1, `${odd} cards stack`);
  }
  assert.equal(columns('cards', 4, 1007), 2);
  assert.equal(columns('cards', 4, 1008), 4);
  assert.equal(columns('cards', 3, 751), 1);
  assert.equal(columns('cards', 3, 752), 3);
  assert.equal(columns('cards', 2, 495), 1);
  assert.equal(columns('cards', 2, 496), 2);
  // A lone tile is at most 420 px wide.
  assert.match(css, /\.eg-grid\.tiles:has\(> :only-child\) \{ grid-template-columns: minmax\(0, 420px\); \}/);
});
