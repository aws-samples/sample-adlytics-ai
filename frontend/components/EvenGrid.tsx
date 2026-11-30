// SPDX-License-Identifier: MIT-0
import type { ReactNode } from 'react';

/**
 * The even grid (owner rule 2026-11-27, design-system §3.7): the wrapper is the grid's own size
 * container, and the stylesheet picks the column count from the number of rendered children, so
 * a row never leaves an orphan such as 3 above 1. Tiles take 2, 3 or 4 columns from 420, 640 and
 * 900 px; cards from 496, 752 and 1,008 px. Pure CSS: nothing is measured in script.
 */
export function EvenGrid({
  kind,
  className,
  children,
}: {
  readonly kind: 'tiles' | 'cards';
  readonly className?: string;
  readonly children: ReactNode;
}) {
  return (
    <div className="eg">
      <div className={className === undefined ? `eg-grid ${kind}` : `eg-grid ${kind} ${className}`}>{children}</div>
    </div>
  );
}
