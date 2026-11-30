// SPDX-License-Identifier: MIT-0
'use client';
import { PRODUCT_NAME_PENDING, PRODUCT_NAME_TIP } from '@/lib/retail-health-product';

import { InfoTip } from './InfoTip';

/** The one pop-up that explains an unnamed product's caption (F-04 P1), shown once per surface. */
export function ProductNameTip() {
  return <InfoTip title={PRODUCT_NAME_PENDING}>{PRODUCT_NAME_TIP}</InfoTip>;
}
