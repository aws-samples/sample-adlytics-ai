// SPDX-License-Identifier: MIT-0
'use client';

import Link from 'next/link';
import { notFoundLabel, rootTab, visibleHubs } from '@/lib/route-manifest';
import { PAGE_HEADING_ID } from './Dialog';
import { EvenGrid } from './EvenGrid';
import { Icon } from './Icon';

/**
 * The not-found page (ADR-123 decision 2, ia §6.3 #6): static, with no data and no session. It
 * offers the root tab, which reads "Go to Overview" once Overview ships, and the customer hubs
 * from the manifest as link cards with their first tab's question (design §5.10). Operator hubs
 * aren't listed, because a signed-out visit can't know the session's entitlements.
 */
export function NotFoundPage() {
  const root = rootTab();
  const hubs = visibleHubs({}).filter((hub) => hub.audience === 'customer');
  return (
    <div className="nf">
      <span className="callout-ic" aria-hidden="true"><Icon name="map" /></span>
      <h1 id={PAGE_HEADING_ID} tabIndex={-1}>{notFoundLabel}</h1>
      <p>This page doesn&apos;t exist or has moved.</p>
      <p><Link className="btn primary" href="/">Go to {root.label}</Link></p>
      <h2>Hubs</h2>
      <EvenGrid kind="cards" className="nf-hubs">
        {hubs.map((hub) => {
          const question = hub.tabs[0]?.question ?? null;
          return <Link className="lcard" href={hub.tabs[0]?.route ?? '/'} key={hub.hub_id}>
            <span className="lcard-t">
              <strong>{hub.label}</strong>
              {question === null ? null : <span className="lcard-s">{question}</span>}
            </span>
            <Icon name="open" />
          </Link>;
        })}
      </EvenGrid>
    </div>
  );
}
