// SPDX-License-Identifier: MIT-0
/**
 * Amazon's forecast read routes (ADR-165): two GET routes behind the existing session authorizer,
 * served whether or not the Adlytics model is switched on, by the same read function as the
 * Adlytics model's routes, with route keys equal to the generated API contract. A drift here would
 * serve a route the Python handler doesn't know, or leave the default Demand forecast page with
 * nothing to read.
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { AMAZON_FORECAST_ROUTES } from '../lib/stacks/api-stack';
import { TEST_CONFIG_CHRONOS_OFF } from './support/config';
import { everyTemplate, resourcesOfType } from './support/templates';

const GENERATED = path.join(__dirname, '..', '..', 'contracts', 'generated', 'amazon-forecast-api.json');
const HANDLER = 'adapters.inbound.forecast_read.handler.handler';

describe("Amazon's forecast read routes", () => {
  it('declares the route keys the generated API contract names', () => {
    const generated = JSON.parse(fs.readFileSync(GENERATED, 'utf8')) as { routes: string[] };
    expect([...AMAZON_FORECAST_ROUTES]).toEqual(generated.routes);
  });

  it.each([
    ['on', everyTemplate().ApiStack],
    ['off', everyTemplate(TEST_CONFIG_CHRONOS_OFF).ApiStack],
  ] as const)('routes both keys as GET through the session authorizer with the Adlytics model %s', (_, api) => {
    const routes = resourcesOfType(api, 'AWS::ApiGatewayV2::Route').filter((route) =>
      String(route.RouteKey).includes('/amazon-forecast'),
    );
    expect(routes.map((route) => route.RouteKey).sort()).toEqual([
      'GET /api/amazon-forecast',
      'GET /api/amazon-forecast/status',
    ]);
    for (const route of routes) {
      expect(route.AuthorizationType).toBe('CUSTOM');
      expect(route.AuthorizerId).toBeDefined();
    }
    // One read function serves both sources.
    const readers = resourcesOfType(api, 'AWS::Lambda::Function').filter((fn) => fn.Handler === HANDLER);
    expect(readers).toHaveLength(1);
  });
});
