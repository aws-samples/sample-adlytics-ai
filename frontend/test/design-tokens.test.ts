// SPDX-License-Identifier: MIT-0
/**
 * The token block in app/globals.css (design-system §3): one palette written as light-dark()
 * pairs, contrast checked in both themes (WCAG 2.2 AA: text 4.5:1, non-text 3:1).
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'vitest';

const css = readFileSync(join(__dirname, '..', 'app', 'globals.css'), 'utf8');
const START = '/* ---------- tokens';
const END = '/* ---------- end tokens ---------- */';
const start = css.indexOf(START);
const end = css.indexOf(END);
const block = css.slice(start, end);

type Theme = 'light' | 'dark';

/** Each `--name: light-dark(#light, #dark)` hex pair in the token block. */
function palette(): ReadonlyMap<string, Record<Theme, string>> {
  const pairs = new Map<string, Record<Theme, string>>();
  for (const match of block.matchAll(/(--[\w-]+):\s*light-dark\(\s*(#[0-9a-f]{6})\s*,\s*(#[0-9a-f]{6})\s*\)\s*;/gi)) {
    pairs.set(match[1]!, { light: match[2]!, dark: match[3]! });
  }
  return pairs;
}

function luminance(hex: string): number {
  const channel = (offset: number) => {
    const value = parseInt(hex.slice(offset, offset + 2), 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

function ratio(a: string, b: string): number {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (high + 0.05) / (low + 0.05);
}

const colours = palette();
function colour(name: string, theme: Theme): string {
  const pair = colours.get(name);
  assert.ok(pair, `${name} is a light-dark() hex pair in the token block`);
  return pair[theme];
}

function assertContrast(foreground: string, background: string, minimum: number) {
  for (const theme of ['light', 'dark'] as const) {
    const value = ratio(colour(foreground, theme), colour(background, theme));
    assert.ok(value >= minimum, `${foreground} on ${background} in ${theme}: ${value.toFixed(2)}:1, needs ${minimum}:1`);
  }
}

test('the stylesheet holds one palette: one token block, light-dark() pairs and no fallback copy', () => {
  assert.ok(start >= 0 && end > start, 'the token block has its start and end markers');
  assert.equal(css.indexOf(START, start + 1), -1, 'one token block');
  assert.equal(css.match(/^\s*--bg:/gm)?.length, 1, '--bg is defined once');
  assert.equal(/@supports\s+not/.test(css), false, 'no @supports not fallback palette');
  assert.equal(/prefers-color-scheme/.test(css), false, 'System follows the OS through color-scheme alone');
  assert.match(block, /:root,\s*\[data-theme="dark"\]\s*\{\s*color-scheme:\s*dark;/);
  assert.match(block, /\[data-theme="light"\]\s*\{\s*color-scheme:\s*light;/);
  assert.match(block, /\[data-theme="system"\]\s*\{\s*color-scheme:\s*light dark;/);
  for (const retired of ['--accent-glow', '--good-glow', '--bad-glow']) assert.equal(css.includes(retired), false, `${retired} is retired`);
  for (const added of ['--surface-nav', '--accent-hover', '--data-1', '--data-2', '--data-3', '--data-4', '--data-5', '--data-prior', '--shadow-ink']) {
    assert.match(block, new RegExp(`${added}:`), `${added} is defined`);
  }
  assert.equal(colour('--text-faint', 'light'), '#5f6b80');
});

test('reduced motion sets every motion duration token to 0ms', () => {
  const durations = [...block.matchAll(/(--motion-[\w-]+):\s*\d+ms/g)].map((match) => match[1]!);
  const reduced = block.slice(block.indexOf('@media (prefers-reduced-motion: reduce)'));
  assert.ok(durations.length >= 3);
  for (const name of new Set(durations)) assert.match(reduced, new RegExp(`${name}:\\s*0ms`), `${name} is 0ms under reduced motion`);
});

test('text tokens meet 4.5:1 on cards and the page in both themes', () => {
  for (const text of ['--text', '--text-dim', '--text-faint', '--accent', '--ai', '--good', '--bad', '--warn']) {
    assertContrast(text, '--card', 4.5);
    assertContrast(text, '--bg', 4.5);
  }
  assertContrast('--text', '--surface-nav', 4.5);
  assertContrast('--text-dim', '--surface-nav', 4.5);
  assertContrast('--on-accent', '--accent', 4.5);
  assertContrast('--on-accent', '--accent-hover', 4.5);
  assertContrast('--on-ai', '--ai', 4.5);
});

test('non-text tokens meet 3:1 on cards and the page in both themes', () => {
  for (const stroke of ['--stroke-strong', '--chart-prior-strong', '--data-1', '--data-2', '--data-3', '--data-4', '--data-5']) {
    assertContrast(stroke, '--card', 3);
    assertContrast(stroke, '--bg', 3);
  }
});

test('component rules use tokens only: no literal colour, px font size, px radius, duration or stray weight', () => {
  const rules = css.slice(0, start) + css.slice(end + END.length);
  const banned: ReadonlyArray<readonly [string, RegExp]> = [
    ['hex colour', /#[0-9a-f]{3,8}\b/gi],
    ['rgb() colour', /\brgba?\(/g],
    ['hsl() colour', /\bhsla?\(/g],
    ['px font size', /font-size:\s*[\d.]+px/g],
    ['px font shorthand', /\bfont:[^;}]*\d+px/g],
    ['px radius', /border-radius:[^;}]*\d+px/g],
    ['ms duration', /\d+(\.\d+)?ms\b/g],
    ['s duration', /(transition|animation)[\w-]*:[^;}]*\d(\.\d+)?s\b/g],
    ['weight other than 400, 600 or 700', /font-weight:\s*(?!(400|600|700)\b)\d+/g],
    ['upper case', /text-transform:\s*uppercase/g],
    ['positive letter-spacing', /letter-spacing:\s*0?\.\d/g],
  ];
  const found = banned.flatMap(([label, pattern]) => [...rules.matchAll(pattern)].map((match) => `${label}: ${match[0]}`));
  assert.deepEqual(found, []);
});
