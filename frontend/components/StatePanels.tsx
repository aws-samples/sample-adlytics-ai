// SPDX-License-Identifier: MIT-0
/**
 * Shared state components (ia §7.9, §8.3): a callout that names what is missing in plain
 * words with the next step, and the page error, which keeps the hub header above it and
 * offers Try again and a way to the root tab. Both use the one empty-state layout (design
 * §5.10): an icon in a soft circle, a title, one line and the actions.
 */
'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import type { ReactNode } from 'react';

import { locateRoute, rootTab } from '@/lib/route-manifest';
import { EvenGrid } from './EvenGrid';
import { Icon, type IconName } from './Icon';

export function StateCallout({
  actions,
  children,
  headingLevel = 2,
  icon,
  live,
  title,
  tone = 'neutral',
}: {
  readonly actions?: ReactNode;
  readonly children: ReactNode;
  readonly headingLevel?: 2 | 3;
  /** The circle's icon; by default info for neutral, a warning for warn and bad. */
  readonly icon?: IconName;
  /** `alert` for a failure the user just caused or must act on; `status` for a calm update. */
  readonly live?: 'alert' | 'status';
  readonly title: string;
  readonly tone?: 'neutral' | 'warn' | 'bad';
}) {
  const Heading = headingLevel === 2 ? 'h2' : 'h3';
  return (
    <section className={`callout empty-state ${tone}`} {...(live === undefined ? {} : { role: live })}>
      <span className="callout-ic" aria-hidden="true"><Icon name={icon ?? (tone === 'neutral' ? 'info' : 'warn')} /></span>
      <Heading>{title}</Heading>
      <p>{children}</p>
      {actions === undefined ? null : <div className="acts">{actions}</div>}
    </section>
  );
}

/**
 * "Go to {root tab}": the root route's own tab label, so it reads "Go to Overview" once that
 * ships. On the root tab itself the link would lead back here, so it isn't offered.
 */
export function GoToRootLink({ primary = false }: { readonly primary?: boolean }) {
  const pathname = usePathname();
  const root = rootTab();
  if (locateRoute(pathname ?? '/')?.tab.tab_id === root.tab_id) return null;
  return <Link className={primary ? 'btn primary' : 'btn'} href="/">Go to {root.label}</Link>;
}

/**
 * Design §5.12: "We couldn't load {tab}", named by the open tab, with Try again first. The
 * message says what to do; it never claims anything about the data.
 */
export function PageError({ message, onRetry }: { readonly message: string; readonly onRetry?: () => void }) {
  const pathname = usePathname();
  const tab = locateRoute(pathname ?? '/')?.tab.label ?? null;
  return (
    <StateCallout
      live="alert"
      title={tab === null ? "We couldn't load this page" : `We couldn't load ${tab}`}
      tone="warn"
      actions={<>
        {onRetry === undefined ? null : <button type="button" className="btn primary" onClick={onRetry}>Try again</button>}
        <GoToRootLink />
      </>}
    >
      {message}
    </StateCallout>
  );
}

/**
 * Design §5.11: a page's loading skeleton draws the template (tile row, one chart card) under
 * the scope bar's outline, and its one polite line says "Loading {tab}".
 */
export function TemplateSkeleton({ className, tab, tiles = 4 }: {
  readonly className?: string;
  readonly tab: string;
  readonly tiles?: 0 | 2 | 3 | 4;
}) {
  return <div className={className} role="status" aria-label={`Loading ${tab}`}>
    {tiles === 0 ? null : <div aria-hidden="true"><EvenGrid kind="tiles">
      {Array.from({ length: tiles }, (_, item) => <div className="tile static" key={item}><span className="skel h-label" /><span className="skel h-value" /><span className="skel h-line short" /></div>)}
    </EvenGrid></div>}
    <div className="panel" aria-hidden="true"><span className="skel h-label" /><span className="skel h-chart" /></div>
    <p className="loading-note"><span className="spin" aria-hidden="true" />Loading {tab}…</p>
  </div>;
}
