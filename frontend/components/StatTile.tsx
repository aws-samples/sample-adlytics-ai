// SPDX-License-Identifier: MIT-0
'use client';
import type { ReactNode } from 'react';

import { Icon } from './Icon';
import { InfoTip } from './InfoTip';

/**
 * One stat tile (design-system §5.3), shared by every page that shows figures as tiles. The label
 * sits in a reserved two-line area so values line up; the value never wraps; the change chip has
 * its own line under it; then the comparison and the basis. Every text is served or formatted
 * from a served value: the tile computes nothing.
 *
 * - `onOpen` makes the whole tile the button that opens its focus view, with a chevron on hover
 *   and focus; such a tile has no info pop-up and shows its basis in full.
 * - Otherwise `info` and `exact` fill the label's info pop-up: the definition and, when the
 *   value is shown in whole units, the exact two-place value (S5). The basis is then clamped to
 *   two lines and repeated in full in the pop-up.
 * - `absent` replaces the value with "Not available" (or `absentValue`) and puts the served
 *   reason in the basis slot, on the sunken surface.
 */
export function StatTile({
  absent = null,
  absentValue = 'Not available',
  basis = null,
  change = null,
  children,
  className,
  comparison = null,
  exact = null,
  info = null,
  infoTitle,
  label,
  market = null,
  onOpen,
  openDisabled = false,
  openLabel,
  slot,
  value,
}: {
  /** The served reason a figure is absent; null for a present figure. */
  readonly absent?: ReactNode;
  readonly absentValue?: string;
  readonly basis?: ReactNode;
  /** The change chip (`TileChange` or `ChangeChip`), on its own line under the value. */
  readonly change?: ReactNode;
  /** Lines the tile carries after its basis, such as a coverage absence or a link. */
  readonly children?: ReactNode;
  readonly className?: string;
  /** "{prior window}: {served prior}" or the served comparison text. */
  readonly comparison?: ReactNode;
  /** The exact two-place value of a whole-unit money value, shown in the info pop-up. */
  readonly exact?: string | null;
  /** The info pop-up's definition. */
  readonly info?: ReactNode;
  /** The info pop-up's title, when it names the concept rather than the tile ("Low, likely and high"). */
  readonly infoTitle?: string;
  readonly label: string;
  /** The served marketplace a tile measures, when the page shows more than one. */
  readonly market?: ReactNode;
  readonly onOpen?: ((origin: HTMLButtonElement) => void) | undefined;
  /** The opener stays in place but can't open (the selection it needs isn't served). */
  readonly openDisabled?: boolean;
  /** The opener's accessible name, which names the tile ("Open the focus view for …"). */
  readonly openLabel?: string;
  /** The tile's `data-slot`, for the mockup trace. */
  readonly slot?: string;
  readonly value?: ReactNode;
}) {
  const missing = absent !== null && absent !== undefined && absent !== false;
  const opener = onOpen !== undefined && !missing;
  const hasInfo = (info !== null && info !== undefined) || exact !== null;
  const tip = opener || !hasInfo ? null : <InfoTip title={infoTitle ?? label}>
    {info === null || info === undefined ? null : <span className="line">{info}</span>}
    {exact === null ? null : <span className="line">Exact value: {exact}</span>}
    {basis === null || basis === undefined || basis === info ? null : <span className="line">{basis}</span>}
  </InfoTip>;
  const classes = ['tile', 'stat-tile', missing ? 'na' : opener ? 'opener' : 'static', className]
    .filter((part) => part !== undefined && part !== '')
    .join(' ');
  return <div className={classes} data-slot={slot}>
    <div className="k"><span className="t-l">{label}</span>{tip}</div>
    {market === null || market === undefined ? null : <span className="market">{market}</span>}
    <span className="v num">{missing ? absentValue : value}</span>
    {missing || change === null || change === undefined ? null : <span className="t-chg">{change}</span>}
    {missing || comparison === null || comparison === undefined ? null : <span className="prior">{comparison}</span>}
    {missing
      ? <span className="basis reason">{absent}</span>
      : basis === null || basis === undefined ? null : <span className={tip === null ? 'basis' : 'basis clamp'}>{basis}</span>}
    {children}
    {opener ? <>
      <button type="button" className="ask" aria-haspopup="dialog" disabled={openDisabled} onClick={(event) => onOpen(event.currentTarget)}>{openLabel ?? `Open the focus view for ${label.toLowerCase()}`}</button>
      <span className="chev"><Icon name="open" small /></span>
    </> : null}
  </div>;
}
