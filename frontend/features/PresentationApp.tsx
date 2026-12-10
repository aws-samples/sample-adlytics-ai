// SPDX-License-Identifier: MIT-0
import type { ReactNode } from 'react';

import {
  ApplicationController,
  PresentationController,
  type PresentationRoute,
} from '@/components/PresentationController';
import { DemandForecastSources } from '@/components/AmazonForecastView';
import { NotFoundPage } from '@/components/NotFoundPage';
import { PromptAdminPage } from '@/components/PromptAdminPage';
import { notFoundTitle } from '@/components/notFoundTitle';

export function ApplicationRoot({ children }: { readonly children: ReactNode }) {
  return <ApplicationController>{children}</ApplicationController>;
}

export function PromptAdministrationApp() {
  return <PromptAdminPage />;
}

export { notFoundTitle };

export function NotFoundApp() {
  return <NotFoundPage />;
}

export function PresentationApp({ route }: { readonly route: PresentationRoute }) {
  return <PresentationController route={route} />;
}
/**
 * ADR-163, ADR-165: the Demand forecast tab shows Amazon's forecast by default, and the Adlytics
 * model's only where the deployment serves it; the root layout's controller owns the shell.
 */
export function DemandForecastApp() {
  return <DemandForecastSources />;
}
