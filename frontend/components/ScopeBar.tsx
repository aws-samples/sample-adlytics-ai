// SPDX-License-Identifier: MIT-0
import type { ReactNode } from 'react';

import { formatIsoDateRange } from '@/lib/exact-format';
import type { AnyTemporalControl, TemporalWindow } from '@/lib/presentation-v2';

import { dayCount } from './TemporalControl';

/** The label a page with a window control shows before its window text (R2-3). */
export const SCOPE_CURRENT_PERIOD = 'Current period';
/** The window control's visible caption in the scope bar (design §6.3). */
export const SCOPE_WINDOW_CAPTION = 'Window';

/**
 * The scope bar's window text (R2-3): "{range} · {n} days · compared with {prior}". Every part
 * is a served window; the browser only counts the days between two served dates. A page with no
 * served comparison window ends after the day count.
 */
export function scopeWindowText(window: TemporalWindow, prior: TemporalWindow | null): string {
  const days = dayCount(window.start, window.end);
  const lead = `${formatIsoDateRange(window.start, window.end)} · ${days} ${days === 1 ? 'day' : 'days'}`;
  return prior === null ? lead : `${lead} · compared with ${formatIsoDateRange(prior.start, prior.end)}`;
}

/**
 * The label and window text a served control gives the scope bar. A date control reads
 * "Current period" and its resolved window (no option is guessed for a served default, P1
 * interim until P2-01); Retention's fixed vintage reads its served label, or nothing.
 */
export function controlScope(control: AnyTemporalControl, prior: TemporalWindow | null): {
  readonly label: string | undefined;
  readonly windowText: string | null;
} {
  if (!('presets' in control)) return { label: undefined, windowText: control.resolved?.label_text ?? null };
  return { label: SCOPE_CURRENT_PERIOD, windowText: scopeWindowText(control.resolved.window, prior) };
}

/**
 * The parts of a page's scope bar its route adapter supplies; the controller adds the window
 * control and, unless the adapter serves its own text, the window text built from the control.
 */
export interface ScopeParts {
  /** Replaces "Current period" (a single-window page names its window kind). */
  readonly label?: string;
  /** Served text that replaces the window text built from the control; null shows none. */
  readonly windowText?: string | null;
  /** The served comparison window the built window text names. */
  readonly prior?: TemporalWindow | null;
  /** True when the window text is a served line that changes in place (announced politely). */
  readonly live?: boolean;
  readonly pills?: ReactNode;
  readonly freshness?: ReactNode;
  readonly filters?: ReactNode;
  /** A served line under the bar: the page's served scope sentence or comparison note. */
  readonly note?: ReactNode;
  /** Content above the bar that belongs to the page's identity (the campaign switcher). */
  readonly lead?: ReactNode;
}

/**
 * One scope bar on every page with a window (design-system §4.2 item 3, §5.4; R2-3, R2-4): on
 * the left the label and window text, then the freshness and scope pills; on the right the window
 * control and page filters. It wraps below 720 px and stacks below 560 px (stylesheet).
 */
export function ScopeBar({
  ariaLabel = 'Period and scope',
  control,
  controlLabel,
  filters,
  freshness,
  label,
  live = false,
  note,
  pills,
  windowText,
}: {
  readonly ariaLabel?: string;
  readonly control?: ReactNode;
  /** The control's visible caption ("Window", "Weeks"); the control keeps its own accessible name. */
  readonly controlLabel?: string | undefined;
  readonly filters?: ReactNode;
  readonly freshness?: ReactNode;
  readonly label?: string | undefined;
  readonly live?: boolean;
  /** A served line under the bar (a calendar period's comparison note). */
  readonly note?: ReactNode;
  readonly pills?: ReactNode;
  /** The window text; undefined while loading draws its skeleton, null draws none. */
  readonly windowText?: ReactNode;
}) {
  const hasPills = (pills !== undefined && pills !== null) || (freshness !== undefined && freshness !== null);
  const hasRight = (control !== undefined && control !== null) || (filters !== undefined && filters !== null);
  return <section className="scope-bar" aria-label={ariaLabel}>
    <div className="scope-left">
      {windowText === undefined
        ? <p className="scope-win scope-skel" aria-hidden="true"><span className="skel h-line" /></p>
        : windowText === null && label === undefined ? null : <p className="scope-win" aria-live={live ? 'polite' : undefined}>
          {label === undefined ? null : <span className="scope-label">{label}</span>}
          {windowText === null ? null : <span className="scope-text">{windowText}</span>}
        </p>}
      {hasPills ? <div className="scope-pills">{pills}{freshness}</div> : null}
    </div>
    {hasRight ? <div className="scope-right">
      {control === undefined || control === null || controlLabel === undefined ? control : <div className="scope-field">
        <span className="scope-field-l" aria-hidden="true">{controlLabel}</span>
        {control}
      </div>}
      {filters}
    </div> : null}
    {note === undefined || note === null ? null : <p className="scope-note">{note}</p>}
  </section>;
}
